"""SNOMED-CT hybrid search, concept inspection, hierarchy traversal, and ICD-10 lookup."""

from __future__ import annotations

import json
import math
import pathlib
import sqlite3
import threading
from typing import Any

import numpy as np

from knowledge_db.config import (
    DEFAULT_RERANK,
    DEFAULT_RERANK_CANDIDATES,
    DEFAULT_TOP_K,
    LOINC_QUERY_INSTRUCTION,
    MAX_TOP_K,
    SNOMED_QUERY_INSTRUCTION,
    SNOMED_RERANK_INSTRUCTION,
    SNOMED_SQLITE_PATH,
    SNOMED_USEARCH_PATH,
    SNOMED_VECTORS_PATH,
)
from knowledge_db.hybrid import (
    VectorStore,
    open_readonly_sqlite,
    run_fts_search,
    run_hybrid_retrieval,
    warm_sqlite_tables,
)
from knowledge_db.text_utils import normalize_whitespace

_ = LOINC_QUERY_INSTRUCTION  # keep config import grouping explicit

IS_A_TYPE_ID = "116680003"
FSN_TYPE_ID = "900000000000003001"
SYNONYM_TYPE_ID = "900000000000013009"

CONCEPT_INACT_LABELS: dict[str, str] = {
    "900000000000495008": "Concept non-current",
    "900000000000482003": "Duplicate",
    "900000000000484002": "Ambiguous",
    "900000000000483008": "Outdated",
    "900000000000485001": "Erroneous",
    "900000000000486000": "Limited",
    "900000000000487009": "Moved elsewhere",
    "900000000000492006": "Pending move",
    "900000000000490003": "Nonconformance to editorial policy",
}

ASSOCIATION_REFSET_LABELS: dict[str, str] = {
    "900000000000523009": "POSSIBLY EQUIVALENT TO",
    "900000000000526001": "REPLACED BY",
    "900000000000527005": "SAME AS",
    "900000000000524003": "MOVED TO",
    "900000000000528000": "WAS A",
    "900000000000530003": "ALTERNATIVE",
    "900000000000525002": "MOVED FROM",
    "1186924009": "PARTIALLY EQUIVALENT TO",
    "1186921001": "POSSIBLY REPLACED BY",
}


