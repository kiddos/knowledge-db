"""Build the SNOMED-CT SQLite (graph/relational + FTS5) and USearch vector databases."""

from __future__ import annotations

import collections
import json
import pathlib
import re
import sqlite3
import time

from knowledge_db.config import (
    SNOMED_DATA_DIR,
    SNOMED_SQLITE_PATH,
    SNOMED_USEARCH_PATH,
    SNOMED_VECTORS_PATH,
)
from knowledge_db.hybrid import build_usearch_index, encode_corpus_to_memmap
from knowledge_db.text_utils import tokenize_for_fts_index

ROOT_CONCEPT_ID = "138875005"
IS_A_TYPE_ID = "116680003"
FSN_TYPE_ID = "900000000000003001"
SYNONYM_TYPE_ID = "900000000000013009"
EN_US_REFSET_ID = "900000000000509007"
EN_GB_REFSET_ID = "900000000000508004"
PREFERRED_ID = "900000000000548007"
ICD10_REFSET_ID = "447562003"

SEMANTIC_TAG_RE = re.compile(r"\(([^()]+)\)\s*$")

INTEGER_COLS = frozenset(
    {
        "active",
        "relationshipGroup",
        "mapGroup",
        "mapPriority",
        "grouped",
        "attributeOrder",
        "descriptionLength",
    }
)

TABLE_PATTERNS: dict[str, tuple[str, str]] = {
    "concept": ("Terminology", "sct2_Concept_Snapshot_"),
    "description": ("Terminology", "sct2_Description_Snapshot-"),
    "relationship": ("Terminology", "sct2_Relationship_Snapshot_"),
    "relationship_concrete_values": (
        "Terminology",
        "sct2_RelationshipConcreteValues_Snapshot_",
    ),
    "text_definition": ("Terminology", "sct2_TextDefinition_Snapshot-"),
    "owl_expression": ("Terminology", "sct2_sRefset_OWLExpressionSnapshot_"),
    "simple_refset": ("Refset/Content", "der2_Refset_SimpleSnapshot_"),
    "association_refset": ("Refset/Content", "der2_cRefset_AssociationSnapshot_"),
    "attribute_value_refset": (
        "Refset/Content",
        "der2_cRefset_AttributeValueSnapshot_",
    ),
    "language_refset": ("Refset/Language", "der2_cRefset_LanguageSnapshot-"),
    "simple_map": ("Refset/Map", "der2_sRefset_SimpleMapSnapshot_"),
    "extended_map": ("Refset/Map", "der2_iisssccRefset_ExtendedMapSnapshot_"),
}

TABLE_INDEXES: dict[str, list[tuple[str, ...]]] = {
    "concept": [("id",), ("active",)],
    "description": [("id",), ("conceptId", "active"), ("typeId",)],
    "text_definition": [("conceptId", "active")],
    "language_refset": [("referencedComponentId", "active"), ("refsetId",)],
    "relationship": [
        ("sourceId", "active", "typeId"),
        ("destinationId", "active", "typeId"),
        ("typeId",),
    ],
    "relationship_concrete_values": [("sourceId", "active")],
    "owl_expression": [("referencedComponentId", "active")],
    "simple_refset": [("referencedComponentId", "active"), ("refsetId",)],
    "association_refset": [
        ("referencedComponentId", "active"),
        ("targetComponentId", "active"),
    ],
    "attribute_value_refset": [("referencedComponentId", "active")],
    "simple_map": [("referencedComponentId", "active"), ("mapTarget",)],
    "extended_map": [("referencedComponentId", "active"), ("mapTarget",)],
}


