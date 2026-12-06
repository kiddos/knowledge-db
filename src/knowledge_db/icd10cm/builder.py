"""Build the ICD-10-CM FY 2027 SQLite (relational/hierarchy + FTS5) and USearch vector databases."""

from __future__ import annotations

import collections
import datetime
import fnmatch
import json
import pathlib
import re
import sqlite3
import time
import xml.etree.ElementTree as ET
import zipfile
from typing import Any, Callable

from knowledge_db.config import (
    ICD10CM_DATA_DIR,
    ICD10CM_SQLITE_PATH,
)
from knowledge_db.hybrid import build_corpus_vectors
from knowledge_db.text_utils import normalize_whitespace, tokenize_for_fts_index

_EXCEL_EPOCH = datetime.date(1899, 12, 30)
_SPREADSHEET_NS = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
_DOTLESS_CODE_RE = re.compile(r"^([A-Z][0-9A-Z]{2})([0-9A-Z]{1,4})$")

NOTE_TAGS = (
    "inclusionTerm",
    "includes",
    "excludes1",
    "excludes2",
    "codeFirst",
    "useAdditionalCode",
    "codeAlso",
    "notes",
    "sevenChrNote",
)

DRUG_COLS = (
    (2, "poisoning_accidental", "Poisoning Accidental"),
    (3, "poisoning_self_harm", "Poisoning Intentional self-harm"),
    (4, "poisoning_assault", "Poisoning Assault"),
    (5, "poisoning_undetermined", "Poisoning Undetermined"),
    (6, "adverse_effect", "Adverse effect"),
    (7, "underdosing", "Underdosing"),
)

NEOPLASM_COLS = (
    (2, "malignant_primary", "Malignant Primary"),
    (3, "malignant_secondary", "Malignant Secondary"),
    (4, "ca_in_situ", "Ca in situ"),
    (5, "benign", "Benign"),
    (6, "uncertain_behavior", "Uncertain Behavior"),
    (7, "unspecified_behavior", "Unspecified Behavior"),
)


def _elem_text(el: ET.Element | None) -> str:
    if el is None:
        return ""
    return normalize_whitespace("".join(el.itertext()))


def _title_and_nemod(title_el: ET.Element | None) -> tuple[str, str]:
    """Return (clean_title_with_nemod, nemod_text) inserting space before <nemod> if needed."""
    if title_el is None:
        return "", ""
    nemod_parts: list[str] = []
    chunks: list[str] = []
    if title_el.text:
        chunks.append(title_el.text)
    for child in title_el:
        child_txt = "".join(child.itertext())
        if child.tag == "nemod":
            nemod_parts.append(normalize_whitespace(child_txt))
            if chunks and not chunks[-1].endswith((" ", "(")) and not child_txt.startswith(" "):
                chunks.append(" ")
        chunks.append(child_txt)
        if child.tail:
            chunks.append(child.tail)
    return normalize_whitespace("".join(chunks)), normalize_whitespace(" ".join(nemod_parts))


def _pad_7th_char_base(code: str) -> str:
    """Pad an ICD-10-CM stem with 'X' placeholders up to the 6th alphanumeric position."""
    if "." not in code and len(code) == 3:
        return f"{code}.XXX"
    if len(code) < 7:
        return code + ("X" * (7 - len(code)))
    return code


def _extract_notes(el: ET.Element) -> dict[str, list[str]]:
    grouped: dict[str, list[str]] = {}
    for tag in NOTE_TAGS:
        items: list[str] = []
        for block in el.findall(tag):
            notes = block.findall("note")
            if notes:
                for n in notes:
                    txt = _elem_text(n)
                    if txt:
                        items.append(txt)
            else:
                txt = _elem_text(block)
                if txt:
                    items.append(txt)
        if items:
            grouped[tag] = items
    return grouped


