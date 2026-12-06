"""Build the LOINC 2.83 SQLite (graph/relational + FTS5) and USearch vector databases."""

from __future__ import annotations

import collections
import csv
import json
import pathlib
import re
import sqlite3
import time

from knowledge_db.config import (
    LOINC_DATA_DIR,
    LOINC_SQLITE_PATH,
    LOINC_USEARCH_PATH,
    LOINC_VECTORS_PATH,
)
from knowledge_db.hybrid import build_usearch_index, encode_corpus_to_memmap
from knowledge_db.text_utils import to_traditional_tw, tokenize_for_fts_index

IDENT_RE = re.compile(r"[^A-Za-z0-9_]")
RELATED_SPLIT_RE = re.compile(r"[;\s]+")

CLASSTYPE_LABELS: dict[str, str] = {
    "1": "Laboratory",
    "2": "Clinical",
    "3": "Claims attachments",
    "4": "Surveys",
}

LOINC_TABLES: dict[str, pathlib.Path] = {
    "loinc": pathlib.Path("LoincTable/Loinc.csv"),
    "map_to": pathlib.Path("LoincTable/MapTo.csv"),
    "source_organization": pathlib.Path("LoincTable/SourceOrganization.csv"),
    "part": pathlib.Path("AccessoryFiles/PartFile/Part.csv"),
    "part_link_primary": pathlib.Path("AccessoryFiles/PartFile/LoincPartLink_Primary.csv"),
    "part_related_code": pathlib.Path("AccessoryFiles/PartFile/PartRelatedCodeMapping.csv"),
    "answer_list": pathlib.Path("AccessoryFiles/AnswerFile/AnswerList.csv"),
    "answer_list_link": pathlib.Path("AccessoryFiles/AnswerFile/LoincAnswerListLink.csv"),
    "panels_and_forms": pathlib.Path("AccessoryFiles/PanelsAndForms/PanelsAndForms.csv"),
    "parent_group": pathlib.Path("AccessoryFiles/GroupFile/ParentGroup.csv"),
    "group": pathlib.Path("AccessoryFiles/GroupFile/Group.csv"),
    "group_terms": pathlib.Path("AccessoryFiles/GroupFile/GroupLoincTerms.csv"),
    "component_hierarchy": pathlib.Path(
        "AccessoryFiles/ComponentHierarchyBySystem/ComponentHierarchyBySystem.csv"
    ),
    "consumer_name": pathlib.Path("AccessoryFiles/ConsumerName/ConsumerName.csv"),
    "document_ontology": pathlib.Path("AccessoryFiles/DocumentOntology/DocumentOntology.csv"),
    "radiology_playbook": pathlib.Path(
        "AccessoryFiles/LoincRsnaRadiologyPlaybook/LoincRsnaRadiologyPlaybook.csv"
    ),
    "ieee_device_mapping": pathlib.Path(
        "AccessoryFiles/LoincIeeeMedicalDeviceCodeMappingTable/LoincIeeeMedicalDeviceCodeMappingTable.csv"
    ),
    "universal_lab_orders": pathlib.Path(
        "AccessoryFiles/LoincUniversalLabOrdersValueSet/LoincUniversalLabOrdersValueSet.csv"
    ),
    "zh_cn5": pathlib.Path("AccessoryFiles/LinguisticVariants/zhCN5LinguisticVariant.csv"),
}

TABLE_INDEXES: dict[str, list[tuple[str, ...]]] = {
    "loinc": [("LOINC_NUM",), ("CLASS",), ("STATUS",), ("CLASSTYPE",)],
    "map_to": [("LOINC",), ("MAP_TO",)],
    "part": [("PartNumber",), ("PartTypeName",)],
    "part_link_primary": [("LoincNumber",), ("PartNumber",), ("LinkTypeName",)],
    "part_related_code": [("PartNumber",), ("ExtCodeSystem",), ("ExtCodeId",)],
    "answer_list": [("AnswerListId",), ("AnswerStringId",)],
    "answer_list_link": [("LoincNumber",), ("AnswerListId",)],
    "panels_and_forms": [("ParentLoinc",), ("Loinc",)],
    "parent_group": [("ParentGroupId",)],
    "group": [("GroupId",), ("ParentGroupId",)],
    "group_terms": [("GroupId",), ("LoincNumber",)],
    "component_hierarchy": [("CODE",), ("IMMEDIATE_PARENT",)],
    "consumer_name": [("LoincNumber",)],
    "document_ontology": [("LoincNumber",), ("PartNumber",)],
    "radiology_playbook": [("LoincNumber",), ("PartNumber",), ("RPID",)],
    "ieee_device_mapping": [("LOINC_NUM",)],
    "universal_lab_orders": [("LOINC_NUM",)],
    "zh_cn5": [("LOINC_NUM",)],
}


