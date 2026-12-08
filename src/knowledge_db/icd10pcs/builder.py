"""Build the ICD-10-PCS FY 2027 SQLite (relational/axes + FTS5) and USearch vector databases."""

from __future__ import annotations

import collections
import fnmatch
import pathlib
import re
import sqlite3
import time
import zipfile
from typing import Any

from knowledge_db.config import (
    ICD10PCS_DATA_DIR,
    ICD10PCS_SQLITE_PATH,
)
from knowledge_db.hybrid import build_corpus_vectors
from knowledge_db.text_utils import normalize_whitespace, tokenize_for_fts_index

SECTION_NAMES: dict[str, str] = {
    "0": "Medical and Surgical",
    "1": "Obstetrics",
    "2": "Placement",
    "3": "Administration",
    "4": "Measurement and Monitoring",
    "5": "Extracorporeal or Systemic Assistance and Performance",
    "6": "Extracorporeal or Systemic Therapies",
    "7": "Osteopathic",
    "8": "Other Procedures",
    "9": "Chiropractic",
    "B": "Imaging",
    "C": "Nuclear Medicine",
    "D": "Radiation Therapy",
    "F": "Physical Rehabilitation and Diagnostic Audiology",
    "G": "Mental Health",
    "H": "Substance Abuse Treatment",
    "X": "New Technology",
}

APPROACH_SECTIONS = frozenset({"0", "1", "2", "3", "4", "8", "X"})

APPROACH_NAMES: dict[str, str] = {
    "0": "Open",
    "3": "Percutaneous",
    "4": "Percutaneous Endoscopic",
    "7": "Via Natural or Artificial Opening",
    "8": "Via Natural or Artificial Opening Endoscopic",
    "F": "Via Natural or Artificial Opening With Percutaneous Endoscopic Assistance",
    "X": "External",
}

_NEW_TECH_RE = re.compile(r"New Technology Group (\d+)\b")
_YEAR_RE = re.compile(r"(\d{4})")


def _parse_header_axes(code: str, long_desc: str) -> tuple[str, str, str, str]:
    """Extract (section_name, body_system_name, root_operation_name) from a 3-char header."""
    sec_code = code[0]
    sec_name = SECTION_NAMES.get(sec_code, "")

    if sec_code == "0":
        if ", " in long_desc:
            bs_name, op_name = long_desc.rsplit(", ", 1)
        else:
            bs_name, op_name = long_desc, ""
        return sec_code, sec_name, bs_name.strip(), op_name.strip()

    remainder = long_desc
    prefix = f"{sec_name}, "
    if sec_name and remainder.startswith(prefix):
        remainder = remainder[len(prefix):]
    elif ", " in remainder:
        parsed_sec, remainder = remainder.split(", ", 1)
        if not sec_name:
            sec_name = parsed_sec.strip()

    if sec_code in {"G", "H"}:
        return sec_code, sec_name, "None", remainder.strip()

    if ", " in remainder:
        bs_name, op_name = remainder.rsplit(", ", 1)
        return sec_code, sec_name, bs_name.strip(), op_name.strip()

    # Tables such as X0Z / XEZ omit a Root Operation segment.
    return sec_code, sec_name, remainder.strip(), ""


def _locate_sources(
    data_dir: pathlib.Path,
) -> tuple[zipfile.ZipFile | None, str | pathlib.Path, str | pathlib.Path | None]:
    """Locate the ICD-10-PCS Order File and optional Addenda file (loose or zipped)."""
    if not data_dir.exists():
        raise FileNotFoundError(f"ICD-10-PCS data directory not found: {data_dir}")

    order_txt = sorted(data_dir.glob("icd10pcs_order_*.txt"))
    addenda_txt = sorted(data_dir.glob("order_addenda_*.txt"))
    if order_txt:
        return None, order_txt[0], (addenda_txt[0] if addenda_txt else None)

    zip_candidates = sorted(data_dir.glob("*.zip"))
    for zpath in zip_candidates:
        zf = zipfile.ZipFile(zpath, "r")
        order_member: str | None = None
        addenda_member: str | None = None
        for name in zf.namelist():
            base = pathlib.PurePosixPath(name).name.lower()
            if fnmatch.fnmatch(base, "icd10pcs_order_*.txt"):
                order_member = name
            elif fnmatch.fnmatch(base, "order_addenda_*.txt"):
                addenda_member = name
        if order_member is not None:
            return zf, order_member, addenda_member
        zf.close()

    raise FileNotFoundError(f"No ICD-10-PCS order file or zip archive found in {data_dir}")


