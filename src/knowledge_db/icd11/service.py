"""ICD-11 MMS hybrid search, code/URI inspection, hierarchy traversal, and postcoordination."""

from __future__ import annotations

import collections
import json
import pathlib
import re
import sqlite3
import threading
from typing import Any, Sequence

import numpy as np

from knowledge_db.config import (
    DEFAULT_RERANK,
    DEFAULT_RERANK_CANDIDATES,
    DEFAULT_TOP_K,
    ICD11_QUERY_INSTRUCTION,
    ICD11_RERANK_INSTRUCTION,
    ICD11_SQLITE_PATH,
    ICD11_USEARCH_PATH,
    ICD11_VECTORS_PATH,
    MAX_TOP_K,
)
from knowledge_db.hybrid import (
    VectorStore,
    open_readonly_sqlite,
    run_fts_search,
    run_hybrid_retrieval,
    warm_sqlite_tables,
)
from knowledge_db.icd11.postcoordination import (
    code_candidates,
    parse_postcoordination_expression,
)
from knowledge_db.text_utils import expand_query_variants, normalize_whitespace

_ICD11_CODE_LIKE_RE = re.compile(
    r"^[0-9A-HJ-NP-TV-Z][0-9A-HJ-NP-Z]{3}(?:\.[0-9A-HJ-NP-Z]{1,2}|[0-9A-HJ-NP-Z]{1,2})?$")


def _extract_uri_tail(raw: str) -> str:
    clean = normalize_whitespace(raw)
    if "/icd/entity/" in clean:
        return clean.split("/icd/entity/", 1)[1].lstrip("/")
    m = re.search(r"/icd/release/11/(?:[^/]+/)?mms/(.+)$", clean)
    if m:
        return m.group(1).lstrip("/")
    return clean.lstrip("/")


