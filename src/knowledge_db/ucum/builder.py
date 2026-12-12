"""Build the UCUM 2.3 SQLite (definitions/common-units + FTS5) and USearch vector databases."""

from __future__ import annotations

import json
import pathlib
import re
import sqlite3
import time
import xml.etree.ElementTree as ET
import zipfile
from typing import Any

from knowledge_db.config import (
    UCUM_DATA_DIR,
    UCUM_SQLITE_PATH,
)
from knowledge_db.hybrid import (
    build_corpus_vectors,
    finalize_sqlite_build,
    prepare_sqlite_build_conn,
)
from knowledge_db.text_utils import normalize_whitespace, tokenize_for_fts_index
from knowledge_db.ucum.parser import (
    UcumEngine,
    UnitDefinition,
    dim_dict,
    format_dim_vector,
)

_ESSENCE_NS = "{http://unitsofmeasure.org/ucum-essence}"
_XLSX_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_ANNOTATION_RE = re.compile(r"\{([^{}]*)\}")


def _read_data_bytes(data_dir: pathlib.Path, rel_path: str) -> bytes:
    """Read a UCUM file from extracted ucum-main/ or fall back to ucum-main.zip."""
    disk_path = data_dir / "ucum-main" / rel_path
    if disk_path.exists():
        return disk_path.read_bytes()
    zip_path = data_dir / "ucum-main.zip"
    if zip_path.exists():
        with zipfile.ZipFile(zip_path) as zf:
            return zf.read(f"ucum-main/{rel_path}")
    raise FileNotFoundError(f"UCUM data file not found at {disk_path} or inside {zip_path}")


def _parse_essence_xml(
        xml_bytes: bytes) -> tuple[
            dict[str, str],
            list[dict[str, Any]],
            list[dict[str, Any]],
        ]:
    """Parse ucum-essence.xml into (metadata, prefixes, units)."""
    root = ET.fromstring(xml_bytes)
    meta = {
        "version": root.attrib.get("version", ""),
        "revision": root.attrib.get("revision", ""),
        "revision_date": root.attrib.get("revision-date", ""),
    }

    prefixes: list[dict[str, Any]] = []
    for p in root.findall(f"{_ESSENCE_NS}prefix"):
        val_el = p.find(f"{_ESSENCE_NS}value")
        val_str = val_el.attrib.get("value", "1") if val_el is not None else "1"
        prefixes.append({
            "code": p.attrib["Code"],
            "code_ci": p.attrib["CODE"],
            "name": normalize_whitespace(p.findtext(f"{_ESSENCE_NS}name") or ""),
            "print_symbol": normalize_whitespace(p.findtext(f"{_ESSENCE_NS}printSymbol") or ""),
            "value_str": val_str,
            "factor": float(val_str),
        })

    units: list[dict[str, Any]] = []
    for bu in root.findall(f"{_ESSENCE_NS}base-unit"):
        names = [
            normalize_whitespace(n.text or "")
            for n in bu.findall(f"{_ESSENCE_NS}name")
            if (n.text or "").strip()
        ]
        units.append({
            "code": bu.attrib["Code"],
            "code_ci": bu.attrib["CODE"],
            "entry_type": "base-unit",
            "names": names,
            "primary_name": names[0] if names else bu.attrib["Code"],
            "print_symbol": normalize_whitespace(bu.findtext(f"{_ESSENCE_NS}printSymbol") or ""),
            "property": normalize_whitespace(bu.findtext(f"{_ESSENCE_NS}property") or ""),
            "class_name": "base",
            "dim": bu.attrib.get("dim", ""),
            "is_metric": 1,
            "is_arbitrary": 0,
            "is_special": 0,
            "value_num": "1",
            "value_unit": bu.attrib["Code"],
            "value_unit_ci": bu.attrib["CODE"],
            "func_name": None,
            "func_value": None,
            "func_unit": None,
            "is_exact": 1,
        })

    for u in root.findall(f"{_ESSENCE_NS}unit"):
        names = [
            normalize_whitespace(n.text or "")
            for n in u.findall(f"{_ESSENCE_NS}name")
            if (n.text or "").strip()
        ]
        val_el = u.find(f"{_ESSENCE_NS}value")
        func_el = val_el.find(f"{_ESSENCE_NS}function") if val_el is not None else None
        val_num = val_el.attrib.get("value") if val_el is not None else None
        val_unit = val_el.attrib.get("Unit") if val_el is not None else None
        val_unit_ci = val_el.attrib.get("UNIT") if val_el is not None else None
        is_special = 1 if u.attrib.get("isSpecial") == "yes" else 0
        is_exact = 0 if (is_special or (val_num is not None and "." in val_num)) else 1
        units.append({
            "code": u.attrib["Code"],
            "code_ci": u.attrib["CODE"],
            "entry_type": "unit",
            "names": names,
            "primary_name": names[0] if names else u.attrib["Code"],
            "print_symbol": normalize_whitespace(u.findtext(f"{_ESSENCE_NS}printSymbol") or ""),
            "property": normalize_whitespace(u.findtext(f"{_ESSENCE_NS}property") or ""),
            "class_name": u.attrib.get("class", ""),
            "dim": None,
            "is_metric": 1 if u.attrib.get("isMetric") == "yes" else 0,
            "is_arbitrary": 1 if u.attrib.get("isArbitrary") == "yes" else 0,
            "is_special": is_special,
            "value_num": val_num,
            "value_unit": val_unit,
            "value_unit_ci": val_unit_ci,
            "func_name": func_el.attrib.get("name") if func_el is not None else None,
            "func_value": func_el.attrib.get("value") if func_el is not None else None,
            "func_unit": func_el.attrib.get("Unit") if func_el is not None else None,
            "is_exact": is_exact,
        })

    return meta, prefixes, units