def _sanitize_ident(name: str) -> str:
    return IDENT_RE.sub("_", name)


def _import_csv_table(
    conn: sqlite3.Connection, table_name: str, csv_path: pathlib.Path
) -> int:
    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        header = next(reader, None)
        if not header:
            return 0
        cols = [_sanitize_ident(c) for c in header]
        col_defs = ", ".join(f'"{c}" TEXT' for c in cols)
        placeholders = ", ".join("?" for _ in cols)
        conn.execute(f'DROP TABLE IF EXISTS "{table_name}"')
        conn.execute(f'CREATE TABLE "{table_name}" ({col_defs})')

        insert_sql = f'INSERT INTO "{table_name}" VALUES ({placeholders})'
        batch: list[list[str]] = []
        total = 0
        for row in reader:
            if len(row) < len(cols):
                row = row + [""] * (len(cols) - len(row))
            batch.append(row[: len(cols)])
            if len(batch) >= 10000:
                conn.executemany(insert_sql, batch)
                total += len(batch)
                batch.clear()
        if batch:
            conn.executemany(insert_sql, batch)
            total += len(batch)

    for idx_cols in TABLE_INDEXES.get(table_name, []):
        safe_cols = [_sanitize_ident(c) for c in idx_cols]
        if all(c in cols for c in safe_cols):
            idx_name = f"idx_{table_name}_{'_'.join(safe_cols)}"
            col_list = ", ".join(f'"{c}"' for c in safe_cols)
            conn.execute(
                f'CREATE INDEX IF NOT EXISTS "{idx_name}" ON "{table_name}" ({col_list})'
            )
    return total


def _dedupe_related(raw: str, skip_terms: set[str], max_chars: int = 220) -> str:
    if not raw:
        return ""
    kept: list[str] = []
    seen = set(t.lower() for t in skip_terms if t)
    total_len = 0
    for token in RELATED_SPLIT_RE.split(raw):
        clean = token.strip()
        if not clean:
            continue
        low = clean.lower()
        if low in seen:
            continue
        seen.add(low)
        if total_len + len(clean) + 2 > max_chars:
            break
        kept.append(clean)
        total_len += len(clean) + 2
    return "; ".join(kept)


