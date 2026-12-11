"""ICD-10-CM hybrid search, code/7th-char inspection, hierarchy, conversion, and table lookups."""

from __future__ import annotations

import collections
import json
import pathlib
import re
import sqlite3
import threading
from typing import Any

import numpy as np

from knowledge_db.config import (
    DEFAULT_RERANK,
    DEFAULT_RERANK_CANDIDATES,
    DEFAULT_TOP_K,
    ICD10CM_QUERY_INSTRUCTION,
    ICD10CM_RERANK_INSTRUCTION,
    ICD10CM_SQLITE_PATH,
    ICD10CM_USEARCH_PATH,
    ICD10CM_VECTORS_PATH,
    MAX_TOP_K,
    SNOMED_SQLITE_PATH,
)
from knowledge_db.hybrid import (
    VectorStore,
    open_readonly_sqlite,
    run_fts_search,
    run_hybrid_retrieval,
    warm_sqlite_tables,
)
from knowledge_db.text_utils import normalize_whitespace

_DOTLESS_ICD_RE = re.compile(r"^([A-Za-z][0-9A-Za-z]{2})([0-9A-Za-z]{1,4})$")
_ICD_CODE_LIKE_RE = re.compile(r"^[A-Za-z][0-9A-Za-z]{2}(?:\.[0-9A-Za-z]{1,4}|[0-9A-Za-z]{1,4})?$")
_CODE_TOKEN_RE = re.compile(r"[A-Z][0-9A-Z]{2}(?:\.[0-9A-Z]+)?")


def _code_candidates(raw: str) -> list[str]:
    """Return normalized ICD-10-CM code variants (uppercased, dotted & dotless)."""
    clean = normalize_whitespace(raw).upper()
    if not clean:
        return []
    out = [clean]
    m = _DOTLESS_ICD_RE.match(clean)
    if m and "." not in clean:
        dotted = f"{m.group(1)}.{m.group(2)}"
        out.append(dotted)
    elif "." in clean:
        dotless = clean.replace(".", "")
        if dotless not in out:
            out.append(dotless)
    return out


