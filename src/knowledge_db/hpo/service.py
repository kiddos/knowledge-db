"""Runtime query, graph traversal, and cross-reference lookup service for HPO."""

from __future__ import annotations

import collections
import json
import math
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
    HPO_QUERY_INSTRUCTION,
    HPO_RERANK_INSTRUCTION,
    HPO_SQLITE_PATH,
    HPO_USEARCH_PATH,
    HPO_VECTORS_PATH,
    MAX_TOP_K,
)
from knowledge_db.hybrid import (
    VectorStore,
    open_readonly_sqlite,
    run_fts_search,
    run_hybrid_retrieval,
    warm_sqlite_tables,
)

HPO_ROOT_ID = "HP:0000001"
_HP_ID_RE = re.compile(r"^(?:HP[:_]?)?(\d{7})$", re.IGNORECASE)


def normalize_hp_id(raw: str) -> str | None:
    """Normalize 'HP:0000003', 'HP0000003', 'HP_0000003', or '0000003' to 'HP:0000003'."""
    match = _HP_ID_RE.match(raw.strip())
    if not match:
        return None
    return f"HP:{match.group(1)}"


class HpoService:
    """Thread-safe service for HPO semantic + lexical + graph retrieval."""

    def __init__(
        self,
        sqlite_path: pathlib.Path = HPO_SQLITE_PATH,
        usearch_path: pathlib.Path = HPO_USEARCH_PATH,
        vectors_path: pathlib.Path = HPO_VECTORS_PATH,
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
        self._code_to_idx: dict[str, int] = {}
        self._graph_priors: dict[int, float] = {}

    def _conn(self) -> sqlite3.Connection:
        conn: sqlite3.Connection | None = getattr(self._local, "conn", None)
        if conn is None:
            conn = open_readonly_sqlite(
                self.sqlite_path,
                not_found_label="HPO SQLite database",
            )
            self._local.conn = conn
        return conn

    def warm_cache(self) -> None:
        """Eagerly load metadata and sequentially warm hot SQLite pages."""
        self._ensure_loaded()
        warm_sqlite_tables(self._conn(), "term_summary", "hpo_fts")

    def _ensure_loaded(self) -> None:
        if self._idx_to_code is not None:
            return
        with self._init_lock:
            if self._idx_to_code is not None:
                return
            conn = self._conn()
            rows = conn.execute("SELECT vec_idx, id, child_count FROM term_summary").fetchall()
            idx_to_code: dict[int, str] = {}
            code_to_idx: dict[str, int] = {}
            priors: dict[int, float] = {}
            for r in rows:
                vidx = int(r["vec_idx"])
                tid = str(r["id"])
                cnt = int(r["child_count"])
                idx_to_code[vidx] = tid
                code_to_idx[tid] = vidx
                if tid == HPO_ROOT_ID:
                    priors[vidx] = -0.5
                elif cnt > 0:
                    priors[vidx] = 0.075 * math.log1p(min(cnt, 50))
            self._idx_to_code = idx_to_code
            self._code_to_idx = code_to_idx
            self._graph_priors = priors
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

    def _resolve_hp_id(self, conn: sqlite3.Connection,
                       raw_id: str) -> tuple[str | None, str | None]:
        """Resolve an HP ID or alt_id to (canonical_id, resolved_from_alt_id)."""
        norm = normalize_hp_id(raw_id)
        if norm is None:
            return None, None
        row = conn.execute("SELECT id, is_obsolete FROM term WHERE id = ?", (norm,)).fetchone()
        if row is not None and int(row["is_obsolete"]) == 0:
            return str(row["id"]), None
        alt_row = conn.execute("SELECT term_id FROM term_alt_id WHERE alt_id = ?",
                               (norm,)).fetchone()
        if alt_row is not None:
            return str(alt_row["term_id"]), norm
        if row is not None:
            return str(row["id"]), None
        return None, None

    def stats(self) -> dict[str, Any]:
        """Return HPO database statistics and top-level branch counts."""
        conn = self._conn()
        active_count = conn.execute("SELECT COUNT(*) FROM term_summary").fetchone()[0]
        total_count = conn.execute("SELECT COUNT(*) FROM term").fetchone()[0]
        obsolete_count = conn.execute(
            "SELECT COUNT(*) FROM term WHERE is_obsolete = 1").fetchone()[0]
        branches = self.list_branches()
        return {
            "total_terms": int(total_count),
            "active_terms_indexed": int(active_count),
            "obsolete_terms": int(obsolete_count),
            "top_branches": branches["top_branches"],
        }

    def list_branches(self) -> dict[str, list[dict[str, Any]]]:
        """Return top-level branches and 23 organ-system sub-branches with term counts."""
        conn = self._conn()
        top_rows = conn.execute("""
            SELECT branch_id, branch_name, COUNT(DISTINCT term_id) AS term_count
            FROM term_branch
            WHERE branch_kind = 'top'
            GROUP BY branch_id, branch_name
            ORDER BY term_count DESC
            """).fetchall()
        organ_rows = conn.execute("""
            SELECT branch_id, branch_name, COUNT(DISTINCT term_id) AS term_count
            FROM term_branch
            WHERE branch_kind = 'organ_system'
            GROUP BY branch_id, branch_name
            ORDER BY term_count DESC
            """).fetchall()
        return {
            "top_branches": [{
                "id": str(r["branch_id"]),
                "name": str(r["branch_name"]),
                "term_count": int(r["term_count"]),
            } for r in top_rows],
            "organ_system_branches": [{
                "id": str(r["branch_id"]),
                "name": str(r["branch_name"]),
                "term_count": int(r["term_count"]),
            } for r in organ_rows],
        }

    def _allowed_indices(
        self,
        conn: sqlite3.Connection,
        *,
        branch: str | None = None,
        organ_system: str | None = None,
        ancestor: str | None = None,
        leaf_only: bool | None = None,
        has_xref: bool | None = None,
    ) -> set[int] | None:
        allowed: set[int] | None = None

        def _intersect(candidate_ids: set[int]) -> None:
            nonlocal allowed
            allowed = candidate_ids if allowed is None else (allowed & candidate_ids)

        if branch:
            norm_b = normalize_hp_id(branch)
            if norm_b:
                rows = conn.execute(
                    """
                    SELECT DISTINCT ts.vec_idx
                    FROM term_branch tb
                    JOIN term_summary ts ON ts.id = tb.term_id
                    WHERE tb.branch_kind = 'top' AND tb.branch_id = ?
                    """,
                    (norm_b,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT DISTINCT ts.vec_idx
                    FROM term_branch tb
                    JOIN term_summary ts ON ts.id = tb.term_id
                    WHERE tb.branch_kind = 'top' AND LOWER(tb.branch_name) = LOWER(?)
                    """,
                    (branch.strip(),),
                ).fetchall()
            _intersect({int(r[0]) for r in rows})

        if organ_system:
            norm_o = normalize_hp_id(organ_system)
            if norm_o:
                rows = conn.execute(
                    """
                    SELECT DISTINCT ts.vec_idx
                    FROM term_branch tb
                    JOIN term_summary ts ON ts.id = tb.term_id
                    WHERE tb.branch_kind = 'organ_system' AND tb.branch_id = ?
                    """,
                    (norm_o,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT DISTINCT ts.vec_idx
                    FROM term_branch tb
                    JOIN term_summary ts ON ts.id = tb.term_id
                    WHERE tb.branch_kind = 'organ_system' AND LOWER(tb.branch_name) = LOWER(?)
                    """,
                    (organ_system.strip(),),
                ).fetchall()
            _intersect({int(r[0]) for r in rows})

        if ancestor:
            canon, _ = self._resolve_hp_id(conn, ancestor)
            if canon is None:
                return set()
            desc = self._bfs_descendant_ids(conn, canon)
            desc.add(canon)
            _intersect({self._code_to_idx[c] for c in desc if c in self._code_to_idx})

        if leaf_only is not None:
            flag = 1 if leaf_only else 0
            rows = conn.execute(
                "SELECT vec_idx FROM term_summary WHERE is_leaf = ?",
                (flag,),
            ).fetchall()
            _intersect({int(r[0]) for r in rows})

        if has_xref is not None:
            flag = 1 if has_xref else 0
            rows = conn.execute(
                "SELECT vec_idx FROM term_summary WHERE has_xref = ?",
                (flag,),
            ).fetchall()
            _intersect({int(r[0]) for r in rows})

        return allowed

    def _bfs_descendant_ids(self, conn: sqlite3.Connection, root_id: str) -> set[str]:
        visited: set[str] = set()
        queue: collections.deque[str] = collections.deque([root_id])
        while queue:
            cur = queue.popleft()
            rows = conn.execute(
                "SELECT child_id FROM term_is_a WHERE parent_id = ?",
                (cur,),
            ).fetchall()
            for r in rows:
                cid = str(r[0])
                if cid not in visited:
                    visited.add(cid)
                    queue.append(cid)
        return visited

    def query(
        self,
        text: str,
        k: int = DEFAULT_TOP_K,
        branch: str | None = None,
        organ_system: str | None = None,
        ancestor: str | None = None,
        leaf_only: bool | None = None,
        has_xref: bool | None = None,
        rerank: bool = DEFAULT_RERANK,
        rerank_candidates: int = DEFAULT_RERANK_CANDIDATES,
        embedder: object | None = None,
    ) -> list[dict[str, Any]]:
        """Query HPO terms with hybrid dense + FTS5 + graph centrality retrieval."""
        clean = text.strip()
        if not clean:
            return []
        k = max(1, min(int(k), MAX_TOP_K))
        self._ensure_loaded()
        assert self._idx_to_code is not None
        conn = self._conn()

        allowed_indices = self._allowed_indices(
            conn,
            branch=branch,
            organ_system=organ_system,
            ancestor=ancestor,
            leaf_only=leaf_only,
            has_xref=has_xref,
        )
        if allowed_indices is not None and not allowed_indices:
            return []

        def exact_match_fn() -> set[int]:
            matches: set[int] = set()
            canon, _ = self._resolve_hp_id(conn, clean)
            if canon is not None and canon in self._code_to_idx:
                matches.add(self._code_to_idx[canon])
            if ":" in clean:
                xref_rows = conn.execute(
                    """
                    SELECT ts.vec_idx
                    FROM term_xref tx
                    JOIN term_summary ts ON ts.id = tx.term_id
                    WHERE UPPER(tx.xref) = UPPER(?)
                    """,
                    (clean,),
                ).fetchall()
                matches.update(int(r[0]) for r in xref_rows)
            if allowed_indices is not None:
                matches &= allowed_indices
            return matches

        def lexical_search_fn(limit: int) -> list[tuple[int, float]]:
            fetch_limit = limit if allowed_indices is None else min(limit * 4, 400)
            hits = run_fts_search(conn, "hpo_fts", clean, fetch_limit)
            if allowed_indices is not None:
                hits = [(vidx, score) for vidx, score in hits if vidx in allowed_indices]
            return hits[:limit]

        def fetch_docs_fn(indices: list[int]) -> dict[int, str]:
            if not indices:
                return {}
            placeholders = ",".join("?" for _ in indices)
            rows = conn.execute(
                f"SELECT vec_idx, rerank_doc FROM term_summary WHERE vec_idx IN ({placeholders})",
                indices,
            ).fetchall()
            return {int(r["vec_idx"]): str(r["rerank_doc"]) for r in rows}

        allowed_arr = (np.fromiter(allowed_indices, dtype=np.int64)
                       if allowed_indices is not None else None)
        active_embedder = embedder if embedder is not None else self._get_embedder()
        ranked = run_hybrid_retrieval(
            query=clean,
            k=k,
            rerank=rerank,
            rerank_candidates=rerank_candidates,
            query_instruction=HPO_QUERY_INSTRUCTION,
            rerank_instruction=HPO_RERANK_INSTRUCTION,
            embedder=active_embedder,
            reranker=self._get_reranker() if rerank else None,
            vector_store=self.vectors,
            idx_to_code=self._idx_to_code,
            allowed_indices=allowed_arr,
            allowed_set=allowed_indices,
            lexical_search_fn=lexical_search_fn,
            exact_match_fn=exact_match_fn,
            fetch_docs_fn=fetch_docs_fn,
            prior_by_idx=self._graph_priors,
        )
        if not ranked:
            return []

        placeholders = ",".join("?" for _ in ranked)
        rows = conn.execute(
            f"""
            SELECT vec_idx, id, name, definition, comment, top_branch_id, top_branch_name,
                   is_leaf, child_count, synonyms_json, xrefs_json, alt_ids_json, branches_json
            FROM term_summary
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
                "code": str(row["id"]),
                "id": str(row["id"]),
                "name": str(row["name"]),
                "definition": row["definition"],
                "comment": row["comment"],
                "top_branch_id": row["top_branch_id"],
                "top_branch_name": row["top_branch_name"],
                "is_leaf": bool(row["is_leaf"]),
                "child_count": int(row["child_count"]),
                "synonyms": json.loads(row["synonyms_json"]),
                "xrefs": json.loads(row["xrefs_json"]),
                "alt_ids": json.loads(row["alt_ids_json"]),
                "branches": json.loads(row["branches_json"]),
                "score": hit.final_score,
                "scores": {
                    "dense": hit.dense_score,
                    "lexical": hit.lexical_score,
                    "rrf": hit.rrf_score,
                    "rerank": hit.rerank_score,
                    "exact_match": hit.exact_match,
                },
            })
        return output

    def get_term(self, hp_id: str) -> dict[str, Any] | None:
        """Retrieve full HPO term details, resolving alt_ids transparently."""
        conn = self._conn()
        canon, resolved_from = self._resolve_hp_id(conn, hp_id)
        if canon is None:
            return None

        row = conn.execute(
            """
            SELECT id, name, definition, comment, is_obsolete, is_leaf,
                   top_branch_id, top_branch_name, child_count
            FROM term
            WHERE id = ?
            """,
            (canon,),
        ).fetchone()
        if row is None:
            return None

        parents = [{
            "id": str(r["id"]),
            "name": str(r["name"]),
        } for r in conn.execute(
            """
            SELECT t.id, t.name
            FROM term_is_a ia
            JOIN term t ON t.id = ia.parent_id
            WHERE ia.child_id = ?
            ORDER BY t.id
            """,
            (canon,),
        ).fetchall()]

        children = [{
            "id": str(r["id"]),
            "name": str(r["name"]),
        } for r in conn.execute(
            """
            SELECT t.id, t.name
            FROM term_is_a ia
            JOIN term t ON t.id = ia.child_id
            WHERE ia.parent_id = ?
            ORDER BY t.id
            """,
            (canon,),
        ).fetchall()]

        synonyms = [{
            "synonym": str(r["synonym"]),
            "scope": str(r["scope"]),
            "type": r["synonym_type"],
        } for r in conn.execute(
            "SELECT synonym, scope, synonym_type FROM term_synonym WHERE term_id = ?",
            (canon,),
        ).fetchall()]

        xrefs = [
            str(r["xref"]) for r in conn.execute(
                "SELECT xref FROM term_xref WHERE term_id = ? ORDER BY xref",
                (canon,),
            ).fetchall()
        ]
        alt_ids = [
            str(r["alt_id"]) for r in conn.execute(
                "SELECT alt_id FROM term_alt_id WHERE term_id = ? ORDER BY alt_id",
                (canon,),
            ).fetchall()
        ]
        subsets = [
            str(r["subset"]) for r in conn.execute(
                "SELECT subset FROM term_subset WHERE term_id = ? ORDER BY subset",
                (canon,),
            ).fetchall()
        ]

        branch_rows = conn.execute(
            "SELECT branch_id, branch_name, branch_kind FROM term_branch WHERE term_id = ? ORDER BY branch_id",
            (canon,),
        ).fetchall()
        branches = [{
            "id": str(r["branch_id"]),
            "name": str(r["branch_name"]),
            "kind": str(r["branch_kind"]),
        } for r in branch_rows]

        replace_rows = conn.execute(
            "SELECT target_id, relation FROM term_replace WHERE obsolete_id = ? ORDER BY relation, target_id",
            (canon,),
        ).fetchall()
        replaced_by = [
            str(r["target_id"]) for r in replace_rows if str(r["relation"]) == "replaced_by"
        ]
        consider = [str(r["target_id"]) for r in replace_rows if str(r["relation"]) == "consider"]

        return {
            "id": str(row["id"]),
            "name": str(row["name"]),
            "definition": row["definition"],
            "comment": row["comment"],
            "is_obsolete": bool(row["is_obsolete"]),
            "is_leaf": bool(row["is_leaf"]),
            "top_branch_id": row["top_branch_id"],
            "top_branch_name": row["top_branch_name"],
            "child_count": int(row["child_count"]),
            "resolved_from_alt_id": resolved_from,
            "parents": parents,
            "children": children,
            "synonyms": synonyms,
            "xrefs": xrefs,
            "alt_ids": alt_ids,
            "subsets": subsets,
            "branches": branches,
            "replaced_by": replaced_by,
            "consider": consider,
        }

    def get_hierarchy(
        self,
        hp_id: str,
        direction: str = "ancestors",
        max_depth: int = 5,
        limit: int = 200,
    ) -> dict[str, Any] | None:
        """BFS traversal of HPO is_a ancestors or descendants."""
        conn = self._conn()
        canon, resolved_from = self._resolve_hp_id(conn, hp_id)
        if canon is None:
            return None
        root_row = conn.execute(
            "SELECT id, name FROM term WHERE id = ?",
            (canon,),
        ).fetchone()
        if root_row is None:
            return None

        if direction not in {"ancestors", "descendants"}:
            raise ValueError("direction must be 'ancestors' or 'descendants'")

        max_depth = max(1, min(int(max_depth), 20))
        limit = max(1, min(int(limit), 1000))

        sql = ("SELECT parent_id FROM term_is_a WHERE child_id = ?" if direction == "ancestors" else
               "SELECT child_id FROM term_is_a WHERE parent_id = ?")

        visited: dict[str, int] = {canon: 0}
        queue: collections.deque[tuple[str, int]] = collections.deque([(canon, 0)])
        nodes: list[dict[str, Any]] = []

        while queue and len(nodes) < limit:
            cur_id, depth = queue.popleft()
            if depth >= max_depth:
                continue
            next_ids = [str(r[0]) for r in conn.execute(sql, (cur_id,)).fetchall()]
            if not next_ids:
                continue
            placeholders = ",".join("?" for _ in next_ids)
            name_map = {
                str(r["id"]): str(r["name"]) for r in conn.execute(
                    f"SELECT id, name FROM term WHERE id IN ({placeholders})",
                    next_ids,
                ).fetchall()
            }
            for nid in sorted(next_ids):
                if nid in visited:
                    continue
                visited[nid] = depth + 1
                nodes.append({
                    "id": nid,
                    "name": name_map.get(nid, ""),
                    "depth": depth + 1,
                })
                queue.append((nid, depth + 1))
                if len(nodes) >= limit:
                    break

        return {
            "id": str(root_row["id"]),
            "name": str(root_row["name"]),
            "resolved_from_alt_id": resolved_from,
            "direction": direction,
            "max_depth": max_depth,
            "nodes": nodes,
        }

    def lookup_xref(self, xref_code: str) -> dict[str, Any]:
        """Reverse lookup from an external xref (e.g. 'ICD-10:Q21.0' or 'Q21.0') to HPO terms."""
        clean = xref_code.strip()
        if not clean:
            return {"query": clean, "matches": []}
        conn = self._conn()
        if ":" in clean:
            rows = conn.execute(
                """
                SELECT DISTINCT t.id, t.name, t.top_branch_name, t.is_obsolete, tx.xref
                FROM term_xref tx
                JOIN term t ON t.id = tx.term_id
                WHERE UPPER(tx.xref) = UPPER(?)
                ORDER BY t.is_obsolete ASC, t.id ASC
                """,
                (clean,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT DISTINCT t.id, t.name, t.top_branch_name, t.is_obsolete, tx.xref
                FROM term_xref tx
                JOIN term t ON t.id = tx.term_id
                WHERE UPPER(tx.code) = UPPER(?)
                ORDER BY t.is_obsolete ASC, t.id ASC
                """,
                (clean,),
            ).fetchall()

        return {
            "query":
                clean,
            "matches": [{
                "id": str(r["id"]),
                "name": str(r["name"]),
                "top_branch_name": r["top_branch_name"],
                "is_obsolete": bool(r["is_obsolete"]),
                "xref": str(r["xref"]),
            } for r in rows],
        }