class Icd11Service:
    """Thread-safe service for ICD-11 MMS semantic + lexical + hierarchy retrieval."""

    def __init__(
        self,
        sqlite_path: pathlib.Path = ICD11_SQLITE_PATH,
        usearch_path: pathlib.Path = ICD11_USEARCH_PATH,
        vectors_path: pathlib.Path = ICD11_VECTORS_PATH,
        embedder: object | None = None,
        reranker: object | None = None,
    ) -> None:
        self.sqlite_path = sqlite_path
        self.vectors = VectorStore(usearch_path, vectors_path)
        self._embedder = embedder
        self._reranker = reranker
        self._local = threading.local()
        self._init_lock = threading.Lock()
        self._idx_to_code: dict[int, str] | None = None
        self._prior_by_idx: dict[int, float] | None = None

    def _conn(self) -> sqlite3.Connection:
        conn: sqlite3.Connection | None = getattr(self._local, "conn", None)
        if conn is None:
            conn = open_readonly_sqlite(
                self.sqlite_path,
                not_found_label="ICD-11 SQLite database",
            )
            self._local.conn = conn
        return conn

    def warm_cache(self) -> None:
        """Eagerly load metadata and sequentially warm hot SQLite pages."""
        self._ensure_loaded()
        warm_sqlite_tables(self._conn(), "icd11_summary", "icd11_fts")

    def _ensure_loaded(self) -> None:
        if self._idx_to_code is not None and self._prior_by_idx is not None:
            return
        with self._init_lock:
            if self._idx_to_code is not None and self._prior_by_idx is not None:
                return
            conn = self._conn()
            rows = conn.execute("""
                SELECT vec_idx, code, is_residual, is_extension, primary_tabulation
                FROM icd11_summary
                """).fetchall()
            idx_to_code: dict[int, str] = {}
            prior_by_idx: dict[int, float] = {}
            for r in rows:
                vidx = int(r[0])
                idx_to_code[vidx] = str(r[1])
                # Mild domain prior favoring core clinical primary-tabulation non-residual
                # concepts over residuals (.Y/.Z) and Chapter X extension codes on ties.
                prior_by_idx[vidx] = ((0.45 if int(r[2]) == 0 else 0.0) +
                                      (0.35 if int(r[3]) == 0 else 0.0) +
                                      (0.20 if int(r[4]) == 1 else 0.0))
            self._idx_to_code = idx_to_code
            self._prior_by_idx = prior_by_idx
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
        clean = normalize_whitespace(chapter).upper()
        padded = f"0{clean}" if len(clean) == 1 and clean.isdigit() else clean
        row = conn.execute(
            "SELECT chapter_no FROM chapters WHERE UPPER(chapter_no) = ? OR UPPER(chapter_no) = ?",
            (clean, padded),
        ).fetchone()
        if row is not None:
            return str(row[0])
        row = conn.execute(
            "SELECT chapter_no FROM chapters WHERE LOWER(title_en) LIKE LOWER(?) OR title_zh_tw LIKE ?",
            (f"%{chapter}%", f"%{chapter}%"),
        ).fetchone()
        return str(row[0]) if row is not None else clean

    def stats(self) -> dict[str, Any]:
        conn = self._conn()
        meta = {
            str(r[0]): str(r[1]) for r in conn.execute("SELECT key, value FROM metadata").fetchall()
        }
        chapters = conn.execute("SELECT COUNT(*) FROM chapters").fetchone()[0]
        total_nodes = conn.execute("SELECT COUNT(*) FROM icd11_nodes").fetchone()[0]
        blocks = conn.execute(
            "SELECT COUNT(*) FROM icd11_nodes WHERE class_kind = 'block'").fetchone()[0]
        categories = conn.execute(
            "SELECT COUNT(*) FROM icd11_nodes WHERE class_kind = 'category'").fetchone()[0]
        indexed_nodes = conn.execute("SELECT COUNT(*) FROM icd11_summary").fetchone()[0]
        residuals = conn.execute(
            "SELECT COUNT(*) FROM icd11_summary WHERE is_residual = 1").fetchone()[0]
        extensions = conn.execute(
            "SELECT COUNT(*) FROM icd11_summary WHERE is_extension = 1").fetchone()[0]
        primary_tabs = conn.execute(
            "SELECT COUNT(*) FROM icd11_summary WHERE primary_tabulation = 1").fetchone()[0]
        vectors = (self.vectors.size if self.vectors.index_path.exists() and
                   self.vectors.vectors_path.exists() else 0)
        return {
            "release_label": meta.get("release_label", ""),
            "api_release_id": meta.get("api_release_id", ""),
            "chapters": int(chapters),
            "total_nodes": int(total_nodes),
            "blocks": int(blocks),
            "categories": int(categories),
            "indexed_nodes": int(indexed_nodes),
            "residual_codes": int(residuals),
            "extension_codes": int(extensions),
            "primary_tabulation_codes": int(primary_tabs),
            "enriched_nodes": int(meta.get("enriched_nodes", 0)),
            "vectors": int(vectors),
        }

    def list_chapters(self) -> list[dict[str, Any]]:
        conn = self._conn()
        rows = conn.execute("""
            SELECT chapter_no, foundation_uri, linearization_uri,
                   title_en, title_zh_tw, definition_en, definition_zh_tw,
                   total_rows, block_count, category_count, residual_count
            FROM chapters
            ORDER BY CASE
                WHEN chapter_no GLOB '[0-9][0-9]' THEN CAST(chapter_no AS INTEGER)
                WHEN chapter_no = 'V' THEN 98
                WHEN chapter_no = 'X' THEN 99
                ELSE 100
            END
            """).fetchall()
        return [{
            "chapter_no": str(r["chapter_no"]),
            "foundation_uri": str(r["foundation_uri"]),
            "linearization_uri": str(r["linearization_uri"]),
            "title_en": str(r["title_en"]),
            "title_zh_tw": str(r["title_zh_tw"]),
            "definition_en": str(r["definition_en"]),
            "definition_zh_tw": str(r["definition_zh_tw"]),
            "total_rows": int(r["total_rows"]),
            "block_count": int(r["block_count"]),
            "category_count": int(r["category_count"]),
            "residual_count": int(r["residual_count"]),
        } for r in rows]

    def _build_node_payload(self, conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
        row_id = int(row["row_id"])
        children = [{
            "row_id": int(c["row_id"]),
            "code": str(c["code"]),
            "block_id": str(c["block_id"]),
            "class_kind": str(c["class_kind"]),
            "title_en": str(c["title_en"]),
            "title_zh_tw": str(c["title_zh_tw"]),
            "is_residual": bool(c["is_residual"]),
            "is_leaf": bool(c["is_leaf"]),
            "linearization_uri": str(c["linearization_uri"]),
        } for c in conn.execute(
            """
                SELECT row_id, code, block_id, class_kind, title_en, title_zh_tw,
                       is_residual, is_leaf, linearization_uri
                FROM icd11_nodes
                WHERE parent_row_id = ?
                ORDER BY row_id
                """,
            (row_id,),
        ).fetchall()]
        prim = row["primary_tabulation"]
        return {
            "row_id":
                row_id,
            "code":
                str(row["code"]),
            "block_id":
                str(row["block_id"]),
            "class_kind":
                str(row["class_kind"]),
            "chapter_no":
                str(row["chapter_no"]),
            "depth_in_kind":
                int(row["depth_in_kind"]),
            "tree_depth":
                int(row["tree_depth"]),
            "is_residual":
                bool(row["is_residual"]),
            "is_leaf":
                bool(row["is_leaf"]),
            "is_extension":
                bool(row["is_extension"]),
            "primary_tabulation":
                None if prim is None else bool(prim),
            "no_of_non_residual_children":
                int(row["no_of_non_residual_children"]),
            "groupings": [
                g for g in (
                    str(row["grouping1"]),
                    str(row["grouping2"]),
                    str(row["grouping3"]),
                    str(row["grouping4"]),
                    str(row["grouping5"]),
                ) if g
            ],
            "title_en":
                str(row["title_en"]),
            "title_zh_tw":
                str(row["title_zh_tw"]),
            "fully_specified_name_en":
                str(row["fsn_en"]),
            "fully_specified_name_zh_tw":
                str(row["fsn_zh_tw"]),
            "definition_en":
                str(row["definition_en"]),
            "definition_zh_tw":
                str(row["definition_zh_tw"]),
            "long_definition_en":
                str(row["long_definition_en"]),
            "long_definition_zh_tw":
                str(row["long_definition_zh_tw"]),
            "coding_note_en":
                str(row["coding_note_en"]),
            "coding_note_zh_tw":
                str(row["coding_note_zh_tw"]),
            "inclusions":
                json.loads(row["inclusions_json"] or "{}"),
            "exclusions":
                json.loads(row["exclusions_json"] or "{}"),
            "index_terms":
                json.loads(row["index_terms_json"] or "{}"),
            "postcoordination_scales":
                json.loads(row["postcoordination_json"] or "[]"),
            "foundation_child_elsewhere":
                json.loads(row["foundation_child_elsewhere_json"] or "[]"),
            "ancestors":
                json.loads(row["ancestors_json"] or "[]"),
            "children":
                children,
            "foundation_uri":
                str(row["foundation_uri"]),
            "linearization_uri":
                str(row["linearization_uri"]),
            "browser_url":
                str(row["browser_url"]),
        }

    def _find_node_row(self, conn: sqlite3.Connection, identifier: str) -> sqlite3.Row | None:
        clean = normalize_whitespace(identifier)
        if not clean:
            return None

        for cand in code_candidates(clean):
            row = conn.execute(
                "SELECT * FROM icd11_nodes WHERE code = ? LIMIT 1",
                (cand,),
            ).fetchone()
            if row is not None:
                return row

        tail = _extract_uri_tail(clean)
        norm_uri = clean.replace("https://", "http://")
        return conn.execute(
            """
            SELECT * FROM icd11_nodes
            WHERE entity_tail = ?
               OR linearization_uri = ?
               OR foundation_uri = ?
               OR foundation_uri = ?
            LIMIT 1
            """,
            (tail, norm_uri, norm_uri, f"http://id.who.int/icd/entity/{tail}"),
        ).fetchone()

    def get_code(self, code_or_expr: str) -> dict[str, Any] | None:
        """Inspect an ICD-11 code, entity tail/URI, or postcoordination expression."""
        conn = self._conn()
        clean = normalize_whitespace(code_or_expr)
        if "&" in clean or ("/" in clean and not clean.startswith("http") and not clean.endswith(
            ("/other", "/unspecified"))):
            parsed = parse_postcoordination_expression(conn, clean)
            if not parsed["valid"] and parsed["cluster_count"] == 1:
                return None
            return parsed

        row = self._find_node_row(conn, clean)
        if row is None:
            return None
        return self._build_node_payload(conn, row)

    def get_entity(self, entity_id_or_uri: str) -> dict[str, Any] | None:
        """Look up any ICD-11 node (chapter, block, or category) by entity ID or URI."""
        conn = self._conn()
        row = self._find_node_row(conn, entity_id_or_uri)
        if row is None:
            return None
        return self._build_node_payload(conn, row)

    def parse_postcoordination(self, expression: str) -> dict[str, Any]:
        """Parse and validate a postcoordination code expression offline."""
        return parse_postcoordination_expression(self._conn(), expression)

    def get_hierarchy(
        self,
        code_or_id: str,
        direction: str = "both",
        max_depth: int = 3,
        limit: int = 50,
    ) -> dict[str, Any] | None:
        """Return BFS ancestors and/or descendants for an ICD-11 code or entity ID."""
        conn = self._conn()
        target_row = self._find_node_row(conn, code_or_id)
        if target_row is None:
            return None
        target_id = int(target_row["row_id"])
        result: dict[str, Any] = {
            "row_id": target_id,
            "code": str(target_row["code"]),
            "class_kind": str(target_row["class_kind"]),
            "title_en": str(target_row["title_en"]),
            "title_zh_tw": str(target_row["title_zh_tw"]),
            "linearization_uri": str(target_row["linearization_uri"]),
        }

        if direction in ("ancestors", "both"):
            ancestors: list[dict[str, Any]] = []
            cur_pid = target_row["parent_row_id"]
            depth = 1
            while cur_pid is not None and depth <= max_depth:
                p = conn.execute(
                    """
                    SELECT row_id, parent_row_id, code, block_id, class_kind,
                           title_en, title_zh_tw, linearization_uri
                    FROM icd11_nodes
                    WHERE row_id = ?
                    """,
                    (int(cur_pid),),
                ).fetchone()
                if p is None:
                    break
                ancestors.append({
                    "row_id": int(p["row_id"]),
                    "code": str(p["code"]),
                    "block_id": str(p["block_id"]),
                    "class_kind": str(p["class_kind"]),
                    "title_en": str(p["title_en"]),
                    "title_zh_tw": str(p["title_zh_tw"]),
                    "linearization_uri": str(p["linearization_uri"]),
                    "depth": depth,
                })
                cur_pid = p["parent_row_id"]
                depth += 1
            result["ancestors"] = ancestors

        if direction in ("descendants", "both"):
            descendants: list[dict[str, Any]] = []
            visited = {target_id}
            queue = collections.deque([(target_id, 0)])
            while queue and len(descendants) < limit:
                node_id, depth = queue.popleft()
                if depth >= max_depth:
                    continue
                for child in conn.execute(
                        """
                    SELECT row_id, code, block_id, class_kind, is_residual, is_leaf,
                           title_en, title_zh_tw, linearization_uri
                    FROM icd11_nodes
                    WHERE parent_row_id = ?
                    ORDER BY row_id
                    """,
                    (node_id,),
                ):
                    cid = int(child["row_id"])
                    if cid in visited:
                        continue
                    visited.add(cid)
                    descendants.append({
                        "row_id": cid,
                        "code": str(child["code"]),
                        "block_id": str(child["block_id"]),
                        "class_kind": str(child["class_kind"]),
                        "is_residual": bool(child["is_residual"]),
                        "is_leaf": bool(child["is_leaf"]),
                        "title_en": str(child["title_en"]),
                        "title_zh_tw": str(child["title_zh_tw"]),
                        "linearization_uri": str(child["linearization_uri"]),
                        "depth": depth + 1,
                    })
                    if len(descendants) >= limit:
                        break
                    queue.append((cid, depth + 1))
            result["descendants"] = descendants

        return result

    def query(
        self,
        text: str,
        k: int = DEFAULT_TOP_K,
        *,
        chapter: str | None = None,
        primary_tabulation: bool | None = None,
        is_residual: bool | None = None,
        is_extension: bool | None = None,
        is_leaf: bool | None = None,
        exclude_residuals: bool = False,
        exclude_extension: bool = False,
        rerank: bool = DEFAULT_RERANK,
        rerank_candidates: int = DEFAULT_RERANK_CANDIDATES,
    ) -> list[dict[str, Any]]:
        """Hybrid vector + FTS5 + domain-prior retrieval over ICD-11 MMS categories."""
        clean = normalize_whitespace(text)
        if not clean:
            return []

        self._ensure_loaded()
        assert self._idx_to_code is not None and self._prior_by_idx is not None
        k = max(1, min(int(k), MAX_TOP_K))
        conn = self._conn()
        resolved_chapter = self._resolve_chapter(conn, chapter)

        sql_clauses: list[str] = []
        sql_params: list[Any] = []
        if resolved_chapter is not None:
            sql_clauses.append("chapter_no = ?")
            sql_params.append(resolved_chapter)
        if primary_tabulation is not None:
            sql_clauses.append("primary_tabulation = ?")
            sql_params.append(1 if primary_tabulation else 0)
        if is_residual is not None:
            sql_clauses.append("is_residual = ?")
            sql_params.append(1 if is_residual else 0)
        elif exclude_residuals:
            sql_clauses.append("is_residual = 0")
        if is_extension is not None:
            sql_clauses.append("is_extension = ?")
            sql_params.append(1 if is_extension else 0)
        elif exclude_extension:
            sql_clauses.append("is_extension = 0")
        if is_leaf is not None:
            sql_clauses.append("is_leaf = ?")
            sql_params.append(1 if is_leaf else 0)

        allowed_indices: np.ndarray | None = None
        allowed_set: set[int] | None = None
        if sql_clauses:
            where_sql = " AND ".join(sql_clauses)
            id_rows = conn.execute(
                f"SELECT vec_idx FROM icd11_summary WHERE {where_sql}",
                sql_params,
            ).fetchall()
            allowed_list = [int(r[0]) for r in id_rows]
            if not allowed_list:
                return []
            allowed_indices = np.asarray(allowed_list, dtype=np.int64)
            allowed_set = set(allowed_list)

        def lexical_search_fn(limit: int) -> list[tuple[int, float]]:
            raw = run_fts_search(
                conn=conn,
                fts_table="icd11_fts",
                query=clean,
                limit=limit,
                extra_where=sql_clauses,
                extra_params=sql_params,
            )
            if allowed_set is not None:
                raw = [item for item in raw if item[0] in allowed_set][:limit]
            return raw

        def exact_match_fn() -> set[int]:
            hits: set[int] = set()
            upper_q = clean.upper()
            if (_ICD11_CODE_LIKE_RE.match(upper_q) or "id.who.int/icd/" in clean or
                    clean.isdigit()):
                for cand in code_candidates(clean):
                    erow = conn.execute(
                        "SELECT vec_idx FROM icd11_summary WHERE code = ?",
                        (cand,),
                    ).fetchone()
                    if erow is not None:
                        hits.add(int(erow[0]))
                if "id.who.int/icd/" in clean or clean.isdigit():
                    tail = _extract_uri_tail(clean)
                    for erow in conn.execute(
                            """
                        SELECT vec_idx FROM icd11_summary
                        WHERE entity_tail = ? OR foundation_uri = ?
                        """,
                        (tail, f"http://id.who.int/icd/entity/{tail}"),
                    ).fetchall():
                        hits.add(int(erow[0]))
            for variant in expand_query_variants(clean):
                for erow in conn.execute(
                        """
                    SELECT vec_idx FROM icd11_summary
                    WHERE LOWER(title_en) = LOWER(?) OR title_zh_tw = ?
                    LIMIT 5
                    """,
                    (variant, variant),
                ).fetchall():
                    hits.add(int(erow[0]))
            if allowed_set is not None:
                hits &= allowed_set
            return hits

        def fetch_docs_fn(vec_indices: Sequence[int]) -> dict[int, str]:
            if not vec_indices:
                return {}
            placeholders = ",".join("?" for _ in vec_indices)
            rows = conn.execute(
                f"""
                SELECT vec_idx, code, title_en, title_zh_tw, fsn_en, definition_en,
                       inclusions_json, index_terms_json
                FROM icd11_summary
                WHERE vec_idx IN ({placeholders})
                """,
                list(vec_indices),
            ).fetchall()
            docs: dict[int, str] = {}
            for r in rows:
                inc = json.loads(r["inclusions_json"] or "{}")
                idx_terms = json.loads(r["index_terms_json"] or "{}")
                inc_str = ", ".join((inc.get("en", []) + inc.get("zh_tw", []))[:6])
                idx_str = ", ".join((idx_terms.get("en", []) + idx_terms.get("zh_tw", []))[:8])
                parts = [f"{r['code']} {r['title_en']}"]
                if r["title_zh_tw"]:
                    parts.append(str(r["title_zh_tw"]))
                if r["fsn_en"] and r["fsn_en"] != r["title_en"]:
                    parts.append(f"FSN: {r['fsn_en']}")
                if r["definition_en"]:
                    parts.append(f"Definition: {r['definition_en'][:300]}")
                if inc_str:
                    parts.append(f"Inclusions: {inc_str}")
                if idx_str:
                    parts.append(f"Index terms: {idx_str}")
                docs[int(r["vec_idx"])] = " | ".join(parts)
            return docs

        ranked = run_hybrid_retrieval(
            query=clean,
            k=k,
            rerank=rerank,
            rerank_candidates=rerank_candidates,
            query_instruction=ICD11_QUERY_INSTRUCTION,
            rerank_instruction=ICD11_RERANK_INSTRUCTION,
            embedder=self._get_embedder(),
            reranker=self._get_reranker() if rerank else None,
            vector_store=self.vectors,
            idx_to_code=self._idx_to_code,
            allowed_indices=allowed_indices,
            lexical_search_fn=lexical_search_fn,
            exact_match_fn=exact_match_fn,
            fetch_docs_fn=fetch_docs_fn,
            prior_by_idx=self._prior_by_idx,
            allowed_set=allowed_set,
        )
        if not ranked:
            return []

        placeholders = ",".join("?" for _ in ranked)
        rows = conn.execute(
            f"""
            SELECT vec_idx, code, title_en, title_zh_tw, fsn_en, fsn_zh_tw,
                   chapter_no, chapter_desc_en, chapter_desc_zh_tw,
                   is_residual, is_leaf, is_extension, primary_tabulation,
                   definition_en, definition_zh_tw, inclusions_json,
                   index_terms_json, ancestors_json, foundation_uri,
                   linearization_uri, browser_url
            FROM icd11_summary
            WHERE vec_idx IN ({placeholders})
            """,
            [h.vec_idx for h in ranked],
        ).fetchall()
        row_by_idx = {int(r["vec_idx"]): r for r in rows}

        results: list[dict[str, Any]] = []
        for hit in ranked:
            row = row_by_idx.get(hit.vec_idx)
            if row is None:
                continue
            ancestors = json.loads(row["ancestors_json"] or "[]")
            inclusions = json.loads(row["inclusions_json"] or "{}")
            index_terms = json.loads(row["index_terms_json"] or "{}")
            results.append({
                "code":
                    str(row["code"]),
                "title_en":
                    str(row["title_en"]),
                "title_zh_tw":
                    str(row["title_zh_tw"]),
                "fully_specified_name_en":
                    str(row["fsn_en"]),
                "fully_specified_name_zh_tw":
                    str(row["fsn_zh_tw"]),
                "chapter_no":
                    str(row["chapter_no"]),
                "chapter_desc_en":
                    str(row["chapter_desc_en"]),
                "chapter_desc_zh_tw":
                    str(row["chapter_desc_zh_tw"]),
                "is_residual":
                    bool(row["is_residual"]),
                "is_leaf":
                    bool(row["is_leaf"]),
                "is_extension":
                    bool(row["is_extension"]),
                "primary_tabulation":
                    bool(row["primary_tabulation"]),
                "definition_en":
                    str(row["definition_en"]),
                "definition_zh_tw":
                    str(row["definition_zh_tw"]),
                "inclusions":
                    inclusions,
                "index_terms_preview": (index_terms.get("en", []) + index_terms.get("zh_tw", []))
                                       [:10],
                "ancestors": [
                    f"{a['code']} {a['title_en']}".strip()
                    for a in ancestors
                    if a.get("class_kind") != "chapter"
                ],
                "foundation_uri":
                    str(row["foundation_uri"]),
                "linearization_uri":
                    str(row["linearization_uri"]),
                "browser_url":
                    str(row["browser_url"]),
                "score":
                    round(float(hit.final_score), 6),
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
            })
        return results
