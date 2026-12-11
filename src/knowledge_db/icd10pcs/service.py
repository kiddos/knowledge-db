"""ICD-10-PCS hybrid search, code/table inspection, CMS order-range lookup, and addenda."""

from __future__ import annotations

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
    ICD10PCS_QUERY_INSTRUCTION,
    ICD10PCS_RERANK_INSTRUCTION,
    ICD10PCS_SQLITE_PATH,
    ICD10PCS_USEARCH_PATH,
    ICD10PCS_VECTORS_PATH,
    MAX_TOP_K,
)
from knowledge_db.hybrid import (
    VectorStore,
    open_readonly_sqlite,
    run_fts_search,
    run_hybrid_retrieval,
    warm_sqlite_tables,
)
from knowledge_db.icd10pcs.builder import APPROACH_NAMES, SECTION_NAMES
from knowledge_db.text_utils import normalize_whitespace

_PCS_CODE_LIKE_RE = re.compile(r"^[0-9A-HJ-NP-Z]{3,7}$")
_PCS_PREFIX_RE = re.compile(r"^[0-9A-HJ-NP-Z]{1,7}$")


class Icd10pcsService:
    """Thread-safe service for ICD-10-PCS semantic + lexical + axis/range retrieval."""

    def __init__(
        self,
        sqlite_path: pathlib.Path = ICD10PCS_SQLITE_PATH,
        usearch_path: pathlib.Path = ICD10PCS_USEARCH_PATH,
        vectors_path: pathlib.Path = ICD10PCS_VECTORS_PATH,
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

    def _conn(self) -> sqlite3.Connection:
        conn: sqlite3.Connection | None = getattr(self._local, "conn", None)
        if conn is None:
            conn = open_readonly_sqlite(
                self.sqlite_path,
                not_found_label="ICD-10-PCS SQLite database",
            )
            self._local.conn = conn
        return conn

    def warm_cache(self) -> None:
        """Eagerly load metadata and sequentially warm hot SQLite pages."""
        self._ensure_loaded()
        warm_sqlite_tables(self._conn(), "icd10pcs_summary", "icd10pcs_fts")

    def _ensure_loaded(self) -> None:
        if self._idx_to_code is not None:
            return
        with self._init_lock:
            if self._idx_to_code is not None:
                return
            conn = self._conn()
            rows = conn.execute("""
                SELECT vec_idx, code
                FROM icd10pcs_summary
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
            from knowledge_db import embeddings

            factory = getattr(embeddings, "create_reranker", None)
            self._reranker = factory() if factory is not None else embeddings.Qwen3Reranker()
        return self._reranker

    def _resolve_section(self, conn: sqlite3.Connection, section: str | None) -> str | None:
        if not section:
            return None
        clean = normalize_whitespace(section)
        upper = clean.upper()
        if len(upper) == 1 and upper in SECTION_NAMES:
            return upper
        row = conn.execute(
            "SELECT section_code FROM sections WHERE LOWER(section_name) = LOWER(?)",
            (clean,),
        ).fetchone()
        if row is not None:
            return str(row[0])
        row = conn.execute(
            "SELECT section_code FROM sections WHERE LOWER(section_name) LIKE LOWER(?)",
            (f"%{clean}%",),
        ).fetchone()
        return str(row[0]) if row is not None else upper

    def _resolve_approach(self, approach: str | None) -> str | None:
        if not approach:
            return None
        clean = normalize_whitespace(approach)
        upper = clean.upper()
        if len(upper) == 1 and upper in APPROACH_NAMES:
            return upper
        stripped = re.sub(r"\s+approach$", "", clean, flags=re.IGNORECASE).strip().lower()
        for code, name in APPROACH_NAMES.items():
            if name.lower() == stripped or name.lower() == clean.lower():
                return code
        for code, name in APPROACH_NAMES.items():
            if stripped and stripped in name.lower():
                return code
        return upper

    def stats(self) -> dict[str, Any]:
        conn = self._conn()
        rel_ver = conn.execute(
            "SELECT value FROM metadata WHERE key = 'release_version'").fetchone()
        sections = conn.execute("SELECT COUNT(*) FROM sections").fetchone()[0]
        tables = conn.execute("SELECT COUNT(*) FROM pcs_tables").fetchone()[0]
        total_records = conn.execute("SELECT COUNT(*) FROM icd10pcs_summary").fetchone()[0]
        valid_codes = conn.execute(
            "SELECT COUNT(*) FROM icd10pcs_summary WHERE is_billable = 1").fetchone()[0]
        headers = conn.execute(
            "SELECT COUNT(*) FROM icd10pcs_summary WHERE is_billable = 0").fetchone()[0]
        addenda = conn.execute("SELECT COUNT(*) FROM addenda").fetchone()[0]
        vectors = (self.vectors.size if self.vectors.index_path.exists() and
                   self.vectors.vectors_path.exists() else 0)
        return {
            "release_version": str(rel_ver[0]) if rel_ver else "2027",
            "sections": int(sections),
            "tables": int(tables),
            "headers": int(headers),
            "valid_codes": int(valid_codes),
            "total_records": int(total_records),
            "addenda_rows": int(addenda),
            "vectors": int(vectors),
        }

    def query(
        self,
        text: str,
        k: int = DEFAULT_TOP_K,
        section: str | None = None,
        table: str | None = None,
        body_system: str | None = None,
        root_operation: str | None = None,
        approach: str | None = None,
        billable_only: bool | None = None,
        new_tech_group: int | None = None,
        is_addendum: bool | None = None,
        rerank: bool = DEFAULT_RERANK,
        rerank_candidates: int = DEFAULT_RERANK_CANDIDATES,
    ) -> list[dict[str, Any]]:
        """Run bilingual hybrid retrieval over ICD-10-PCS headers and billable codes."""
        clean = normalize_whitespace(text)
        if not clean:
            return []
        k = max(1, min(int(k), MAX_TOP_K))
        self._ensure_loaded()
        assert self._idx_to_code is not None
        conn = self._conn()

        sql_clauses: list[str] = []
        sql_params: list[object] = []
        fts_clauses: list[str] = []
        fts_params: list[object] = []

        resolved_section = self._resolve_section(conn, section)
        if resolved_section is not None:
            sql_clauses.append("section_code = ?")
            sql_params.append(resolved_section)
            fts_clauses.append("section_code = ?")
            fts_params.append(resolved_section)

        if table:
            tbl = normalize_whitespace(table).upper()
            sql_clauses.append("table_code = ?")
            sql_params.append(tbl)
            fts_clauses.append("table_code = ?")
            fts_params.append(tbl)

        if body_system:
            bs_clean = normalize_whitespace(body_system)
            bs_upper = bs_clean.upper()
            if len(bs_upper) == 2 and _PCS_PREFIX_RE.match(bs_upper):
                # 2-char prefix combines section_code + body_system_code (e.g. '02').
                sql_clauses.append("section_code = ? AND body_system_code = ?")
                sql_params.extend([bs_upper[0], bs_upper[1]])
                fts_clauses.append("section_code = ? AND body_system_code = ?")
                fts_params.extend([bs_upper[0], bs_upper[1]])
            elif len(bs_upper) == 1 and _PCS_PREFIX_RE.match(bs_upper):
                sql_clauses.append("body_system_code = ?")
                sql_params.append(bs_upper)
                fts_clauses.append("body_system_code = ?")
                fts_params.append(bs_upper)
            else:
                exact_bs = conn.execute(
                    "SELECT DISTINCT body_system_name FROM pcs_tables WHERE LOWER(body_system_name) = LOWER(?)",
                    (bs_clean,),
                ).fetchall()
                if exact_bs:
                    sql_clauses.append("LOWER(body_system_name) = LOWER(?)")
                    sql_params.append(bs_clean)
                    bs_codes = sorted({
                        str(r[0]) for r in conn.execute(
                            "SELECT DISTINCT body_system_code FROM pcs_tables WHERE LOWER(body_system_name) = LOWER(?)",
                            (bs_clean,),
                        ).fetchall()
                    })
                else:
                    sql_clauses.append("LOWER(body_system_name) LIKE LOWER(?)")
                    sql_params.append(f"%{bs_clean}%")
                    bs_codes = sorted({
                        str(r[0]) for r in conn.execute(
                            "SELECT DISTINCT body_system_code FROM pcs_tables WHERE LOWER(body_system_name) LIKE LOWER(?)",
                            (f"%{bs_clean}%",),
                        ).fetchall()
                    })
                if not bs_codes:
                    return []
                ph = ",".join("?" for _ in bs_codes)
                fts_clauses.append(f"body_system_code IN ({ph})")
                fts_params.extend(bs_codes)

        if root_operation:
            op_clean = normalize_whitespace(root_operation)
            op_upper = op_clean.upper()
            if len(op_upper) == 1 and _PCS_PREFIX_RE.match(op_upper):
                sql_clauses.append("root_operation_code = ?")
                sql_params.append(op_upper)
                fts_clauses.append("root_operation_code = ?")
                fts_params.append(op_upper)
            else:
                exact_op = conn.execute(
                    "SELECT DISTINCT root_operation_code FROM pcs_tables WHERE LOWER(root_operation_name) = LOWER(?)",
                    (op_clean,),
                ).fetchall()
                if exact_op:
                    sql_clauses.append("LOWER(root_operation_name) = LOWER(?)")
                    sql_params.append(op_clean)
                    op_codes = sorted({str(r[0]) for r in exact_op})
                else:
                    sql_clauses.append("LOWER(root_operation_name) LIKE LOWER(?)")
                    sql_params.append(f"%{op_clean}%")
                    op_codes = sorted({
                        str(r[0]) for r in conn.execute(
                            "SELECT DISTINCT root_operation_code FROM pcs_tables WHERE LOWER(root_operation_name) LIKE LOWER(?)",
                            (f"%{op_clean}%",),
                        ).fetchall()
                    })
                if not op_codes:
                    return []
                ph = ",".join("?" for _ in op_codes)
                fts_clauses.append(f"root_operation_code IN ({ph})")
                fts_params.extend(op_codes)

        resolved_approach = self._resolve_approach(approach)
        if resolved_approach is not None:
            sql_clauses.append("approach_code = ?")
            sql_params.append(resolved_approach)
            fts_clauses.append("approach_code = ?")
            fts_params.append(resolved_approach)

        if billable_only is not None:
            flag = 1 if billable_only else 0
            sql_clauses.append("is_billable = ?")
            sql_params.append(flag)
            fts_clauses.append("is_billable = ?")
            fts_params.append(flag)

        if new_tech_group is not None:
            nt_int = int(new_tech_group)
            sql_clauses.append("new_tech_group = ?")
            sql_params.append(nt_int)
            fts_clauses.append("new_tech_group = ?")
            fts_params.append(nt_int)

        if is_addendum is not None:
            add_flag = 1 if is_addendum else 0
            sql_clauses.append("is_addendum = ?")
            sql_params.append(add_flag)
            fts_clauses.append("is_addendum = ?")
            fts_params.append(add_flag)

        allowed_indices: np.ndarray | None = None
        allowed_set: set[int] | None = None
        if sql_clauses:
            where_sql = " AND ".join(sql_clauses)
            id_rows = conn.execute(
                f"SELECT vec_idx FROM icd10pcs_summary WHERE {where_sql}",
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
                fts_table="icd10pcs_fts",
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
            upper_q = clean.upper()
            if _PCS_CODE_LIKE_RE.match(upper_q):
                if len(upper_q) in (3, 7):
                    row = conn.execute(
                        "SELECT vec_idx FROM icd10pcs_summary WHERE code = ?",
                        (upper_q,),
                    ).fetchone()
                    if row is not None:
                        hits.add(int(row[0]))
                else:
                    # 4-6 character partial prefix (e.g. '0270' or '02100')
                    rows = conn.execute(
                        "SELECT vec_idx FROM icd10pcs_summary WHERE code LIKE ? ORDER BY order_num LIMIT 20",
                        (f"{upper_q}%",),
                    ).fetchall()
                    for r in rows:
                        hits.add(int(r[0]))
            desc_rows = conn.execute(
                """
                SELECT vec_idx FROM icd10pcs_summary
                WHERE LOWER(long_desc) = LOWER(?) OR LOWER(short_desc) = LOWER(?)
                LIMIT 5
                """,
                (clean, clean),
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
                SELECT vec_idx, code, long_desc, section_name, body_system_name, root_operation_name
                FROM icd10pcs_summary
                WHERE vec_idx IN ({placeholders})
                """,
                list(vec_indices),
            ).fetchall()
            docs: dict[int, str] = {}
            for r in rows:
                axis_parts = [
                    p for p in (r["section_name"], r["body_system_name"], r["root_operation_name"])
                    if p
                ]
                docs[int(r["vec_idx"])] = (f"{r['code']} {r['long_desc']}\n"
                                           f"Axes: {' | '.join(axis_parts)}")
            return docs

        ranked = run_hybrid_retrieval(
            query=clean,
            k=k,
            rerank=rerank,
            rerank_candidates=rerank_candidates,
            query_instruction=ICD10PCS_QUERY_INSTRUCTION,
            rerank_instruction=ICD10PCS_RERANK_INSTRUCTION,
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
            SELECT vec_idx, code, order_num, table_code, section_code, section_name,
                   body_system_code, body_system_name, root_operation_code, root_operation_name,
                   approach_code, approach_name, is_billable, is_addendum, new_tech_group,
                   short_desc, long_desc
            FROM icd10pcs_summary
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
            output.append({
                "code": row["code"],
                "order_number": int(row["order_num"]),
                "table_code": row["table_code"],
                "section_code": row["section_code"],
                "section_name": row["section_name"],
                "body_system_code": row["body_system_code"],
                "body_system_name": row["body_system_name"],
                "root_operation_code": row["root_operation_code"],
                "root_operation_name": row["root_operation_name"],
                "approach_code": row["approach_code"] or None,
                "approach_name": row["approach_name"] or None,
                "is_billable": bool(row["is_billable"]),
                "is_addendum": bool(row["is_addendum"]),
                "new_tech_group": row["new_tech_group"],
                "short_desc": row["short_desc"],
                "long_desc": row["long_desc"],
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
            })
        return output

    @staticmethod
    def _row_to_brief(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "code": row["code"],
            "order_number": int(row["order_num"]),
            "is_billable": bool(row["is_billable"]),
            "is_addendum": bool(row["is_addendum"]),
            "short_desc": row["short_desc"],
            "long_desc": row["long_desc"],
        }

    def get_code(self, raw_code: str) -> dict[str, Any] | None:
        """Inspect full ICD-10-PCS code or 3-character table header metadata."""
        clean = normalize_whitespace(raw_code).upper()
        if not clean:
            return None
        conn = self._conn()
        row = conn.execute("SELECT * FROM pcs_codes WHERE code = ?", (clean,)).fetchone()
        if row is None:
            return None

        table_row = conn.execute(
            "SELECT * FROM pcs_tables WHERE table_code = ?",
            (row["table_code"],),
        ).fetchone()
        add_row = (conn.execute("SELECT action FROM addenda WHERE code = ?",
                                (clean,)).fetchone() if row["is_addendum"] else None)

        children_sample: list[dict[str, Any]] = []
        if not row["is_billable"]:
            child_rows = conn.execute(
                """
                SELECT code, order_num, is_billable, is_addendum, short_desc, long_desc
                FROM pcs_codes
                WHERE table_code = ? AND is_billable = 1
                ORDER BY order_num
                LIMIT 25
                """,
                (clean,),
            ).fetchall()
            children_sample = [self._row_to_brief(c) for c in child_rows]

        return {
            "code": row["code"],
            "order_number": int(row["order_num"]),
            "table_code": row["table_code"],
            "section": {
                "code": row["section_code"],
                "name": row["section_name"],
            },
            "body_system": {
                "code": row["body_system_code"],
                "name": row["body_system_name"],
            },
            "root_operation": {
                "code": row["root_operation_code"],
                "name": row["root_operation_name"],
            },
            "axes": {
                "section": row["section_code"],
                "body_system": row["body_system_code"],
                "root_operation": row["root_operation_code"],
                "body_part": row["body_part_code"] or None,
                "approach": row["approach_code"] or None,
                "approach_name": row["approach_name"] or None,
                "device": row["device_code"] or None,
                "qualifier": row["qualifier_code"] or None,
            },
            "is_billable": bool(row["is_billable"]),
            "is_addendum": bool(row["is_addendum"]),
            "addendum_action": str(add_row["action"]) if add_row is not None else None,
            "new_tech_group": row["new_tech_group"],
            "short_desc": row["short_desc"],
            "long_desc": row["long_desc"],
            "table_header": ({
                "table_code": table_row["table_code"],
                "order_number": int(table_row["order_num"]),
                "short_desc": table_row["short_desc"],
                "long_desc": table_row["long_desc"],
                "valid_code_count": int(table_row["valid_count"]),
            } if table_row is not None else None),
            "children_sample": children_sample,
        }

    def get_hierarchy(
        self,
        raw_code: str,
        direction: str = "both",
        limit: int = 50,
    ) -> dict[str, Any] | None:
        """Inspect ICD-10-PCS section/table ancestors and billable code descendants."""
        clean = normalize_whitespace(raw_code).upper()
        if not clean:
            return None
        limit = max(1, min(int(limit), 500))
        conn = self._conn()
        row = conn.execute("SELECT * FROM pcs_codes WHERE code = ?", (clean,)).fetchone()
        if row is None:
            return None

        ancestors: list[dict[str, Any]] = []
        descendants: list[dict[str, Any]] = []
        total_descendants = 0

        if direction in ("ancestors", "both"):
            ancestors.append({
                "level": "section",
                "code": row["section_code"],
                "name": row["section_name"],
            })
            if row["is_billable"]:
                trow = conn.execute(
                    "SELECT * FROM pcs_tables WHERE table_code = ?",
                    (row["table_code"],),
                ).fetchone()
                if trow is not None:
                    ancestors.append({
                        "level": "table",
                        "code": trow["table_code"],
                        "order_number": int(trow["order_num"]),
                        "short_desc": trow["short_desc"],
                        "long_desc": trow["long_desc"],
                    })

        if direction in ("descendants", "both"):
            if not row["is_billable"]:
                total_descendants = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM pcs_codes WHERE table_code = ? AND is_billable = 1",
                        (clean,),
                    ).fetchone()[0])
                child_rows = conn.execute(
                    """
                    SELECT code, order_num, is_billable, is_addendum, short_desc, long_desc
                    FROM pcs_codes
                    WHERE table_code = ? AND is_billable = 1
                    ORDER BY order_num
                    LIMIT ?
                    """,
                    (clean, limit),
                ).fetchall()
                descendants = [self._row_to_brief(c) for c in child_rows]

        return {
            "code": row["code"],
            "order_number": int(row["order_num"]),
            "is_billable": bool(row["is_billable"]),
            "short_desc": row["short_desc"],
            "long_desc": row["long_desc"],
            "ancestors": ancestors,
            "total_descendants": total_descendants,
            "descendants": descendants,
        }

    def lookup_range(
        self,
        start: str,
        end: str,
        billable_only: bool | None = True,
        limit: int = 200,
    ) -> dict[str, Any] | None:
        """Resolve an official CMS order_number range (e.g. '0270' to '0273')."""
        s_clean = normalize_whitespace(start).upper()
        e_clean = normalize_whitespace(end).upper()
        if not s_clean or not e_clean:
            return None
        if not _PCS_PREFIX_RE.match(s_clean) or not _PCS_PREFIX_RE.match(e_clean):
            raise ValueError("start and end must be 1-7 character ICD-10-PCS codes or prefixes")
        limit = max(1, min(int(limit), 1000))
        conn = self._conn()

        if len(s_clean) in (3, 7):
            low_row = conn.execute(
                "SELECT MIN(order_num) FROM pcs_codes WHERE code = ?",
                (s_clean,),
            ).fetchone()
        else:
            low_row = conn.execute(
                "SELECT MIN(order_num) FROM pcs_codes WHERE code LIKE ?",
                (f"{s_clean}%",),
            ).fetchone()

        if len(e_clean) == 7:
            high_row = conn.execute(
                "SELECT MAX(order_num) FROM pcs_codes WHERE code = ?",
                (e_clean,),
            ).fetchone()
        else:
            high_row = conn.execute(
                "SELECT MAX(order_num) FROM pcs_codes WHERE code LIKE ?",
                (f"{e_clean}%",),
            ).fetchone()

        if low_row is None or low_row[0] is None or high_row is None or high_row[0] is None:
            return None

        low_order = int(low_row[0])
        high_order = int(high_row[0])
        if low_order > high_order:
            raise ValueError(
                f"Range start {s_clean!r} (order {low_order}) follows end {e_clean!r} (order {high_order})"
            )

        clauses = ["order_num BETWEEN ? AND ?"]
        params: list[object] = [low_order, high_order]
        if billable_only is not None:
            clauses.append("is_billable = ?")
            params.append(1 if billable_only else 0)
        where_sql = " AND ".join(clauses)

        total = int(
            conn.execute(f"SELECT COUNT(*) FROM pcs_codes WHERE {where_sql}", params).fetchone()[0])
        rows = conn.execute(
            f"""
            SELECT code, order_num, table_code, section_code, is_billable, is_addendum,
                   new_tech_group, short_desc, long_desc
            FROM pcs_codes
            WHERE {where_sql}
            ORDER BY order_num
            LIMIT ?
            """,
            [*params, limit],
        ).fetchall()

        results = [{
            "code": r["code"],
            "order_number": int(r["order_num"]),
            "table_code": r["table_code"],
            "section_code": r["section_code"],
            "is_billable": bool(r["is_billable"]),
            "is_addendum": bool(r["is_addendum"]),
            "new_tech_group": r["new_tech_group"],
            "short_desc": r["short_desc"],
            "long_desc": r["long_desc"],
        } for r in rows]

        return {
            "start": s_clean,
            "end": e_clean,
            "order_start": low_order,
            "order_end": high_order,
            "total_in_range": total,
            "count": len(results),
            "results": results,
        }

    def list_addenda(
        self,
        section: str | None = None,
        limit: int = 200,
    ) -> dict[str, Any]:
        """List FY 2027 ICD-10-PCS addenda entries with optional section filter."""
        limit = max(1, min(int(limit), 1000))
        conn = self._conn()
        clauses: list[str] = []
        params: list[object] = []

        resolved_section = self._resolve_section(conn, section)
        if resolved_section is not None:
            clauses.append("a.section_code = ?")
            params.append(resolved_section)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        total = int(
            conn.execute(f"SELECT COUNT(*) FROM addenda a {where_sql}", params).fetchone()[0])
        rows = conn.execute(
            f"""
            SELECT a.code, a.action, a.is_billable, a.section_code, a.short_desc, a.long_desc,
                   p.order_num, p.table_code, p.new_tech_group
            FROM addenda a
            LEFT JOIN pcs_codes p ON p.code = a.code
            {where_sql}
            ORDER BY COALESCE(p.order_num, 999999), a.code
            LIMIT ?
            """,
            [*params, limit],
        ).fetchall()

        results = [{
            "code": r["code"],
            "action": r["action"],
            "order_number": int(r["order_num"]) if r["order_num"] is not None else None,
            "table_code": r["table_code"],
            "section_code": r["section_code"],
            "is_billable": bool(r["is_billable"]),
            "new_tech_group": r["new_tech_group"],
            "short_desc": r["short_desc"],
            "long_desc": r["long_desc"],
        } for r in rows]

        return {"total": total, "count": len(results), "results": results}