def _parse_common_units_xlsx(xlsx_bytes: bytes) -> list[dict[str, Any]]:
    """Parse TableOfExampleUcumCodesForElectronicMessaging.xlsx using stdlib zipfile+ET."""
    import io

    rows_out: list[dict[str, Any]] = []
    with zipfile.ZipFile(io.BytesIO(xlsx_bytes)) as zf:
        ss: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            sst = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in sst.findall(f"{_XLSX_NS}si"):
                ss.append("".join(t.text or "" for t in si.iter(f"{_XLSX_NS}t")))

        ws = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
        all_rows = ws.findall(f".//{_XLSX_NS}row")
        for r in all_rows[2:]:  # skip title row (1) and header row (2)
            cells: dict[str, str] = {}
            for c in r.findall(f"{_XLSX_NS}c"):
                ref = c.attrib.get("r", "")
                col = "".join(ch for ch in ref if ch.isalpha())
                t = c.attrib.get("t")
                v = c.findtext(f"{_XLSX_NS}v")
                if t == "s" and v is not None:
                    val = ss[int(v)]
                elif t == "inlineStr":
                    val = "".join(x.text or "" for x in c.iter(f"{_XLSX_NS}t"))
                else:
                    val = v or ""
                cells[col] = val

            code = normalize_whitespace(cells.get("B", ""))
            if not code:
                continue
            row_num_raw = normalize_whitespace(cells.get("A", ""))
            row_num = int(row_num_raw) if row_num_raw.isdigit() else len(rows_out) + 1
            desc = normalize_whitespace(cells.get("C", ""))
            comment = normalize_whitespace(cells.get("D", ""))
            annotations = _ANNOTATION_RE.findall(code)
            rows_out.append({
                "row_num": row_num,
                "code": code,
                "code_ci": code.upper(),
                "description": desc,
                "comment": comment,
                "annotations": annotations,
                "is_ratio": 1 if "/" in code else 0,
                "has_bracket_unit": 1 if "[" in code else 0,
            })
    return rows_out


