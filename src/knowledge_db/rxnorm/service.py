"""RxNorm hybrid search, code/NDC inspection, drug graph relations, and cross-mapping."""

from __future__ import annotations

import collections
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
    MAX_TOP_K,
    RXNORM_QUERY_INSTRUCTION,
    RXNORM_RERANK_INSTRUCTION,
    RXNORM_SQLITE_PATH,
    RXNORM_USEARCH_PATH,
    RXNORM_VECTORS_PATH,
    SNOMED_SQLITE_PATH,
)
from knowledge_db.hybrid import (
    VectorStore,
    open_readonly_sqlite,
    run_fts_search,
    run_hybrid_retrieval,
    warm_sqlite_tables,
)
from knowledge_db.rxnorm.builder import normalize_ndc
from knowledge_db.text_utils import normalize_whitespace

_TTY_PRIORS: dict[str, float] = {
    "IN": 0.45,
    "BN": 0.35,
    "SCD": 0.20,
    "SBD": 0.20,
    "PIN": 0.20,
    "MIN": 0.20,
    "GPCK": 0.15,
    "BPCK": 0.15,
    "SCDC": 0.05,
    "SBDC": 0.05,
    "SCDF": 0.05,
    "SBDF": 0.05,
}

_ATC_CODE_RE = re.compile(r"^[A-Za-z]\d{2}(?:[A-Za-z]{1,2}\d{0,2})?$")
_DRUGBANK_ID_RE = re.compile(r"^DB\d{5}$", re.IGNORECASE)
_UNII_CODE_RE = re.compile(r"^[A-Z0-9]{10}$")