def find_snapshot_tables(data_dir: pathlib.Path = SNOMED_DATA_DIR) -> dict[str, pathlib.Path]:
    """Locate Snapshot RF2 tables under data_dir."""
    candidates = sorted(
        p for p in data_dir.iterdir() if p.is_dir() and (p / "Snapshot").is_dir()
    )
    if not candidates:
        raise FileNotFoundError(f"No SNOMED CT RF2 release dir found in {data_dir}")
    snapshot_dir = candidates[0] / "Snapshot"
    tables: dict[str, pathlib.Path] = {}
    for logical, (subdir, prefix) in TABLE_PATTERNS.items():
        folder = snapshot_dir / subdir
        matches = sorted(folder.glob(f"{prefix}*.txt")) if folder.is_dir() else []
        if matches:
            tables[logical] = matches[0]
    return tables


def strip_semantic_tag(fsn: str) -> str:
    return SEMANTIC_TAG_RE.sub("", fsn).strip()


def extract_semantic_tag(fsn: str) -> str:
    match = SEMANTIC_TAG_RE.search(fsn)
    return match.group(1).strip() if match else ""


def _import_rf2_table(
    conn: sqlite3.Connection, table_name: str, path: pathlib.Path
) -> int:
    with path.open("r", encoding="utf-8") as fh:
        header_line = fh.readline()
        if not header_line:
            return 0
        cols = header_line.rstrip("\r\n").split("\t")
        col_defs = ", ".join(
            f'"{c}" INTEGER' if c in INTEGER_COLS else f'"{c}" TEXT' for c in cols
        )
        placeholders = ", ".join("?" for _ in cols)
        conn.execute(f'DROP TABLE IF EXISTS "{table_name}"')
        conn.execute(f'CREATE TABLE "{table_name}" ({col_defs})')

        insert_sql = f'INSERT INTO "{table_name}" VALUES ({placeholders})'
        int_indices = [i for i, c in enumerate(cols) if c in INTEGER_COLS]
        batch: list[list[object]] = []
        total = 0

        for line in fh:
            parts: list[object] = line.rstrip("\r\n").split("\t")
            for idx in int_indices:
                val = parts[idx]
                parts[idx] = int(val) if val != "" else None
            batch.append(parts)
            if len(batch) >= 25000:
                conn.executemany(insert_sql, batch)
                total += len(batch)
                batch.clear()
        if batch:
            conn.executemany(insert_sql, batch)
            total += len(batch)

    for idx_cols in TABLE_INDEXES.get(table_name, []):
        if all(c in cols for c in idx_cols):
            idx_name = f"idx_{table_name}_{'_'.join(idx_cols)}"
            col_list = ", ".join(f'"{c}"' for c in idx_cols)
            conn.execute(
                f'CREATE INDEX IF NOT EXISTS "{idx_name}" ON "{table_name}" ({col_list})'
            )
    return total


