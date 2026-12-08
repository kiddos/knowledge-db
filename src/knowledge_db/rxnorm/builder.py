"""Build the RxNorm SQLite (relational/graph + FTS5) and USearch vector databases."""

from __future__ import annotations

import collections
import json
import pathlib
import re
import sqlite3
import time
from typing import Any

from knowledge_db.config import RXNORM_DATA_DIR, RXNORM_SQLITE_PATH
from knowledge_db.hybrid import build_corpus_vectors
from knowledge_db.text_utils import normalize_whitespace, tokenize_for_fts_index

SYNONYM_TTYS = frozenset({"SY", "TMSY", "PSN", "ET"})
BRAND_TTYS = frozenset({"BN", "SBD", "SBDC", "SBDF", "SBDFP", "SBDG", "BPCK"})
CORE_CLINICAL_TTYS = frozenset({"IN", "BN", "SCD", "SBD", "GPCK", "BPCK"})

# Public SRL=0 sources plus SNOMEDCT_US code cross-links (omitting proprietary SRL 1-3 vendor DBs).
PUBLIC_SABS = frozenset({
    "RXNORM",
    "MTHSPL",
    "VANDF",
    "DRUGBANK",
    "ATC",
    "CVX",
    "USP",
    "MTHCMSFRF",
})
EXTERNAL_MAP_SABS = PUBLIC_SABS | frozenset({"SNOMEDCT_US"}) - frozenset({"RXNORM"})

_NDC_SAB_PRIORITY = {"RXNORM": 0, "MTHSPL": 1, "VANDF": 2, "CVX": 3}

_KEEP_RXNORM_ATNS = frozenset({
    "RXN_STRENGTH",
    "RXN_AVAILABLE_STRENGTH",
    "RXTERM_FORM",
    "RXN_QUANTITY",
    "RXN_QUALITATIVE_DISTINCTION",
    "RXN_BN_CARDINALITY",
    "RXN_AI",
    "RXN_AM",
    "RXN_BOSS_FROM",
    "RXN_BOSS_STRENGTH_NUM_VALUE",
    "RXN_BOSS_STRENGTH_NUM_UNIT",
    "RXN_BOSS_STRENGTH_DENOM_VALUE",
    "RXN_BOSS_STRENGTH_DENOM_UNIT",
    "RXN_HUMAN_DRUG",
    "RXN_VET_DRUG",
    "RXN_ACTIVATED",
    "RXN_OBSOLETED",
})
_KEEP_EXTERNAL_ATNS = frozenset({"FDA_UNII_CODE", "ATC_LEVEL", "SID"})

_HYPHEN_NDC_RE = re.compile(r"^(\d{1,5})-(\d{1,4})-(\d{1,2})$")


def normalize_ndc(raw: str) -> str | None:
    """Normalize an NDC string (11-digit, 12-digit VANDF, or hyphenated FDA) to 11-digit HIPAA."""
    clean = normalize_whitespace(raw)
    if not clean:
        return None
    m = _HYPHEN_NDC_RE.match(clean)
    if m:
        labeler, product, package = m.groups()
        return f"{labeler.zfill(5)}{product.zfill(4)}{package.zfill(2)}"
    digits = clean.replace("-", "")
    if not digits.isdigit():
        return None
    if len(digits) == 11:
        return digits
    if len(digits) == 12 and digits.startswith("0"):
        return digits[1:]
    return None


def _locate_rrf_dir(data_dir: pathlib.Path) -> pathlib.Path:
    """Locate directory containing RXNCONSO.RRF (either data_dir/rrf or data_dir)."""
    if (data_dir / "rrf" / "RXNCONSO.RRF").exists():
        return data_dir / "rrf"
    if (data_dir / "RXNCONSO.RRF").exists():
        return data_dir
    raise FileNotFoundError(f"RXNCONSO.RRF not found under {data_dir} or {data_dir / 'rrf'}")


def _iter_rrf(path: pathlib.Path):
    """Yield pipe-split field lists from an NLM RRF file (trailing '|' stripped)."""
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            yield line.rstrip("\r\n").split("|")[:-1]