def build_ucum_sqlite(
    data_dir: pathlib.Path = UCUM_DATA_DIR,
    sqlite_path: pathlib.Path = UCUM_SQLITE_PATH,
) -> pathlib.Path:
    """Parse UCUM 2.3 essence XML and common-units XLSX into SQLite + FTS5."""
    t0 = time.monotonic()
    essence_bytes = _read_data_bytes(data_dir, "ucum-essence.xml")
    xlsx_bytes = _read_data_bytes(
        data_dir,
        "common-units/TableOfExampleUcumCodesForElectronicMessaging.xlsx",
    )

    meta, prefixes, units = _parse_essence_xml(essence_bytes)
    common_units = _parse_common_units_xlsx(xlsx_bytes)

    engine = UcumEngine(
        prefixes={p["code"]: float(p["factor"]) for p in prefixes},
        units={
            u["code"]:
                UnitDefinition(
                    code=u["code"],
                    code_ci=u["code_ci"],
                    primary_name=u["primary_name"],
                    is_base=(u["entry_type"] == "base-unit"),
                    is_metric=bool(u["is_metric"]),
                    is_arbitrary=bool(u["is_arbitrary"]),
                    is_special=bool(u["is_special"]),
                    dim_symbol=u["dim"] or None,
                    value_num=u["value_num"],
                    value_unit=u["value_unit"],
                    func_name=u["func_name"],
                    func_value=u["func_value"],
                    func_unit=u["func_unit"],
                ) for u in units
        },
    )

    sqlite_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = sqlite_path.with_suffix(".sqlite.tmp")
    if tmp_path.exists():
        tmp_path.unlink()

    conn = prepare_sqlite_build_conn(tmp_path)
    try:
        conn.executescript("""
            CREATE TABLE ucum_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            ) WITHOUT ROWID;

            CREATE TABLE ucum_prefixes (
                code TEXT PRIMARY KEY,
                code_ci TEXT NOT NULL,
                name TEXT NOT NULL,
                print_symbol TEXT NOT NULL,
                value_str TEXT NOT NULL,
                factor REAL NOT NULL
            ) WITHOUT ROWID;

            CREATE TABLE ucum_units (
                code TEXT PRIMARY KEY,
                code_ci TEXT NOT NULL,
                entry_type TEXT NOT NULL,
                names_json TEXT NOT NULL,
                primary_name TEXT NOT NULL,
                print_symbol TEXT NOT NULL,
                property TEXT NOT NULL,
                class_name TEXT NOT NULL,
                dim TEXT,
                is_metric INTEGER NOT NULL,
                is_arbitrary INTEGER NOT NULL,
                is_special INTEGER NOT NULL,
                value_num TEXT,
                value_unit TEXT,
                value_unit_ci TEXT,
                func_name TEXT,
                func_value TEXT,
                func_unit TEXT,
                is_exact INTEGER NOT NULL,
                canonical_factor REAL,
                dim_vector_json TEXT,
                dim_str TEXT
            ) WITHOUT ROWID;

            CREATE TABLE ucum_common_units (
                row_num INTEGER PRIMARY KEY,
                code TEXT NOT NULL,
                code_ci TEXT NOT NULL,
                description TEXT NOT NULL,
                comment TEXT NOT NULL,
                annotations_json TEXT NOT NULL,
                is_ratio INTEGER NOT NULL,
                has_bracket_unit INTEGER NOT NULL
            );

            CREATE TABLE ucum_summary (
                vec_idx INTEGER PRIMARY KEY,
                record_id TEXT NOT NULL UNIQUE,
                code TEXT NOT NULL,
                code_ci TEXT NOT NULL,
                entry_type TEXT NOT NULL,
                primary_name TEXT NOT NULL,
                names_text TEXT NOT NULL,
                print_symbol TEXT NOT NULL,
                property TEXT NOT NULL,
                class_name TEXT NOT NULL,
                is_metric INTEGER NOT NULL,
                is_arbitrary INTEGER NOT NULL,
                is_special INTEGER NOT NULL,
                is_common INTEGER NOT NULL,
                description TEXT NOT NULL,
                comment TEXT NOT NULL,
                search_doc TEXT NOT NULL,
                rerank_doc TEXT NOT NULL
            );

            CREATE VIRTUAL TABLE ucum_fts USING fts5(
                vec_idx UNINDEXED,
                record_id UNINDEXED,
                code UNINDEXED,
                code_ci UNINDEXED,
                entry_type UNINDEXED,
                class_name UNINDEXED,
                property UNINDEXED,
                is_metric UNINDEXED,
                is_arbitrary UNINDEXED,
                is_special UNINDEXED,
                is_common UNINDEXED,
                term_text,
                fts_tokens,
                tokenize = 'unicode61'
            );
            """)

        conn.executemany(
            "INSERT INTO ucum_meta VALUES (?, ?)",
            [
                ("version", meta["version"]),
                ("revision", meta["revision"]),
                ("revision_date", meta["revision_date"]),
            ],
        )

        conn.executemany(
            "INSERT INTO ucum_prefixes VALUES (?, ?, ?, ?, ?, ?)",
            [(
                p["code"],
                p["code_ci"],
                p["name"],
                p["print_symbol"],
                p["value_str"],
                p["factor"],
            ) for p in prefixes],
        )

        unit_rows: list[tuple[Any, ...]] = []
        for u in units:
            res = engine.get_resolved(u["code"])
            c_factor = res.factor if res is not None else None
            d_vec = json.dumps(dim_dict(res.dims)) if res is not None else None
            d_str = format_dim_vector(res.dims) if res is not None else None
            unit_rows.append((
                u["code"],
                u["code_ci"],
                u["entry_type"],
                json.dumps(u["names"], ensure_ascii=False),
                u["primary_name"],
                u["print_symbol"],
                u["property"],
                u["class_name"],
                u["dim"],
                u["is_metric"],
                u["is_arbitrary"],
                u["is_special"],
                u["value_num"],
                u["value_unit"],
                u["value_unit_ci"],
                u["func_name"],
                u["func_value"],
                u["func_unit"],
                u["is_exact"],
                c_factor,
                d_vec,
                d_str,
            ))
        conn.executemany(
            "INSERT INTO ucum_units VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            unit_rows,
        )

        conn.executemany(
            "INSERT INTO ucum_common_units VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [(
                cu["row_num"],
                cu["code"],
                cu["code_ci"],
                cu["description"],
                cu["comment"],
                json.dumps(cu["annotations"], ensure_ascii=False),
                cu["is_ratio"],
                cu["has_bracket_unit"],
            ) for cu in common_units],
        )

        summary_rows: list[tuple[Any, ...]] = []
        fts_rows: list[tuple[Any, ...]] = []
        vec_idx = 0

        # 1. Prefixes (24)
        for p in prefixes:
            rec_id = f"prefix:{p['code']}"
            sym_part = f", symbol {p['print_symbol']}" if p["print_symbol"] else ""
            search_doc = (
                f"UCUM prefix {p['name']} ({p['code']}{sym_part}): factor {p['value_str']}")
            rerank_doc = f"{search_doc} | case-insensitive {p['code_ci']}"
            term_text = normalize_whitespace(
                f"{p['code']} {p['code_ci']} {p['name']} {p['print_symbol']} prefix")
            summary_rows.append((
                vec_idx,
                rec_id,
                p["code"],
                p["code_ci"],
                "prefix",
                p["name"],
                p["name"],
                p["print_symbol"],
                "prefix",
                "prefix",
                1,
                0,
                0,
                0,
                f"SI/IEC prefix {p['name']} ({p['value_str']})",
                "",
                search_doc,
                rerank_doc,
            ))
            fts_rows.append((
                vec_idx,
                rec_id,
                p["code"],
                p["code_ci"],
                "prefix",
                "prefix",
                "prefix",
                1,
                0,
                0,
                0,
                term_text,
                tokenize_for_fts_index(term_text),
            ))
            vec_idx += 1

        # 2. Base & Derived Units (320)
        for u in units:
            rec_id = f"unit:{u['code']}"
            names_joined = " / ".join(u["names"]) if u["names"] else u["primary_name"]
            sym_part = f", symbol {u['print_symbol']}" if u["print_symbol"] else ""
            prop = u["property"]
            cls = u["class_name"]
            search_doc = (f"UCUM {u['entry_type']} {names_joined} ({u['code']}{sym_part})"
                          f" — {prop} [{cls}]")
            flags = []
            if u["is_metric"]:
                flags.append("metric")
            if u["is_arbitrary"]:
                flags.append("arbitrary")
            if u["is_special"]:
                flags.append("special")
            def_str = (f"{u['func_name']}({u['func_value']} {u['func_unit']})"
                       if u["is_special"] else f"{u['value_num'] or '1'} {u['value_unit'] or '1'}")
            rerank_doc = f"{search_doc} | def: {def_str}" + (f" | {', '.join(flags)}"
                                                             if flags else "")
            term_text = normalize_whitespace(
                f"{u['code']} {u['code_ci']} {names_joined} {u['print_symbol']} {prop} {cls}")
            summary_rows.append((
                vec_idx,
                rec_id,
                u["code"],
                u["code_ci"],
                u["entry_type"],
                u["primary_name"],
                names_joined,
                u["print_symbol"],
                prop,
                cls,
                u["is_metric"],
                u["is_arbitrary"],
                u["is_special"],
                0,
                names_joined,
                "",
                search_doc,
                rerank_doc,
            ))
            fts_rows.append((
                vec_idx,
                rec_id,
                u["code"],
                u["code_ci"],
                u["entry_type"],
                cls,
                prop,
                u["is_metric"],
                u["is_arbitrary"],
                u["is_special"],
                0,
                term_text,
                tokenize_for_fts_index(term_text),
            ))
            vec_idx += 1

        # 3. Common Clinical/Lab Unit Expressions (848)
        for cu in common_units:
            rec_id = f"common:{cu['row_num']}"
            search_doc = f"UCUM common unit {cu['description']} ({cu['code']})"
            if cu["comment"]:
                rerank_doc = f"{search_doc} | {cu['comment']}"
            else:
                rerank_doc = search_doc
            ann_str = " ".join(cu["annotations"])
            term_text = normalize_whitespace(
                f"{cu['code']} {cu['code_ci']} {cu['description']} {ann_str} {cu['comment']}")
            summary_rows.append((
                vec_idx,
                rec_id,
                cu["code"],
                cu["code_ci"],
                "common-unit",
                cu["description"],
                cu["description"],
                "",
                "common-unit",
                "common-units",
                0,
                0,
                0,
                1,
                cu["description"],
                cu["comment"],
                search_doc,
                rerank_doc,
            ))
            fts_rows.append((
                vec_idx,
                rec_id,
                cu["code"],
                cu["code_ci"],
                "common-unit",
                "common-units",
                "common-unit",
                0,
                0,
                0,
                1,
                term_text,
                tokenize_for_fts_index(term_text),
            ))
            vec_idx += 1

        conn.executemany(
            "INSERT INTO ucum_summary VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            summary_rows,
        )
        conn.executemany(
            "INSERT INTO ucum_fts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            fts_rows,
        )

        conn.executescript("""
            CREATE INDEX idx_ucum_units_ci ON ucum_units(code_ci);
            CREATE INDEX idx_ucum_units_class ON ucum_units(class_name);
            CREATE INDEX idx_ucum_units_prop ON ucum_units(property);
            CREATE INDEX idx_ucum_common_code ON ucum_common_units(code);
            CREATE INDEX idx_ucum_common_ci ON ucum_common_units(code_ci);
            CREATE INDEX idx_ucum_summary_code ON ucum_summary(code);
            CREATE INDEX idx_ucum_summary_ci ON ucum_summary(code_ci);
            CREATE INDEX idx_ucum_summary_filters ON ucum_summary(
                entry_type, class_name, property, is_metric, is_arbitrary, is_special, is_common
            );
            """)

        finalize_sqlite_build(conn, fts_tables=("ucum_fts",))
    finally:
        conn.close()

    tmp_path.replace(sqlite_path)
    print(
        f"[UCUM] SQLite build complete ({vec_idx:,} rows: "
        f"{len(prefixes)} prefixes + {len(units)} essence units + {len(common_units)} common units) "
        f"in {time.monotonic() - t0:.1f}s -> {sqlite_path}",
        flush=True,
    )
    return sqlite_path


def build_ucum_vectors(
    sqlite_path: pathlib.Path = UCUM_SQLITE_PATH,
    vectors_path: pathlib.Path | None = None,
    usearch_path: pathlib.Path | None = None,
    embedder: object | None = None,
    embed_model: str | None = None,
    batch_size: int = 64,
    chunk_size: int = 4096,
) -> int:
    """Encode UCUM summary search_doc rows into float16 memmap + USearch HNSW index."""
    return build_corpus_vectors(
        terminology="ucum",
        sqlite_path=sqlite_path,
        summary_table="ucum_summary",
        label="UCUM",
        vectors_path=vectors_path,
        usearch_path=usearch_path,
        embedder=embedder,
        embed_model=embed_model,
        batch_size=batch_size,
        chunk_size=chunk_size,
    )