def _build_concept_summaries(
    conn: sqlite3.Connection, tables: dict[str, pathlib.Path]
) -> int:
    t0 = time.monotonic()

    # 1. Active concept IDs
    active_concepts: set[str] = set()
    with tables["concept"].open("r", encoding="utf-8") as fh:
        fh.readline()
        for line in fh:
            parts = line.rstrip("\r\n").split("\t")
            if parts[2] == "1":
                active_concepts.add(parts[0])

    # 2. Active descriptions for active concepts
    desc_meta: dict[str, tuple[str, str, str]] = {}
    fsn_by_cid: dict[str, str] = {}
    synonyms_by_cid: dict[str, list[tuple[str, str]]] = collections.defaultdict(list)
    with tables["description"].open("r", encoding="utf-8") as fh:
        fh.readline()
        for line in fh:
            did, _eff, active, _mod, cid, _lang, tid, term, _cs = line.rstrip(
                "\r\n"
            ).split("\t")
            if active != "1" or cid not in active_concepts:
                continue
            desc_meta[did] = (cid, tid, term)
            if tid == FSN_TYPE_ID and cid not in fsn_by_cid:
                fsn_by_cid[cid] = term
            elif tid == SYNONYM_TYPE_ID:
                synonyms_by_cid[cid].append((did, term))

    # 3. Language acceptability (en-US Preferred > en-GB Preferred)
    pref_us_syn: dict[str, str] = {}
    pref_gb_syn: dict[str, str] = {}
    pref_us_fsn: dict[str, str] = {}
    pref_desc_ids: set[str] = set()
    with tables["language_refset"].open("r", encoding="utf-8") as fh:
        fh.readline()
        for line in fh:
            _id, _eff, active, _mod, refset_id, ref_comp_id, acc_id = line.rstrip(
                "\r\n"
            ).split("\t")
            if active != "1" or acc_id != PREFERRED_ID:
                continue
            info = desc_meta.get(ref_comp_id)
            if info is None:
                continue
            cid, tid, term = info
            pref_desc_ids.add(ref_comp_id)
            if tid == FSN_TYPE_ID and refset_id == EN_US_REFSET_ID:
                pref_us_fsn[cid] = term
            elif tid == SYNONYM_TYPE_ID:
                if refset_id == EN_US_REFSET_ID:
                    pref_us_syn[cid] = term
                elif refset_id == EN_GB_REFSET_ID:
                    pref_gb_syn[cid] = term
    for cid, fsn in pref_us_fsn.items():
        fsn_by_cid[cid] = fsn

    # 4. Active text definitions
    defs_by_cid: dict[str, str] = {}
    if "text_definition" in tables:
        with tables["text_definition"].open("r", encoding="utf-8") as fh:
            fh.readline()
            for line in fh:
                _id, _eff, active, _mod, cid, _lang, _tid, term, _cs = line.rstrip(
                    "\r\n"
                ).split("\t")
                if active == "1" and cid in active_concepts and cid not in defs_by_cid:
                    defs_by_cid[cid] = term

    # 5. Active relationships: Is-A hierarchy + defining attributes
    parents_by_cid: dict[str, list[str]] = collections.defaultdict(list)
    children_by_cid: dict[str, list[str]] = collections.defaultdict(list)
    attrs_by_cid: dict[str, list[tuple[str, str, int]]] = collections.defaultdict(list)
    with tables["relationship"].open("r", encoding="utf-8") as fh:
        fh.readline()
        for line in fh:
            _id, _eff, active, _mod, src, dst, grp, tid, _char, _modif = line.rstrip(
                "\r\n"
            ).split("\t")
            if active != "1" or src not in active_concepts or dst not in active_concepts:
                continue
            if tid == IS_A_TYPE_ID:
                parents_by_cid[src].append(dst)
                children_by_cid[dst].append(src)
            else:
                attrs_by_cid[src].append((tid, dst, int(grp or 0)))

    def label_for(cid: str) -> str:
        return (
            pref_us_syn.get(cid)
            or pref_gb_syn.get(cid)
            or strip_semantic_tag(fsn_by_cid.get(cid, cid))
        )

    # Assign top-level hierarchy via BFS from direct children of root 138875005
    top_hierarchy_by_cid: dict[str, str] = {ROOT_CONCEPT_ID: "SNOMED CT Concept"}
    for branch_id in sorted(children_by_cid.get(ROOT_CONCEPT_ID, []), key=int):
        branch_label = label_for(branch_id)
        queue = collections.deque([branch_id])
        seen_branch = {branch_id}
        while queue:
            cur = queue.popleft()
            if cur not in top_hierarchy_by_cid:
                top_hierarchy_by_cid[cur] = branch_label
            for child in children_by_cid.get(cur, []):
                if child not in seen_branch:
                    seen_branch.add(child)
                    queue.append(child)

    # 6. ICD-10 Extended Map targets
    icd10_by_cid: dict[str, list[str]] = collections.defaultdict(list)
    if "extended_map" in tables:
        with tables["extended_map"].open("r", encoding="utf-8") as fh:
            fh.readline()
            for line in fh:
                parts = line.rstrip("\r\n").split("\t")
                if (
                    parts[2] == "1"
                    and parts[4] == ICD10_REFSET_ID
                    and parts[5] in active_concepts
                    and parts[10]
                ):
                    target = parts[10]
                    if target not in icd10_by_cid[parts[5]]:
                        icd10_by_cid[parts[5]].append(target)

    # 7. Populate concept_summary and description_fts
    conn.execute("DROP TABLE IF EXISTS concept_summary")
    conn.execute(
        """
        CREATE TABLE concept_summary (
            vec_idx INTEGER PRIMARY KEY,
            concept_id TEXT UNIQUE NOT NULL,
            fsn TEXT NOT NULL,
            preferred_term TEXT NOT NULL,
            semantic_tag TEXT NOT NULL,
            top_hierarchy TEXT NOT NULL,
            synonyms_json TEXT NOT NULL,
            definition TEXT NOT NULL,
            parents_json TEXT NOT NULL,
            attributes_json TEXT NOT NULL,
            icd10_json TEXT NOT NULL,
            search_doc TEXT NOT NULL
        )
        """
    )
    conn.execute("DROP TABLE IF EXISTS description_fts")
    conn.execute(
        """
        CREATE VIRTUAL TABLE description_fts USING fts5(
            vec_idx UNINDEXED,
            concept_id UNINDEXED,
            semantic_tag UNINDEXED,
            top_hierarchy UNINDEXED,
            is_preferred UNINDEXED,
            term UNINDEXED,
            fts_tokens
        )
        """
    )

    sorted_cids = sorted(active_concepts, key=int)
    summary_batch: list[tuple[object, ...]] = []
    fts_batch: list[tuple[object, ...]] = []

    for vec_idx, cid in enumerate(sorted_cids):
        fsn = fsn_by_cid.get(cid, cid)
        preferred = label_for(cid)
        sem_tag = extract_semantic_tag(fsn)
        top_hier = top_hierarchy_by_cid.get(cid, "")

        unique_syns: list[str] = []
        seen_syn_lower = {preferred.lower()}
        for _did, syn_term in synonyms_by_cid.get(cid, []):
            key = syn_term.lower()
            if key not in seen_syn_lower:
                seen_syn_lower.add(key)
                unique_syns.append(syn_term)

        definition = defs_by_cid.get(cid, "")
        parent_items = [
            {"id": pid, "term": label_for(pid)}
            for pid in dict.fromkeys(parents_by_cid.get(cid, []))
        ]
        attr_items = [
            {
                "type_id": tid,
                "type_name": label_for(tid),
                "value_id": dst,
                "value_name": label_for(dst),
                "group": grp,
            }
            for tid, dst, grp in attrs_by_cid.get(cid, [])
        ]
        icd10_codes = icd10_by_cid.get(cid, [])

        doc_lines = [preferred, f"FSN: {fsn}"]
        if sem_tag or top_hier:
            doc_lines.append(f"Tag: {sem_tag} | Branch: {top_hier}")
        if unique_syns:
            doc_lines.append("Synonyms: " + "; ".join(unique_syns[:15]))
        if parent_items:
            doc_lines.append(
                "Parents: " + "; ".join(p["term"] for p in parent_items[:8])
            )
        if attr_items:
            attr_strs = list(
                dict.fromkeys(
                    f"{a['type_name']}: {a['value_name']}" for a in attr_items[:10]
                )
            )
            doc_lines.append("Attributes: " + "; ".join(attr_strs))
        if definition:
            doc_lines.append(f"Definition: {definition[:300]}")
        if icd10_codes:
            doc_lines.append("ICD-10: " + ", ".join(icd10_codes[:4]))
        search_doc = "\n".join(doc_lines)

        summary_batch.append(
            (
                vec_idx,
                cid,
                fsn,
                preferred,
                sem_tag,
                top_hier,
                json.dumps(unique_syns, ensure_ascii=False),
                definition,
                json.dumps(parent_items, ensure_ascii=False),
                json.dumps(attr_items, ensure_ascii=False),
                json.dumps(icd10_codes, ensure_ascii=False),
                search_doc,
            )
        )

        # FTS entries: preferred term, FSN, unique synonyms, and concept ID
        fts_entries: list[tuple[str, int]] = [(preferred, 1)]
        if fsn and fsn != preferred:
            fts_entries.append((fsn, 1))
        for syn in unique_syns:
            fts_entries.append((syn, 0))
        if definition:
            fts_entries.append((definition[:400], 0))
        fts_entries.append((cid, 1))
        for icd in icd10_codes:
            fts_entries.append((icd, 0))

        for raw_term, is_pref in fts_entries:
            toks = tokenize_for_fts_index(raw_term)
            if toks:
                fts_batch.append(
                    (vec_idx, cid, sem_tag, top_hier, is_pref, raw_term, toks)
                )

        if len(summary_batch) >= 10000:
            conn.executemany(
                "INSERT INTO concept_summary VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                summary_batch,
            )
            conn.executemany(
                "INSERT INTO description_fts (vec_idx, concept_id, semantic_tag, top_hierarchy, is_preferred, term, fts_tokens) VALUES (?, ?, ?, ?, ?, ?, ?)",
                fts_batch,
            )
            summary_batch.clear()
            fts_batch.clear()

    if summary_batch:
        conn.executemany(
            "INSERT INTO concept_summary VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            summary_batch,
        )
    if fts_batch:
        conn.executemany(
            "INSERT INTO description_fts (vec_idx, concept_id, semantic_tag, top_hierarchy, is_preferred, term, fts_tokens) VALUES (?, ?, ?, ?, ?, ?, ?)",
            fts_batch,
        )

    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_cs_semantic_tag ON concept_summary(semantic_tag)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_cs_top_hierarchy ON concept_summary(top_hierarchy)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_cs_pref_lower ON concept_summary(LOWER(preferred_term))"
    )
    elapsed = time.monotonic() - t0
    print(f"[SNOMED] Built concept_summary + description_fts for {len(sorted_cids):,} concepts in {elapsed:.1f}s")
    return len(sorted_cids)


