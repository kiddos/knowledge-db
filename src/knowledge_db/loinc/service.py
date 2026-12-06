"""LOINC hybrid search, code inspection, hierarchy/panel traversal, and SNOMED links."""

from __future__ import annotations

import json
import math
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
    LOINC_QUERY_INSTRUCTION,
    LOINC_RERANK_INSTRUCTION,
    LOINC_SQLITE_PATH,
    LOINC_USEARCH_PATH,
    LOINC_VECTORS_PATH,
    MAX_TOP_K,
)
from knowledge_db.hybrid import VectorStore, run_fts_search, run_hybrid_retrieval
from knowledge_db.text_utils import normalize_whitespace, to_traditional_tw

_LOINC_CODE_RE = re.compile(r"\d+-\d+")


class LoincService:
    """Thread-safe service for LOINC semantic + lexical + relational/graph retrieval."""

    def __init__(
        self,
        sqlite_path: pathlib.Path = LOINC_SQLITE_PATH,
        usearch_path: pathlib.Path = LOINC_USEARCH_PATH,
        vectors_path: pathlib.Path = LOINC_VECTORS_PATH,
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
        self._common_priors: dict[int, float] = {}
        self._active_indices: np.ndarray | None = None
        self._active_set: frozenset[int] | None = None

    def _conn(self) -> sqlite3.Connection:
        conn: sqlite3.Connection | None = getattr(self._local, "conn", None)
        if conn is None:
            if not self.sqlite_path.exists():
                raise FileNotFoundError(
                    f"LOINC SQLite database not found: {self.sqlite_path}"
                )
            conn = sqlite3.connect(
                f"file:{self.sqlite_path}?mode=ro",
                uri=True,
                check_same_thread=False,
            )
            conn.row_factory = sqlite3.Row
            self._local.conn = conn
        return conn

    def _ensure_loaded(self) -> None:
        if self._idx_to_code is not None:
            return
        with self._init_lock:
            if self._idx_to_code is not None:
                return
            conn = self._conn()
            rows = conn.execute(
                "SELECT vec_idx, loinc_num, status FROM loinc_summary"
            ).fetchall()
            self._idx_to_code = {int(r[0]): str(r[1]) for r in rows}
            active_list = [int(r[0]) for r in rows if r[2] == "ACTIVE"]
            self._active_indices = np.asarray(active_list, dtype=np.int64)
            self._active_set = frozenset(active_list)

            code_to_idx = {str(r[1]): int(r[0]) for r in rows}
            univ_codes = {
                str(r[0])
                for r in conn.execute(
                    "SELECT LOINC_NUM FROM universal_lab_orders"
                ).fetchall()
            }
            priors: dict[int, float] = {}
            for r in conn.execute(
                "SELECT LOINC_NUM, COMMON_TEST_RANK, COMMON_ORDER_RANK FROM loinc"
            ).fetchall():
                code = str(r[0])
                vec_idx = code_to_idx.get(code)
                if vec_idx is None:
                    continue
                ranks = []
                for raw_rank in (r[1], r[2]):
                    if raw_rank and str(raw_rank).isdigit() and int(raw_rank) > 0:
                        ranks.append(int(raw_rank))
                prior = (
                    1.0 / (1.0 + math.log1p(min(ranks))) if ranks else 0.0
                )
                if code in univ_codes:
                    prior += 0.12
                if prior > 0.0:
                    priors[vec_idx] = prior
            self._common_priors = priors
            self.vectors.load()

    def _get_embedder(self) -> object:
        if self._embedder is None:
            from knowledge_db.embeddings import create_embedder

            self._embedder = create_embedder()
        return self._embedder

    def _get_reranker(self) -> object:
        if self._reranker is None:
            from knowledge_db.embeddings import Qwen3Reranker

            self._reranker = Qwen3Reranker()
        return self._reranker

    def stats(self) -> dict[str, Any]:
        conn = self._conn()
        total = conn.execute("SELECT COUNT(*) FROM loinc_summary").fetchone()[0]
        statuses = [
            {"status": r[0], "count": int(r[1])}
            for r in conn.execute(
                "SELECT status, COUNT(*) FROM loinc_summary GROUP BY status ORDER BY COUNT(*) DESC"
            ).fetchall()
        ]
        classtypes = [
            {"classtype": r[0], "count": int(r[1])}
            for r in conn.execute(
                "SELECT classtype, COUNT(*) FROM loinc_summary GROUP BY classtype ORDER BY classtype"
            ).fetchall()
        ]
        return {
            "total_terms": int(total),
            "statuses": statuses,
            "classtypes": classtypes,
        }

    def query(
        self,
        text: str,
        k: int = DEFAULT_TOP_K,
        statuses: Sequence[str] | None = None,
        classtype: str | None = None,
        loinc_class: str | None = None,
        scale_typ: str | None = None,
        system: str | None = None,
        exclude_third_party_copyright: bool = False,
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

        eff_statuses = (
            ["ACTIVE"] if statuses is None else [s.strip().upper() for s in statuses if s.strip()]
        )

        where_clauses: list[str] = []
        where_params: list[object] = []

        if eff_statuses:
            ph = ",".join("?" for _ in eff_statuses)
            where_clauses.append(f"status IN ({ph})")
            where_params.extend(eff_statuses)
        if classtype:
            where_clauses.append("classtype = ?")
            where_params.append(classtype.strip())
        if loinc_class:
            where_clauses.append("UPPER(loinc_class) = UPPER(?)")
            where_params.append(loinc_class.strip())
        if scale_typ:
            where_clauses.append("LOWER(scale_typ) = LOWER(?)")
            where_params.append(scale_typ.strip())
        if system:
            where_clauses.append("LOWER(system) = LOWER(?)")
            where_params.append(system.strip())
        if exclude_third_party_copyright:
            where_clauses.append("copyright_origin = 'LOINC'")

        allowed_indices: np.ndarray | None = None
        allowed_set: frozenset[int] | set[int] | None = None
        is_default_active_only = (
            eff_statuses == ["ACTIVE"]
            and not classtype
            and not loinc_class
            and not scale_typ
            and not system
            and not exclude_third_party_copyright
        )
        if is_default_active_only:
            allowed_indices = self._active_indices
            allowed_set = self._active_set
        elif where_clauses:
            sql = "SELECT vec_idx FROM loinc_summary WHERE " + " AND ".join(
                where_clauses
            )
            allowed_rows = conn.execute(sql, where_params).fetchall()
            if not allowed_rows:
                return []
            allowed_indices = np.fromiter(
                (int(r[0]) for r in allowed_rows), dtype=np.int64
            )
            allowed_set = set(int(x) for x in allowed_indices.tolist())

        # Build FTS filter expressions using matching UNINDEXED columns
        fts_clauses: list[str] = []
        fts_params: list[object] = []
        if eff_statuses:
            ph = ",".join("?" for _ in eff_statuses)
            fts_clauses.append(f"status IN ({ph})")
            fts_params.extend(eff_statuses)
        if classtype:
            fts_clauses.append("classtype = ?")
            fts_params.append(classtype.strip())
        if loinc_class:
            fts_clauses.append("loinc_class = ? COLLATE NOCASE")
            fts_params.append(loinc_class.strip())
        if scale_typ:
            fts_clauses.append("scale_typ = ? COLLATE NOCASE")
            fts_params.append(scale_typ.strip())
        if system:
            fts_clauses.append("system = ? COLLATE NOCASE")
            fts_params.append(system.strip())
        if exclude_third_party_copyright:
            fts_clauses.append("copyright_origin = 'LOINC'")

        def lexical_search_fn(limit: int) -> list[tuple[int, float]]:
            raw_limit = min(max(limit * 2, 120), 160)
            if is_default_active_only and self._active_set is not None:
                raw = run_fts_search(
                    conn=conn,
                    fts_table="loinc_fts",
                    query=clean,
                    limit=raw_limit,
                    dedup=False,
                )
                candidates = [item for item in raw if item[0] in self._active_set]
            else:
                candidates = run_fts_search(
                    conn=conn,
                    fts_table="loinc_fts",
                    query=clean,
                    limit=raw_limit,
                    extra_where=fts_clauses,
                    extra_params=fts_params,
                    dedup=False,
                )
            if self._common_priors and candidates:
                priors = self._common_priors
                candidates = sorted(
                    ((v, s + 8.0 * priors.get(v, 0.0)) for v, s in candidates),
                    key=lambda item: item[1],
                    reverse=True,
                )
            return candidates[:limit]

        def exact_match_fn() -> set[int]:
            hits: set[int] = set()
            if _LOINC_CODE_RE.fullmatch(clean):
                row = conn.execute(
                    "SELECT vec_idx FROM loinc_summary WHERE loinc_num = ?",
                    (clean,),
                ).fetchone()
                if row is not None:
                    hits.add(int(row[0]))
            for r in conn.execute(
                "SELECT vec_idx FROM loinc_summary WHERE LOWER(long_common_name) = LOWER(?) LIMIT 5",
                (clean,),
            ).fetchall():
                hits.add(int(r[0]))
            if allowed_set is not None:
                hits &= allowed_set
            return hits

        def fetch_docs_fn(vec_indices: Sequence[int]) -> dict[int, str]:
            if not vec_indices:
                return {}
            ph = ",".join("?" for _ in vec_indices)
            rows = conn.execute(
                f"SELECT vec_idx, search_doc, zh_tw_related FROM loinc_summary WHERE vec_idx IN ({ph})",
                list(vec_indices),
            ).fetchall()
            out: dict[int, str] = {}
            for r in rows:
                doc = str(r[1])
                if r[2]:
                    # Keep concise synonym hints at front of zh_tw_related without noisy boilerplate
                    short_aliases = [
                        p.strip()
                        for p in str(r[2]).split(";")
                        if p.strip() and len(p.strip()) <= 16
                    ][:10]
                    if short_aliases:
                        doc = f"{doc}\n別名: {'; '.join(short_aliases)}"
                out[int(r[0])] = doc
            return out

        ranked = run_hybrid_retrieval(
            query=clean,
            k=k,
            rerank=rerank,
            rerank_candidates=rerank_candidates,
            query_instruction=LOINC_QUERY_INSTRUCTION,
            rerank_instruction=LOINC_RERANK_INSTRUCTION,
            embedder=self._get_embedder(),
            reranker=self._get_reranker() if rerank else None,
            vector_store=self.vectors,
            idx_to_code=self._idx_to_code,
            allowed_indices=allowed_indices,
            lexical_search_fn=lexical_search_fn,
            exact_match_fn=exact_match_fn,
            fetch_docs_fn=fetch_docs_fn,
            prior_by_idx=self._common_priors,
            allowed_set=allowed_set,
        )
        if not ranked:
            return []

        ph = ",".join("?" for _ in ranked)
        rows = conn.execute(
            f"""
            SELECT s.vec_idx, s.loinc_num, s.status, s.classtype, s.loinc_class,
                   s.scale_typ, s.system, s.order_obs, s.copyright_origin,
                   s.long_common_name, s.shortname, s.display_name, s.consumer_name,
                   s.zh_tw_component, s.zh_tw_system, s.zh_tw_method, s.zh_tw_related,
                   s.snomed_mappings_json,
                   l.COMPONENT, l.PROPERTY, l.TIME_ASPCT, l.METHOD_TYP, l.EXAMPLE_UCUM_UNITS
            FROM loinc_summary s
            JOIN loinc l ON l.LOINC_NUM = s.loinc_num
            WHERE s.vec_idx IN ({ph})
            """,
            [h.vec_idx for h in ranked],
        ).fetchall()
        row_by_idx = {int(r["vec_idx"]): r for r in rows}

        output: list[dict[str, Any]] = []
        for hit in ranked:
            row = row_by_idx.get(hit.vec_idx)
            if row is None:
                continue
            output.append(
                {
                    "code": row["loinc_num"],
                    "long_common_name": row["long_common_name"],
                    "shortname": row["shortname"],
                    "display_name": row["display_name"],
                    "consumer_name": row["consumer_name"],
                    "status": row["status"],
                    "classtype": row["classtype"],
                    "loinc_class": row["loinc_class"],
                    "order_obs": row["order_obs"],
                    "copyright_origin": row["copyright_origin"],
                    "axes": {
                        "component": row["COMPONENT"],
                        "property": row["PROPERTY"],
                        "time_aspect": row["TIME_ASPCT"],
                        "system": row["system"],
                        "scale_type": row["scale_typ"],
                        "method_type": row["METHOD_TYP"],
                    },
                    "example_ucum_units": row["EXAMPLE_UCUM_UNITS"],
                    "zh_tw": {
                        "component": row["zh_tw_component"],
                        "system": row["zh_tw_system"],
                        "method": row["zh_tw_method"],
                        "related": row["zh_tw_related"],
                    },
                    "score": round(float(hit.final_score), 6),
                    "scores": {
                        "dense": round(hit.dense_score, 6)
                        if hit.dense_score is not None
                        else None,
                        "lexical": round(hit.lexical_score, 6)
                        if hit.lexical_score is not None
                        else None,
                        "rrf": round(hit.rrf_score, 6),
                        "rerank": round(hit.rerank_score, 6)
                        if hit.rerank_score is not None
                        else None,
                        "exact_match": hit.exact_match,
                    },
                    "snomed_mappings": json.loads(row["snomed_mappings_json"]),
                }
            )
        return output

    def get_code(self, loinc_num: str) -> dict[str, Any] | None:
        conn = self._conn()
        code = loinc_num.strip().upper()
        core = conn.execute(
            "SELECT * FROM loinc WHERE UPPER(LOINC_NUM) = ?", (code,)
        ).fetchone()
        if core is None:
            return None

        summary = conn.execute(
            "SELECT * FROM loinc_summary WHERE loinc_num = ?", (core["LOINC_NUM"],)
        ).fetchone()
        real_code = str(core["LOINC_NUM"])

        parts = [
            {
                "part_number": r["PartNumber"],
                "part_name": r["PartName"],
                "part_type": r["PartTypeName"],
                "link_type": r["LinkTypeName"],
                "property": r["Property"],
            }
            for r in conn.execute(
                """
                SELECT PartNumber, PartName, PartTypeName, LinkTypeName, Property
                FROM part_link_primary
                WHERE LoincNumber = ?
                ORDER BY LinkTypeName, PartTypeName
                """,
                (real_code,),
            ).fetchall()
        ]

        map_to = [
            {"map_to": r["MAP_TO"], "comment": r["COMMENT"]}
            for r in conn.execute(
                "SELECT MAP_TO, COMMENT FROM map_to WHERE LOINC = ?", (real_code,)
            ).fetchall()
        ]

        hier_rows = conn.execute(
            "SELECT PATH_TO_ROOT, IMMEDIATE_PARENT FROM component_hierarchy WHERE CODE = ?",
            (real_code,),
        ).fetchall()
        parent_part_ids = list(
            dict.fromkeys(r["IMMEDIATE_PARENT"] for r in hier_rows if r["IMMEDIATE_PARENT"])
        )
        part_names: dict[str, str] = {}
        if parent_part_ids:
            ph = ",".join("?" for _ in parent_part_ids)
            for r in conn.execute(
                f"SELECT DISTINCT CODE, CODE_TEXT FROM component_hierarchy WHERE CODE IN ({ph})",
                parent_part_ids,
            ).fetchall():
                part_names[str(r["CODE"])] = str(r["CODE_TEXT"])

        hierarchy = [
            {
                "immediate_parent": r["IMMEDIATE_PARENT"],
                "immediate_parent_name": part_names.get(r["IMMEDIATE_PARENT"], ""),
                "path_to_root": r["PATH_TO_ROOT"],
            }
            for r in hier_rows
        ]

        parent_panels = [
            {
                "parent_loinc": r["ParentLoinc"],
                "parent_name": r["ParentName"],
                "required": r["ObservationRequiredInPanel"],
            }
            for r in conn.execute(
                """
                SELECT DISTINCT ParentLoinc, ParentName, ObservationRequiredInPanel
                FROM panels_and_forms
                WHERE Loinc = ? AND ParentLoinc != Loinc
                """,
                (real_code,),
            ).fetchall()
        ]
        panel_members = [
            {
                "sequence": r["SEQUENCE"],
                "loinc": r["Loinc"],
                "name": r["LoincName"],
                "display_name": r["DisplayNameForForm"],
                "required": r["ObservationRequiredInPanel"],
                "cardinality": r["ObservationCategory"],
            }
            for r in conn.execute(
                """
                SELECT SEQUENCE, Loinc, LoincName, DisplayNameForForm,
                       ObservationRequiredInPanel, ObservationCategory
                FROM panels_and_forms
                WHERE ParentLoinc = ? AND Loinc != ParentLoinc
                ORDER BY CAST(SEQUENCE AS INTEGER), Loinc
                """,
                (real_code,),
            ).fetchall()
        ]

        groups = [
            {
                "category": r["Category"],
                "group_id": r["GroupId"],
                "group_name": r["Group"],
                "parent_group": r["ParentGroup"],
            }
            for r in conn.execute(
                """
                SELECT DISTINCT gt.Category, gt.GroupId, g."Group", pg.ParentGroup
                FROM group_terms gt
                LEFT JOIN "group" g ON g.GroupId = gt.GroupId
                LEFT JOIN parent_group pg ON pg.ParentGroupId = g.ParentGroupId
                WHERE gt.LoincNumber = ?
                """,
                (real_code,),
            ).fetchall()
        ]

        answer_links = conn.execute(
            """
            SELECT AnswerListId, AnswerListName, AnswerListLinkType, ApplicableContext
            FROM answer_list_link
            WHERE LoincNumber = ?
            """,
            (real_code,),
        ).fetchall()
        answer_lists: list[dict[str, Any]] = []
        for link in answer_links:
            ans_rows = conn.execute(
                """
                SELECT SequenceNumber, AnswerStringId, DisplayText, Score, ExtCodeId, ExtCodeSystem
                FROM answer_list
                WHERE AnswerListId = ?
                ORDER BY CAST(SequenceNumber AS INTEGER), AnswerStringId
                LIMIT 30
                """,
                (link["AnswerListId"],),
            ).fetchall()
            answer_lists.append(
                {
                    "answer_list_id": link["AnswerListId"],
                    "answer_list_name": link["AnswerListName"],
                    "link_type": link["AnswerListLinkType"],
                    "applicable_context": link["ApplicableContext"],
                    "answers": [
                        {
                            "sequence": a["SequenceNumber"],
                            "answer_id": a["AnswerStringId"],
                            "text": a["DisplayText"],
                            "score": a["Score"],
                            "ext_code_id": a["ExtCodeId"],
                            "ext_code_system": a["ExtCodeSystem"],
                        }
                        for a in ans_rows
                    ],
                }
            )

        zh_row = conn.execute(
            "SELECT * FROM zh_cn5 WHERE LOINC_NUM = ?", (real_code,)
        ).fetchone()
        zh_tw = (
            {
                "component": to_traditional_tw(zh_row["COMPONENT"]),
                "property": to_traditional_tw(zh_row["PROPERTY"]),
                "time_aspect": to_traditional_tw(zh_row["TIME_ASPCT"]),
                "system": to_traditional_tw(zh_row["SYSTEM"]),
                "scale_type": to_traditional_tw(zh_row["SCALE_TYP"]),
                "method_type": to_traditional_tw(zh_row["METHOD_TYP"]),
                "class": to_traditional_tw(zh_row["CLASS"]),
                "related": summary["zh_tw_related"] if summary else "",
            }
            if zh_row
            else None
        )

        return {
            "loinc_num": real_code,
            "long_common_name": core["LONG_COMMON_NAME"],
            "shortname": core["SHORTNAME"],
            "display_name": core["DisplayName"],
            "consumer_name": summary["consumer_name"] if summary else "",
            "status": core["STATUS"],
            "classtype": core["CLASSTYPE"],
            "loinc_class": core["CLASS"],
            "order_obs": core["ORDER_OBS"],
            "panel_type": core["PanelType"],
            "definition": core["DefinitionDescription"],
            "formula": core["FORMULA"],
            "example_ucum_units": core["EXAMPLE_UCUM_UNITS"],
            "example_units": core["EXAMPLE_UNITS"],
            "external_copyright_notice": core["EXTERNAL_COPYRIGHT_NOTICE"],
            "version_first_released": core["VersionFirstReleased"],
            "version_last_changed": core["VersionLastChanged"],
            "axes": {
                "component": core["COMPONENT"],
                "property": core["PROPERTY"],
                "time_aspect": core["TIME_ASPCT"],
                "system": core["SYSTEM"],
                "scale_type": core["SCALE_TYP"],
                "method_type": core["METHOD_TYP"],
            },
            "zh_tw": zh_tw,
            "parts": parts,
            "snomed_mappings": json.loads(summary["snomed_mappings_json"])
            if summary
            else [],
            "hierarchy": hierarchy,
            "parent_panels": parent_panels,
            "panel_members": panel_members,
            "groups": groups,
            "answer_lists": answer_lists,
            "map_to": map_to,
        }

    def get_panel(self, loinc_num: str) -> dict[str, Any] | None:
        info = self.get_code(loinc_num)
        if info is None:
            return None
        return {
            "loinc_num": info["loinc_num"],
            "long_common_name": info["long_common_name"],
            "panel_type": info["panel_type"],
            "parent_panels": info["parent_panels"],
            "members": info["panel_members"],
        }

    def lookup_by_snomed(self, sctid: str, limit: int = 50) -> list[dict[str, Any]]:
        conn = self._conn()
        rows = conn.execute(
            """
            SELECT DISTINCT ls.loinc_num, ls.long_common_name, ls.shortname, ls.status,
                   ls.loinc_class, ls.system, ls.scale_typ,
                   prc.PartNumber, prc.PartName, prc.PartTypeName, prc.Equivalence
            FROM part_related_code prc
            JOIN part_link_primary plp ON plp.PartNumber = prc.PartNumber
            JOIN loinc_summary ls ON ls.loinc_num = plp.LoincNumber
            WHERE prc.ExtCodeSystem = 'http://snomed.info/sct' AND prc.ExtCodeId = ?
            ORDER BY ls.status, ls.loinc_num
            LIMIT ?
            """,
            (sctid.strip(), limit),
        ).fetchall()
        return [
            {
                "code": r["loinc_num"],
                "long_common_name": r["long_common_name"],
                "shortname": r["shortname"],
                "status": r["status"],
                "loinc_class": r["loinc_class"],
                "system": r["system"],
                "scale_typ": r["scale_typ"],
                "matched_part": {
                    "part_number": r["PartNumber"],
                    "part_name": r["PartName"],
                    "part_type": r["PartTypeName"],
                    "equivalence": r["Equivalence"],
                },
            }
            for r in rows
        ]