def build_rxnorm_sqlite(
    data_dir: pathlib.Path = RXNORM_DATA_DIR,
    sqlite_path: pathlib.Path = RXNORM_SQLITE_PATH,
) -> pathlib.Path:
    """Parse RxNorm RRF files into SQLite relational/graph + FTS5 tables."""
    t0 = time.monotonic()
    rrf_dir = _locate_rrf_dir(data_dir)
    sqlite_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = sqlite_path.with_suffix(".sqlite.tmp")
    if tmp_path.exists():
        tmp_path.unlink()

    # Release metadata from RXNSAB.RRF (optional in minimal test fixtures).
    release_version = "2026-12-07"
    sab_rows: list[tuple[str, str, str, int, str]] = []
    sab_path = rrf_dir / "RXNSAB.RRF"
    if sab_path.exists():
        for p in _iter_rrf(sab_path):
            if len(p) < 25:
                continue
            rsab = p[3]
            if rsab not in PUBLIC_SABS and rsab != "SNOMEDCT_US":
                continue
            vsab = p[2]
            sver = p[6]
            srl = int(p[13]) if p[13].isdigit() else 0
            son = p[4]
            sab_rows.append((rsab, vsab, sver, srl, son))
            if rsab == "RXNORM" and vsab:
                release_version = vsab

    # Pass 1: RXNCONSO.RRF -> collect RXNORM concepts, synonyms, and public/SNOMED external maps.
    concepts: dict[str, dict[str, Any]] = {}
    rxnorm_synonyms: list[tuple[str, str, str, str, str]] = []
    syn_by_cui: dict[str, list[tuple[str, str]]] = collections.defaultdict(list)
    ext_maps_seen: set[tuple[str, str, str, str, str, str]] = set()
    ext_by_cui: dict[str, list[tuple[str, str, str, str]]] = collections.defaultdict(list)
    spl_dp_counts: dict[str, int] = collections.Counter()

    for p in _iter_rrf(rrf_dir / "RXNCONSO.RRF"):
        if len(p) < 18:
            continue
        rxcui = p[0]
        sab = p[11]
        tty = p[12]
        code = p[13]
        text_str = normalize_whitespace(p[14])
        suppress = p[16] or "N"
        cvf = p[17]

        if sab == "RXNORM":
            entry = concepts.get(rxcui)
            if entry is None:
                entry = {
                    "rxcui": rxcui,
                    "tty": tty,
                    "name": text_str,
                    "psn": None,
                    "suppress": suppress,
                    "is_prescribable": 0,
                    "has_primary": False,
                }
                concepts[rxcui] = entry

            is_syn = tty in SYNONYM_TTYS
            if not is_syn:
                entry["tty"] = tty
                entry["name"] = text_str
                entry["suppress"] = suppress
                entry["has_primary"] = True
            elif not entry["has_primary"] and tty == "ET":
                entry["tty"] = tty
                if not entry["name"]:
                    entry["name"] = text_str
                entry["suppress"] = suppress

            if tty == "PSN" and suppress == "N" and entry["psn"] is None:
                entry["psn"] = text_str
            if suppress == "N" and cvf == "4096":
                entry["is_prescribable"] = 1
            if is_syn:
                rxnorm_synonyms.append((rxcui, tty, text_str, suppress, cvf))
                if suppress == "N":
                    syn_by_cui[rxcui].append((tty, text_str))
            continue

        if sab == "MTHSPL" and tty in {"DP", "MTH_RXN_DP"}:
            spl_dp_counts[rxcui] += 1
            if tty == "DP":
                # Skip storing manufacturer-level DP label rows in external_maps; NDCs & count suffice.
                continue

        if sab in EXTERNAL_MAP_SABS:
            if sab == "SNOMEDCT_US" and tty not in {"PT", "SY", "FN"}:
                continue
            key = (rxcui, sab, tty, code, text_str, suppress)
            if key not in ext_maps_seen:
                ext_maps_seen.add(key)
                ext_by_cui[rxcui].append((sab, tty, code, text_str))

    # Pass 2: RXNSAT.RRF -> NDCs (normalized 11-digit) + clinical attributes.
    ndc_best: dict[tuple[str, str], tuple[str, str, str]] = {}
    attrs_seen: set[tuple[str, str, str, str]] = set()
    attr_by_cui: dict[str, dict[str, str]] = collections.defaultdict(dict)

    sat_path = rrf_dir / "RXNSAT.RRF"
    if sat_path.exists():
        for p in _iter_rrf(sat_path):
            if len(p) < 13:
                continue
            rxcui = p[0]
            if rxcui not in concepts:
                continue
            atn = p[8]
            sab = p[9]
            atv = normalize_whitespace(p[10])
            suppress = p[11] or "N"

            if atn == "NDC" and sab in _NDC_SAB_PRIORITY:
                ndc11 = normalize_ndc(atv)
                if ndc11 is None:
                    continue
                pair = (ndc11, rxcui)
                prio = (0 if suppress == "N" else 1, _NDC_SAB_PRIORITY[sab])
                prev = ndc_best.get(pair)
                if prev is None or prio < (0 if prev[2] == "N" else 1, _NDC_SAB_PRIORITY[prev[1]]):
                    ndc_best[pair] = (atv, sab, suppress)
                continue

            if (sab == "RXNORM" and atn in _KEEP_RXNORM_ATNS) or (sab in PUBLIC_SABS and
                                                                  atn in _KEEP_EXTERNAL_ATNS):
                if not atv:
                    continue
                akey = (rxcui, atn, atv, sab)
                if akey not in attrs_seen:
                    attrs_seen.add(akey)
                    if atn not in attr_by_cui[rxcui]:
                        attr_by_cui[rxcui][atn] = atv

    ndc_counts: dict[str, int] = collections.Counter()
    for _ndc11, rxcui in ndc_best:
        ndc_counts[rxcui] += 1

    # Pass 3: RXNSTY.RRF -> Semantic types for RXNORM concepts.
    sty_rows: list[tuple[str, str, str]] = []
    sty_seen: set[tuple[str, str]] = set()
    sty_path = rrf_dir / "RXNSTY.RRF"
    if sty_path.exists():
        for p in _iter_rrf(sty_path):
            if len(p) < 6:
                continue
            rxcui, tui, sty = p[0], p[1], p[3]
            if rxcui in concepts and (rxcui, tui) not in sty_seen:
                sty_seen.add((rxcui, tui))
                sty_rows.append((rxcui, tui, sty))

    # Pass 4: RXNREL.RRF -> CUI-to-CUI RXNORM semantic drug graph edges.
    rel_rows: list[tuple[str, str, str, str]] = []
    rel_seen: set[tuple[str, str, str, str]] = set()
    rel_path = rrf_dir / "RXNREL.RRF"
    if rel_path.exists():
        for p in _iter_rrf(rel_path):
            if len(p) < 16:
                continue
            sab = p[10]
            if sab != "RXNORM" or p[2] != "CUI" or p[6] != "CUI":
                continue
            cui1, rel, cui2, rela = p[0], p[3], p[4], p[7]
            if not cui1 or not cui2 or not rela:
                continue
            if cui1 not in concepts or cui2 not in concepts:
                continue
            rkey = (cui1, rel, rela, cui2)
            if rkey not in rel_seen:
                rel_seen.add(rkey)
                rel_rows.append(rkey)

    # Pass 5: History tables (RXNCUI.RRF, RXNCUICHANGES.RRF, RXNATOMARCHIVE.RRF).
    history_rows: list[tuple[str, str, str, str, str, str]] = []
    hist_seen: set[tuple[str, str, str]] = set()

    changes_path = rrf_dir / "RXNCUICHANGES.RRF"
    if changes_path.exists():
        for p in _iter_rrf(changes_path):
            if len(p) < 7:
                continue
            old_cui, new_cui = p[5], p[6]
            if old_cui and new_cui and old_cui != new_cui:
                hkey = (old_cui, new_cui, "RXNCUICHANGES")
                if hkey not in hist_seen:
                    hist_seen.add(hkey)
                    history_rows.append((old_cui, new_cui, "RXNCUICHANGES", p[3], p[4], ""))

    cui_hist_path = rrf_dir / "RXNCUI.RRF"
    if cui_hist_path.exists():
        for p in _iter_rrf(cui_hist_path):
            if len(p) < 5:
                continue
            cui1, ver_start, ver_end, _card, cui2 = p[0], p[1], p[2], p[3], p[4]
            if cui1 and cui2 and cui1 != cui2:
                hkey = (cui1, cui2, "RXNCUI")
                if hkey not in hist_seen:
                    hist_seen.add(hkey)
                    history_rows.append((cui1, cui2, "RXNCUI", "", "", f"{ver_start}..{ver_end}"))

    arch_path = rrf_dir / "RXNATOMARCHIVE.RRF"
    if arch_path.exists():
        for p in _iter_rrf(arch_path):
            if len(p) < 16:
                continue
            old_cui = p[12]
            merged_cui = p[15]
            if not old_cui or not merged_cui:
                continue
            if old_cui not in concepts or old_cui != merged_cui:
                hkey = (old_cui, merged_cui, "RXNATOMARCHIVE")
                if hkey not in hist_seen:
                    hist_seen.add(hkey)
                    history_rows.append((old_cui, merged_cui, "RXNATOMARCHIVE", p[14],
                                         normalize_whitespace(p[2]), p[9]))

    # Sort active concepts deterministically by numeric RXCUI to assign vec_idx 0..N-1.
    def _cui_sort_key(c: str) -> tuple[int, str]:
        return (int(c), c) if c.isdigit() else (10**12, c)

    sorted_cuis = sorted(concepts.keys(), key=_cui_sort_key)
    vec_idx_map: dict[str, int] = {}
    next_vec_idx = 0
    for rxcui in sorted_cuis:
        if concepts[rxcui]["suppress"] == "N":
            vec_idx_map[rxcui] = next_vec_idx
            next_vec_idx += 1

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

            CREATE TABLE sources (
                rsab TEXT PRIMARY KEY,
                vsab TEXT NOT NULL,
                sver TEXT NOT NULL,
                srl INTEGER NOT NULL,
                son TEXT NOT NULL
            );

            CREATE TABLE rxnorm_concepts (
                rxcui TEXT PRIMARY KEY,
                vec_idx INTEGER UNIQUE,
                tty TEXT NOT NULL,
                name TEXT NOT NULL,
                psn TEXT,
                suppress TEXT NOT NULL,
                is_active INTEGER NOT NULL,
                is_prescribable INTEGER NOT NULL,
                is_brand INTEGER NOT NULL,
                ndc_count INTEGER NOT NULL,
                spl_count INTEGER NOT NULL,
                rxterm_form TEXT,
                strength TEXT,
                human_drug INTEGER NOT NULL,
                vet_drug INTEGER NOT NULL,
                obsoleted_date TEXT,
                activated_date TEXT
            );

            CREATE TABLE rxnorm_synonyms (
                rxcui TEXT NOT NULL,
                tty TEXT NOT NULL,
                str TEXT NOT NULL,
                suppress TEXT NOT NULL,
                cvf TEXT NOT NULL
            );

            CREATE TABLE rxnorm_external_maps (
                rxcui TEXT NOT NULL,
                sab TEXT NOT NULL,
                tty TEXT NOT NULL,
                code TEXT NOT NULL,
                str TEXT NOT NULL,
                suppress TEXT NOT NULL
            );

            CREATE TABLE rxnorm_ndcs (
                ndc11 TEXT NOT NULL,
                rxcui TEXT NOT NULL,
                raw_ndc TEXT NOT NULL,
                sab TEXT NOT NULL,
                suppress TEXT NOT NULL,
                PRIMARY KEY (ndc11, rxcui)
            );

            CREATE TABLE rxnorm_attrs (
                rxcui TEXT NOT NULL,
                atn TEXT NOT NULL,
                atv TEXT NOT NULL,
                sab TEXT NOT NULL
            );

            CREATE TABLE rxnorm_rel (
                rxcui1 TEXT NOT NULL,
                rel TEXT NOT NULL,
                rela TEXT NOT NULL,
                rxcui2 TEXT NOT NULL
            );

            CREATE TABLE rxnorm_sty (
                rxcui TEXT NOT NULL,
                tui TEXT NOT NULL,
                sty TEXT NOT NULL,
                PRIMARY KEY (rxcui, tui)
            );

            CREATE TABLE rxnorm_history (
                old_rxcui TEXT NOT NULL,
                new_rxcui TEXT NOT NULL,
                source_table TEXT NOT NULL,
                tty TEXT NOT NULL,
                str TEXT NOT NULL,
                version_info TEXT NOT NULL
            );

            CREATE TABLE rxnorm_summary (
                vec_idx INTEGER PRIMARY KEY,
                rxcui TEXT NOT NULL UNIQUE,
                tty TEXT NOT NULL,
                name TEXT NOT NULL,
                psn TEXT,
                is_prescribable INTEGER NOT NULL,
                is_brand INTEGER NOT NULL,
                ndc_count INTEGER NOT NULL,
                spl_count INTEGER NOT NULL,
                rxterm_form TEXT,
                strength TEXT,
                atc_codes TEXT NOT NULL,
                snomed_ids TEXT NOT NULL,
                search_doc TEXT NOT NULL
            );

            CREATE VIRTUAL TABLE rxnorm_fts USING fts5(
                vec_idx UNINDEXED,
                rxcui UNINDEXED,
                tty UNINDEXED,
                is_prescribable UNINDEXED,
                is_brand UNINDEXED,
                has_ndc UNINDEXED,
                is_primary UNINDEXED,
                term_text UNINDEXED,
                fts_tokens
            );
            """)

        if sab_rows:
            conn.executemany("INSERT INTO sources VALUES (?, ?, ?, ?, ?)", sab_rows)

        concept_batch: list[tuple[Any, ...]] = []
        summary_batch: list[tuple[Any, ...]] = []
        fts_batch: list[tuple[Any, ...]] = []

        prescribable_count = 0
        for rxcui in sorted_cuis:
            c = concepts[rxcui]
            vec_idx = vec_idx_map.get(rxcui)
            tty = c["tty"]
            name = c["name"]
            psn = c["psn"]
            suppress = c["suppress"]
            is_active = 1 if suppress == "N" else 0
            is_prescribable = int(c["is_prescribable"])
            if is_prescribable:
                prescribable_count += 1
            is_brand = 1 if tty in BRAND_TTYS else 0
            ndc_cnt = int(ndc_counts.get(rxcui, 0))
            spl_cnt = int(spl_dp_counts.get(rxcui, 0))
            attrs = attr_by_cui.get(rxcui, {})
            rxterm_form = attrs.get("RXTERM_FORM")
            strength = attrs.get("RXN_STRENGTH") or attrs.get("RXN_AVAILABLE_STRENGTH")
            human_drug = 1 if attrs.get("RXN_HUMAN_DRUG") == "US" else 0
            vet_drug = 1 if attrs.get("RXN_VET_DRUG") == "US" else 0
            obsoleted_date = attrs.get("RXN_OBSOLETED")
            activated_date = attrs.get("RXN_ACTIVATED")

            concept_batch.append((
                rxcui,
                vec_idx,
                tty,
                name,
                psn,
                suppress,
                is_active,
                is_prescribable,
                is_brand,
                ndc_cnt,
                spl_cnt,
                rxterm_form,
                strength,
                human_drug,
                vet_drug,
                obsoleted_date,
                activated_date,
            ))

            if vec_idx is not None:
                ext_list = ext_by_cui.get(rxcui, [])
                atc_codes = sorted({code for sab, _tty, code, _s in ext_list if sab == "ATC"})
                snomed_ids = sorted(
                    {code for sab, _tty, code, _s in ext_list if sab == "SNOMEDCT_US"})

                # Build concise dense search_doc without noisy boilerplate dilution.
                doc_parts = [name]
                if psn and psn.lower() != name.lower():
                    doc_parts.append(psn)
                if tty in {"IN", "PIN", "MIN"}:
                    seen_lower = {p.lower() for p in doc_parts}
                    alt_names: list[str] = []
                    for sab, e_tty, _code, e_str in ext_list:
                        if ((sab == "ATC" and e_tty in {"IN", "PT", "RXN_IN", "RXN_PT"}) or
                            (sab == "SNOMEDCT_US" and e_tty == "PT")):
                            if e_str and e_str.lower() not in seen_lower:
                                seen_lower.add(e_str.lower())
                                alt_names.append(e_str)
                                if len(alt_names) >= 2:
                                    break
                    doc_parts.extend(alt_names)
                search_doc = " | ".join(doc_parts)

                summary_batch.append((
                    vec_idx,
                    rxcui,
                    tty,
                    name,
                    psn,
                    is_prescribable,
                    is_brand,
                    ndc_cnt,
                    spl_cnt,
                    rxterm_form,
                    strength,
                    json.dumps(atc_codes, ensure_ascii=False),
                    json.dumps(snomed_ids, ensure_ascii=False),
                    search_doc,
                ))

                has_ndc = 1 if ndc_cnt > 0 else 0
                fts_entries: list[tuple[int, str]] = [(1, name)]
                seen_fts = {name.lower()}

                def _add_fts(text_val: str) -> None:
                    if text_val and text_val.lower() not in seen_fts:
                        seen_fts.add(text_val.lower())
                        fts_entries.append((0, text_val))

                if psn:
                    _add_fts(psn)
                for _s_tty, s_str in syn_by_cui.get(rxcui, []):
                    _add_fts(s_str)
                for sab, e_tty, e_code, e_str in ext_list:
                    if sab == "ATC":
                        _add_fts(e_str)
                        _add_fts(e_code)
                    elif sab == "DRUGBANK" and e_tty in {"IN", "SY"}:
                        _add_fts(e_str)
                        _add_fts(e_code)
                    elif sab in {"USP", "CVX"} or (sab == "VANDF" and e_tty in {"IN", "PT"}):
                        _add_fts(e_str)
                    elif sab == "SNOMEDCT_US" and e_tty in {"PT", "SY"}:
                        _add_fts(e_str)
                    elif sab == "MTHSPL" and e_tty == "SU":
                        _add_fts(e_str)
                        _add_fts(e_code)
                unii = attrs.get("FDA_UNII_CODE")
                if unii:
                    _add_fts(unii)

                for is_primary, term_text in fts_entries:
                    toks = tokenize_for_fts_index(term_text)
                    if not toks:
                        continue
                    fts_batch.append((
                        vec_idx,
                        rxcui,
                        tty,
                        is_prescribable,
                        is_brand,
                        has_ndc,
                        is_primary,
                        term_text,
                        toks,
                    ))

            if len(concept_batch) >= 5000:
                conn.executemany(
                    "INSERT INTO rxnorm_concepts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    concept_batch,
                )
                concept_batch.clear()
            if len(summary_batch) >= 5000:
                conn.executemany(
                    "INSERT INTO rxnorm_summary VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    summary_batch,
                )
                summary_batch.clear()
            if len(fts_batch) >= 10000:
                conn.executemany(
                    "INSERT INTO rxnorm_fts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    fts_batch,
                )
                fts_batch.clear()

        if concept_batch:
            conn.executemany(
                "INSERT INTO rxnorm_concepts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                concept_batch,
            )
        if summary_batch:
            conn.executemany(
                "INSERT INTO rxnorm_summary VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                summary_batch,
            )
        if fts_batch:
            conn.executemany(
                "INSERT INTO rxnorm_fts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                fts_batch,
            )

        if rxnorm_synonyms:
            conn.executemany(
                "INSERT INTO rxnorm_synonyms VALUES (?, ?, ?, ?, ?)",
                rxnorm_synonyms,
            )
        ext_rows = [(rxcui, sab, tty, code, text_str, suppress)
                    for (rxcui, sab, tty, code, text_str, suppress) in sorted(ext_maps_seen)
                    if rxcui in concepts]
        if ext_rows:
            conn.executemany(
                "INSERT INTO rxnorm_external_maps VALUES (?, ?, ?, ?, ?, ?)",
                ext_rows,
            )
        ndc_rows = [(ndc11, rxcui, raw_ndc, sab, suppress)
                    for (ndc11, rxcui), (raw_ndc, sab, suppress) in sorted(ndc_best.items())]
        if ndc_rows:
            conn.executemany(
                "INSERT INTO rxnorm_ndcs VALUES (?, ?, ?, ?, ?)",
                ndc_rows,
            )
        if attrs_seen:
            conn.executemany(
                "INSERT INTO rxnorm_attrs VALUES (?, ?, ?, ?)",
                sorted(attrs_seen),
            )
        if rel_rows:
            conn.executemany(
                "INSERT INTO rxnorm_rel VALUES (?, ?, ?, ?)",
                rel_rows,
            )
        if sty_rows:
            conn.executemany(
                "INSERT INTO rxnorm_sty VALUES (?, ?, ?)",
                sty_rows,
            )
        if history_rows:
            conn.executemany(
                "INSERT INTO rxnorm_history VALUES (?, ?, ?, ?, ?, ?)",
                history_rows,
            )

        conn.executemany(
            "INSERT INTO metadata VALUES (?, ?)",
            [
                ("release_version", release_version),
                ("total_rxnorm_concepts", str(len(concepts))),
                ("active_concepts", str(next_vec_idx)),
                ("prescribable_concepts", str(prescribable_count)),
                ("ndc_links", str(len(ndc_rows))),
                ("rel_edges", str(len(rel_rows))),
            ],
        )

        conn.executescript("""
            CREATE INDEX idx_rxnorm_concepts_tty ON rxnorm_concepts(tty, is_active);
            CREATE INDEX idx_rxnorm_concepts_name ON rxnorm_concepts(LOWER(name));
            CREATE INDEX idx_rxnorm_summary_filters ON rxnorm_summary(
                tty, is_prescribable, is_brand, ndc_count
            );
            CREATE INDEX idx_rxnorm_summary_name ON rxnorm_summary(LOWER(name));
            CREATE INDEX idx_rxnorm_summary_psn ON rxnorm_summary(LOWER(psn));
            CREATE INDEX idx_rxnorm_syn_cui ON rxnorm_synonyms(rxcui);
            CREATE INDEX idx_rxnorm_syn_str ON rxnorm_synonyms(LOWER(str));
            CREATE INDEX idx_rxnorm_ext_cui ON rxnorm_external_maps(rxcui, sab);
            CREATE INDEX idx_rxnorm_ext_sab_code ON rxnorm_external_maps(sab, LOWER(code));
            CREATE INDEX idx_rxnorm_ndcs_ndc11 ON rxnorm_ndcs(ndc11);
            CREATE INDEX idx_rxnorm_ndcs_rxcui ON rxnorm_ndcs(rxcui);
            CREATE INDEX idx_rxnorm_attrs_cui ON rxnorm_attrs(rxcui, atn);
            CREATE INDEX idx_rxnorm_attrs_atn_atv ON rxnorm_attrs(atn, LOWER(atv));
            CREATE INDEX idx_rxnorm_rel_cui1 ON rxnorm_rel(rxcui1, rela);
            CREATE INDEX idx_rxnorm_rel_cui2 ON rxnorm_rel(rxcui2, rela);
            CREATE INDEX idx_rxnorm_sty_cui ON rxnorm_sty(rxcui);
            CREATE INDEX idx_rxnorm_history_old ON rxnorm_history(old_rxcui);
            """)

        conn.commit()
    finally:
        conn.close()

    tmp_path.replace(sqlite_path)
    print(
        f"[RxNorm] SQLite build complete ({len(concepts):,} total RXNORM concepts, "
        f"{next_vec_idx:,} active indexed, {prescribable_count:,} prescribable, "
        f"{len(ndc_rows):,} NDC links) in {time.monotonic() - t0:.1f}s -> {sqlite_path}",
        flush=True,
    )
    return sqlite_path


def build_rxnorm_vectors(
    sqlite_path: pathlib.Path = RXNORM_SQLITE_PATH,
    vectors_path: pathlib.Path | None = None,
    usearch_path: pathlib.Path | None = None,
    embedder: object | None = None,
    embed_model: str | None = None,
    batch_size: int = 64,
    chunk_size: int = 4096,
) -> int:
    """Encode active RxNorm summary search_doc rows into float16 memmap + USearch HNSW index."""
    return build_corpus_vectors(
        terminology="rxnorm",
        sqlite_path=sqlite_path,
        summary_table="rxnorm_summary",
        label="RxNorm",
        vectors_path=vectors_path,
        usearch_path=usearch_path,
        embedder=embedder,
        embed_model=embed_model,
        batch_size=batch_size,
        chunk_size=chunk_size,
    )