def _locate_sources(
    data_dir: pathlib.Path,
) -> tuple[zipfile.ZipFile | None, dict[str, str | pathlib.Path], pathlib.Path | None]:
    """Locate ICD-10-CM XML sources (zipped or unpacked) and optional conversion XLSX."""
    if not data_dir.exists():
        raise FileNotFoundError(f"ICD-10-CM data directory not found: {data_dir}")

    xlsx_candidates = sorted(data_dir.glob("*CONVERSION-TABLE*.xlsx"))
    xlsx_path = xlsx_candidates[0] if xlsx_candidates else None

    zip_candidates = sorted(data_dir.glob("icd10cm-table-and-index-*.zip"))
    if zip_candidates:
        zf = zipfile.ZipFile(zip_candidates[0], "r")
        names = [n for n in zf.namelist() if n.lower().endswith(".xml")]
        mapping: dict[str, str | pathlib.Path] = {}
        for name in names:
            base = pathlib.PurePosixPath(name).name.lower()
            if fnmatch.fnmatch(base, "*tabular*.xml"):
                mapping["tabular"] = name
            elif fnmatch.fnmatch(base, "*eindex*.xml"):
                mapping["eindex"] = name
            elif fnmatch.fnmatch(base, "*index*.xml"):
                mapping["index"] = name
            elif fnmatch.fnmatch(base, "*drug*.xml"):
                mapping["drug"] = name
            elif fnmatch.fnmatch(base, "*neoplasm*.xml"):
                mapping["neoplasm"] = name
        if "tabular" not in mapping:
            zf.close()
            raise FileNotFoundError(f"No tabular XML found inside {zip_candidates[0]}")
        return zf, mapping, xlsx_path

    xml_files = sorted(data_dir.rglob("*.xml"))
    mapping = {}
    for path in xml_files:
        base = path.name.lower()
        if fnmatch.fnmatch(base, "*tabular*.xml"):
            mapping["tabular"] = path
        elif fnmatch.fnmatch(base, "*eindex*.xml"):
            mapping["eindex"] = path
        elif fnmatch.fnmatch(base, "*index*.xml"):
            mapping["index"] = path
        elif fnmatch.fnmatch(base, "*drug*.xml"):
            mapping["drug"] = path
        elif fnmatch.fnmatch(base, "*neoplasm*.xml"):
            mapping["neoplasm"] = path
    if "tabular" not in mapping:
        raise FileNotFoundError(f"No ICD-10-CM tabular XML or archive found in {data_dir}")
    return None, mapping, xlsx_path


def _read_xml_root(
    zf: zipfile.ZipFile | None,
    source: str | pathlib.Path,
) -> ET.Element:
    if zf is not None and isinstance(source, str):
        return ET.fromstring(zf.read(source))
    assert isinstance(source, pathlib.Path)
    return ET.fromstring(source.read_bytes())


def _parse_conversion_xlsx(
    xlsx_path: pathlib.Path,
    billable_set: set[str],
) -> list[tuple[str, str, str, str, int, str]]:
    """Parse FY2027 Conversion Table XLSX using stdlib zipfile + ElementTree."""
    with zipfile.ZipFile(xlsx_path, "r") as xz:
        strings: list[str] = []
        if "xl/sharedStrings.xml" in xz.namelist():
            ss_root = ET.fromstring(xz.read("xl/sharedStrings.xml"))
            for si in ss_root.findall("s:si", _SPREADSHEET_NS):
                strings.append("".join(t.text or "" for t in si.iter(
                    "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t")))

        sheet_name = "xl/worksheets/sheet1.xml"
        sh_root = ET.fromstring(xz.read(sheet_name))
        rows_out: list[tuple[str, str, str, str, int, str]] = []
        seen_triples: set[tuple[str, str, str]] = set()

        for row_el in sh_root.findall(".//s:sheetData/s:row", _SPREADSHEET_NS):
            rnum = int(row_el.attrib.get("r", "0"))
            if rnum < 3:
                continue
            vals: dict[str, str] = {}
            for cell_el in row_el.findall("s:c", _SPREADSHEET_NS):
                ref = cell_el.attrib.get("r", "")
                col = "".join(ch for ch in ref if ch.isalpha())
                ctype = cell_el.attrib.get("t")
                v_el = cell_el.find("s:v", _SPREADSHEET_NS)
                is_el = cell_el.find("s:is", _SPREADSHEET_NS)
                if v_el is not None and v_el.text is not None:
                    raw_val = (strings[int(v_el.text)] if ctype == "s" else v_el.text)
                elif is_el is not None:
                    raw_val = "".join(t.text or "" for t in is_el.iter(
                        "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t"))
                else:
                    raw_val = ""
                vals[col] = raw_val

            raw_curr = vals.get("A", "")
            raw_eff = vals.get("B", "").strip()
            raw_prev = vals.get("C", "").strip()
            if not raw_curr.strip() and not raw_eff and not raw_prev:
                continue
            if raw_curr.strip().lower().startswith("total new codes"):
                continue

            curr = raw_curr.strip()
            notes: list[str] = []
            if raw_curr != curr:
                notes.append("trimmed_whitespace")

            if raw_eff.isdigit() and len(raw_eff) == 5:
                eff_date = (_EXCEL_EPOCH + datetime.timedelta(days=int(raw_eff))).isoformat()
            else:
                eff_date = raw_eff

            if curr not in billable_set:
                m = _DOTLESS_CODE_RE.match(curr)
                if m:
                    dotted = f"{m.group(1)}.{m.group(2)}"
                    if dotted in billable_set:
                        notes.append(f"inserted_dot_from:{curr}")
                        curr = dotted

            triple = (curr, eff_date, raw_prev)
            if triple in seen_triples:
                continue
            seen_triples.add(triple)
            rows_out.append((curr, raw_curr, eff_date, raw_prev, 0, ";".join(notes)))

    return rows_out


