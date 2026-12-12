"""UCUM hybrid search, code/prefix/class inspection, expression validation, and unit conversion."""

from __future__ import annotations

import json
import pathlib
import sqlite3
import threading
from typing import Any

import numpy as np

from knowledge_db.config import (
    DEFAULT_RERANK,
    DEFAULT_RERANK_CANDIDATES,
    DEFAULT_TOP_K,
    MAX_TOP_K,
    UCUM_QUERY_INSTRUCTION,
    UCUM_RERANK_INSTRUCTION,
    UCUM_SQLITE_PATH,
    UCUM_USEARCH_PATH,
    UCUM_VECTORS_PATH,
)
from knowledge_db.hybrid import (
    VectorStore,
    open_readonly_sqlite,
    run_fts_search,
    run_hybrid_retrieval,
    warm_sqlite_tables,
)
from knowledge_db.text_utils import normalize_whitespace
from knowledge_db.ucum.parser import UcumEngine, UnitDefinition


class UcumService:
    """Thread-safe service for UCUM semantic + lexical retrieval, validation, and conversion."""

    def __init__(
        self,
        sqlite_path: pathlib.Path = UCUM_SQLITE_PATH,
        usearch_path: pathlib.Path = UCUM_USEARCH_PATH,
        vectors_path: pathlib.Path = UCUM_VECTORS_PATH,
        embedder: object | None = None,
        reranker: object | None = None,
    ) -> None:
        self.sqlite_path = sqlite_path
        self.vectors = VectorStore(usearch_path, vectors_path)
        self._embedder = embedder
        self._reranker = reranker
        self._local = threading.local()
        self._init_lock = threading.Lock()
        self._idx_to_record_id: dict[int, str] | None = None
        self._engine: UcumEngine | None = None

    def _conn(self) -> sqlite3.Connection:
        conn: sqlite3.Connection | None = getattr(self._local, "conn", None)
        if conn is None:
            conn = open_readonly_sqlite(
                self.sqlite_path,
                not_found_label="UCUM SQLite database",
            )
            self._local.conn = conn
        return conn

    def warm_cache(self) -> None:
        """Eagerly load metadata, UCUM engine, and warm hot SQLite pages."""
        self._ensure_loaded()
        self._ensure_engine()
        warm_sqlite_tables(self._conn(), "ucum_summary", "ucum_fts")

    def _ensure_loaded(self) -> None:
        if self._idx_to_record_id is not None:
            return
        with self._init_lock:
            if self._idx_to_record_id is not None:
                return
            conn = self._conn()
            rows = conn.execute("SELECT vec_idx, record_id FROM ucum_summary").fetchall()
            self._idx_to_record_id = {int(r[0]): str(r[1]) for r in rows}
            self.vectors.load()

    def _ensure_engine(self) -> UcumEngine:
        if self._engine is not None:
            return self._engine
        with self._init_lock:
            if self._engine is not None:
                return self._engine
            conn = self._conn()
            p_rows = conn.execute("SELECT code, factor FROM ucum_prefixes").fetchall()
            prefixes = {str(r[0]): float(r[1]) for r in p_rows}

            u_rows = conn.execute("""
                SELECT code, code_ci, primary_name, entry_type, is_metric,
                       is_arbitrary, is_special, dim, value_num, value_unit,
                       func_name, func_value, func_unit
                FROM ucum_units
                """).fetchall()
            units = {
                str(r[0]):
                    UnitDefinition(
                        code=str(r[0]),
                        code_ci=str(r[1]),
                        primary_name=str(r[2]),
                        is_base=(str(r[3]) == "base-unit"),
                        is_metric=bool(r[4]),
                        is_arbitrary=bool(r[5]),
                        is_special=bool(r[6]),
                        dim_symbol=r[7],
                        value_num=r[8],
                        value_unit=r[9],
                        func_name=r[10],
                        func_value=r[11],
                        func_unit=r[12],
                    ) for r in u_rows
            }
            self._engine = UcumEngine(prefixes=prefixes, units=units)
            return self._engine

    def _get_embedder(self) -> object:
        if self._embedder is None:
            from knowledge_db.embeddings import create_embedder

            self._embedder = create_embedder()
        return self._embedder

    def _get_reranker(self) -> object:
        if self._reranker is None:
            from knowledge_db import embeddings

            factory = getattr(embeddings, "create_reranker", None)
            self._reranker = factory() if factory is not None else embeddings.Qwen3Reranker()
        return self._reranker

    def stats(self) -> dict[str, Any]:
        """Return UCUM database counts and version metadata."""
        conn = self._conn()
        meta = dict(conn.execute("SELECT key, value FROM ucum_meta").fetchall())
        total = int(conn.execute("SELECT COUNT(*) FROM ucum_summary").fetchone()[0])
        prefixes = int(conn.execute("SELECT COUNT(*) FROM ucum_prefixes").fetchone()[0])
        units = int(conn.execute("SELECT COUNT(*) FROM ucum_units").fetchone()[0])
        common = int(conn.execute("SELECT COUNT(*) FROM ucum_common_units").fetchone()[0])
        return {
            "version": meta.get("version", ""),
            "revision_date": meta.get("revision_date", ""),
            "total_indexed": total,
            "prefixes": prefixes,
            "essence_units": units,
            "common_units": common,
        }

    def _filter_clauses(
        self,
        *,
        entry_type: str | None = None,
        class_name: str | None = None,
        property_name: str | None = None,
        is_metric: bool | None = None,
        is_arbitrary: bool | None = None,
        is_special: bool | None = None,
        is_common: bool | None = None,
    ) -> tuple[list[str], list[Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if entry_type is not None:
            clauses.append("entry_type = ?")
            params.append(entry_type.strip())
        if class_name is not None:
            clauses.append("class_name = ?")
            params.append(class_name.strip())
        if property_name is not None:
            clauses.append("property = ?")
            params.append(property_name.strip())
        if is_metric is not None:
            clauses.append("is_metric = ?")
            params.append(1 if is_metric else 0)
        if is_arbitrary is not None:
            clauses.append("is_arbitrary = ?")
            params.append(1 if is_arbitrary else 0)
        if is_special is not None:
            clauses.append("is_special = ?")
            params.append(1 if is_special else 0)
        if is_common is not None:
            clauses.append("is_common = ?")
            params.append(1 if is_common else 0)
        return clauses, params

    def query(
        self,
        text: str,
        k: int = DEFAULT_TOP_K,
        entry_type: str | None = None,
        class_name: str | None = None,
        property_name: str | None = None,
        is_metric: bool | None = None,
        is_arbitrary: bool | None = None,
        is_special: bool | None = None,
        is_common: bool | None = None,
        rerank: bool = DEFAULT_RERANK,
        rerank_candidates: int = DEFAULT_RERANK_CANDIDATES,
    ) -> list[dict[str, Any]]:
        """Run bilingual hybrid retrieval over UCUM prefixes, units, and common expressions."""
        query_norm = normalize_whitespace(text)
        if not query_norm:
            return []
        k = max(1, min(k, MAX_TOP_K))
        self._ensure_loaded()
        assert self._idx_to_record_id is not None

        conn = self._conn()
        clauses, params = self._filter_clauses(
            entry_type=entry_type,
            class_name=class_name,
            property_name=property_name,
            is_metric=is_metric,
            is_arbitrary=is_arbitrary,
            is_special=is_special,
            is_common=is_common,
        )
        where_sql = (" WHERE " + " AND ".join(clauses)) if clauses else ""

        allowed_indices: np.ndarray | None = None
        allowed_set: set[int] | None = None
        if where_sql:
            rows = conn.execute(
                f"SELECT vec_idx FROM ucum_summary{where_sql}",
                params,
            ).fetchall()
            if not rows:
                return []
            allowed_indices = np.fromiter((int(r[0]) for r in rows),
                                          dtype=np.int64,
                                          count=len(rows))
            allowed_set = {int(r[0]) for r in rows}

        def lexical_search_fn(limit: int) -> list[tuple[int, float]]:
            return run_fts_search(
                conn,
                "ucum_fts",
                query_norm,
                limit=limit,
                extra_where=clauses,
                extra_params=params,
            )

        def exact_match_fn() -> set[int]:
            # Exact match on case-sensitive code first, then case-insensitive code_ci
            cs_sql = "SELECT vec_idx FROM ucum_summary WHERE code = ?"
            cs_params: list[Any] = [query_norm]
            if where_sql:
                cs_sql += " AND " + where_sql[len(" WHERE "):]
                cs_params.extend(params)
            cs_rows = conn.execute(cs_sql, cs_params).fetchall()
            if cs_rows:
                return {int(r[0]) for r in cs_rows}

            ci_sql = "SELECT vec_idx FROM ucum_summary WHERE code_ci = ?"
            ci_params: list[Any] = [query_norm.upper()]
            if where_sql:
                ci_sql += " AND " + where_sql[len(" WHERE "):]
                ci_params.extend(params)
            ci_rows = conn.execute(ci_sql, ci_params).fetchall()
            return {int(r[0]) for r in ci_rows}

        def fetch_docs_fn(indices: list[int]) -> dict[int, str]:
            if not indices:
                return {}
            placeholders = ",".join("?" for _ in indices)
            doc_rows = conn.execute(
                f"SELECT vec_idx, rerank_doc FROM ucum_summary WHERE vec_idx IN ({placeholders})",
                indices,
            ).fetchall()
            return {int(r[0]): str(r[1]) for r in doc_rows}

        hits = run_hybrid_retrieval(
            query=query_norm,
            k=k,
            rerank=rerank,
            rerank_candidates=rerank_candidates,
            query_instruction=UCUM_QUERY_INSTRUCTION,
            rerank_instruction=UCUM_RERANK_INSTRUCTION,
            embedder=self._get_embedder(),
            reranker=self._get_reranker() if rerank else None,
            vector_store=self.vectors,
            idx_to_code=self._idx_to_record_id,
            allowed_indices=allowed_indices,
            lexical_search_fn=lexical_search_fn,
            exact_match_fn=exact_match_fn,
            fetch_docs_fn=fetch_docs_fn,
            allowed_set=allowed_set,
            exact_vector_search=bool(allowed_indices is not None),
        )
        if not hits:
            return []

        hit_indices = [h.vec_idx for h in hits]
        placeholders = ",".join("?" for _ in hit_indices)
        meta_rows = conn.execute(
            f"""
            SELECT vec_idx, record_id, code, code_ci, entry_type, primary_name,
                   names_text, print_symbol, property, class_name,
                   is_metric, is_arbitrary, is_special, is_common,
                   description, comment
            FROM ucum_summary
            WHERE vec_idx IN ({placeholders})
            """,
            hit_indices,
        ).fetchall()
        meta_by_idx = {int(r[0]): r for r in meta_rows}

        results: list[dict[str, Any]] = []
        for h in hits:
            row = meta_by_idx.get(h.vec_idx)
            if row is None:
                continue
            results.append({
                "record_id": str(row[1]),
                "code": str(row[2]),
                "code_ci": str(row[3]),
                "entry_type": str(row[4]),
                "name": str(row[5]),
                "names": str(row[6]),
                "print_symbol": str(row[7]) or None,
                "property": str(row[8]),
                "class_name": str(row[9]),
                "is_metric": bool(row[10]),
                "is_arbitrary": bool(row[11]),
                "is_special": bool(row[12]),
                "is_common": bool(row[13]),
                "description": str(row[14]),
                "comment": str(row[15]) or None,
                "final_score": round(h.final_score, 6),
                "scores": {
                    "dense": round(h.dense_score, 6) if h.dense_score is not None else None,
                    "lexical": round(h.lexical_score, 6) if h.lexical_score is not None else None,
                    "rrf": round(h.rrf_score, 6) if h.rrf_score is not None else None,
                    "rerank": round(h.rerank_score, 6) if h.rerank_score is not None else None,
                    "exact_match": h.exact_match,
                },
            })
        return results

    def get_code(self, code: str, *, case_sensitive: bool = True) -> dict[str, Any] | None:
        """Look up a UCUM unit, prefix, or common-unit code with case-sensitive primary + CI fallback."""
        q = code.strip()
        if not q:
            return None
        conn = self._conn()

        if case_sensitive:
            unit_rows = conn.execute("SELECT * FROM ucum_units WHERE code = ?", (q,)).fetchall()
            prefix_rows = conn.execute("SELECT * FROM ucum_prefixes WHERE code = ?",
                                       (q,)).fetchall()
            common_rows = conn.execute(
                "SELECT * FROM ucum_common_units WHERE code = ? ORDER BY row_num",
                (q,),
            ).fetchall()
            matched_mode = "case-sensitive"
        else:
            unit_rows = []
            prefix_rows = []
            common_rows = []
            matched_mode = "case-insensitive"

        # Case-insensitive fallback if requested or if CS lookup found nothing
        if not (unit_rows or prefix_rows or common_rows):
            q_ci = q.upper()
            unit_rows = conn.execute(
                "SELECT * FROM ucum_units WHERE code_ci = ? ORDER BY code",
                (q_ci,),
            ).fetchall()
            prefix_rows = conn.execute(
                "SELECT * FROM ucum_prefixes WHERE code_ci = ? ORDER BY code",
                (q_ci,),
            ).fetchall()
            common_rows = conn.execute(
                "SELECT * FROM ucum_common_units WHERE code_ci = ? ORDER BY row_num",
                (q_ci,),
            ).fetchall()
            matched_mode = "case-insensitive"

        if not (unit_rows or prefix_rows or common_rows):
            return None

        units_out = [{
            "code": r[0],
            "code_ci": r[1],
            "entry_type": r[2],
            "names": json.loads(r[3]),
            "primary_name": r[4],
            "print_symbol": r[5] or None,
            "property": r[6],
            "class_name": r[7],
            "dim": r[8],
            "is_metric": bool(r[9]),
            "is_arbitrary": bool(r[10]),
            "is_special": bool(r[11]),
            "value_num": r[12],
            "value_unit": r[13],
            "value_unit_ci": r[14],
            "func_name": r[15],
            "func_value": r[16],
            "func_unit": r[17],
            "is_exact": bool(r[18]),
            "canonical_factor": r[19],
            "dim_vector": json.loads(r[20]) if r[20] else None,
            "dim_str": r[21],
        } for r in unit_rows]
        prefixes_out = [{
            "code": r[0],
            "code_ci": r[1],
            "name": r[2],
            "print_symbol": r[3] or None,
            "value_str": r[4],
            "factor": r[5],
        } for r in prefix_rows]
        common_out = [{
            "row_num": r[0],
            "code": r[1],
            "code_ci": r[2],
            "description": r[3],
            "comment": r[4] or None,
            "annotations": json.loads(r[5]),
            "is_ratio": bool(r[6]),
            "has_bracket_unit": bool(r[7]),
        } for r in common_rows]

        return {
            "query": code,
            "matched_mode": matched_mode,
            "units": units_out,
            "prefixes": prefixes_out,
            "common_units": common_out,
        }

    def validate(self, expr: str, *, case_sensitive: bool = True) -> dict[str, Any]:
        """Validate and perform 7D dimensional analysis on a UCUM expression."""
        engine = self._ensure_engine()
        return engine.validate(expr, case_sensitive=case_sensitive)

    def convert(
        self,
        value: float,
        from_expr: str,
        to_expr: str,
        *,
        case_sensitive: bool = True,
    ) -> dict[str, Any]:
        """Convert a numeric value between two commensurable UCUM expressions."""
        engine = self._ensure_engine()
        return engine.convert(value, from_expr, to_expr, case_sensitive=case_sensitive)

    def list_prefixes(self) -> list[dict[str, Any]]:
        """Return all 24 UCUM SI/IEC prefixes."""
        rows = self._conn().execute(
            "SELECT code, code_ci, name, print_symbol, value_str, factor FROM ucum_prefixes"
        ).fetchall()
        return [{
            "code": r[0],
            "code_ci": r[1],
            "name": r[2],
            "print_symbol": r[3] or None,
            "value_str": r[4],
            "factor": r[5],
        } for r in rows]

    def list_classes(self) -> dict[str, Any]:
        """Return UCUM unit class counts and property counts."""
        conn = self._conn()
        class_rows = conn.execute("""
            SELECT class_name, COUNT(*)
            FROM ucum_units
            GROUP BY class_name
            ORDER BY COUNT(*) DESC, class_name
            """).fetchall()
        prop_rows = conn.execute("""
            SELECT property, COUNT(*)
            FROM ucum_units
            GROUP BY property
            ORDER BY COUNT(*) DESC, property
            """).fetchall()
        return {
            "classes": [{
                "class_name": str(r[0]),
                "count": int(r[1])
            } for r in class_rows],
            "properties": [{
                "property": str(r[0]),
                "count": int(r[1])
            } for r in prop_rows],
        }