class SnomedService:
    """Thread-safe service for SNOMED-CT semantic + lexical + graph retrieval."""

    def __init__(
        self,
        sqlite_path: pathlib.Path = SNOMED_SQLITE_PATH,
        usearch_path: pathlib.Path = SNOMED_USEARCH_PATH,
        vectors_path: pathlib.Path = SNOMED_VECTORS_PATH,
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
        self._graph_priors: dict[int, float] = {}

    def _conn(self) -> sqlite3.Connection:
        conn: sqlite3.Connection | None = getattr(self._local, "conn", None)
        if conn is None:
            conn = open_readonly_sqlite(
                self.sqlite_path,
                not_found_label="SNOMED-CT SQLite database",
            )
            self._local.conn = conn
        return conn

    def warm_cache(self) -> None:
        """Eagerly load metadata and sequentially warm hot SQLite pages."""
        self._ensure_loaded()
        warm_sqlite_tables(self._conn(), "concept_summary", "description_fts")

    def _ensure_loaded(self) -> None:
        if self._idx_to_code is not None:
            return
        with self._init_lock:
            if self._idx_to_code is not None:
                return
            conn = self._conn()
            rows = conn.execute(
                "SELECT vec_idx, concept_id, top_hierarchy FROM concept_summary").fetchall()
            self._idx_to_code = {int(r[0]): str(r[1]) for r in rows}
            code_to_meta = {str(r[1]): (int(r[0]), str(r[2])) for r in rows}
            has_precomputed_counts = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='is_a_child_counts'"
            ).fetchone() is not None
            if has_precomputed_counts:
                child_counts = {
                    str(r[0]): int(r[1]) for r in conn.execute(
                        "SELECT concept_id, child_count FROM is_a_child_counts").fetchall()
                }
            else:
                child_counts = {
                    str(r[0]): int(r[1]) for r in conn.execute(
                        """
                        SELECT destinationId, COUNT(*)
                        FROM relationship
                        WHERE active = 1 AND typeId = ?
                        GROUP BY destinationId
                        """,
                        (IS_A_TYPE_ID,),
                    ).fetchall()
                }
            priors: dict[int, float] = {}
            metadata_branches = {
                "SNOMED CT Model Component",
                "Special concept",
                "SNOMED CT Concept",
            }
            for cid, (vec_idx, branch) in code_to_meta.items():
                if branch in metadata_branches:
                    priors[vec_idx] = -0.8
                else:
                    cnt = child_counts.get(cid, 0)
                    if cnt > 0:
                        priors[vec_idx] = 0.075 * math.log1p(min(cnt, 50))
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

    def stats(self) -> dict[str, Any]:
        conn = self._conn()
        active_count = conn.execute("SELECT COUNT(*) FROM concept_summary").fetchone()[0]
        total_count = conn.execute("SELECT COUNT(*) FROM concept").fetchone()[0]
        branches = [{
            "branch": r[0],
            "count": int(r[1])
        } for r in conn.execute(
            "SELECT top_hierarchy, COUNT(*) FROM concept_summary GROUP BY top_hierarchy ORDER BY COUNT(*) DESC"
        ).fetchall()]
        return {
            "total_concepts": int(total_count),
            "active_concepts_indexed": int(active_count),
            "branches": branches,
        }

    def query(
        self,
        text: str,
        k: int = DEFAULT_TOP_K,
        semantic_tag: str | None = None,
        top_hierarchy: str | None = None,
        has_icd10: bool | None = None,
        rerank: bool = DEFAULT_RERANK,
        rerank_candidates: int = DEFAULT_RERANK_CANDIDATES,
    ) -> list[dict[str, Any]]:
        clean = normalize_whitespace(text)
        if not clean:
            return []
        if k < 1 or k > MAX_TOP_K:
            raise ValueError(f"k must be between 1 and {MAX_TOP_K}, got {k}")

        self._ensure_loaded()
        assert self._idx_to_code is not None
        conn = self._conn()

        # Build SQL filter predicates if requested
        where_clauses: list[str] = []
        where_params: list[object] = []
        fts_clauses: list[str] = []
        fts_params: list[object] = []

        if semantic_tag:
            where_clauses.append("LOWER(semantic_tag) = LOWER(?)")
            where_params.append(semantic_tag.strip())
            fts_clauses.append("semantic_tag = ? COLLATE NOCASE")
            fts_params.append(semantic_tag.strip())
        if top_hierarchy:
            where_clauses.append("LOWER(top_hierarchy) = LOWER(?)")
            where_params.append(top_hierarchy.strip())
            fts_clauses.append("top_hierarchy = ? COLLATE NOCASE")
            fts_params.append(top_hierarchy.strip())
        if has_icd10 is True:
            where_clauses.append("icd10_json != '[]'")
        elif has_icd10 is False:
            where_clauses.append("icd10_json = '[]'")

        allowed_indices: np.ndarray | None = None
        allowed_set: set[int] | None = None
        if where_clauses:
            sql = "SELECT vec_idx FROM concept_summary WHERE " + " AND ".join(where_clauses)
            allowed_rows = conn.execute(sql, where_params).fetchall()
            if not allowed_rows:
                return []
            allowed_indices = np.fromiter((int(r[0]) for r in allowed_rows), dtype=np.int64)
            if has_icd10 is not None:
                allowed_set = set(int(x) for x in allowed_indices.tolist())

        def lexical_search_fn(limit: int) -> list[tuple[int, float]]:
            raw = run_fts_search(
                conn=conn,
                fts_table="description_fts",
                query=clean,
                limit=limit * 2 if allowed_set is not None else limit,
                extra_where=fts_clauses,
                extra_params=fts_params,
                bonus_expr="is_preferred * 1.5",
                dedup=True,
            )
            if allowed_set is not None:
                raw = [item for item in raw if item[0] in allowed_set][:limit]
            return raw

        def exact_match_fn() -> set[int]:
            hits: set[int] = set()
            if clean.isdigit():
                row = conn.execute(
                    "SELECT vec_idx FROM concept_summary WHERE concept_id = ?",
                    (clean,),
                ).fetchone()
                if row is not None:
                    hits.add(int(row[0]))
            pref_rows = conn.execute(
                "SELECT vec_idx FROM concept_summary WHERE LOWER(preferred_term) = LOWER(?) LIMIT 5",
                (clean,),
            ).fetchall()
            for r in pref_rows:
                hits.add(int(r[0]))
            if allowed_set is not None:
                hits &= allowed_set
            elif allowed_indices is not None:
                valid = set(int(x) for x in allowed_indices.tolist())
                hits &= valid
            return hits

        def fetch_docs_fn(vec_indices: list[int] | tuple[int, ...]) -> dict[int, str]:
            if not vec_indices:
                return {}
            placeholders = ",".join("?" for _ in vec_indices)
            rows = conn.execute(
                f"SELECT vec_idx, search_doc FROM concept_summary WHERE vec_idx IN ({placeholders})",
                list(vec_indices),
            ).fetchall()
            return {int(r[0]): str(r[1]) for r in rows}

        use_priors = (self._graph_priors if top_hierarchy not in ("SNOMED CT Model Component",
                                                                  "Special concept") else None)
        ranked = run_hybrid_retrieval(
            query=clean,
            k=k,
            rerank=rerank,
            rerank_candidates=rerank_candidates,
            query_instruction=SNOMED_QUERY_INSTRUCTION,
            rerank_instruction=SNOMED_RERANK_INSTRUCTION,
            embedder=self._get_embedder(),
            reranker=self._get_reranker() if rerank else None,
            vector_store=self.vectors,
            idx_to_code=self._idx_to_code,
            allowed_indices=allowed_indices,
            lexical_search_fn=lexical_search_fn,
            exact_match_fn=exact_match_fn,
            fetch_docs_fn=fetch_docs_fn,
            prior_by_idx=use_priors,
        )
        if not ranked:
            return []

        placeholders = ",".join("?" for _ in ranked)
        rows = conn.execute(
            f"""
            SELECT vec_idx, concept_id, fsn, preferred_term, semantic_tag,
                   top_hierarchy, synonyms_json, definition, parents_json, icd10_json
            FROM concept_summary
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
                "code": row["concept_id"],
                "preferred_term": row["preferred_term"],
                "fsn": row["fsn"],
                "semantic_tag": row["semantic_tag"],
                "top_hierarchy": row["top_hierarchy"],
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
                "synonyms": json.loads(row["synonyms_json"])[:10],
                "parents": json.loads(row["parents_json"]),
                "icd10_maps": json.loads(row["icd10_json"]),
                "definition": row["definition"],
            })
        return output

    def _labels_for_ids(self, concept_ids: set[str]) -> dict[str, dict[str, str]]:
        if not concept_ids:
            return {}
        conn = self._conn()
        ids = list(concept_ids)
        result: dict[str, dict[str, str]] = {}
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            ph = ",".join("?" for _ in chunk)
            rows = conn.execute(
                f"SELECT concept_id, preferred_term, fsn, semantic_tag FROM concept_summary WHERE concept_id IN ({ph})",
                chunk,
            ).fetchall()
            for r in rows:
                result[str(r["concept_id"])] = {
                    "id": str(r["concept_id"]),
                    "preferred_term": str(r["preferred_term"]),
                    "fsn": str(r["fsn"]),
                    "semantic_tag": str(r["semantic_tag"]),
                }
        missing = [cid for cid in ids if cid not in result]
        if missing:
            for start in range(0, len(missing), 500):
                chunk = missing[start:start + 500]
                ph = ",".join("?" for _ in chunk)
                rows = conn.execute(
                    f"""
                    SELECT conceptId, term
                    FROM description
                    WHERE conceptId IN ({ph}) AND typeId = ?
                    GROUP BY conceptId
                    """,
                    [*chunk, FSN_TYPE_ID],
                ).fetchall()
                for r in rows:
                    result[str(r["conceptId"])] = {
                        "id": str(r["conceptId"]),
                        "preferred_term": str(r["term"]),
                        "fsn": str(r["term"]),
                        "semantic_tag": "",
                    }
        return result

    def _bfs_hierarchy(
        self,
        sctid: str,
        reverse: bool,
        max_depth: int,
        limit: int,
    ) -> list[dict[str, Any]]:
        conn = self._conn()
        visited = {sctid}
        frontier = [sctid]
        collected: list[tuple[str, int]] = []

        src_col = "destinationId" if reverse else "sourceId"
        dst_col = "sourceId" if reverse else "destinationId"

        for depth in range(1, max_depth + 1):
            if not frontier or len(collected) >= limit:
                break
            next_frontier: list[str] = []
            for start in range(0, len(frontier), 400):
                chunk = frontier[start:start + 400]
                ph = ",".join("?" for _ in chunk)
                rows = conn.execute(
                    f"""
                    SELECT DISTINCT {dst_col}
                    FROM relationship
                    WHERE {src_col} IN ({ph}) AND active = 1 AND typeId = ?
                    """,
                    [*chunk, IS_A_TYPE_ID],
                ).fetchall()
                for r in rows:
                    nid = str(r[0])
                    if nid not in visited:
                        visited.add(nid)
                        next_frontier.append(nid)
                        collected.append((nid, depth))
                        if len(collected) >= limit:
                            break
                if len(collected) >= limit:
                    break
            frontier = next_frontier

        labels = self._labels_for_ids({cid for cid, _ in collected})
        return [{
            "id": cid,
            "depth": depth,
            "preferred_term": labels.get(cid, {}).get("preferred_term", cid),
            "fsn": labels.get(cid, {}).get("fsn", ""),
            "semantic_tag": labels.get(cid, {}).get("semantic_tag", ""),
        } for cid, depth in collected]

    def get_hierarchy(
        self,
        sctid: str,
        direction: str = "both",
        max_depth: int = 3,
        limit: int = 50,
    ) -> dict[str, Any] | None:
        conn = self._conn()
        row = conn.execute("SELECT id, active FROM concept WHERE id = ?", (sctid,)).fetchone()
        if row is None:
            return None

        labels = self._labels_for_ids({sctid})
        info = labels.get(sctid, {"id": sctid, "preferred_term": sctid, "fsn": ""})

        ancestors: list[dict[str, Any]] = []
        descendants: list[dict[str, Any]] = []
        if direction in ("ancestors", "both"):
            ancestors = self._bfs_hierarchy(sctid, reverse=False, max_depth=max_depth, limit=limit)
        if direction in ("descendants", "both"):
            descendants = self._bfs_hierarchy(sctid, reverse=True, max_depth=max_depth, limit=limit)
        return {
            "concept_id": sctid,
            "active": bool(row["active"]),
            "preferred_term": info.get("preferred_term", ""),
            "fsn": info.get("fsn", ""),
            "ancestors": ancestors,
            "descendants": descendants,
        }

    def get_concept(self,
                    sctid: str,
                    max_depth: int = 3,
                    descendant_limit: int = 50) -> dict[str, Any] | None:
        conn = self._conn()
        concept_row = conn.execute(
            "SELECT id, effectiveTime, active, moduleId, definitionStatusId FROM concept WHERE id = ?",
            (sctid,),
        ).fetchone()
        if concept_row is None:
            return None

        summary = conn.execute("SELECT * FROM concept_summary WHERE concept_id = ?",
                               (sctid,)).fetchone()

        desc_rows = conn.execute(
            """
            SELECT id, active, typeId, term
            FROM description
            WHERE conceptId = ?
            ORDER BY active DESC, typeId ASC
            """,
            (sctid,),
        ).fetchall()

        descriptions = [{
            "id": str(r["id"]),
            "active": bool(r["active"]),
            "type": "FSN" if r["typeId"] == FSN_TYPE_ID else "Synonym",
            "term": str(r["term"]),
        } for r in desc_rows]

        # Defining attributes & concrete values
        attr_rows = conn.execute(
            """
            SELECT relationshipGroup, typeId, destinationId
            FROM relationship
            WHERE sourceId = ? AND active = 1 AND typeId != ?
            ORDER BY relationshipGroup, typeId
            """,
            (sctid, IS_A_TYPE_ID),
        ).fetchall()
        concrete_rows = conn.execute(
            """
            SELECT relationshipGroup, typeId, value
            FROM relationship_concrete_values
            WHERE sourceId = ? AND active = 1
            ORDER BY relationshipGroup, typeId
            """,
            (sctid,),
        ).fetchall()

        ref_ids = {str(r["typeId"]) for r in attr_rows} | {
            str(r["destinationId"]) for r in attr_rows
        } | {str(r["typeId"]) for r in concrete_rows}
        labels = self._labels_for_ids(ref_ids)

        attributes = [{
            "group":
                int(r["relationshipGroup"] or 0),
            "type_id":
                str(r["typeId"]),
            "type_name":
                labels.get(str(r["typeId"]), {}).get("preferred_term", str(r["typeId"])),
            "value_id":
                str(r["destinationId"]),
            "value_name":
                labels.get(str(r["destinationId"]), {}).get("preferred_term",
                                                            str(r["destinationId"])),
        } for r in attr_rows]
        concrete_values = [{
            "group": int(r["relationshipGroup"] or 0),
            "type_id": str(r["typeId"]),
            "type_name": labels.get(str(r["typeId"]), {}).get("preferred_term", str(r["typeId"])),
            "value": str(r["value"]),
        } for r in concrete_rows]

        # Maps: ICD-10 extended map & CTV3/ICD-O simple map
        icd10_rows = conn.execute(
            """
            SELECT mapGroup, mapPriority, mapRule, mapAdvice, mapTarget
            FROM extended_map
            WHERE referencedComponentId = ? AND active = 1
            ORDER BY mapGroup, mapPriority
            """,
            (sctid,),
        ).fetchall()
        simple_map_rows = conn.execute(
            """
            SELECT refsetId, mapTarget
            FROM simple_map
            WHERE referencedComponentId = ? AND active = 1
            """,
            (sctid,),
        ).fetchall()

        # Inactivation & historical associations if inactive (or always check)
        inactivation_reasons = [
            CONCEPT_INACT_LABELS.get(str(r["valueId"]), str(r["valueId"])) for r in conn.execute(
                "SELECT valueId FROM attribute_value_refset WHERE referencedComponentId = ? AND active = 1",
                (sctid,),
            ).fetchall()
        ]
        assoc_rows = conn.execute(
            """
            SELECT refsetId, targetComponentId
            FROM association_refset
            WHERE referencedComponentId = ? AND active = 1
            """,
            (sctid,),
        ).fetchall()
        assoc_labels = self._labels_for_ids({str(r["targetComponentId"]) for r in assoc_rows})
        associations = [{
            "association":
                ASSOCIATION_REFSET_LABELS.get(str(r["refsetId"]), str(r["refsetId"])),
            "target_id":
                str(r["targetComponentId"]),
            "target_term":
                assoc_labels.get(str(r["targetComponentId"]), {}).get("preferred_term",
                                                                      str(r["targetComponentId"])),
        } for r in assoc_rows]

        hierarchy = self.get_hierarchy(sctid,
                                       direction="both",
                                       max_depth=max_depth,
                                       limit=descendant_limit)

        return {
            "concept_id":
                sctid,
            "active":
                bool(concept_row["active"]),
            "effective_time":
                concept_row["effectiveTime"],
            "module_id":
                concept_row["moduleId"],
            "definition_status": ("Sufficiently defined" if concept_row["definitionStatusId"]
                                  == "900000000000073002" else "Primitive"),
            "preferred_term":
                summary["preferred_term"] if summary else
                (descriptions[0]["term"] if descriptions else sctid),
            "fsn":
                summary["fsn"] if summary else "",
            "semantic_tag":
                summary["semantic_tag"] if summary else "",
            "top_hierarchy":
                summary["top_hierarchy"] if summary else "",
            "definition":
                summary["definition"] if summary else "",
            "descriptions":
                descriptions,
            "ancestors":
                hierarchy["ancestors"] if hierarchy else [],
            "descendants":
                hierarchy["descendants"] if hierarchy else [],
            "attributes":
                attributes,
            "concrete_values":
                concrete_values,
            "icd10_maps": [{
                "group": int(r["mapGroup"] or 0),
                "priority": int(r["mapPriority"] or 0),
                "rule": r["mapRule"],
                "advice": r["mapAdvice"],
                "target": r["mapTarget"],
            } for r in icd10_rows],
            "simple_maps": [{
                "refset_id": r["refsetId"],
                "target": r["mapTarget"]
            } for r in simple_map_rows],
            "inactivation_reasons":
                inactivation_reasons,
            "associations":
                associations,
        }

    def lookup_by_icd10(self, icd10_code: str, limit: int = 20) -> list[dict[str, Any]]:
        conn = self._conn()
        rows = conn.execute(
            """
            SELECT DISTINCT cs.concept_id, cs.preferred_term, cs.fsn, cs.semantic_tag,
                   cs.top_hierarchy, em.mapTarget, em.mapRule, em.mapAdvice
            FROM extended_map em
            JOIN concept_summary cs ON cs.concept_id = em.referencedComponentId
            WHERE em.active = 1 AND UPPER(em.mapTarget) = UPPER(?)
            ORDER BY em.mapGroup, em.mapPriority, cs.preferred_term
            LIMIT ?
            """,
            (icd10_code.strip(), limit),
        ).fetchall()
        return [{
            "code": r["concept_id"],
            "preferred_term": r["preferred_term"],
            "fsn": r["fsn"],
            "semantic_tag": r["semantic_tag"],
            "top_hierarchy": r["top_hierarchy"],
            "icd10_target": r["mapTarget"],
            "map_rule": r["mapRule"],
            "map_advice": r["mapAdvice"],
        } for r in rows]