def _build_loinc_summaries(
    conn: sqlite3.Connection, data_dir: pathlib.Path
) -> int:
    t0 = time.monotonic()

    # 1. Consumer names
    consumer_by_code: dict[str, str] = {}
    with (data_dir / LOINC_TABLES["consumer_name"]).open(
        "r", encoding="utf-8-sig", newline=""
    ) as fh:
        for row in csv.DictReader(fh):
            if row["ConsumerName"]:
                consumer_by_code[row["LoincNumber"]] = row["ConsumerName"]

    # 2. zhCN5 linguistic variant -> Taiwan Traditional Chinese via OpenCC s2twp
    zh_by_code: dict[str, dict[str, str]] = {}
    with (data_dir / LOINC_TABLES["zh_cn5"]).open(
        "r", encoding="utf-8-sig", newline=""
    ) as fh:
        for row in csv.DictReader(fh):
            code = row["LOINC_NUM"]
            comp_raw = row["COMPONENT"]
            prop_raw = row["PROPERTY"]
            time_raw = row["TIME_ASPCT"]
            sys_raw = row["SYSTEM"]
            scale_raw = row["SCALE_TYP"]
            meth_raw = row["METHOD_TYP"]
            cls_raw = row["CLASS"]
            rel_raw = row["RELATEDNAMES2"]

            comp_tw = to_traditional_tw(comp_raw)
            prop_tw = to_traditional_tw(prop_raw)
            time_tw = to_traditional_tw(time_raw)
            sys_tw = to_traditional_tw(sys_raw)
            scale_tw = to_traditional_tw(scale_raw)
            meth_tw = to_traditional_tw(meth_raw)
            cls_tw = to_traditional_tw(cls_raw)
            rel_tw = _dedupe_related(
                to_traditional_tw(rel_raw),
                {comp_tw, prop_tw, time_tw, sys_tw, scale_tw, meth_tw, cls_tw},
                max_chars=220,
            )
            zh_by_code[code] = {
                "comp_tw": comp_tw,
                "prop_tw": prop_tw,
                "time_tw": time_tw,
                "sys_tw": sys_tw,
                "scale_tw": scale_tw,
                "meth_tw": meth_tw,
                "cls_tw": cls_tw,
                "rel_tw": rel_tw,
                "raw_cn": " ".join(
                    x
                    for x in (comp_raw, sys_raw, meth_raw, cls_raw, rel_raw[:200])
                    if x
                ),
            }

    # 3. Part -> SNOMED CT external code mappings
    snomed_by_part: dict[str, list[dict[str, str]]] = collections.defaultdict(list)
    with (data_dir / LOINC_TABLES["part_related_code"]).open(
        "r", encoding="utf-8-sig", newline=""
    ) as fh:
        for row in csv.DictReader(fh):
            if row["ExtCodeSystem"] == "http://snomed.info/sct":
                snomed_by_part[row["PartNumber"]].append(
                    {
                        "part_number": row["PartNumber"],
                        "part_name": row["PartName"],
                        "part_type": row["PartTypeName"],
                        "snomed_id": row["ExtCodeId"],
                        "snomed_name": row["ExtCodeDisplayName"],
                        "equivalence": row["Equivalence"],
                    }
                )

    snomed_by_loinc: dict[str, list[dict[str, str]]] = collections.defaultdict(list)
    seen_snomed_pair: set[tuple[str, str, str]] = set()
    with (data_dir / LOINC_TABLES["part_link_primary"]).open(
        "r", encoding="utf-8-sig", newline=""
    ) as fh:
        for row in csv.DictReader(fh):
            pnum = row["PartNumber"]
            if pnum not in snomed_by_part:
                continue
            lnum = row["LoincNumber"]
            for m in snomed_by_part[pnum]:
                key = (lnum, pnum, m["snomed_id"])
                if key not in seen_snomed_pair:
                    seen_snomed_pair.add(key)
                    snomed_by_loinc[lnum].append(m)

    # 4. Component hierarchy labels
    part_labels: dict[str, str] = {}
    hier_parents_by_code: dict[str, list[str]] = collections.defaultdict(list)
    with (data_dir / LOINC_TABLES["component_hierarchy"]).open(
        "r", encoding="utf-8-sig", newline=""
    ) as fh:
        for row in csv.DictReader(fh):
            code = row["CODE"]
            text = row["CODE_TEXT"]
            if code.startswith("LP"):
                part_labels[code] = text
            elif row["IMMEDIATE_PARENT"]:
                hier_parents_by_code[code].append(row["IMMEDIATE_PARENT"])

    # 5. Read core LOINC rows and build loinc_summary + loinc_fts
    loinc_rows: list[dict[str, str]] = []
    with (data_dir / LOINC_TABLES["loinc"]).open(
        "r", encoding="utf-8-sig", newline=""
    ) as fh:
        for row in csv.DictReader(fh):
            loinc_rows.append(row)
    loinc_rows.sort(key=lambda r: r["LOINC_NUM"])

    conn.execute("DROP TABLE IF EXISTS loinc_summary")
    conn.execute(
        """
        CREATE TABLE loinc_summary (
            vec_idx INTEGER PRIMARY KEY,
            loinc_num TEXT UNIQUE NOT NULL,
            status TEXT NOT NULL,
            classtype TEXT NOT NULL,
            loinc_class TEXT NOT NULL,
            scale_typ TEXT NOT NULL,
            system TEXT NOT NULL,
            order_obs TEXT NOT NULL,
            copyright_origin TEXT NOT NULL,
            long_common_name TEXT NOT NULL,
            shortname TEXT NOT NULL,
            display_name TEXT NOT NULL,
            consumer_name TEXT NOT NULL,
            zh_tw_component TEXT NOT NULL,
            zh_tw_system TEXT NOT NULL,
            zh_tw_method TEXT NOT NULL,
            zh_tw_related TEXT NOT NULL,
            snomed_mappings_json TEXT NOT NULL,
            search_doc TEXT NOT NULL
        )
        """
    )
    conn.execute("DROP TABLE IF EXISTS loinc_fts")
    conn.execute(
        """
        CREATE VIRTUAL TABLE loinc_fts USING fts5(
            vec_idx UNINDEXED,
            loinc_num UNINDEXED,
            status UNINDEXED,
            classtype UNINDEXED,
            loinc_class UNINDEXED,
            scale_typ UNINDEXED,
            system UNINDEXED,
            copyright_origin UNINDEXED,
            fts_tokens
        )
        """
    )

    summary_batch: list[tuple[object, ...]] = []
    fts_batch: list[tuple[object, ...]] = []

    for vec_idx, row in enumerate(loinc_rows):
        code = row.get("LOINC_NUM") or ""
        status = row.get("STATUS") or ""
        classtype = row.get("CLASSTYPE") or ""
        loinc_class = row.get("CLASS") or ""
        scale_typ = row.get("SCALE_TYP") or ""
        system = row.get("SYSTEM") or ""
        order_obs = row.get("ORDER_OBS") or ""
        copyright_origin = (
            "3rdParty" if row.get("EXTERNAL_COPYRIGHT_NOTICE") else "LOINC"
        )
        lcn = row.get("LONG_COMMON_NAME") or ""
        shortname = row.get("SHORTNAME") or ""
        display_name = row.get("DisplayName") or ""
        consumer_name = consumer_by_code.get(code, "")

        zh = zh_by_code.get(code, {})
        zh_comp = zh.get("comp_tw", "")
        zh_sys = zh.get("sys_tw", "")
        zh_meth = zh.get("meth_tw", "")
        zh_prop = zh.get("prop_tw", "")
        zh_scale = zh.get("scale_tw", "")
        zh_cls = zh.get("cls_tw", "")
        zh_rel = zh.get("rel_tw", "")

        snomed_maps = snomed_by_loinc.get(code, [])
        hier_parent_names = list(
            dict.fromkeys(
                part_labels[p]
                for p in hier_parents_by_code.get(code, [])
                if p in part_labels
            )
        )

        # Build bilingual search document
        doc_lines = [lcn or shortname or row["COMPONENT"]]
        alt_names = [
            f"{label}: {val}"
            for label, val in (
                ("Short", shortname),
                ("Display", display_name),
                ("Consumer", consumer_name),
            )
            if val and val != lcn
        ]
        if alt_names:
            doc_lines.append(" | ".join(alt_names))

        axes_parts = [
            f"Component={row.get('COMPONENT') or ''}",
            f"Property={row.get('PROPERTY') or ''}",
            f"Time={row.get('TIME_ASPCT') or ''}",
            f"System={system}",
            f"Scale={scale_typ}",
        ]
        if row.get("METHOD_TYP"):
            axes_parts.append(f"Method={row['METHOD_TYP']}")
        doc_lines.append("Axes: " + " | ".join(axes_parts))

        cls_label = CLASSTYPE_LABELS.get(classtype, classtype)
        meta_line = f"Class: {loinc_class} ({cls_label})"
        if row.get("EXAMPLE_UCUM_UNITS"):
            meta_line += f" | Units: {row['EXAMPLE_UCUM_UNITS']}"
        doc_lines.append(meta_line)

        if hier_parent_names:
            doc_lines.append("Hierarchy: " + "; ".join(hier_parent_names[:4]))

        if zh_comp or zh_sys:
            zh_axes = [f"成分={zh_comp}"]
            if zh_sys:
                zh_axes.append(f"檢體={zh_sys}")
            if zh_prop:
                zh_axes.append(f"性質={zh_prop}")
            if zh_scale:
                zh_axes.append(f"尺度={zh_scale}")
            if zh_meth:
                zh_axes.append(f"方法={zh_meth}")
            if zh_cls:
                zh_axes.append(f"類別={zh_cls}")
            doc_lines.append("繁中軸線: " + " | ".join(zh_axes))

        en_rel = _dedupe_related(
            row.get("RELATEDNAMES2") or "",
            {row.get("COMPONENT") or "", system, shortname, loinc_class},
            max_chars=180,
        )

        search_doc = "\n".join(doc_lines)

        summary_batch.append(
            (
                vec_idx,
                code,
                status,
                classtype,
                loinc_class,
                scale_typ,
                system,
                order_obs,
                copyright_origin,
                lcn,
                shortname,
                display_name,
                consumer_name,
                zh_comp,
                zh_sys,
                zh_meth,
                zh_rel,
                json.dumps(snomed_maps, ensure_ascii=False),
                search_doc,
            )
        )

        fts_source = " ".join(
            x
            for x in (
                code,
                lcn,
                shortname,
                display_name,
                consumer_name,
                row.get("COMPONENT") or "",
                system,
                row.get("METHOD_TYP") or "",
                loinc_class,
                en_rel,
                zh_comp,
                zh_sys,
                zh_meth,
                zh_cls,
                zh_rel,
                zh.get("raw_cn", ""),
            )
            if x
        )
        fts_tokens = tokenize_for_fts_index(fts_source)
        fts_batch.append(
            (
                vec_idx,
                code,
                status,
                classtype,
                loinc_class,
                scale_typ,
                system,
                copyright_origin,
                fts_tokens,
            )
        )

        if len(summary_batch) >= 10000:
            conn.executemany(
                "INSERT INTO loinc_summary VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                summary_batch,
            )
            conn.executemany(
                "INSERT INTO loinc_fts (vec_idx, loinc_num, status, classtype, loinc_class, scale_typ, system, copyright_origin, fts_tokens) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                fts_batch,
            )
            summary_batch.clear()
            fts_batch.clear()

    if summary_batch:
        conn.executemany(
            "INSERT INTO loinc_summary VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            summary_batch,
        )
    if fts_batch:
        conn.executemany(
            "INSERT INTO loinc_fts (vec_idx, loinc_num, status, classtype, loinc_class, scale_typ, system, copyright_origin, fts_tokens) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            fts_batch,
        )

    conn.execute("CREATE INDEX IF NOT EXISTS idx_ls_status ON loinc_summary(status)")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_ls_classtype ON loinc_summary(classtype)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_ls_class ON loinc_summary(loinc_class)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_ls_scale ON loinc_summary(scale_typ)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_ls_lcn_lower ON loinc_summary(LOWER(long_common_name))"
    )
    elapsed = time.monotonic() - t0
    print(f"[LOINC] Built loinc_summary + loinc_fts for {len(loinc_rows):,} terms in {elapsed:.1f}s")
    return len(loinc_rows)