class Icd10cmService:
    """Thread-safe service for ICD-10-CM semantic + lexical + relational retrieval."""

    def __init__(
        self,
        sqlite_path: pathlib.Path = ICD10CM_SQLITE_PATH,
        usearch_path: pathlib.Path = ICD10CM_USEARCH_PATH,
        vectors_path: pathlib.Path = ICD10CM_VECTORS_PATH,
        snomed_sqlite_path: pathlib.Path | None = SNOMED_SQLITE_PATH,
        embedder: object | None = None,
        reranker: object | None = None,
    ) -> None:
        self.sqlite_path = sqlite_path
        self.vectors = VectorStore(usearch_path, vectors_path)
        self.snomed_sqlite_path = snomed_sqlite_path
        self._embedder = embedder
        self._reranker = reranker
        self._local = threading.local()
        self._init_lock = threading.Lock()
        self._idx_to_code: dict[int, str] | None = None

    def _conn(self) -> sqlite3.Connection:
        conn: sqlite3.Connection | None = getattr(self._local, "conn", None)
        if conn is None:
            conn = open_readonly_sqlite(
                self.sqlite_path,
                not_found_label="ICD-10-CM SQLite database",
            )
            self._local.conn = conn
        return conn

    def warm_cache(self) -> None:
        """Eagerly load metadata and sequentially warm hot SQLite pages."""
        self._ensure_loaded()
        warm_sqlite_tables(self._conn(), "icd10cm_summary", "icd10cm_fts")

    def _snomed_conn(self) -> sqlite3.Connection | None:
        if self.snomed_sqlite_path is None or not self.snomed_sqlite_path.exists():
            return None
        conn: sqlite3.Connection | None = getattr(self._local, "snomed_conn", None)
        if conn is None:
            conn = open_readonly_sqlite(
                self.snomed_sqlite_path,
                not_found_label="SNOMED-CT SQLite database",
            )
            self._local.snomed_conn = conn
        return conn

    def _ensure_loaded(self) -> None:
        if self._idx_to_code is not None:
            return
        with self._init_lock:
            if self._idx_to_code is not None:
                return
            conn = self._conn()
            rows = conn.execute("""
                SELECT vec_idx, code
                FROM icd10cm_summary
                """).fetchall()
            self._idx_to_code = {int(r[0]): str(r[1]) for r in rows}
            self.vectors.load()

    def _get_embedder(self) -> object:
        if self._embedder is None:
            from knowledge_db.embeddings import create_embedder

            self._embedder = create_embedder()
        return self._embedder

    def _get_reranker(self) -> object:
        if self._reranker is None:
            from knowledge_db.embeddings import create_reranker

            self._reranker = create_reranker()
        return self._reranker

    def _resolve_chapter(self, conn: sqlite3.Connection, chapter: str | None) -> str | None:
        if not chapter:
            return None
        clean = normalize_whitespace(chapter)
        stripped_zero = clean.lstrip("0") or clean
        row = conn.execute(
            "SELECT chapter_num FROM chapters WHERE chapter_num = ? OR chapter_num = ?",
            (clean, stripped_zero),
        ).fetchone()
        if row is not None:
            return str(row[0])
        # Allow filtering by range token e.g. 'E00-E89'
        row = conn.execute(
            "SELECT chapter_num FROM chapters WHERE LOWER(desc) LIKE LOWER(?)",
            (f"%({clean})%",),
        ).fetchone()
        return str(row[0]) if row is not None else clean

    def _resolve_base_code(self, conn: sqlite3.Connection,
                           raw_code: str) -> tuple[str, dict[str, str] | None]:
        """Resolve a diag code or 7th-char billable code (with or without dot)."""
        for cand in _code_candidates(raw_code):
            row = conn.execute("SELECT code FROM diag WHERE code = ?", (cand,)).fetchone()
            if row is not None:
                return str(row[0]), None
            brow = conn.execute(
                """
                SELECT billable_code, base_code, seventh_char, seventh_char_desc
                FROM billable_codes
                WHERE billable_code = ?
                """,
                (cand,),
            ).fetchone()
            if brow is not None:
                return str(brow["base_code"]), {
                    "billable_code": str(brow["billable_code"]),
                    "seventh_char": str(brow["seventh_char"]),
                    "seventh_char_desc": str(brow["seventh_char_desc"]),
                }
        return normalize_whitespace(raw_code).upper(), None

    def stats(self) -> dict[str, Any]:
        conn = self._conn()
        rel_ver = conn.execute(
            "SELECT value FROM metadata WHERE key = 'release_version'").fetchone()
        chapters = conn.execute("SELECT COUNT(*) FROM chapters").fetchone()[0]
        sections = conn.execute("SELECT COUNT(*) FROM sections").fetchone()[0]
        total_diags = conn.execute("SELECT COUNT(*) FROM diag").fetchone()[0]
        placeholders = conn.execute(
            "SELECT COUNT(*) FROM diag WHERE is_placeholder = 1").fetchone()[0]
        indexed_nodes = conn.execute("SELECT COUNT(*) FROM icd10cm_summary").fetchone()[0]
        leaf_nodes = conn.execute(
            "SELECT COUNT(*) FROM icd10cm_summary WHERE is_leaf = 1").fetchone()[0]
        billable_codes = conn.execute("SELECT COUNT(*) FROM billable_codes").fetchone()[0]
        seven_chr_blocks = conn.execute(
            "SELECT COUNT(DISTINCT source_code) FROM seven_chr_def").fetchone()[0]
        index_entries = conn.execute("SELECT COUNT(*) FROM index_entries").fetchone()[0]
        drug_rows = conn.execute("SELECT COUNT(*) FROM drug_table").fetchone()[0]
        neoplasm_rows = conn.execute("SELECT COUNT(*) FROM neoplasm_table").fetchone()[0]
        conversion_rows = conn.execute("SELECT COUNT(*) FROM conversion_table").fetchone()[0]
        vectors = (self.vectors.size if self.vectors.index_path.exists() and
                   self.vectors.vectors_path.exists() else 0)
        return {
            "release_version": str(rel_ver[0]) if rel_ver else "2027",
            "chapters": int(chapters),
            "sections": int(sections),
            "total_diag_nodes": int(total_diags),
            "placeholder_nodes": int(placeholders),
            "indexed_nodes": int(indexed_nodes),
            "leaf_nodes": int(leaf_nodes),
            "billable_codes": int(billable_codes),
            "seven_chr_defs": int(seven_chr_blocks),
            "index_entries": int(index_entries),
            "drug_rows": int(drug_rows),
            "neoplasm_rows": int(neoplasm_rows),
            "conversion_rows": int(conversion_rows),
            "vectors": int(vectors),
        }

    def query(
        self,
        text: str,
        k: int = DEFAULT_TOP_K,
        chapter: str | None = None,
        section: str | None = None,
        billable_only: bool | None = None,
        has_7th_char: bool | None = None,
        rerank: bool = DEFAULT_RERANK,
        rerank_candidates: int = DEFAULT_RERANK_CANDIDATES,
    ) -> list[dict[str, Any]]:
        """Run bilingual hybrid retrieval over ICD-10-CM codes."""
        clean = normalize_whitespace(text)
        if not clean:
            return []
        k = max(1, min(int(k), MAX_TOP_K))
        self._ensure_loaded()
        assert self._idx_to_code is not None
        conn = self._conn()

        resolved_chapter = self._resolve_chapter(conn, chapter)

        sql_clauses: list[str] = []
        sql_params: list[object] = []
        fts_clauses: list[str] = []
        fts_params: list[object] = []

        if resolved_chapter is not None:
            sql_clauses.append("chapter_num = ?")
            sql_params.append(resolved_chapter)
            fts_clauses.append("chapter_num = ?")
            fts_params.append(resolved_chapter)
        if section:
            sec_clean = normalize_whitespace(section).upper()
            sql_clauses.append("UPPER(section_id) = ?")
            sql_params.append(sec_clean)
            fts_clauses.append("section_id = ?")
            fts_params.append(sec_clean)
        if billable_only is not None:
            flag = 1 if billable_only else 0
            sql_clauses.append("is_leaf = ?")
            sql_params.append(flag)
            fts_clauses.append("is_leaf = ?")
            fts_params.append(flag)
        if has_7th_char is not None:
            flag7 = 1 if has_7th_char else 0
            sql_clauses.append("has_7th_char = ?")
            sql_params.append(flag7)
            fts_clauses.append("has_7th_char = ?")
            fts_params.append(flag7)

        allowed_indices: np.ndarray | None = None
        allowed_set: set[int] | None = None
        if sql_clauses:
            where_sql = " AND ".join(sql_clauses)
            id_rows = conn.execute(
                f"SELECT vec_idx FROM icd10cm_summary WHERE {where_sql}",
                sql_params,
            ).fetchall()
            allowed_list = [int(r[0]) for r in id_rows]
            if not allowed_list:
                return []
            allowed_indices = np.asarray(allowed_list, dtype=np.int64)
            allowed_set = set(allowed_list)

        matched_billable_by_vec: dict[int, dict[str, str]] = {}

        def lexical_search_fn(limit: int) -> list[tuple[int, float]]:
            raw = run_fts_search(
                conn=conn,
                fts_table="icd10cm_fts",
                query=clean,
                limit=limit,
                extra_where=fts_clauses,
                extra_params=fts_params,
                bonus_expr="is_primary * 1.5",
                dedup=True,
            )
            if allowed_set is not None:
                raw = [item for item in raw if item[0] in allowed_set][:limit]
            return raw

        def exact_match_fn() -> set[int]:
            hits: set[int] = set()
            if _ICD_CODE_LIKE_RE.match(clean):
                for cand in _code_candidates(clean):
                    row = conn.execute(
                        "SELECT vec_idx FROM icd10cm_summary WHERE code = ?",
                        (cand,),
                    ).fetchone()
                    if row is not None:
                        hits.add(int(row[0]))
                    brow = conn.execute(
                        """
                        SELECT vec_idx, billable_code, seventh_char, seventh_char_desc
                        FROM billable_codes
                        WHERE billable_code = ?
                        """,
                        (cand,),
                    ).fetchone()
                    if brow is not None:
                        v_idx = int(brow["vec_idx"])
                        hits.add(v_idx)
                        if brow["seventh_char"]:
                            matched_billable_by_vec[v_idx] = {
                                "billable_code": str(brow["billable_code"]),
                                "seventh_char": str(brow["seventh_char"]),
                                "seventh_char_desc": str(brow["seventh_char_desc"]),
                            }
            desc_rows = conn.execute(
                "SELECT vec_idx FROM icd10cm_summary WHERE LOWER(desc) = LOWER(?) LIMIT 5",
                (clean,),
            ).fetchall()
            for r in desc_rows:
                hits.add(int(r[0]))
            if allowed_set is not None:
                hits &= allowed_set
            return hits

        def fetch_docs_fn(vec_indices: list[int] | tuple[int, ...]) -> dict[int, str]:
            if not vec_indices:
                return {}
            placeholders = ",".join("?" for _ in vec_indices)
            rows = conn.execute(
                f"""
                SELECT vec_idx, code, desc, chapter_desc, inclusion_terms_json, index_synonyms_json
                FROM icd10cm_summary
                WHERE vec_idx IN ({placeholders})
                """,
                list(vec_indices),
            ).fetchall()
            docs: dict[int, str] = {}
            for r in rows:
                parts = [f"{r['code']} {r['desc']}", f"Chapter: {r['chapter_desc']}"]
                incs = json.loads(r["inclusion_terms_json"])
                if incs:
                    parts.append("Includes: " + "; ".join(incs[:6]))
                syns = json.loads(r["index_synonyms_json"])
                if syns:
                    parts.append("Index Terms: " + "; ".join(syns[:8]))
                docs[int(r["vec_idx"])] = "\n".join(parts)
            return docs

        ranked = run_hybrid_retrieval(
            query=clean,
            k=k,
            rerank=rerank,
            rerank_candidates=rerank_candidates,
            query_instruction=ICD10CM_QUERY_INSTRUCTION,
            rerank_instruction=ICD10CM_RERANK_INSTRUCTION,
            embedder=self._get_embedder(),
            reranker=self._get_reranker() if rerank else None,
            vector_store=self.vectors,
            idx_to_code=self._idx_to_code,
            allowed_indices=allowed_indices,
            lexical_search_fn=lexical_search_fn,
            exact_match_fn=exact_match_fn,
            fetch_docs_fn=fetch_docs_fn,
            prior_by_idx=None,
            allowed_set=allowed_set,
        )
        if not ranked:
            return []

        placeholders = ",".join("?" for _ in ranked)
        rows = conn.execute(
            f"""
            SELECT vec_idx, code, desc, chapter_num, chapter_desc, section_id, section_desc,
                   parent_code, is_leaf, is_billable_direct, has_7th_char, depth,
                   ancestors_json, inclusion_terms_json, seven_chr_json
            FROM icd10cm_summary
            WHERE vec_idx IN ({placeholders})
            """,
            [h.vec_idx for h in ranked],
        ).fetchall()
        row_by_idx = {int(r["vec_idx"]): r for r in rows}

        output: list[dict[str, Any]] = []
        for hit in ranked:
            row = row_by_idx.get(hit.vec_idx)
            if row is None:
                continue
            item: dict[str, Any] = {
                "code": row["code"],
                "desc": row["desc"],
                "chapter_num": row["chapter_num"],
                "chapter_desc": row["chapter_desc"],
                "section_id": row["section_id"],
                "section_desc": row["section_desc"],
                "parent_code": row["parent_code"] or None,
                "is_leaf": bool(row["is_leaf"]),
                "is_billable_direct": bool(row["is_billable_direct"]),
                "has_7th_char": bool(row["has_7th_char"]),
                "ancestors": json.loads(row["ancestors_json"]),
                "inclusion_terms": json.loads(row["inclusion_terms_json"]),
                "seven_chr_extensions": json.loads(row["seven_chr_json"]),
                "score": round(float(hit.final_score), 6),
                "scores": {
                    "dense":
                        round(hit.dense_score, 6) if hit.dense_score is not None else None,
                    "lexical":
                        round(hit.lexical_score, 6) if hit.lexical_score is not None else None,
                    "rrf":
                        round(hit.rrf_score, 6),
                    "rerank":
                        round(hit.rerank_score, 6) if hit.rerank_score is not None else None,
                    "exact_match":
                        hit.exact_match,
                },
            }
            if hit.vec_idx in matched_billable_by_vec:
                item["matched_billable"] = matched_billable_by_vec[hit.vec_idx]
            output.append(item)
        return output

    def get_code(self, raw_code: str) -> dict[str, Any] | None:
        """Inspect full ICD-10-CM tabular metadata, notes, 7th-char expansions, and crosswalks."""
        conn = self._conn()
        base_code, matched_7th = self._resolve_base_code(conn, raw_code)
        row = conn.execute("SELECT * FROM diag WHERE code = ?", (base_code,)).fetchone()
        if row is None:
            return None

        children = [{
            "code": str(r["code"]),
            "desc": str(r["desc"]),
            "is_leaf": bool(r["is_leaf"]),
            "is_placeholder": bool(r["is_placeholder"]),
            "has_7th_char": bool(r["has_7th_char"]),
        } for r in conn.execute(
            """
                SELECT code, desc, is_leaf, is_placeholder, has_7th_char
                FROM diag
                WHERE parent_code = ?
                ORDER BY code
                """,
            (base_code,),
        ).fetchall()]

        billable_list = [{
            "billable_code": str(r["billable_code"]),
            "seventh_char": str(r["seventh_char"]),
            "seventh_char_desc": str(r["seventh_char_desc"]),
            "full_desc": str(r["full_desc"]),
        } for r in conn.execute(
            """
                SELECT billable_code, seventh_char, seventh_char_desc, full_desc
                FROM billable_codes
                WHERE base_code = ?
                ORDER BY billable_code
                LIMIT 30
                """,
            (base_code,),
        ).fetchall()]

        idx_entries = [{
            "source": str(r["source"]),
            "term_path": str(r["term_path"]),
            "code": str(r["code"]),
            "manif": str(r["manif"]),
        } for r in conn.execute(
            """
                SELECT source, term_path, code, manif
                FROM index_entries
                WHERE base_code = ?
                LIMIT 50
                """,
            (base_code,),
        ).fetchall()]

        visual_impairment: list[dict[str, str]] = []
        if base_code == "H54":
            visual_impairment = [{
                "category": str(r["category"]),
                "range_heading": str(r["range_heading"]),
                "max_acuity": str(r["max_acuity"]),
                "min_acuity": str(r["min_acuity"]),
            } for r in conn.execute(
                "SELECT category, range_heading, max_acuity, min_acuity FROM visual_impairment").
                                 fetchall()]

        lookup_target = matched_7th["billable_code"] if matched_7th else base_code
        conversion = self.lookup_conversion(lookup_target)

        snomed_maps: list[dict[str, Any]] = []
        sconn = self._snomed_conn()
        if sconn is not None:
            map_targets = list(dict.fromkeys([lookup_target, base_code]))
            placeholders = ",".join("?" for _ in map_targets)
            srows = sconn.execute(
                f"""
                SELECT DISTINCT cs.concept_id, cs.preferred_term, cs.fsn, cs.semantic_tag,
                       em.mapTarget, em.mapRule, em.mapAdvice
                FROM extended_map em
                JOIN concept_summary cs ON cs.concept_id = em.referencedComponentId
                WHERE em.active = 1 AND em.mapTarget IN ({placeholders})
                ORDER BY em.mapGroup, em.mapPriority, cs.concept_id
                LIMIT 25
                """,
                map_targets,
            ).fetchall()
            snomed_maps = [{
                "concept_id": str(r["concept_id"]),
                "preferred_term": str(r["preferred_term"]),
                "fsn": str(r["fsn"]),
                "semantic_tag": str(r["semantic_tag"]),
                "map_target": str(r["mapTarget"]),
                "map_rule": str(r["mapRule"]),
                "map_advice": str(r["mapAdvice"]),
            } for r in srows]

        result: dict[str, Any] = {
            "code": str(row["code"]),
            "requested_code": normalize_whitespace(raw_code).upper(),
            "desc": str(row["desc"]),
            "chapter_num": str(row["chapter_num"]),
            "chapter_desc": str(row["chapter_desc"]),
            "section_id": str(row["section_id"]),
            "section_desc": str(row["section_desc"]),
            "parent_code": str(row["parent_code"]) or None,
            "depth": int(row["depth"]),
            "is_leaf": bool(row["is_leaf"]),
            "is_placeholder": bool(row["is_placeholder"]),
            "is_billable_direct": bool(row["is_billable_direct"]),
            "has_7th_char": bool(row["has_7th_char"]),
            "seven_chr_source": str(row["seven_chr_source"]) or None,
            "seven_chr_extensions": json.loads(row["seven_chr_json"]),
            "billable_codes": billable_list,
            "ancestors": json.loads(row["ancestors_json"]),
            "children": children,
            "notes": json.loads(row["notes_json"]),
            "index_entries": idx_entries,
            "conversion": conversion,
            "snomed_mappings": snomed_maps,
        }
        if matched_7th is not None:
            result["matched_billable"] = matched_7th
        if visual_impairment:
            result["visual_impairment"] = visual_impairment
        return result

    def get_hierarchy(
        self,
        raw_code: str,
        direction: str = "both",
        max_depth: int = 3,
        limit: int = 50,
    ) -> dict[str, Any] | None:
        """Traverse ancestor and descendant subtrees in the ICD-10-CM tabular hierarchy."""
        conn = self._conn()
        base_code, matched_7th = self._resolve_base_code(conn, raw_code)
        row = conn.execute(
            """
            SELECT code, desc, chapter_num, chapter_desc, section_id, section_desc, ancestors_json
            FROM diag
            WHERE code = ?
            """,
            (base_code,),
        ).fetchone()
        if row is None:
            return None

        ancestors: list[dict[str, Any]] = []
        if direction in ("ancestors", "both"):
            ancestors = json.loads(row["ancestors_json"])

        descendants: list[dict[str, Any]] = []
        if direction in ("descendants", "both"):
            queue = collections.deque([(base_code, 0)])
            seen = {base_code}
            while queue and len(descendants) < limit:
                cur_code, depth = queue.popleft()
                if depth >= max_depth:
                    continue
                kids = conn.execute(
                    """
                    SELECT code, desc, is_leaf, is_placeholder, has_7th_char
                    FROM diag
                    WHERE parent_code = ?
                    ORDER BY code
                    """,
                    (cur_code,),
                ).fetchall()
                for kr in kids:
                    kcode = str(kr["code"])
                    if kcode in seen:
                        continue
                    seen.add(kcode)
                    descendants.append({
                        "code": kcode,
                        "desc": str(kr["desc"]),
                        "depth": depth + 1,
                        "is_leaf": bool(kr["is_leaf"]),
                        "is_placeholder": bool(kr["is_placeholder"]),
                        "has_7th_char": bool(kr["has_7th_char"]),
                    })
                    if len(descendants) >= limit:
                        break
                    queue.append((kcode, depth + 1))

        out: dict[str, Any] = {
            "code": str(row["code"]),
            "desc": str(row["desc"]),
            "chapter_num": str(row["chapter_num"]),
            "chapter_desc": str(row["chapter_desc"]),
            "section_id": str(row["section_id"]),
            "section_desc": str(row["section_desc"]),
            "ancestors": ancestors,
            "descendants": descendants,
        }
        if matched_7th is not None:
            out["matched_billable"] = matched_7th
        return out

    def lookup_conversion(self, raw_code: str) -> dict[str, Any]:
        """Forward and reverse lookup in the FY 2027 ICD-10-CM Conversion Table."""
        conn = self._conn()
        candidates = _code_candidates(raw_code)
        if not candidates:
            return {"code": raw_code, "as_current": [], "as_previous": []}
        dotted = next((c for c in candidates if "." in c), candidates[0])

        placeholders = ",".join("?" for _ in candidates)
        curr_rows = conn.execute(
            f"""
            SELECT current_code, raw_current_code, effective_date, previous_codes, anomaly_note
            FROM conversion_table
            WHERE UPPER(current_code) IN ({placeholders})
            ORDER BY effective_date, current_code
            """,
            candidates,
        ).fetchall()
        as_current = [{
            "current_code": str(r["current_code"]),
            "effective_date": str(r["effective_date"]),
            "previous_codes": str(r["previous_codes"]),
            "anomaly_note": str(r["anomaly_note"]) or None,
        } for r in curr_rows]

        # Match as_previous using LIKE prefilter + exact regex token check
        prev_like_clauses = " OR ".join("UPPER(previous_codes) LIKE ?" for _ in candidates)
        prev_params = [f"%{c}%" for c in candidates]
        prev_candidates = conn.execute(
            f"""
            SELECT current_code, effective_date, previous_codes, anomaly_note
            FROM conversion_table
            WHERE {prev_like_clauses}
            ORDER BY effective_date, current_code
            """,
            prev_params,
        ).fetchall()
        cand_set = set(candidates)
        as_previous = []
        for r in prev_candidates:
            tokens = set(_CODE_TOKEN_RE.findall(str(r["previous_codes"]).upper()))
            if tokens & cand_set:
                as_previous.append({
                    "current_code": str(r["current_code"]),
                    "effective_date": str(r["effective_date"]),
                    "previous_codes": str(r["previous_codes"]),
                    "anomaly_note": str(r["anomaly_note"]) or None,
                })

        return {
            "code": dotted,
            "as_current": as_current,
            "as_previous": as_previous,
        }

    def search_drugs(self, query_text: str, limit: int = 25) -> list[dict[str, Any]]:
        """Search the Table of Drugs and Chemicals by substance name or T-code."""
        clean = normalize_whitespace(query_text)
        if not clean:
            return []
        limit = max(1, min(int(limit), 100))
        conn = self._conn()
        like = f"%{clean}%"
        rows = conn.execute(
            """
            SELECT letter, substance, term_path, nemod,
                   poisoning_accidental, poisoning_self_harm, poisoning_assault,
                   poisoning_undetermined, adverse_effect, underdosing, see, see_also
            FROM drug_table
            WHERE substance LIKE ? COLLATE NOCASE
               OR term_path LIKE ? COLLATE NOCASE
               OR poisoning_accidental = UPPER(?)
               OR poisoning_self_harm = UPPER(?)
               OR poisoning_assault = UPPER(?)
               OR poisoning_undetermined = UPPER(?)
               OR adverse_effect = UPPER(?)
               OR underdosing = UPPER(?)
            ORDER BY CASE WHEN LOWER(substance) = LOWER(?) THEN 0 ELSE 1 END, id
            LIMIT ?
            """,
            (like, like, clean, clean, clean, clean, clean, clean, clean, limit),
        ).fetchall()
        return [{
            "letter": str(r["letter"]),
            "substance": str(r["substance"]),
            "term_path": str(r["term_path"]),
            "nemod": str(r["nemod"]),
            "poisoning_accidental": str(r["poisoning_accidental"]),
            "poisoning_self_harm": str(r["poisoning_self_harm"]),
            "poisoning_assault": str(r["poisoning_assault"]),
            "poisoning_undetermined": str(r["poisoning_undetermined"]),
            "adverse_effect": str(r["adverse_effect"]),
            "underdosing": str(r["underdosing"]),
            "see": str(r["see"]),
            "see_also": str(r["see_also"]),
        } for r in rows]

    def search_neoplasms(self, query_text: str, limit: int = 25) -> list[dict[str, Any]]:
        """Search the Table of Neoplasms by anatomical site or C/D code."""
        clean = normalize_whitespace(query_text)
        if not clean:
            return []
        limit = max(1, min(int(limit), 100))
        conn = self._conn()
        like = f"%{clean}%"
        rows = conn.execute(
            """
            SELECT term_path, nemod, malignant_primary, malignant_secondary,
                   ca_in_situ, benign, uncertain_behavior, unspecified_behavior,
                   see, see_also
            FROM neoplasm_table
            WHERE term_path LIKE ? COLLATE NOCASE
               OR malignant_primary LIKE ? COLLATE NOCASE
               OR malignant_secondary LIKE ? COLLATE NOCASE
               OR ca_in_situ LIKE ? COLLATE NOCASE
               OR benign LIKE ? COLLATE NOCASE
               OR uncertain_behavior LIKE ? COLLATE NOCASE
               OR unspecified_behavior LIKE ? COLLATE NOCASE
            ORDER BY CASE WHEN LOWER(term_path) = LOWER(?) THEN 0 ELSE 1 END, id
            LIMIT ?
            """,
            (like, like, like, like, like, like, like, clean, limit),
        ).fetchall()
        return [{
            "term_path": str(r["term_path"]),
            "nemod": str(r["nemod"]),
            "malignant_primary": str(r["malignant_primary"]),
            "malignant_secondary": str(r["malignant_secondary"]),
            "ca_in_situ": str(r["ca_in_situ"]),
            "benign": str(r["benign"]),
            "uncertain_behavior": str(r["uncertain_behavior"]),
            "unspecified_behavior": str(r["unspecified_behavior"]),
            "see": str(r["see"]),
            "see_also": str(r["see_also"]),
        } for r in rows]