def _read_text_source(zf: zipfile.ZipFile | None, source: str | pathlib.Path) -> str:
    if zf is not None and isinstance(source, str):
        return zf.read(source).decode("utf-8")
    assert isinstance(source, pathlib.Path)
    return source.read_text(encoding="utf-8")


def _parse_addenda(text: str) -> dict[str, tuple[str, str, str]]:
    """Parse order_addenda_*.txt returning {code: (action, short_desc, long_desc)}."""
    out: dict[str, tuple[str, str, str]] = {}
    for raw_line in text.splitlines():
        line = raw_line.rstrip("\r\n")
        if not line or ":" not in line[:13]:
            continue
        action = line[:13].split(":", 1)[0].strip()
        if len(line) < 82:
            continue
        code = line[13:20].strip()
        short_desc = normalize_whitespace(line[21:81])
        long_desc = normalize_whitespace(line[82:])
        if code:
            out[code] = (action, short_desc, long_desc)
    return out


def build_icd10pcs_sqlite(
    data_dir: pathlib.Path = ICD10PCS_DATA_DIR,
    sqlite_path: pathlib.Path = ICD10PCS_SQLITE_PATH,
) -> pathlib.Path:
    """Parse ICD-10-PCS Order File + Addenda into SQLite relational + FTS5 tables."""
    t0 = time.monotonic()
    sqlite_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = sqlite_path.with_suffix(".sqlite.tmp")
    if tmp_path.exists():
        tmp_path.unlink()

    zf, order_src, addenda_src = _locate_sources(data_dir)
    try:
        order_name = (order_src if isinstance(order_src, str) else order_src.name)
        year_match = _YEAR_RE.search(order_name)
        release_version = year_match.group(1) if year_match else "2027"

        addenda_map = (_parse_addenda(_read_text_source(zf, addenda_src))
                       if addenda_src is not None else {})
        order_lines = _read_text_source(zf, order_src).splitlines()
    finally:
        if zf is not None:
            zf.close()

    # Pass 1: parse fixed-width records and collect 3-char table header metadata
    raw_records: list[dict[str, Any]] = []
    table_meta: dict[str, dict[str, Any]] = {}
    section_counts: dict[str, dict[str, int]] = collections.defaultdict(lambda: {
        "headers": 0,
        "valid": 0
    })
    table_valid_counts: dict[str, int] = collections.Counter()

    for line in order_lines:
        if not line.strip() or len(line) < 78:
            continue
        order_num = int(line[0:5])
        code = line[6:13].strip()
        is_billable = 1 if line[14:15] == "1" else 0
        short_desc = normalize_whitespace(line[16:76])
        long_desc = normalize_whitespace(line[77:])

        if is_billable == 0:
            sec_code, sec_name, bs_name, op_name = _parse_header_axes(code, long_desc)
            bs_code = code[1:2]
            op_code = code[2:3]
            table_meta[code] = {
                "table_code": code,
                "order_num": order_num,
                "section_code": sec_code,
                "section_name": sec_name,
                "body_system_code": bs_code,
                "body_system_name": bs_name,
                "root_operation_code": op_code,
                "root_operation_name": op_name,
                "short_desc": short_desc,
                "long_desc": long_desc,
            }
            section_counts[sec_code]["headers"] += 1
        else:
            sec_code = code[0:1]
            table_valid_counts[code[:3]] += 1
            section_counts[sec_code]["valid"] += 1

        raw_records.append({
            "order_num": order_num,
            "code": code,
            "is_billable": is_billable,
            "short_desc": short_desc,
            "long_desc": long_desc,
        })

    conn = sqlite3.connect(str(tmp_path))
    try:
        conn.execute("PRAGMA journal_mode = OFF")
        conn.execute("PRAGMA synchronous = OFF")
        conn.execute("PRAGMA temp_store = MEMORY")

        conn.executescript("""
            CREATE TABLE metadata (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE sections (
                section_code TEXT PRIMARY KEY,
                section_name TEXT NOT NULL,
                header_count INTEGER NOT NULL,
                valid_count INTEGER NOT NULL
            );

            CREATE TABLE pcs_tables (
                table_code TEXT PRIMARY KEY,
                order_num INTEGER NOT NULL,
                section_code TEXT NOT NULL,
                section_name TEXT NOT NULL,
                body_system_code TEXT NOT NULL,
                body_system_name TEXT NOT NULL,
                root_operation_code TEXT NOT NULL,
                root_operation_name TEXT NOT NULL,
                short_desc TEXT NOT NULL,
                long_desc TEXT NOT NULL,
                valid_count INTEGER NOT NULL
            );

            CREATE TABLE pcs_codes (
                code TEXT PRIMARY KEY,
                vec_idx INTEGER NOT NULL UNIQUE,
                order_num INTEGER NOT NULL UNIQUE,
                table_code TEXT NOT NULL,
                section_code TEXT NOT NULL,
                section_name TEXT NOT NULL,
                body_system_code TEXT NOT NULL,
                body_system_name TEXT NOT NULL,
                root_operation_code TEXT NOT NULL,
                root_operation_name TEXT NOT NULL,
                body_part_code TEXT NOT NULL,
                approach_code TEXT NOT NULL,
                approach_name TEXT NOT NULL,
                device_code TEXT NOT NULL,
                qualifier_code TEXT NOT NULL,
                is_billable INTEGER NOT NULL,
                is_addendum INTEGER NOT NULL,
                new_tech_group INTEGER,
                short_desc TEXT NOT NULL,
                long_desc TEXT NOT NULL
            );

            CREATE TABLE addenda (
                code TEXT PRIMARY KEY,
                action TEXT NOT NULL,
                is_billable INTEGER NOT NULL,
                section_code TEXT NOT NULL,
                short_desc TEXT NOT NULL,
                long_desc TEXT NOT NULL
            );

            CREATE TABLE icd10pcs_summary (
                vec_idx INTEGER PRIMARY KEY,
                code TEXT NOT NULL UNIQUE,
                order_num INTEGER NOT NULL UNIQUE,
                table_code TEXT NOT NULL,
                section_code TEXT NOT NULL,
                section_name TEXT NOT NULL,
                body_system_code TEXT NOT NULL,
                body_system_name TEXT NOT NULL,
                root_operation_code TEXT NOT NULL,
                root_operation_name TEXT NOT NULL,
                approach_code TEXT NOT NULL,
                approach_name TEXT NOT NULL,
                is_billable INTEGER NOT NULL,
                is_addendum INTEGER NOT NULL,
                new_tech_group INTEGER,
                short_desc TEXT NOT NULL,
                long_desc TEXT NOT NULL,
                search_doc TEXT NOT NULL
            );

            CREATE VIRTUAL TABLE icd10pcs_fts USING fts5(
                vec_idx UNINDEXED,
                code UNINDEXED,
                section_code UNINDEXED,
                table_code UNINDEXED,
                body_system_code UNINDEXED,
                root_operation_code UNINDEXED,
                approach_code UNINDEXED,
                is_billable UNINDEXED,
                is_addendum UNINDEXED,
                new_tech_group UNINDEXED,
                is_primary UNINDEXED,
                term_text UNINDEXED,
                fts_tokens
            );
            """)

        conn.executemany(
            "INSERT INTO metadata VALUES (?, ?)",
            [
                ("release_version", release_version),
                ("total_records", str(len(raw_records))),
                ("header_count", str(len(table_meta))),
                ("valid_code_count", str(len(raw_records) - len(table_meta))),
                ("addenda_count", str(len(addenda_map))),
            ],
        )

        section_rows = [(
            sec_code,
            SECTION_NAMES.get(sec_code, ""),
            counts["headers"],
            counts["valid"],
        ) for sec_code, counts in sorted(section_counts.items())]
        conn.executemany("INSERT INTO sections VALUES (?, ?, ?, ?)", section_rows)

        table_rows = [(
            t["table_code"],
            t["order_num"],
            t["section_code"],
            t["section_name"],
            t["body_system_code"],
            t["body_system_name"],
            t["root_operation_code"],
            t["root_operation_name"],
            t["short_desc"],
            t["long_desc"],
            int(table_valid_counts.get(t["table_code"], 0)),
        ) for t in sorted(table_meta.values(), key=lambda x: x["order_num"])]
        conn.executemany(
            "INSERT INTO pcs_tables VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            table_rows,
        )

        addenda_rows = [(
            code,
            action,
            1 if len(code) == 7 else 0,
            code[0],
            sdesc,
            ldesc,
        ) for code, (action, sdesc, ldesc) in sorted(addenda_map.items())]
        if addenda_rows:
            conn.executemany("INSERT INTO addenda VALUES (?, ?, ?, ?, ?, ?)", addenda_rows)

        code_batch: list[tuple[Any, ...]] = []
        summary_batch: list[tuple[Any, ...]] = []
        fts_batch: list[tuple[Any, ...]] = []

        for vec_idx, rec in enumerate(raw_records):
            code = rec["code"]
            order_num = rec["order_num"]
            is_billable = rec["is_billable"]
            short_desc = rec["short_desc"]
            long_desc = rec["long_desc"]

            table_code = code[:3]
            tmeta = table_meta.get(table_code)
            if tmeta is not None:
                sec_code = tmeta["section_code"]
                sec_name = tmeta["section_name"]
                bs_code = tmeta["body_system_code"]
                bs_name = tmeta["body_system_name"]
                op_code = tmeta["root_operation_code"]
                op_name = tmeta["root_operation_name"]
            else:
                sec_code = code[0:1]
                sec_name = SECTION_NAMES.get(sec_code, "")
                bs_code = code[1:2] if len(code) >= 2 else ""
                bs_name = ""
                op_code = code[2:3] if len(code) >= 3 else ""
                op_name = ""

            if is_billable == 1 and len(code) == 7:
                body_part_code = code[3:4]
                pos5 = code[4:5]
                device_code = code[5:6]
                qualifier_code = code[6:7]
                if sec_code in APPROACH_SECTIONS:
                    approach_code = pos5
                    approach_name = APPROACH_NAMES.get(pos5, "")
                else:
                    approach_code = ""
                    approach_name = ""
            else:
                body_part_code = ""
                approach_code = ""
                approach_name = ""
                device_code = ""
                qualifier_code = ""

            new_tech_group: int | None = None
            if sec_code == "X":
                m_nt = _NEW_TECH_RE.search(long_desc)
                if m_nt:
                    new_tech_group = int(m_nt.group(1))

            is_addendum = 1 if code in addenda_map else 0
            search_doc = long_desc

            code_batch.append((
                code,
                vec_idx,
                order_num,
                table_code,
                sec_code,
                sec_name,
                bs_code,
                bs_name,
                op_code,
                op_name,
                body_part_code,
                approach_code,
                approach_name,
                device_code,
                qualifier_code,
                is_billable,
                is_addendum,
                new_tech_group,
                short_desc,
                long_desc,
            ))

            summary_batch.append((
                vec_idx,
                code,
                order_num,
                table_code,
                sec_code,
                sec_name,
                bs_code,
                bs_name,
                op_code,
                op_name,
                approach_code,
                approach_name,
                is_billable,
                is_addendum,
                new_tech_group,
                short_desc,
                long_desc,
                search_doc,
            ))

            nt_val = new_tech_group if new_tech_group is not None else -1
            # Primary lexical row: full long description
            fts_terms: list[tuple[int, str]] = [(1, long_desc)]
            # Secondary lexical rows: abbreviated short description + section/axis context
            if short_desc and short_desc != long_desc:
                fts_terms.append((0, short_desc))
            if sec_code == "0" and bs_name:
                fts_terms.append((0, f"{sec_name} {bs_name} {op_name}".strip()))

            for is_primary, term_text in fts_terms:
                toks = tokenize_for_fts_index(term_text)
                if not toks:
                    continue
                fts_batch.append((
                    vec_idx,
                    code,
                    sec_code,
                    table_code,
                    bs_code,
                    op_code,
                    approach_code,
                    is_billable,
                    is_addendum,
                    nt_val,
                    is_primary,
                    term_text,
                    toks,
                ))

            if len(code_batch) >= 5000:
                conn.executemany(
                    "INSERT INTO pcs_codes VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    code_batch,
                )
                code_batch.clear()
            if len(summary_batch) >= 5000:
                conn.executemany(
                    "INSERT INTO icd10pcs_summary VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    summary_batch,
                )
                summary_batch.clear()
            if len(fts_batch) >= 10000:
                conn.executemany(
                    "INSERT INTO icd10pcs_fts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    fts_batch,
                )
                fts_batch.clear()

        if code_batch:
            conn.executemany(
                "INSERT INTO pcs_codes VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                code_batch,
            )
        if summary_batch:
            conn.executemany(
                "INSERT INTO icd10pcs_summary VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                summary_batch,
            )
        if fts_batch:
            conn.executemany(
                "INSERT INTO icd10pcs_fts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                fts_batch,
            )

        conn.executescript("""
            CREATE INDEX idx_pcs_table ON pcs_codes(table_code, order_num);
            CREATE INDEX idx_pcs_filters ON pcs_codes(
                section_code, body_system_code, root_operation_code, approach_code, is_billable
            );
            CREATE INDEX idx_pcs_summary_filters ON icd10pcs_summary(
                section_code, table_code, body_system_code, root_operation_code,
                approach_code, is_billable, is_addendum, new_tech_group
            );
            """)

        conn.commit()
    finally:
        conn.close()

    tmp_path.replace(sqlite_path)
    print(
        f"[ICD10-PCS] SQLite build complete ({len(raw_records):,} rows: "
        f"{len(table_meta):,} headers + {len(raw_records) - len(table_meta):,} codes) "
        f"in {time.monotonic() - t0:.1f}s -> {sqlite_path}",
        flush=True,
    )
    return sqlite_path


def build_icd10pcs_vectors(
    sqlite_path: pathlib.Path = ICD10PCS_SQLITE_PATH,
    vectors_path: pathlib.Path | None = None,
    usearch_path: pathlib.Path | None = None,
    embedder: object | None = None,
    embed_model: str | None = None,
    batch_size: int = 64,
    chunk_size: int = 4096,
) -> int:
    """Encode ICD-10-PCS summary search_doc rows into float16 memmap + USearch HNSW index."""
    return build_corpus_vectors(
        terminology="icd10pcs",
        sqlite_path=sqlite_path,
        summary_table="icd10pcs_summary",
        label="ICD10-PCS",
        vectors_path=vectors_path,
        usearch_path=usearch_path,
        embedder=embedder,
        embed_model=embed_model,
        batch_size=batch_size,
        chunk_size=chunk_size,
    )