class RxnormService:
    """Thread-safe service for RxNorm semantic + lexical + drug-graph retrieval."""

    def __init__(
        self,
        sqlite_path: pathlib.Path = RXNORM_SQLITE_PATH,
        usearch_path: pathlib.Path = RXNORM_USEARCH_PATH,
        vectors_path: pathlib.Path = RXNORM_VECTORS_PATH,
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
        self._priors: dict[int, float] = {}
        self._prescribable_indices: np.ndarray | None = None
        self._prescribable_set: frozenset[int] | None = None

    def _conn(self) -> sqlite3.Connection:
        conn: sqlite3.Connection | None = getattr(self._local, "conn", None)
        if conn is None:
            conn = open_readonly_sqlite(
                self.sqlite_path,
                not_found_label="RxNorm SQLite database",
            )
            self._local.conn = conn
        return conn

    def warm_cache(self) -> None:
        """Eagerly load metadata and sequentially warm hot SQLite pages."""
        self._ensure_loaded()
        warm_sqlite_tables(self._conn(), "rxnorm_summary", "rxnorm_fts")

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
                SELECT vec_idx, rxcui, tty, is_prescribable, ndc_count, spl_count
                FROM rxnorm_summary
                """).fetchall()
            idx_to_code: dict[int, str] = {}
            priors: dict[int, float] = {}
            pres_list: list[int] = []
            for r in rows:
                vec_idx = int(r[0])
                rxcui = str(r[1])
                tty = str(r[2])
                is_pres = int(r[3])
                ndc_cnt = int(r[4])
                spl_cnt = int(r[5])
                idx_to_code[vec_idx] = rxcui
                if is_pres:
                    pres_list.append(vec_idx)
                prior = (0.40 if is_pres else 0.0) + _TTY_PRIORS.get(tty, 0.0)
                if ndc_cnt > 0:
                    prior += 0.15 * min(1.0, math.log1p(ndc_cnt) / 4.0)
                if spl_cnt > 0:
                    prior += 0.10 * min(1.0, math.log1p(spl_cnt) / 4.0)
                if prior > 0.0:
                    priors[vec_idx] = prior
            self._idx_to_code = idx_to_code
            self._priors = priors
            self._prescribable_indices = np.asarray(pres_list, dtype=np.int64)
            self._prescribable_set = frozenset(pres_list)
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

    def stats(self) -> dict[str, Any]:
        conn = self._conn()
        meta = {
            str(r[0]): str(r[1]) for r in conn.execute("SELECT key, value FROM metadata").fetchall()
        }
        tty_counts = [{
            "tty": str(r[0]),
            "count": int(r[1])
        } for r in conn.execute(
            "SELECT tty, COUNT(*) FROM rxnorm_summary GROUP BY tty ORDER BY COUNT(*) DESC").
                      fetchall()]
        vectors = (self.vectors.size if self.vectors.index_path.exists() and
                   self.vectors.vectors_path.exists() else 0)
        return {
            "release_version": meta.get("release_version", "RXNORM_20AA_261207F"),
            "total_concepts": int(meta.get("total_rxnorm_concepts", 0)),
            "active_concepts": int(meta.get("active_concepts", 0)),
            "prescribable_concepts": int(meta.get("prescribable_concepts", 0)),
            "ndc_links": int(meta.get("ndc_links", 0)),
            "rel_edges": int(meta.get("rel_edges", 0)),
            "vectors": int(vectors),
            "tty_counts": tty_counts,
        }

    def query(
        self,
        text: str,
        k: int = DEFAULT_TOP_K,
        tty: str | None = None,
        ttys: Sequence[str] | None = None,
        prescribable_only: bool | None = None,
        is_brand: bool | None = None,
        has_ndc: bool | None = None,
        rerank: bool = DEFAULT_RERANK,
        rerank_candidates: int = DEFAULT_RERANK_CANDIDATES,
    ) -> list[dict[str, Any]]:
        """Run bilingual hybrid retrieval over active RxNorm concepts."""
        clean = normalize_whitespace(text)
        if not clean:
            return []
        if k < 1 or k > MAX_TOP_K:
            raise ValueError(f"k must be between 1 and {MAX_TOP_K}, got {k}")

        self._ensure_loaded()
        assert self._idx_to_code is not None
        conn = self._conn()

        eff_ttys: list[str] = []
        if ttys:
            eff_ttys.extend(t.strip().upper() for t in ttys if t and t.strip())
        if tty and tty.strip():
            upper_t = tty.strip().upper()
            if upper_t not in eff_ttys:
                eff_ttys.append(upper_t)

        sql_clauses: list[str] = []
        sql_params: list[object] = []
        fts_clauses: list[str] = []
        fts_params: list[object] = []

        if eff_ttys:
            ph = ",".join("?" for _ in eff_ttys)
            sql_clauses.append(f"tty IN ({ph})")
            sql_params.extend(eff_ttys)
            fts_clauses.append(f"tty IN ({ph})")
            fts_params.extend(eff_ttys)

        if prescribable_only is not None:
            flag = 1 if prescribable_only else 0
            sql_clauses.append("is_prescribable = ?")
            sql_params.append(flag)
            fts_clauses.append("is_prescribable = ?")
            fts_params.append(flag)

        if is_brand is not None:
            bflag = 1 if is_brand else 0
            sql_clauses.append("is_brand = ?")
            sql_params.append(bflag)
            fts_clauses.append("is_brand = ?")
            fts_params.append(bflag)

        if has_ndc is not None:
            if has_ndc:
                sql_clauses.append("ndc_count > 0")
                fts_clauses.append("has_ndc = 1")
            else:
                sql_clauses.append("ndc_count = 0")
                fts_clauses.append("has_ndc = 0")

        allowed_indices: np.ndarray | None = None
        allowed_set: frozenset[int] | set[int] | None = None
        only_prescribable_true = (prescribable_only is True and not eff_ttys and
                                  is_brand is None and has_ndc is None)
        if only_prescribable_true:
            allowed_indices = self._prescribable_indices
            allowed_set = self._prescribable_set
        elif sql_clauses:
            where_sql = " AND ".join(sql_clauses)
            id_rows = conn.execute(
                f"SELECT vec_idx FROM rxnorm_summary WHERE {where_sql}",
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
                fts_table="rxnorm_fts",
                query=clean,
                limit=limit,
                extra_where=fts_clauses,
                extra_params=fts_params,
                bonus_expr="(is_primary * 1.5 + is_prescribable * 0.4)",
                dedup=True,
            )
            if allowed_set is not None:
                raw = [item for item in raw if item[0] in allowed_set][:limit]
            return raw

        def exact_match_fn() -> set[int]:
            hits: set[int] = set()
            if clean.isdigit():
                row = conn.execute(
                    "SELECT vec_idx FROM rxnorm_summary WHERE rxcui = ?",
                    (clean,),
                ).fetchone()
                if row is not None:
                    hits.add(int(row[0]))

            ndc11 = normalize_ndc(clean)
            if ndc11 is not None:
                ndc_rows = conn.execute(
                    """
                    SELECT s.vec_idx
                    FROM rxnorm_ndcs n
                    JOIN rxnorm_summary s ON s.rxcui = n.rxcui
                    WHERE n.ndc11 = ?
                    LIMIT 25
                    """,
                    (ndc11,),
                ).fetchall()
                for r in ndc_rows:
                    hits.add(int(r[0]))

            upper_q = clean.upper()
            if _ATC_CODE_RE.match(upper_q):
                atc_rows = conn.execute(
                    """
                    SELECT s.vec_idx
                    FROM rxnorm_external_maps m
                    JOIN rxnorm_summary s ON s.rxcui = m.rxcui
                    WHERE m.sab = 'ATC' AND UPPER(m.code) = ?
                    LIMIT 25
                    """,
                    (upper_q,),
                ).fetchall()
                for r in atc_rows:
                    hits.add(int(r[0]))
            elif _DRUGBANK_ID_RE.match(upper_q):
                db_rows = conn.execute(
                    """
                    SELECT s.vec_idx
                    FROM rxnorm_external_maps m
                    JOIN rxnorm_summary s ON s.rxcui = m.rxcui
                    WHERE m.sab = 'DRUGBANK' AND UPPER(m.code) = ?
                    LIMIT 25
                    """,
                    (upper_q,),
                ).fetchall()
                for r in db_rows:
                    hits.add(int(r[0]))
            elif _UNII_CODE_RE.match(upper_q):
                unii_rows = conn.execute(
                    """
                    SELECT s.vec_idx
                    FROM rxnorm_attrs a
                    JOIN rxnorm_summary s ON s.rxcui = a.rxcui
                    WHERE a.atn = 'FDA_UNII_CODE' AND UPPER(a.atv) = ?
                    LIMIT 25
                    """,
                    (upper_q,),
                ).fetchall()
                for r in unii_rows:
                    hits.add(int(r[0]))

            name_rows = conn.execute(
                """
                SELECT vec_idx FROM rxnorm_summary
                WHERE LOWER(name) = LOWER(?) OR LOWER(psn) = LOWER(?)
                LIMIT 10
                """,
                (clean, clean),
            ).fetchall()
            for r in name_rows:
                hits.add(int(r[0]))

            syn_rows = conn.execute(
                """
                SELECT s.vec_idx
                FROM rxnorm_synonyms syn
                JOIN rxnorm_summary s ON s.rxcui = syn.rxcui
                WHERE syn.suppress = 'N' AND LOWER(syn.str) = LOWER(?)
                LIMIT 10
                """,
                (clean,),
            ).fetchall()
            for r in syn_rows:
                hits.add(int(r[0]))

            if allowed_set is not None:
                hits &= allowed_set
            return hits

        def fetch_docs_fn(vec_indices: Sequence[int]) -> dict[int, str]:
            if not vec_indices:
                return {}
            placeholders = ",".join("?" for _ in vec_indices)
            rows = conn.execute(
                f"""
                SELECT vec_idx, rxcui, tty, name, psn, rxterm_form, strength, search_doc
                FROM rxnorm_summary
                WHERE vec_idx IN ({placeholders})
                """,
                list(vec_indices),
            ).fetchall()
            docs: dict[int, str] = {}
            for r in rows:
                lines = [f"RxCUI {r['rxcui']} [{r['tty']}]: {r['search_doc']}"]
                meta_bits = []
                if r["rxterm_form"]:
                    meta_bits.append(f"Form: {r['rxterm_form']}")
                if r["strength"]:
                    meta_bits.append(f"Strength: {r['strength']}")
                if meta_bits:
                    lines.append(" | ".join(meta_bits))
                docs[int(r["vec_idx"])] = "\n".join(lines)
            return docs

        ranked = run_hybrid_retrieval(
            query=clean,
            k=k,
            rerank=rerank,
            rerank_candidates=rerank_candidates,
            query_instruction=RXNORM_QUERY_INSTRUCTION,
            rerank_instruction=RXNORM_RERANK_INSTRUCTION,
            embedder=self._get_embedder(),
            reranker=self._get_reranker() if rerank else None,
            vector_store=self.vectors,
            idx_to_code=self._idx_to_code,
            allowed_indices=allowed_indices,
            lexical_search_fn=lexical_search_fn,
            exact_match_fn=exact_match_fn,
            fetch_docs_fn=fetch_docs_fn,
            prior_by_idx=self._priors,
            allowed_set=allowed_set,
        )
        if not ranked:
            return []

        placeholders = ",".join("?" for _ in ranked)
        rows = conn.execute(
            f"""
            SELECT vec_idx, rxcui, tty, name, psn, is_prescribable, is_brand,
                   ndc_count, spl_count, rxterm_form, strength, atc_codes, snomed_ids
            FROM rxnorm_summary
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
                "code": row["rxcui"],
                "rxcui": row["rxcui"],
                "tty": row["tty"],
                "name": row["name"],
                "psn": row["psn"],
                "is_prescribable": bool(row["is_prescribable"]),
                "is_brand": bool(row["is_brand"]),
                "ndc_count": int(row["ndc_count"]),
                "spl_count": int(row["spl_count"]),
                "rxterm_form": row["rxterm_form"],
                "strength": row["strength"],
                "atc_codes": json.loads(row["atc_codes"]),
                "snomed_ids": json.loads(row["snomed_ids"]),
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

    def _enrich_snomed_terms(self, sctids: list[str]) -> dict[str, str]:
        if not sctids:
            return {}
        snomed_conn = self._snomed_conn()
        if snomed_conn is None:
            return {}
        placeholders = ",".join("?" for _ in sctids)
        rows = snomed_conn.execute(
            f"SELECT concept_id, preferred_term FROM concept_summary WHERE concept_id IN ({placeholders})",
            sctids,
        ).fetchall()
        return {str(r[0]): str(r[1]) for r in rows}

    def get_code(self, rxcui: str) -> dict[str, Any] | None:
        """Inspect an RxNorm concept (active, obsolete, or retired/merged via history)."""
        clean = normalize_whitespace(rxcui)
        if not clean:
            return None
        conn = self._conn()
        row = conn.execute("SELECT * FROM rxnorm_concepts WHERE rxcui = ?", (clean,)).fetchone()
        if row is None:
            hist_rows = conn.execute(
                """
                SELECT old_rxcui, new_rxcui, source_table, tty, str, version_info
                FROM rxnorm_history
                WHERE old_rxcui = ?
                """,
                (clean,),
            ).fetchall()
            if not hist_rows:
                return None
            targets: list[dict[str, Any]] = []
            seen_targets: set[str] = set()
            for h in hist_rows:
                new_cui = str(h["new_rxcui"])
                if new_cui in seen_targets:
                    continue
                seen_targets.add(new_cui)
                target_row = conn.execute(
                    "SELECT rxcui, tty, name, is_active, is_prescribable FROM rxnorm_concepts WHERE rxcui = ?",
                    (new_cui,),
                ).fetchone()
                targets.append({
                    "rxcui": new_cui,
                    "tty": str(target_row["tty"]) if target_row else None,
                    "name": str(target_row["name"]) if target_row else None,
                    "is_active": bool(target_row["is_active"]) if target_row else False,
                    "is_prescribable": bool(target_row["is_prescribable"]) if target_row else False,
                    "source_table": str(h["source_table"]),
                    "version_info": str(h["version_info"]),
                })
            return {
                "code": clean,
                "rxcui": clean,
                "is_active": False,
                "found_in_history": True,
                "archived_records": [{
                    "tty": str(h["tty"]),
                    "str": str(h["str"]),
                    "source_table": str(h["source_table"]),
                    "version_info": str(h["version_info"]),
                } for h in hist_rows[:20]],
                "merged_to": targets,
            }

        synonyms = [{
            "tty": str(r["tty"]),
            "str": str(r["str"]),
            "suppress": str(r["suppress"]),
            "prescribable": r["cvf"] == "4096",
        } for r in conn.execute(
            """
            SELECT tty, str, suppress, cvf
            FROM rxnorm_synonyms
            WHERE rxcui = ?
            ORDER BY (suppress = 'N') DESC, tty, str
            """,
            (clean,),
        ).fetchall()]

        attrs: dict[str, list[str]] = collections.defaultdict(list)
        for r in conn.execute(
                "SELECT atn, atv FROM rxnorm_attrs WHERE rxcui = ? ORDER BY atn, atv",
            (clean,),
        ).fetchall():
            attrs[str(r["atn"])].append(str(r["atv"]))

        ndcs = [{
            "ndc11": str(r["ndc11"]),
            "raw_ndc": str(r["raw_ndc"]),
            "sab": str(r["sab"]),
            "active": str(r["suppress"]) == "N",
        } for r in conn.execute(
            """
            SELECT ndc11, raw_ndc, sab, suppress
            FROM rxnorm_ndcs
            WHERE rxcui = ?
            ORDER BY (suppress = 'N') DESC, ndc11
            LIMIT 100
            """,
            (clean,),
        ).fetchall()]

        ext_rows = conn.execute(
            """
            SELECT sab, tty, code, str, suppress
            FROM rxnorm_external_maps
            WHERE rxcui = ?
            ORDER BY sab, code, tty
            """,
            (clean,),
        ).fetchall()
        snomed_ids = sorted({str(r["code"]) for r in ext_rows if r["sab"] == "SNOMEDCT_US"})
        snomed_terms = self._enrich_snomed_terms(snomed_ids)

        external_maps: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
        for r in ext_rows:
            sab = str(r["sab"])
            item: dict[str, Any] = {
                "code": str(r["code"]),
                "tty": str(r["tty"]),
                "str": str(r["str"]),
                "active": str(r["suppress"]) == "N",
            }
            if sab == "SNOMEDCT_US" and str(r["code"]) in snomed_terms:
                item["snomed_preferred_term"] = snomed_terms[str(r["code"])]
            external_maps[sab].append(item)

        semantic_types = [{
            "tui": str(r["tui"]),
            "sty": str(r["sty"])
        } for r in conn.execute(
            "SELECT tui, sty FROM rxnorm_sty WHERE rxcui = ? ORDER BY tui",
            (clean,),
        ).fetchall()]

        rel_rows = conn.execute(
            """
            SELECT rel.rel, rel.rela, rel.rxcui2, c.tty, c.name, c.is_active, c.is_prescribable
            FROM rxnorm_rel rel
            JOIN rxnorm_concepts c ON c.rxcui = rel.rxcui2
            WHERE rel.rxcui1 = ?
            ORDER BY rel.rela, c.is_active DESC, c.is_prescribable DESC, c.name
            """,
            (clean,),
        ).fetchall()
        rel_by_type: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
        for r in rel_rows:
            rela = str(r["rela"])
            if len(rel_by_type[rela]) < 25:
                rel_by_type[rela].append({
                    "rxcui": str(r["rxcui2"]),
                    "tty": str(r["tty"]),
                    "name": str(r["name"]),
                    "is_active": bool(r["is_active"]),
                    "is_prescribable": bool(r["is_prescribable"]),
                })

        history_into = [{
            "old_rxcui": str(r["old_rxcui"]),
            "source_table": str(r["source_table"]),
            "version_info": str(r["version_info"]),
        } for r in conn.execute(
            """
            SELECT old_rxcui, source_table, version_info
            FROM rxnorm_history
            WHERE new_rxcui = ?
            LIMIT 25
            """,
            (clean,),
        ).fetchall()]

        return {
            "code": str(row["rxcui"]),
            "rxcui": str(row["rxcui"]),
            "tty": str(row["tty"]),
            "name": str(row["name"]),
            "psn": row["psn"],
            "suppress": str(row["suppress"]),
            "is_active": bool(row["is_active"]),
            "is_prescribable": bool(row["is_prescribable"]),
            "is_brand": bool(row["is_brand"]),
            "ndc_count": int(row["ndc_count"]),
            "spl_count": int(row["spl_count"]),
            "rxterm_form": row["rxterm_form"],
            "strength": row["strength"],
            "human_drug": bool(row["human_drug"]),
            "vet_drug": bool(row["vet_drug"]),
            "obsoleted_date": row["obsoleted_date"],
            "activated_date": row["activated_date"],
            "semantic_types": semantic_types,
            "synonyms": synonyms,
            "attributes": dict(attrs),
            "ndcs": ndcs,
            "external_maps": dict(external_maps),
            "relations": dict(rel_by_type),
            "merged_from": history_into,
        }

    def get_relations(
        self,
        rxcui: str,
        rela: str | None = None,
        limit: int = 100,
    ) -> dict[str, Any] | None:
        """Inspect drug-model graph relations for an RxNorm concept."""
        clean = normalize_whitespace(rxcui)
        if not clean:
            return None
        conn = self._conn()
        root = conn.execute(
            "SELECT rxcui, tty, name, is_active, is_prescribable FROM rxnorm_concepts WHERE rxcui = ?",
            (clean,),
        ).fetchone()
        if root is None:
            return None

        params: list[object] = [clean]
        rela_clause = ""
        if rela and rela.strip():
            rela_clause = "AND LOWER(rel.rela) = LOWER(?)"
            params.append(rela.strip())

        total = int(
            conn.execute(
                f"SELECT COUNT(*) FROM rxnorm_rel rel WHERE rel.rxcui1 = ? {rela_clause}",
                params,
            ).fetchone()[0])

        rows = conn.execute(
            f"""
            SELECT rel.rel, rel.rela, rel.rxcui2, c.tty, c.name, c.is_active, c.is_prescribable
            FROM rxnorm_rel rel
            JOIN rxnorm_concepts c ON c.rxcui = rel.rxcui2
            WHERE rel.rxcui1 = ? {rela_clause}
            ORDER BY rel.rela, c.is_active DESC, c.is_prescribable DESC, c.name
            LIMIT ?
            """,
            [*params, limit],
        ).fetchall()

        relations: list[dict[str, Any]] = []
        by_rela: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
        for r in rows:
            item = {
                "rel": str(r["rel"]),
                "rela": str(r["rela"]),
                "rxcui": str(r["rxcui2"]),
                "tty": str(r["tty"]),
                "name": str(r["name"]),
                "is_active": bool(r["is_active"]),
                "is_prescribable": bool(r["is_prescribable"]),
            }
            relations.append(item)
            by_rela[str(r["rela"])].append({
                "rxcui": item["rxcui"],
                "tty": item["tty"],
                "name": item["name"],
                "is_active": item["is_active"],
                "is_prescribable": item["is_prescribable"],
            })

        return {
            "rxcui": str(root["rxcui"]),
            "tty": str(root["tty"]),
            "name": str(root["name"]),
            "is_active": bool(root["is_active"]),
            "is_prescribable": bool(root["is_prescribable"]),
            "total": total,
            "count": len(relations),
            "by_rela": dict(by_rela),
            "relations": relations,
        }

    def lookup_ndc(self, raw_ndc: str, limit: int = 50) -> dict[str, Any]:
        """Resolve an 11-digit or hyphenated FDA NDC to RxNorm concepts."""
        ndc11 = normalize_ndc(raw_ndc)
        if ndc11 is None:
            raise ValueError(
                f"Invalid NDC format: {raw_ndc!r}. Expected 11-digit or hyphenated FDA NDC (e.g. '00071-0155-23')."
            )
        conn = self._conn()
        rows = conn.execute(
            """
            SELECT n.ndc11, n.raw_ndc, n.sab, n.suppress,
                   c.rxcui, c.tty, c.name, c.psn, c.is_active, c.is_prescribable, c.is_brand
            FROM rxnorm_ndcs n
            JOIN rxnorm_concepts c ON c.rxcui = n.rxcui
            WHERE n.ndc11 = ?
            ORDER BY c.is_active DESC, c.is_prescribable DESC, (n.suppress = 'N') DESC, c.rxcui
            LIMIT ?
            """,
            (ndc11, limit),
        ).fetchall()
        results = [{
            "code": str(r["rxcui"]),
            "rxcui": str(r["rxcui"]),
            "tty": str(r["tty"]),
            "name": str(r["name"]),
            "psn": r["psn"],
            "is_active": bool(r["is_active"]),
            "is_prescribable": bool(r["is_prescribable"]),
            "is_brand": bool(r["is_brand"]),
            "ndc11": str(r["ndc11"]),
            "raw_ndc": str(r["raw_ndc"]),
            "ndc_sab": str(r["sab"]),
            "ndc_active": str(r["suppress"]) == "N",
        } for r in rows]
        return {
            "query_ndc": raw_ndc,
            "ndc11": ndc11,
            "count": len(results),
            "results": results,
        }

    def lookup_by_snomed(self, sctid: str, limit: int = 50) -> list[dict[str, Any]]:
        """Reverse-lookup RxNorm concepts mapped to a SNOMED CT concept ID."""
        clean = normalize_whitespace(sctid)
        if not clean:
            return []
        conn = self._conn()
        rows = conn.execute(
            """
            SELECT c.rxcui, c.tty, c.name, c.psn, c.is_active, c.is_prescribable,
                   c.ndc_count, m.tty AS snomed_tty, m.str AS snomed_str
            FROM rxnorm_external_maps m
            JOIN rxnorm_concepts c ON c.rxcui = m.rxcui
            WHERE m.sab = 'SNOMEDCT_US' AND m.code = ?
            ORDER BY c.is_active DESC, c.is_prescribable DESC, c.ndc_count DESC,
                     (m.tty = 'PT') DESC, c.rxcui
            """,
            (clean,),
        ).fetchall()
        out: list[dict[str, Any]] = []
        seen_cuis: set[str] = set()
        for r in rows:
            cui = str(r["rxcui"])
            if cui in seen_cuis:
                continue
            seen_cuis.add(cui)
            out.append({
                "code": cui,
                "rxcui": cui,
                "tty": str(r["tty"]),
                "name": str(r["name"]),
                "psn": r["psn"],
                "is_active": bool(r["is_active"]),
                "is_prescribable": bool(r["is_prescribable"]),
                "ndc_count": int(r["ndc_count"]),
                "snomed_tty": str(r["snomed_tty"]),
                "snomed_term": str(r["snomed_str"]),
            })
            if len(out) >= limit:
                break
        return out

    def lookup_by_atc(self, atc_code: str, limit: int = 50) -> list[dict[str, Any]]:
        """Reverse-lookup RxNorm concepts mapped to an ATC code or prefix (e.g. 'N02BE01' or 'A10BA')."""
        clean = normalize_whitespace(atc_code).upper()
        if not clean:
            return []
        conn = self._conn()
        rows = conn.execute(
            """
            SELECT c.rxcui, c.tty, c.name, c.psn, c.is_active, c.is_prescribable,
                   c.ndc_count, m.code AS atc_code, m.tty AS atc_tty, m.str AS atc_str
            FROM rxnorm_external_maps m
            JOIN rxnorm_concepts c ON c.rxcui = m.rxcui
            WHERE m.sab = 'ATC' AND UPPER(m.code) LIKE ?
            ORDER BY (UPPER(m.code) = ?) DESC, c.is_active DESC, c.is_prescribable DESC,
                     c.ndc_count DESC, c.rxcui
            """,
            (f"{clean}%", clean),
        ).fetchall()
        out: list[dict[str, Any]] = []
        seen_pairs: set[tuple[str, str]] = set()
        for r in rows:
            cui = str(r["rxcui"])
            code_val = str(r["atc_code"])
            if (cui, code_val) in seen_pairs:
                continue
            seen_pairs.add((cui, code_val))
            out.append({
                "code": cui,
                "rxcui": cui,
                "tty": str(r["tty"]),
                "name": str(r["name"]),
                "psn": r["psn"],
                "is_active": bool(r["is_active"]),
                "is_prescribable": bool(r["is_prescribable"]),
                "ndc_count": int(r["ndc_count"]),
                "atc_code": code_val,
                "atc_tty": str(r["atc_tty"]),
                "atc_term": str(r["atc_str"]),
            })
            if len(out) >= limit:
                break
        return out