def build_icd10cm_sqlite(
    data_dir: pathlib.Path = ICD10CM_DATA_DIR,
    sqlite_path: pathlib.Path = ICD10CM_SQLITE_PATH,
) -> pathlib.Path:
    """Build SQLite relational, hierarchy, lookup, and FTS5 DB from ICD-10-CM FY 2027 files."""
    t0 = time.monotonic()
    zf, sources, xlsx_path = _locate_sources(data_dir)
    sqlite_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = sqlite_path.with_suffix(".sqlite.tmp")
    if tmp_path.exists():
        tmp_path.unlink()

    conn = sqlite3.connect(tmp_path)
    try:
        conn.execute("PRAGMA journal_mode = OFF")
        conn.execute("PRAGMA synchronous = OFF")
        conn.execute("PRAGMA temp_store = MEMORY")
        conn.execute("PRAGMA cache_size = -131072")

        # 1. Parse Tabular List XML
        tab_root = _read_xml_root(zf, sources["tabular"])
        release_version = _elem_text(tab_root.find("version")) or "2027"

        chapter_rows: list[tuple[str, str, str]] = []
        section_rows: list[tuple[str, str, str, int, str]] = []
        diag_rows: list[tuple[Any, ...]] = []
        billable_rows: list[tuple[Any, ...]] = []
        seven_chr_rows: list[tuple[str, str, str]] = []
        note_rows: list[tuple[str, str, str, str]] = []
        vis_rows: list[tuple[str, str, str, str]] = []

        code_to_vec_idx: dict[str, int] = {}
        billable_set: set[str] = set()
        billable_to_vec_idx: dict[str, int] = {}
        diag_meta_by_vec: dict[int, dict[str, Any]] = {}
        next_vec_idx = 0

        for ch_el in tab_root.findall("chapter"):
            ch_num = _elem_text(ch_el.find("name"))
            ch_desc = _elem_text(ch_el.find("desc"))
            ch_notes = _extract_notes(ch_el)
            chapter_rows.append((ch_num, ch_desc, json.dumps(ch_notes, ensure_ascii=False)))
            for ntype, texts in ch_notes.items():
                for txt in texts:
                    note_rows.append(("chapter", ch_num, ntype, txt))

            ch_s7_el = ch_el.find("sevenChrDef")
            ch_s7: list[dict[str, str]] | None = None
            ch_s7_src: str | None = None
            if ch_s7_el is not None:
                ch_s7 = [{
                    "char": e.attrib.get("char", ""),
                    "desc": _elem_text(e)
                } for e in ch_s7_el.findall("extension")]
                ch_s7_src = f"chapter:{ch_num}"
                for item in ch_s7:
                    seven_chr_rows.append((ch_s7_src, item["char"], item["desc"]))

            for sec_el in ch_el.findall("section"):
                sec_id = sec_el.attrib.get("id", "")
                sec_desc = _elem_text(sec_el.find("desc"))
                sec_notes = _extract_notes(sec_el)
                top_diags = sec_el.findall("diag")
                is_wrapper = 1 if len(top_diags) == 0 else 0
                section_rows.append((
                    sec_id,
                    ch_num,
                    sec_desc,
                    is_wrapper,
                    json.dumps(sec_notes, ensure_ascii=False),
                ))
                for ntype, texts in sec_notes.items():
                    for txt in texts:
                        note_rows.append(("section", sec_id, ntype, txt))

                sec_s7_el = sec_el.find("sevenChrDef")
                sec_s7 = ch_s7
                sec_s7_src = ch_s7_src
                if sec_s7_el is not None:
                    sec_s7 = [{
                        "char": e.attrib.get("char", ""),
                        "desc": _elem_text(e)
                    } for e in sec_s7_el.findall("extension")]
                    sec_s7_src = f"section:{sec_id}"
                    for item in sec_s7:
                        seven_chr_rows.append((sec_s7_src, item["char"], item["desc"]))

                def walk_diag(
                    d_el: ET.Element,
                    depth: int,
                    parent_code: str,
                    ancestors: list[dict[str, str]],
                    inh_s7: list[dict[str, str]] | None,
                    inh_s7_src: str | None,
                ) -> None:
                    nonlocal next_vec_idx
                    code = _elem_text(d_el.find("name"))
                    desc = _elem_text(d_el.find("desc"))
                    is_placeholder = 1 if d_el.attrib.get("placeholder") == "true" else 0
                    d_notes = _extract_notes(d_el)
                    for ntype, texts in d_notes.items():
                        for txt in texts:
                            note_rows.append(("diag", code, ntype, txt))

                    vis_el = d_el.find("visualImpairment")
                    if vis_el is not None:
                        for vc in vis_el.findall("visCategory"):
                            cat_val = _elem_text(vc.find("value")) or _elem_text(vc.find("heading"))
                            for vr in vc.findall("visRange"):
                                rng_head = _elem_text(vr.find("heading"))
                                vmax = _elem_text(vr.find("visMax/value")) or _elem_text(
                                    vr.find("visMax/heading"))
                                vmin = _elem_text(vr.find("visMin/value")) or _elem_text(
                                    vr.find("visMin/heading"))
                                vis_rows.append((cat_val, rng_head, vmax, vmin))

                    s7_el = d_el.find("sevenChrDef")
                    cur_s7 = inh_s7
                    cur_s7_src = inh_s7_src
                    if s7_el is not None:
                        cur_s7 = [{
                            "char": e.attrib.get("char", ""),
                            "desc": _elem_text(e)
                        } for e in s7_el.findall("extension")]
                        cur_s7_src = code
                        for item in cur_s7:
                            seven_chr_rows.append((code, item["char"], item["desc"]))

                    sub_diags = d_el.findall("diag")
                    is_leaf = 1 if len(sub_diags) == 0 else 0
                    has_7th = 1 if cur_s7 is not None else 0
                    is_billable_direct = 1 if (is_leaf and not is_placeholder and
                                               not has_7th) else 0

                    vec_idx: int | None = None
                    if not is_placeholder:
                        vec_idx = next_vec_idx
                        next_vec_idx += 1
                        code_to_vec_idx[code] = vec_idx
                        diag_meta_by_vec[vec_idx] = {
                            "vec_idx": vec_idx,
                            "code": code,
                            "desc": desc,
                            "chapter_num": ch_num,
                            "chapter_desc": ch_desc,
                            "section_id": sec_id,
                            "section_desc": sec_desc,
                            "parent_code": parent_code,
                            "is_leaf": is_leaf,
                            "is_billable_direct": is_billable_direct,
                            "has_7th_char": has_7th,
                            "depth": depth,
                            "ancestors": list(ancestors),
                            "inclusion_terms": list(d_notes.get("inclusionTerm", [])),
                            "seven_chr": list(cur_s7 or []),
                        }

                    if is_leaf and not is_placeholder:
                        assert vec_idx is not None
                        if cur_s7 is not None:
                            padded = _pad_7th_char_base(code)
                            for ext in cur_s7:
                                bcode = f"{padded}{ext['char']}"
                                billable_set.add(bcode)
                                billable_to_vec_idx[bcode] = vec_idx
                                billable_rows.append((
                                    bcode,
                                    code,
                                    ext["char"],
                                    ext["desc"],
                                    vec_idx,
                                    ch_num,
                                    sec_id,
                                    f"{desc}, {ext['desc']}",
                                ))
                        else:
                            billable_set.add(code)
                            billable_to_vec_idx[code] = vec_idx
                            billable_rows.append((
                                code,
                                code,
                                "",
                                "",
                                vec_idx,
                                ch_num,
                                sec_id,
                                desc,
                            ))

                    diag_rows.append((
                        code,
                        vec_idx,
                        parent_code,
                        ch_num,
                        ch_desc,
                        sec_id,
                        sec_desc,
                        desc,
                        depth,
                        is_leaf,
                        is_placeholder,
                        is_billable_direct,
                        has_7th,
                        cur_s7_src or "",
                        json.dumps(cur_s7 or [], ensure_ascii=False),
                        json.dumps(ancestors, ensure_ascii=False),
                        json.dumps(d_notes, ensure_ascii=False),
                    ))

                    next_ancestors = ancestors + [{"code": code, "desc": desc}]
                    for sub in sub_diags:
                        walk_diag(sub, depth + 1, code, next_ancestors, cur_s7, cur_s7_src)

                for top_d in top_diags:
                    walk_diag(top_d, 1, "", [], sec_s7, sec_s7_src)

        print(
            f"[ICD10-CM] Parsed tabular XML ({release_version}): "
            f"{len(diag_rows):,} <diag> nodes ({next_vec_idx:,} indexed, {len(billable_rows):,} billable)",
            flush=True,
        )

        # 2. Parse Index and E-Index XMLs
        index_rows: list[tuple[Any, ...]] = []
        index_ref_counts: dict[int, int] = collections.Counter()
        exact_index_syns: dict[int, list[str]] = collections.defaultdict(list)
        all_index_syns: dict[int, list[str]] = collections.defaultdict(list)
        seen_syn_by_vec: dict[int, set[str]] = collections.defaultdict(set)

        def _add_syn(vec_idx: int, phrase: str, exact: bool) -> None:
            clean = normalize_whitespace(phrase)
            if not clean:
                return
            key = clean.lower()
            if key not in seen_syn_by_vec[vec_idx]:
                seen_syn_by_vec[vec_idx].add(key)
                all_index_syns[vec_idx].append(clean)
                if exact:
                    exact_index_syns[vec_idx].append(clean)

        for idx_source_name in ("index", "eindex"):
            if idx_source_name not in sources:
                continue
            idx_root = _read_xml_root(zf, sources[idx_source_name])
            for letter_el in idx_root.findall("letter"):
                letter = _elem_text(letter_el.find("title"))

                def walk_term(t_el: ET.Element, path_parts: list[str]) -> None:
                    title_clean, nemod = _title_and_nemod(t_el.find("title"))
                    cur_path = path_parts + ([title_clean] if title_clean else [])
                    term_path = ", ".join(cur_path)
                    raw_code = _elem_text(t_el.find("code"))
                    see = _elem_text(t_el.find("see"))
                    see_also = _elem_text(t_el.find("seeAlso"))
                    manif = _elem_text(t_el.find("manif"))
                    subcat = _elem_text(t_el.find("subcat"))
                    seecat = _elem_text(t_el.find("seecat"))

                    is_trunc = 1 if raw_code.endswith("-") else 0
                    base_code = raw_code.rstrip(".-") if is_trunc else raw_code

                    if raw_code or see or see_also or manif or subcat or seecat:
                        index_rows.append((
                            idx_source_name,
                            letter,
                            term_path,
                            title_clean,
                            nemod,
                            raw_code,
                            base_code,
                            is_trunc,
                            see,
                            see_also,
                            manif,
                            subcat,
                            seecat,
                        ))

                    if raw_code:
                        target_vec = code_to_vec_idx.get(base_code)
                        if target_vec is None:
                            target_vec = billable_to_vec_idx.get(base_code)
                        if target_vec is not None:
                            index_ref_counts[target_vec] += 1
                            _add_syn(target_vec, term_path, exact=(not is_trunc))

                    for child_term in t_el.findall("term"):
                        walk_term(child_term, cur_path)

                for main_el in letter_el.findall("mainTerm"):
                    walk_term(main_el, [])

        # 3. Parse Drug & Neoplasm XMLs
        drug_rows: list[tuple[Any, ...]] = []
        if "drug" in sources:
            drug_root = _read_xml_root(zf, sources["drug"])
            for letter_el in drug_root.findall("letter"):
                letter = _elem_text(letter_el.find("title"))

                def walk_drug(t_el: ET.Element, path_parts: list[str], substance: str) -> None:
                    title_clean, nemod = _title_and_nemod(t_el.find("title"))
                    cur_path = path_parts + ([title_clean] if title_clean else [])
                    cur_sub = substance or title_clean
                    term_path = ", ".join(cur_path)
                    see = _elem_text(t_el.find("see"))
                    see_also = _elem_text(t_el.find("seeAlso"))
                    cells = {
                        int(c.attrib["col"]): _elem_text(c)
                        for c in t_el.findall("cell")
                        if "col" in c.attrib
                    }
                    if cells or see or see_also:
                        col_vals = [cells.get(cnum, "--") for cnum, _, _ in DRUG_COLS]
                        drug_rows.append((
                            letter,
                            cur_sub,
                            term_path,
                            nemod,
                            *col_vals,
                            see,
                            see_also,
                        ))
                        for cnum, _, col_label in DRUG_COLS:
                            cval = cells.get(cnum, "")
                            if cval and cval != "--":
                                t_vec = code_to_vec_idx.get(cval) or billable_to_vec_idx.get(cval)
                                if t_vec is not None:
                                    index_ref_counts[t_vec] += 1
                                    _add_syn(t_vec, f"{term_path} ({col_label})", exact=True)
                    for sub_t in t_el.findall("term"):
                        walk_drug(sub_t, cur_path, cur_sub)

                for main_el in letter_el.findall("mainTerm"):
                    walk_drug(main_el, [], "")

        neoplasm_rows: list[tuple[Any, ...]] = []
        if "neoplasm" in sources:
            neo_root = _read_xml_root(zf, sources["neoplasm"])
            for letter_el in neo_root.findall("letter"):

                def walk_neo(t_el: ET.Element, path_parts: list[str]) -> None:
                    title_clean, nemod = _title_and_nemod(t_el.find("title"))
                    cur_path = path_parts + ([title_clean] if title_clean else [])
                    term_path = ", ".join(cur_path)
                    see = _elem_text(t_el.find("see"))
                    see_also = _elem_text(t_el.find("seeAlso"))
                    cells = {
                        int(c.attrib["col"]): _elem_text(c)
                        for c in t_el.findall("cell")
                        if "col" in c.attrib
                    }
                    if cells or see or see_also:
                        col_vals = [cells.get(cnum, "-") for cnum, _, _ in NEOPLASM_COLS]
                        neoplasm_rows.append((
                            term_path,
                            nemod,
                            *col_vals,
                            see,
                            see_also,
                        ))
                        for cnum, _, col_label in NEOPLASM_COLS:
                            cval = cells.get(cnum, "")
                            if cval and cval != "-":
                                is_trunc = cval.endswith("-")
                                base_c = cval.rstrip(".-") if is_trunc else cval
                                t_vec = code_to_vec_idx.get(base_c) or billable_to_vec_idx.get(
                                    base_c)
                                if t_vec is not None:
                                    index_ref_counts[t_vec] += 1
                                    _add_syn(t_vec,
                                             f"Neoplasm, {term_path} ({col_label})",
                                             exact=(not is_trunc))
                    for sub_t in t_el.findall("term"):
                        walk_neo(sub_t, cur_path)

                for main_el in letter_el.findall("mainTerm"):
                    for sub_t in main_el.findall("term"):
                        walk_neo(sub_t, [])
                    # Also capture root Neoplasm, neoplastic row itself
                    root_cells = {
                        int(c.attrib["col"]): _elem_text(c)
                        for c in main_el.findall("cell")
                        if "col" in c.attrib
                    }
                    if root_cells:
                        title_clean, nemod = _title_and_nemod(main_el.find("title"))
                        neoplasm_rows.append((
                            title_clean,
                            nemod,
                            *[root_cells.get(cnum, "-") for cnum, _, _ in NEOPLASM_COLS],
                            _elem_text(main_el.find("see")),
                            _elem_text(main_el.find("seeAlso")),
                        ))

        # 4. Parse Conversion Table XLSX if available
        conversion_rows = (_parse_conversion_xlsx(xlsx_path, billable_set)
                           if xlsx_path is not None else [])

        # 5. Create SQLite schema & populate all tables
        conn.executescript("""
            CREATE TABLE metadata (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE chapters (
                chapter_num TEXT PRIMARY KEY,
                desc TEXT NOT NULL,
                notes_json TEXT NOT NULL
            );
            CREATE TABLE sections (
                section_id TEXT PRIMARY KEY,
                chapter_num TEXT NOT NULL,
                desc TEXT NOT NULL,
                is_wrapper INTEGER NOT NULL,
                notes_json TEXT NOT NULL
            );
            CREATE TABLE diag (
                code TEXT PRIMARY KEY,
                vec_idx INTEGER,
                parent_code TEXT NOT NULL,
                chapter_num TEXT NOT NULL,
                chapter_desc TEXT NOT NULL,
                section_id TEXT NOT NULL,
                section_desc TEXT NOT NULL,
                desc TEXT NOT NULL,
                depth INTEGER NOT NULL,
                is_leaf INTEGER NOT NULL,
                is_placeholder INTEGER NOT NULL,
                is_billable_direct INTEGER NOT NULL,
                has_7th_char INTEGER NOT NULL,
                seven_chr_source TEXT NOT NULL,
                seven_chr_json TEXT NOT NULL,
                ancestors_json TEXT NOT NULL,
                notes_json TEXT NOT NULL
            );
            CREATE TABLE billable_codes (
                billable_code TEXT PRIMARY KEY,
                base_code TEXT NOT NULL,
                seventh_char TEXT NOT NULL,
                seventh_char_desc TEXT NOT NULL,
                vec_idx INTEGER NOT NULL,
                chapter_num TEXT NOT NULL,
                section_id TEXT NOT NULL,
                full_desc TEXT NOT NULL
            );
            CREATE TABLE seven_chr_def (
                source_code TEXT NOT NULL,
                char TEXT NOT NULL,
                desc TEXT NOT NULL
            );
            CREATE TABLE diag_notes (
                owner_type TEXT NOT NULL,
                owner_code TEXT NOT NULL,
                note_type TEXT NOT NULL,
                note_text TEXT NOT NULL
            );
            CREATE TABLE visual_impairment (
                category TEXT NOT NULL,
                range_heading TEXT NOT NULL,
                max_acuity TEXT NOT NULL,
                min_acuity TEXT NOT NULL
            );
            CREATE TABLE index_entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source TEXT NOT NULL,
                letter TEXT NOT NULL,
                term_path TEXT NOT NULL,
                title TEXT NOT NULL,
                nemod TEXT NOT NULL,
                code TEXT NOT NULL,
                base_code TEXT NOT NULL,
                is_truncated INTEGER NOT NULL,
                see TEXT NOT NULL,
                see_also TEXT NOT NULL,
                manif TEXT NOT NULL,
                subcat TEXT NOT NULL,
                seecat TEXT NOT NULL
            );
            CREATE TABLE drug_table (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                letter TEXT NOT NULL,
                substance TEXT NOT NULL,
                term_path TEXT NOT NULL,
                nemod TEXT NOT NULL,
                poisoning_accidental TEXT NOT NULL,
                poisoning_self_harm TEXT NOT NULL,
                poisoning_assault TEXT NOT NULL,
                poisoning_undetermined TEXT NOT NULL,
                adverse_effect TEXT NOT NULL,
                underdosing TEXT NOT NULL,
                see TEXT NOT NULL,
                see_also TEXT NOT NULL
            );
            CREATE TABLE neoplasm_table (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                term_path TEXT NOT NULL,
                nemod TEXT NOT NULL,
                malignant_primary TEXT NOT NULL,
                malignant_secondary TEXT NOT NULL,
                ca_in_situ TEXT NOT NULL,
                benign TEXT NOT NULL,
                uncertain_behavior TEXT NOT NULL,
                unspecified_behavior TEXT NOT NULL,
                see TEXT NOT NULL,
                see_also TEXT NOT NULL
            );
            CREATE TABLE conversion_table (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                current_code TEXT NOT NULL,
                raw_current_code TEXT NOT NULL,
                effective_date TEXT NOT NULL,
                previous_codes TEXT NOT NULL,
                is_duplicate_removed INTEGER NOT NULL,
                anomaly_note TEXT NOT NULL
            );
            CREATE TABLE icd10cm_summary (
                vec_idx INTEGER PRIMARY KEY,
                code TEXT UNIQUE NOT NULL,
                desc TEXT NOT NULL,
                chapter_num TEXT NOT NULL,
                chapter_desc TEXT NOT NULL,
                section_id TEXT NOT NULL,
                section_desc TEXT NOT NULL,
                parent_code TEXT NOT NULL,
                is_leaf INTEGER NOT NULL,
                is_billable_direct INTEGER NOT NULL,
                has_7th_char INTEGER NOT NULL,
                depth INTEGER NOT NULL,
                index_ref_count INTEGER NOT NULL,
                ancestors_json TEXT NOT NULL,
                inclusion_terms_json TEXT NOT NULL,
                seven_chr_json TEXT NOT NULL,
                index_synonyms_json TEXT NOT NULL,
                search_doc TEXT NOT NULL
            );
            CREATE VIRTUAL TABLE icd10cm_fts USING fts5(
                vec_idx UNINDEXED,
                code UNINDEXED,
                chapter_num UNINDEXED,
                section_id UNINDEXED,
                is_leaf UNINDEXED,
                has_7th_char UNINDEXED,
                is_primary UNINDEXED,
                term UNINDEXED,
                fts_tokens
            );
            """)

        conn.executemany(
            "INSERT INTO metadata VALUES (?, ?)",
            [
                ("release_version", release_version),
                ("diag_total", str(len(diag_rows))),
                ("indexed_nodes", str(next_vec_idx)),
                ("billable_codes", str(len(billable_rows))),
            ],
        )
        conn.executemany("INSERT INTO chapters VALUES (?, ?, ?)", chapter_rows)
        conn.executemany("INSERT INTO sections VALUES (?, ?, ?, ?, ?)", section_rows)
        conn.executemany(
            "INSERT INTO diag VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            diag_rows)
        conn.executemany("INSERT INTO billable_codes VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                         billable_rows)
        conn.executemany("INSERT INTO seven_chr_def VALUES (?, ?, ?)", seven_chr_rows)
        conn.executemany("INSERT INTO diag_notes VALUES (?, ?, ?, ?)", note_rows)
        conn.executemany("INSERT INTO visual_impairment VALUES (?, ?, ?, ?)", vis_rows)
        conn.executemany(
            """
            INSERT INTO index_entries (
                source, letter, term_path, title, nemod, code, base_code,
                is_truncated, see, see_also, manif, subcat, seecat
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            index_rows,
        )
        conn.executemany(
            """
            INSERT INTO drug_table (
                letter, substance, term_path, nemod,
                poisoning_accidental, poisoning_self_harm, poisoning_assault,
                poisoning_undetermined, adverse_effect, underdosing, see, see_also
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            drug_rows,
        )
        conn.executemany(
            """
            INSERT INTO neoplasm_table (
                term_path, nemod,
                malignant_primary, malignant_secondary, ca_in_situ,
                benign, uncertain_behavior, unspecified_behavior, see, see_also
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            neoplasm_rows,
        )
        conn.executemany(
            """
            INSERT INTO conversion_table (
                current_code, raw_current_code, effective_date,
                previous_codes, is_duplicate_removed, anomaly_note
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            conversion_rows,
        )

        # 6. Populate icd10cm_summary and icd10cm_fts
        summary_batch: list[tuple[Any, ...]] = []
        fts_batch: list[tuple[Any, ...]] = []

        for vec_idx in range(next_vec_idx):
            meta = diag_meta_by_vec[vec_idx]
            code = meta["code"]
            desc = meta["desc"]
            ch_num = meta["chapter_num"]
            ch_desc = meta["chapter_desc"]
            sec_id = meta["section_id"]
            sec_desc = meta["section_desc"]
            ancestors = meta["ancestors"]
            inc_terms = meta["inclusion_terms"]
            seven_chr = meta["seven_chr"]
            ref_count = int(index_ref_counts.get(vec_idx, 0))

            # Keep dense search_doc as the standalone clinical <desc> so cross-lingual zh-TW
            # embeddings stay undiluted; inclusion terms and index/drug/neoplasm synonyms
            # are indexed in icd10cm_fts and included in rerank context.
            ordered_syns = list(
                dict.fromkeys(exact_index_syns.get(vec_idx, []) + all_index_syns.get(vec_idx, [])))
            search_doc = desc

            summary_batch.append((
                vec_idx,
                code,
                desc,
                ch_num,
                ch_desc,
                sec_id,
                sec_desc,
                meta["parent_code"],
                meta["is_leaf"],
                meta["is_billable_direct"],
                meta["has_7th_char"],
                meta["depth"],
                ref_count,
                json.dumps(ancestors, ensure_ascii=False),
                json.dumps(inc_terms, ensure_ascii=False),
                json.dumps(seven_chr, ensure_ascii=False),
                json.dumps(ordered_syns[:50], ensure_ascii=False),
                search_doc,
            ))

            dotless = code.replace(".", "")
            primary_text = f"{code} {dotless} {desc}" if dotless != code else f"{code} {desc}"
            if ancestors:
                primary_text += " " + " ".join(a["desc"] for a in ancestors[-2:])
            fts_entries: list[tuple[str, int]] = [(primary_text, 1)]
            for inc in inc_terms:
                fts_entries.append((inc, 1))
            for syn in all_index_syns.get(vec_idx, []):
                fts_entries.append((syn, 0))

            for term_text, is_prim in fts_entries:
                toks = tokenize_for_fts_index(term_text)
                if toks:
                    fts_batch.append((
                        vec_idx,
                        code,
                        ch_num,
                        sec_id,
                        meta["is_leaf"],
                        meta["has_7th_char"],
                        is_prim,
                        term_text,
                        toks,
                    ))

            if len(summary_batch) >= 5000:
                conn.executemany(
                    """
                    INSERT INTO icd10cm_summary VALUES (
                        ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                    )
                    """,
                    summary_batch,
                )
                summary_batch.clear()
            if len(fts_batch) >= 10000:
                conn.executemany(
                    "INSERT INTO icd10cm_fts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    fts_batch,
                )
                fts_batch.clear()

        if summary_batch:
            conn.executemany(
                """
                INSERT INTO icd10cm_summary VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                """,
                summary_batch,
            )
        if fts_batch:
            conn.executemany(
                "INSERT INTO icd10cm_fts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                fts_batch,
            )

        # 7. Create relational lookup indexes
        conn.executescript("""
            CREATE INDEX idx_diag_parent ON diag(parent_code);
            CREATE INDEX idx_diag_chapter_sec ON diag(chapter_num, section_id);
            CREATE INDEX idx_billable_base ON billable_codes(base_code);
            CREATE INDEX idx_billable_vec ON billable_codes(vec_idx);
            CREATE INDEX idx_notes_owner ON diag_notes(owner_type, owner_code);
            CREATE INDEX idx_seven_chr_source ON seven_chr_def(source_code);
            CREATE INDEX idx_index_base_code ON index_entries(base_code);
            CREATE INDEX idx_index_term_path ON index_entries(term_path);
            CREATE INDEX idx_drug_substance ON drug_table(substance);
            CREATE INDEX idx_neoplasm_term ON neoplasm_table(term_path);
            CREATE INDEX idx_conv_current ON conversion_table(current_code);
            CREATE INDEX idx_conv_prev ON conversion_table(previous_codes);
            CREATE INDEX idx_summary_filters ON icd10cm_summary(chapter_num, section_id, is_leaf, has_7th_char);
            """)

        conn.commit()
    finally:
        conn.close()
        if zf is not None:
            zf.close()

    tmp_path.replace(sqlite_path)
    print(f"[ICD10-CM] SQLite build complete in {time.monotonic() - t0:.1f}s -> {sqlite_path}")
    return sqlite_path


def build_icd10cm_vectors(
    sqlite_path: pathlib.Path = ICD10CM_SQLITE_PATH,
    vectors_path: pathlib.Path | None = None,
    usearch_path: pathlib.Path | None = None,
    embedder: object | None = None,
    embed_model: str | None = None,
    batch_size: int = 64,
    chunk_size: int = 4096,
) -> int:
    """Encode ICD-10-CM summary search_doc rows into float16 memmap + USearch HNSW index."""
    return build_corpus_vectors(
        terminology="icd10cm",
        sqlite_path=sqlite_path,
        summary_table="icd10cm_summary",
        label="ICD10-CM",
        vectors_path=vectors_path,
        usearch_path=usearch_path,
        embedder=embedder,
        embed_model=embed_model,
        batch_size=batch_size,
        chunk_size=chunk_size,
    )
