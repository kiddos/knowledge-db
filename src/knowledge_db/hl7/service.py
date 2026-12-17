"""HL7 Terminology (THO) hybrid retrieval, ValueSet expansion, hierarchy, and OID lookup service."""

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
    HL7_QUERY_INSTRUCTION,
    HL7_RERANK_INSTRUCTION,
    HL7_SQLITE_PATH,
    HL7_USEARCH_PATH,
    HL7_VECTORS_PATH,
    MAX_TOP_K,
)
from knowledge_db.hybrid import (
    VectorStore,
    open_readonly_sqlite,
    run_fts_search,
    run_hybrid_retrieval,
    warm_sqlite_tables,
)
from knowledge_db.text_utils import normalize_whitespace

_OID_RE = re.compile(r"^(?:urn:oid:)?([0-9]+(?:\.[0-9]+)+)$", re.IGNORECASE)


def normalize_oid(raw: str) -> str | None:
    """Normalize 'urn:oid:2.16.840...' or '2.16.840...' to '2.16.840...', else None."""
    m = _OID_RE.match(raw.strip())
    return m.group(1) if m else None


class Hl7Service:
    """Thread-safe service for HL7 CodeSystem, ValueSet, Concept, and NamingSystem queries."""

    def __init__(
        self,
        sqlite_path: pathlib.Path = HL7_SQLITE_PATH,
        usearch_path: pathlib.Path = HL7_USEARCH_PATH,
        vectors_path: pathlib.Path = HL7_VECTORS_PATH,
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
        self._priors: dict[int, float] = {}

    def _conn(self) -> sqlite3.Connection:
        conn: sqlite3.Connection | None = getattr(self._local, "conn", None)
        if conn is None:
            conn = open_readonly_sqlite(
                self.sqlite_path,
                not_found_label="HL7 SQLite database",
            )
            self._local.conn = conn
        return conn

    def warm_cache(self) -> None:
        """Eagerly load index metadata and warm hot SQLite pages."""
        self._ensure_loaded()
        warm_sqlite_tables(self._conn(), "hl7_summary", "hl7_fts")

    def _ensure_loaded(self) -> None:
        if self._idx_to_record_id is not None:
            return
        with self._init_lock:
            if self._idx_to_record_id is not None:
                return
            conn = self._conn()
            rows = conn.execute(
                "SELECT vec_idx, record_id, entry_type, is_active, is_selectable FROM hl7_summary"
            ).fetchall()
            idx_to_id: dict[int, str] = {}
            priors: dict[int, float] = {}
            for r in rows:
                vidx = int(r[0])
                idx_to_id[vidx] = str(r[1])
                entry_type = str(r[2])
                is_active = int(r[3])
                is_selectable = int(r[4])
                prior = 0.04 if is_active else -0.12
                if entry_type == "concept" and not is_selectable:
                    prior -= 0.08
                priors[vidx] = prior
            self._idx_to_record_id = idx_to_id
            self._priors = priors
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

    def stats(self) -> dict[str, Any]:
        """Return HL7 database counts and package metadata."""
        conn = self._conn()
        meta = dict(conn.execute("SELECT key, value FROM hl7_meta").fetchall())
        by_type = dict(
            conn.execute(
                "SELECT entry_type, COUNT(*) FROM hl7_summary GROUP BY entry_type").fetchall())
        cs_total = int(conn.execute("SELECT COUNT(*) FROM codesystem").fetchone()[0])
        cs_active = int(
            conn.execute("SELECT COUNT(*) FROM codesystem WHERE status = 'active'").fetchone()[0])
        vs_total = int(conn.execute("SELECT COUNT(*) FROM valueset").fetchone()[0])
        vs_active = int(
            conn.execute("SELECT COUNT(*) FROM valueset WHERE status = 'active'").fetchone()[0])
        concept_total = int(conn.execute("SELECT COUNT(*) FROM codesystem_concept").fetchone()[0])
        ns_total = int(conn.execute("SELECT COUNT(*) FROM namingsystem").fetchone()[0])
        expanded_rows = int(
            conn.execute("SELECT COUNT(*) FROM valueset_expanded_concept").fetchone()[0])
        v2_tables = int(conn.execute("SELECT COUNT(*) FROM v2_table").fetchone()[0])
        return {
            "package_name": meta.get("package_name", "hl7.terminology"),
            "package_version": meta.get("package_version", ""),
            "fhir_version": meta.get("fhir_version", ""),
            "total_indexed": int(meta.get("total_indexed", sum(by_type.values()))),
            "indexed_by_type": by_type,
            "codesystems": cs_total,
            "active_codesystems": cs_active,
            "valuesets": vs_total,
            "active_valuesets": vs_active,
            "concepts": concept_total,
            "namingsystems": ns_total,
            "v2_tables": v2_tables,
            "valueset_expanded_rows": expanded_rows,
        }

    def _filter_clauses(
        self,
        *,
        entry_type: str | None = None,
        domain: str | None = None,
        codesystem_id: str | None = None,
        status: str | None = None,
        active_only: bool | None = None,
        selectable_only: bool | None = None,
        content: str | None = None,
        oid: str | None = None,
    ) -> tuple[list[str], list[Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if entry_type is not None:
            clauses.append("entry_type = ?")
            params.append(entry_type.strip().lower())
        if domain is not None:
            clauses.append("domain = ?")
            params.append(domain.strip().lower())
        if codesystem_id is not None:
            clauses.append("resource_id = ?")
            params.append(codesystem_id.strip())
        if status is not None:
            clauses.append("status = ?")
            params.append(status.strip())
        if active_only is not None:
            clauses.append("is_active = ?")
            params.append(1 if active_only else 0)
        if selectable_only is not None:
            clauses.append("is_selectable = ?")
            params.append(1 if selectable_only else 0)
        if content is not None:
            clauses.append("content = ?")
            params.append(content.strip().lower())
        if oid is not None:
            norm_oid = normalize_oid(oid) or oid.strip()
            clauses.append("oid = ?")
            params.append(norm_oid)
        return clauses, params

    def query(
        self,
        text: str,
        k: int = DEFAULT_TOP_K,
        entry_type: str | None = None,
        domain: str | None = None,
        codesystem_id: str | None = None,
        valueset_id: str | None = None,
        status: str | None = None,
        active_only: bool | None = None,
        selectable_only: bool | None = None,
        content: str | None = None,
        oid: str | None = None,
        rerank: bool = DEFAULT_RERANK,
        rerank_candidates: int = DEFAULT_RERANK_CANDIDATES,
    ) -> list[dict[str, Any]]:
        """Run bilingual hybrid retrieval over HL7 CodeSystems, ValueSets, and Concepts."""
        query_norm = normalize_whitespace(text)
        if not query_norm:
            return []
        k = max(1, min(k, MAX_TOP_K))
        self._ensure_loaded()
        assert self._idx_to_record_id is not None

        conn = self._conn()
        clauses, params = self._filter_clauses(
            entry_type=entry_type,
            domain=domain,
            codesystem_id=codesystem_id,
            status=status,
            active_only=active_only,
            selectable_only=selectable_only,
            content=content,
            oid=oid,
        )
        where_sql = (" WHERE " + " AND ".join(clauses)) if clauses else ""

        vs_allowed_set: set[int] | None = None
        if valueset_id is not None:
            vs_key = valueset_id.strip()
            vs_rows = conn.execute(
                """
                SELECT s.vec_idx
                FROM valueset_expanded_concept vec
                JOIN hl7_summary s
                  ON s.entry_type = 'concept'
                 AND s.resource_id = vec.cs_id
                 AND s.code = vec.code
                WHERE vec.vs_id = ?
                """,
                (vs_key,),
            ).fetchall()
            if not vs_rows:
                return []
            vs_allowed_set = {int(r[0]) for r in vs_rows}

        allowed_indices: np.ndarray | None = None
        allowed_set: set[int] | None = None
        if where_sql or vs_allowed_set is not None:
            if where_sql:
                rows = conn.execute(
                    f"SELECT vec_idx FROM hl7_summary{where_sql}",
                    params,
                ).fetchall()
                base_set = {int(r[0]) for r in rows}
                if vs_allowed_set is not None:
                    base_set &= vs_allowed_set
            else:
                assert vs_allowed_set is not None
                base_set = vs_allowed_set
            if not base_set:
                return []
            sorted_ids = sorted(base_set)
            allowed_indices = np.array(sorted_ids, dtype=np.int64)
            allowed_set = base_set

        def lexical_search_fn(limit: int) -> list[tuple[int, float]]:
            fetch_lim = limit * 4 if vs_allowed_set is not None else limit
            hits = run_fts_search(
                conn,
                "hl7_fts",
                query_norm,
                limit=fetch_lim,
                extra_where=clauses,
                extra_params=params,
            )
            if allowed_set is not None:
                hits = [(idx, score) for idx, score in hits if idx in allowed_set][:limit]
            return hits

        def exact_match_fn() -> set[int]:
            matched: set[int] = set()
            filter_tail = (" AND " + where_sql[len(" WHERE "):]) if where_sql else ""

            # 1. Exact record_id or canonical URL
            rows = conn.execute(
                f"SELECT vec_idx FROM hl7_summary WHERE (record_id = ? OR canonical_url = ?){filter_tail}",
                [query_norm, query_norm, *params],
            ).fetchall()
            matched.update(int(r[0]) for r in rows)

            # 2. Exact OID
            norm_q_oid = normalize_oid(query_norm)
            if norm_q_oid:
                rows = conn.execute(
                    f"SELECT vec_idx FROM hl7_summary WHERE oid = ?{filter_tail}",
                    [norm_q_oid, *params],
                ).fetchall()
                matched.update(int(r[0]) for r in rows)

            # 3. Qualified cs_id#code or cs_id|code
            for sep in ("#", "|"):
                if sep in query_norm:
                    left, right = query_norm.split(sep, 1)
                    rows = conn.execute(
                        f"""SELECT vec_idx FROM hl7_summary
                            WHERE entry_type = 'concept' AND resource_id = ? AND code = ?{filter_tail}""",
                        [left.strip(), right.strip(), *params],
                    ).fetchall()
                    matched.update(int(r[0]) for r in rows)

            # 4. Exact code match (case-sensitive first, then case-insensitive fallback)
            if not matched:
                rows = conn.execute(
                    f"SELECT vec_idx FROM hl7_summary WHERE code = ?{filter_tail}",
                    [query_norm, *params],
                ).fetchall()
                if rows:
                    matched.update(int(r[0]) for r in rows)
                else:
                    rows = conn.execute(
                        f"SELECT vec_idx FROM hl7_summary WHERE LOWER(code) = LOWER(?){filter_tail}",
                        [query_norm, *params],
                    ).fetchall()
                    matched.update(int(r[0]) for r in rows)

            if allowed_set is not None:
                matched &= allowed_set
            return matched

        def fetch_docs_fn(indices: list[int]) -> dict[int, str]:
            if not indices:
                return {}
            placeholders = ",".join("?" for _ in indices)
            doc_rows = conn.execute(
                f"SELECT vec_idx, rerank_doc FROM hl7_summary WHERE vec_idx IN ({placeholders})",
                indices,
            ).fetchall()
            return {int(r[0]): str(r[1]) for r in doc_rows}

        hits = run_hybrid_retrieval(
            query=query_norm,
            k=k,
            rerank=rerank,
            rerank_candidates=rerank_candidates,
            query_instruction=HL7_QUERY_INSTRUCTION,
            rerank_instruction=HL7_RERANK_INSTRUCTION,
            embedder=self._get_embedder(),
            reranker=self._get_reranker() if rerank else None,
            vector_store=self.vectors,
            idx_to_code=self._idx_to_record_id,
            allowed_indices=allowed_indices,
            lexical_search_fn=lexical_search_fn,
            exact_match_fn=exact_match_fn,
            fetch_docs_fn=fetch_docs_fn,
            prior_by_idx=self._priors,
            allowed_set=allowed_set,
            exact_vector_search=bool(allowed_indices is not None),
        )
        if not hits:
            return []

        hit_indices = [h.vec_idx for h in hits]
        placeholders = ",".join("?" for _ in hit_indices)
        meta_rows = conn.execute(
            f"""
            SELECT vec_idx, record_id, entry_type, resource_id, code, canonical_url,
                   title, cs_title, domain, status, is_active, is_selectable,
                   content, oid, description
            FROM hl7_summary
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
                "entry_type": str(row[2]),
                "resource_id": str(row[3]),
                "code": str(row[4]),
                "url": str(row[5]),
                "title": str(row[6]),
                "codesystem_title": str(row[7]) or None,
                "domain": str(row[8]),
                "status": str(row[9]),
                "is_active": bool(row[10]),
                "is_selectable": bool(row[11]),
                "content": str(row[12]) or None,
                "oid": str(row[13]) or None,
                "description": str(row[14]) or None,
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

    def get_codesystem(self, cs_id: str, concept_limit: int = 100) -> dict[str, Any] | None:
        """Retrieve metadata, referencing ValueSets, and sample concepts for a CodeSystem."""
        conn = self._conn()
        row = conn.execute(
            "SELECT * FROM codesystem WHERE id = ? OR url = ?",
            (cs_id.strip(), cs_id.strip()),
        ).fetchone()
        if row is None:
            return None
        resolved_id = str(row["id"])
        concepts = conn.execute(
            """
            SELECT code, display, definition, status, is_abstract, not_selectable,
                   nested_parent_code, nested_depth
            FROM codesystem_concept
            WHERE cs_id = ?
            ORDER BY nested_depth, code
            LIMIT ?
            """,
            (resolved_id, max(1, min(concept_limit, 500))),
        ).fetchall()
        ref_vs = conn.execute(
            """
            SELECT DISTINCT v.id, v.title, v.status
            FROM valueset_compose_rule r
            JOIN valueset v ON v.id = r.vs_id
            WHERE r.system_url = ?
            ORDER BY v.id
            """,
            (str(row["url"]),),
        ).fetchall()
        return {
            "id":
                resolved_id,
            "url":
                str(row["url"]),
            "version":
                str(row["version"] or ""),
            "name":
                str(row["name"] or ""),
            "title":
                str(row["title"] or ""),
            "status":
                str(row["status"]),
            "content":
                str(row["content"]),
            "domain":
                str(row["domain"]),
            "domains":
                json.loads(row["domains_json"] or "[]"),
            "description":
                str(row["description"] or ""),
            "publisher":
                str(row["publisher"] or ""),
            "hierarchy_meaning":
                str(row["hierarchy_meaning"] or "") or None,
            "case_sensitive":
                None if row["case_sensitive"] is None else bool(row["case_sensitive"]),
            "compositional":
                None if row["compositional"] is None else bool(row["compositional"]),
            "value_set":
                str(row["value_set"] or "") or None,
            "oid":
                str(row["oid"] or "") or None,
            "workgroup":
                str(row["workgroup"] or "") or None,
            "fmm":
                str(row["fmm"] or "") or None,
            "concept_count":
                int(row["concept_count"]),
            "referencing_valuesets": [{
                "id": str(v[0]),
                "title": str(v[1] or ""),
                "status": str(v[2]),
            } for v in ref_vs],
            "concepts": [{
                "code": str(c[0]),
                "display": str(c[1] or ""),
                "definition": str(c[2] or "") or None,
                "status": str(c[3]),
                "is_abstract": bool(c[4]),
                "not_selectable": bool(c[5]),
                "nested_parent_code": c[6],
                "nested_depth": int(c[7]),
            } for c in concepts],
        }

    def get_concept(self, cs_id: str, code: str) -> dict[str, Any] | None:
        """Inspect a specific concept inside a CodeSystem, its properties, hierarchy, and ValueSets."""
        conn = self._conn()
        cs_row = conn.execute(
            "SELECT id, url, title, domain FROM codesystem WHERE id = ? OR url = ?",
            (cs_id.strip(), cs_id.strip()),
        ).fetchone()
        if cs_row is None:
            return None
        resolved_cs = str(cs_row["id"])
        row = conn.execute(
            "SELECT * FROM codesystem_concept WHERE cs_id = ? AND code = ?",
            (resolved_cs, code.strip()),
        ).fetchone()
        if row is None:
            return None
        resolved_code = str(row["code"])

        parents = conn.execute(
            """
            SELECT h.parent_code, h.source, c.display
            FROM concept_hierarchy h
            LEFT JOIN codesystem_concept c
              ON c.cs_id = h.cs_id AND c.code = h.parent_code
            WHERE h.cs_id = ? AND h.child_code = ?
            ORDER BY h.source, h.parent_code
            """,
            (resolved_cs, resolved_code),
        ).fetchall()
        children = conn.execute(
            """
            SELECT h.child_code, h.source, c.display
            FROM concept_hierarchy h
            LEFT JOIN codesystem_concept c
              ON c.cs_id = h.cs_id AND c.code = h.child_code
            WHERE h.cs_id = ? AND h.parent_code = ?
            ORDER BY h.source, h.child_code
            """,
            (resolved_cs, resolved_code),
        ).fetchall()
        in_valuesets = conn.execute(
            """
            SELECT vec.vs_id, v.title, v.status
            FROM valueset_expanded_concept vec
            JOIN valueset v ON v.id = vec.vs_id
            WHERE vec.cs_id = ? AND vec.code = ?
            ORDER BY vec.vs_id
            """,
            (resolved_cs, resolved_code),
        ).fetchall()

        return {
            "record_id":
                f"concept:{resolved_cs}#{resolved_code}",
            "codesystem_id":
                resolved_cs,
            "codesystem_url":
                str(cs_row["url"]),
            "codesystem_title":
                str(cs_row["title"] or ""),
            "domain":
                str(cs_row["domain"]),
            "code":
                resolved_code,
            "display":
                str(row["display"] or ""),
            "definition":
                str(row["definition"] or "") or None,
            "status":
                str(row["status"]),
            "is_abstract":
                bool(row["is_abstract"]),
            "not_selectable":
                bool(row["not_selectable"]),
            "nested_parent_code":
                row["nested_parent_code"],
            "nested_depth":
                int(row["nested_depth"]),
            "properties":
                json.loads(row["properties_json"] or "{}"),
            "designations":
                json.loads(row["designations_json"] or "[]"),
            "parents": [{
                "code": str(p[0]),
                "source": str(p[1]),
                "display": str(p[2] or ""),
            } for p in parents],
            "children": [{
                "code": str(ch[0]),
                "source": str(ch[1]),
                "display": str(ch[2] or ""),
            } for ch in children],
            "valuesets": [{
                "id": str(v[0]),
                "title": str(v[1] or ""),
                "status": str(v[2]),
            } for v in in_valuesets],
        }

    def get_concept_hierarchy(
        self,
        cs_id: str,
        code: str,
        direction: str = "both",
        max_depth: int = 3,
        limit: int = 50,
    ) -> dict[str, Any] | None:
        """Traverse unified nested + subsumedBy hierarchy for a CodeSystem concept."""
        conn = self._conn()
        cs_row = conn.execute(
            "SELECT id, title FROM codesystem WHERE id = ? OR url = ?",
            (cs_id.strip(), cs_id.strip()),
        ).fetchone()
        if cs_row is None:
            return None
        resolved_cs = str(cs_row["id"])
        target = conn.execute(
            "SELECT code, display, status FROM codesystem_concept WHERE cs_id = ? AND code = ?",
            (resolved_cs, code.strip()),
        ).fetchone()
        if target is None:
            return None
        root_code = str(target["code"])

        def _bfs(up: bool) -> list[dict[str, Any]]:
            visited: set[str] = {root_code}
            queue: collections.deque[tuple[str, int]] = collections.deque([(root_code, 0)])
            nodes: list[dict[str, Any]] = []
            while queue and len(nodes) < limit:
                cur, depth = queue.popleft()
                if depth >= max_depth:
                    continue
                if up:
                    sql = """
                        SELECT DISTINCT h.parent_code, c.display, c.status, h.source
                        FROM concept_hierarchy h
                        LEFT JOIN codesystem_concept c
                          ON c.cs_id = h.cs_id AND c.code = h.parent_code
                        WHERE h.cs_id = ? AND h.child_code = ?
                        ORDER BY h.parent_code
                    """
                else:
                    sql = """
                        SELECT DISTINCT h.child_code, c.display, c.status, h.source
                        FROM concept_hierarchy h
                        LEFT JOIN codesystem_concept c
                          ON c.cs_id = h.cs_id AND c.code = h.child_code
                        WHERE h.cs_id = ? AND h.parent_code = ?
                        ORDER BY h.child_code
                    """
                for rel_code, disp, st, src in conn.execute(sql, (resolved_cs, cur)).fetchall():
                    rc = str(rel_code)
                    if rc in visited:
                        continue
                    visited.add(rc)
                    nodes.append({
                        "code": rc,
                        "display": str(disp or ""),
                        "status": str(st or ""),
                        "depth": depth + 1,
                        "source": str(src),
                    })
                    queue.append((rc, depth + 1))
                    if len(nodes) >= limit:
                        break
            return nodes

        out: dict[str, Any] = {
            "codesystem_id": resolved_cs,
            "codesystem_title": str(cs_row["title"] or ""),
            "code": root_code,
            "display": str(target["display"] or ""),
            "status": str(target["status"]),
        }
        if direction in {"ancestors", "both"}:
            out["ancestors"] = _bfs(up=True)
        if direction in {"descendants", "both"}:
            out["descendants"] = _bfs(up=False)
        return out

    def get_valueset(self, vs_id: str) -> dict[str, Any] | None:
        """Retrieve ValueSet metadata, compose rules, and expansion counts."""
        conn = self._conn()
        row = conn.execute(
            "SELECT * FROM valueset WHERE id = ? OR url = ?",
            (vs_id.strip(), vs_id.strip()),
        ).fetchone()
        if row is None:
            return None
        resolved_id = str(row["id"])
        rules = conn.execute(
            """
            SELECT clause_type, system_url, system_version, is_internal_system,
                   filter_json, value_sets_json, explicit_concept_count
            FROM valueset_compose_rule
            WHERE vs_id = ?
            ORDER BY id
            """,
            (resolved_id,),
        ).fetchall()
        return {
            "id":
                resolved_id,
            "url":
                str(row["url"]),
            "version":
                str(row["version"] or ""),
            "name":
                str(row["name"] or ""),
            "title":
                str(row["title"] or ""),
            "status":
                str(row["status"]),
            "domain":
                str(row["domain"]),
            "domains":
                json.loads(row["domains_json"] or "[]"),
            "description":
                str(row["description"] or ""),
            "publisher":
                str(row["publisher"] or ""),
            "immutable":
                None if row["immutable"] is None else bool(row["immutable"]),
            "oid":
                str(row["oid"] or "") or None,
            "workgroup":
                str(row["workgroup"] or "") or None,
            "explicit_count":
                int(row["explicit_count"]),
            "filter_count":
                int(row["filter_count"]),
            "exclude_count":
                int(row["exclude_count"]),
            "expanded_count":
                int(row["expanded_count"]),
            "has_external_rules":
                bool(row["has_external_rules"]),
            "compose_rules": [{
                "clause_type": str(r[0]),
                "system_url": str(r[1] or "") or None,
                "system_version": str(r[2] or "") or None,
                "is_internal_system": bool(r[3]),
                "filters": json.loads(r[4] or "[]"),
                "imported_valuesets": json.loads(r[5] or "[]"),
                "explicit_concept_count": int(r[6]),
            } for r in rules],
        }

    def expand_valueset(
        self,
        vs_id: str,
        filter_text: str | None = None,
        offset: int = 0,
        count: int = 100,
    ) -> dict[str, Any] | None:
        """Return paginated materialized expansion rows for a ValueSet."""
        conn = self._conn()
        vs_row = conn.execute(
            "SELECT id, url, title, status, expanded_count, has_external_rules FROM valueset WHERE id = ? OR url = ?",
            (vs_id.strip(), vs_id.strip()),
        ).fetchone()
        if vs_row is None:
            return None
        resolved_id = str(vs_row["id"])
        offset = max(0, offset)
        count = max(1, min(count, 500))

        where = ["vs_id = ?"]
        params: list[Any] = [resolved_id]
        if filter_text and filter_text.strip():
            like = f"%{filter_text.strip()}%"
            where.append("(code LIKE ? OR display LIKE ?)")
            params.extend([like, like])
        where_sql = " WHERE " + " AND ".join(where)

        total_matching = int(
            conn.execute(f"SELECT COUNT(*) FROM valueset_expanded_concept{where_sql}",
                         params).fetchone()[0])
        rows = conn.execute(
            f"""
            SELECT system_url, cs_id, code, display
            FROM valueset_expanded_concept{where_sql}
            ORDER BY system_url, code
            LIMIT ? OFFSET ?
            """,
            [*params, count, offset],
        ).fetchall()
        return {
            "id":
                resolved_id,
            "url":
                str(vs_row["url"]),
            "title":
                str(vs_row["title"] or ""),
            "status":
                str(vs_row["status"]),
            "has_external_rules":
                bool(vs_row["has_external_rules"]),
            "total":
                total_matching,
            "offset":
                offset,
            "count":
                len(rows),
            "contains": [{
                "system": str(r[0]),
                "codesystem_id": r[1],
                "code": str(r[2]),
                "display": str(r[3] or ""),
            } for r in rows],
        }

    def lookup_v2_table(self, table_id: str) -> dict[str, Any] | None:
        """Look up an HL7 v2 table entry from CodeSystem-v2-tables and linked CS/VS."""
        raw = table_id.strip()
        if raw.lower().startswith("v2-"):
            raw = raw[3:]
        if raw.isdigit():
            raw = raw.zfill(4)
        conn = self._conn()
        row = conn.execute("SELECT * FROM v2_table WHERE table_id = ?", (raw,)).fetchone()
        if row is None:
            return None
        return {
            "table_id": str(row["table_id"]),
            "display": str(row["display"] or ""),
            "definition": str(row["definition"] or "") or None,
            "table_oid": str(row["table_oid"] or "") or None,
            "cs_oid": str(row["cs_oid"] or "") or None,
            "cs_uri": str(row["cs_uri"] or "") or None,
            "vs_oid": str(row["vs_oid"] or "") or None,
            "vs_uri": str(row["vs_uri"] or "") or None,
            "table_type": str(row["table_type"] or "") or None,
            "where_used": str(row["where_used"] or "") or None,
            "steward": str(row["steward"] or "") or None,
            "vocab_domain": str(row["vocab_domain"] or "") or None,
            "version_introduced": str(row["version_introduced"] or "") or None,
            "version_csvs_introduced": str(row["version_csvs_introduced"] or "") or None,
            "has_codesystem": bool(row["has_codesystem"]),
        }

    def lookup_oid(self, oid_or_uri: str) -> dict[str, Any] | None:
        """Resolve an OID (or urn:oid:...) or URI across CodeSystem, ValueSet, and NamingSystem."""
        raw = oid_or_uri.strip()
        if not raw:
            return None
        norm = normalize_oid(raw)
        lookup_val = norm or raw
        conn = self._conn()

        cs_rows = conn.execute(
            "SELECT id, url, title, status, oid FROM codesystem WHERE oid = ? OR url = ?",
            (lookup_val, raw),
        ).fetchall()
        vs_rows = conn.execute(
            "SELECT id, url, title, status, oid FROM valueset WHERE oid = ? OR url = ?",
            (lookup_val, raw),
        ).fetchall()
        ns_rows = conn.execute(
            """
            SELECT DISTINCT n.id, n.url, n.title, n.status, n.kind, n.linked_cs_id,
                   u.type, u.value, u.preferred
            FROM namingsystem_uid u
            JOIN namingsystem n ON n.id = u.ns_id
            WHERE u.value = ?
            ORDER BY n.status, n.id
            """,
            (lookup_val,),
        ).fetchall()

        if not (cs_rows or vs_rows or ns_rows):
            return None
        return {
            "query":
                raw,
            "normalized_oid":
                norm,
            "codesystems": [{
                "id": str(r[0]),
                "url": str(r[1]),
                "title": str(r[2] or ""),
                "status": str(r[3]),
                "oid": str(r[4] or ""),
            } for r in cs_rows],
            "valuesets": [{
                "id": str(r[0]),
                "url": str(r[1]),
                "title": str(r[2] or ""),
                "status": str(r[3]),
                "oid": str(r[4] or ""),
            } for r in vs_rows],
            "namingsystems": [{
                "id": str(r[0]),
                "url": str(r[1]),
                "title": str(r[2] or ""),
                "status": str(r[3]),
                "kind": str(r[4]),
                "linked_cs_id": r[5],
                "matched_type": str(r[6]),
                "matched_value": str(r[7]),
                "preferred": None if r[8] is None else bool(r[8]),
            } for r in ns_rows],
        }