def build_loinc_sqlite(
    data_dir: pathlib.Path = LOINC_DATA_DIR,
    sqlite_path: pathlib.Path = LOINC_SQLITE_PATH,
) -> int:
    """Build the full LOINC 2.83 SQLite database from CSV tables + zhCN5 -> zh-TW."""
    sqlite_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = sqlite_path.with_suffix(".sqlite.tmp")
    if tmp_path.exists():
        tmp_path.unlink()

    conn = sqlite3.connect(tmp_path)
    conn.execute("PRAGMA journal_mode = OFF")
    conn.execute("PRAGMA synchronous = OFF")
    conn.execute("PRAGMA temp_store = MEMORY")
    conn.execute("PRAGMA cache_size = -131072")

    try:
        for table_name, rel_path in LOINC_TABLES.items():
            csv_path = data_dir / rel_path
            if csv_path.exists():
                count = _import_csv_table(conn, table_name, csv_path)
                print(f"[LOINC] Imported {table_name:22s}: {count:>10,d} rows")
        total_terms = _build_loinc_summaries(conn, data_dir)
        conn.commit()
        conn.execute("ANALYZE")
        conn.commit()
        conn.execute("PRAGMA journal_mode = DELETE")
    finally:
        conn.close()

    tmp_path.replace(sqlite_path)
    return total_terms


def build_loinc_vectors(
    sqlite_path: pathlib.Path = LOINC_SQLITE_PATH,
    vectors_path: pathlib.Path = LOINC_VECTORS_PATH,
    usearch_path: pathlib.Path = LOINC_USEARCH_PATH,
    embedder: object | None = None,
    batch_size: int = 64,
    chunk_size: int = 4096,
) -> int:
    """Encode loinc_summary search_doc rows into float16 memmap + USearch HNSW."""
    from knowledge_db.embeddings import create_embedder

    conn = sqlite3.connect(sqlite_path)
    try:
        rows = conn.execute(
            "SELECT search_doc FROM loinc_summary ORDER BY vec_idx"
        ).fetchall()
    finally:
        conn.close()

    docs = [r[0] for r in rows]
    model = embedder if embedder is not None else create_embedder()
    encode_corpus_to_memmap(
        docs=docs,
        vectors_path=vectors_path,
        embedder=model,
        chunk_size=chunk_size,
        batch_size=batch_size,
        label="LOINC",
    )
    print("[LOINC] Building USearch HNSW index...", flush=True)
    total = build_usearch_index(vectors_path, usearch_path)
    print(f"[LOINC] Saved USearch index with {total:,} vectors to {usearch_path}")
    return total