def build_snomed_sqlite(
    data_dir: pathlib.Path = SNOMED_DATA_DIR,
    sqlite_path: pathlib.Path = SNOMED_SQLITE_PATH,
) -> int:
    """Build the full SNOMED-CT SQLite database from RF2 Snapshot files."""
    tables = find_snapshot_tables(data_dir)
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
        for table_name, path in tables.items():
            count = _import_rf2_table(conn, table_name, path)
            print(f"[SNOMED] Imported {table_name:28s}: {count:>10,d} rows")
        total_active = _build_concept_summaries(conn, tables)
        conn.commit()
        conn.execute("ANALYZE")
        conn.commit()
        conn.execute("PRAGMA journal_mode = DELETE")
    finally:
        conn.close()

    tmp_path.replace(sqlite_path)
    return total_active


def build_snomed_vectors(
    sqlite_path: pathlib.Path = SNOMED_SQLITE_PATH,
    vectors_path: pathlib.Path = SNOMED_VECTORS_PATH,
    usearch_path: pathlib.Path = SNOMED_USEARCH_PATH,
    embedder: object | None = None,
    batch_size: int = 64,
    chunk_size: int = 4096,
) -> int:
    """Encode concept_summary search_doc rows into float16 memmap + USearch HNSW."""
    from knowledge_db.embeddings import create_embedder

    conn = sqlite3.connect(sqlite_path)
    try:
        rows = conn.execute(
            "SELECT search_doc FROM concept_summary ORDER BY vec_idx"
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
        label="SNOMED-CT",
    )
    print("[SNOMED-CT] Building USearch HNSW index...", flush=True)
    total = build_usearch_index(vectors_path, usearch_path)
    print(f"[SNOMED-CT] Saved USearch index with {total:,} vectors to {usearch_path}")
    return total
