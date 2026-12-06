"""Importable Python client coordinating SNOMED-CT and LOINC knowledge databases."""

from __future__ import annotations

import pathlib
from typing import Any, Sequence

from knowledge_db.config import (
    DEFAULT_RERANK,
    DEFAULT_RERANK_CANDIDATES,
    DEFAULT_TOP_K,
    LOINC_SQLITE_PATH,
    LOINC_USEARCH_PATH,
    LOINC_VECTORS_PATH,
    SNOMED_SQLITE_PATH,
    SNOMED_USEARCH_PATH,
    SNOMED_VECTORS_PATH,
)
from knowledge_db.embeddings import Qwen3Reranker, create_embedder
from knowledge_db.loinc.service import LoincService
from knowledge_db.snomed.service import SnomedService


class KnowledgeDBClient:
    """Unified high-level Python client sharing a single GPU embedder & reranker."""

    def __init__(
        self,
        snomed_sqlite_path: pathlib.Path = SNOMED_SQLITE_PATH,
        snomed_usearch_path: pathlib.Path = SNOMED_USEARCH_PATH,
        snomed_vectors_path: pathlib.Path = SNOMED_VECTORS_PATH,
        loinc_sqlite_path: pathlib.Path = LOINC_SQLITE_PATH,
        loinc_usearch_path: pathlib.Path = LOINC_USEARCH_PATH,
        loinc_vectors_path: pathlib.Path = LOINC_VECTORS_PATH,
        embedder: object | None = None,
        reranker: object | None = None,
    ) -> None:
        self.embedder = embedder if embedder is not None else create_embedder()
        self.reranker = reranker if reranker is not None else Qwen3Reranker()
        self.snomed = SnomedService(
            sqlite_path=snomed_sqlite_path,
            usearch_path=snomed_usearch_path,
            vectors_path=snomed_vectors_path,
            embedder=self.embedder,
            reranker=self.reranker,
        )
        self.loinc = LoincService(
            sqlite_path=loinc_sqlite_path,
            usearch_path=loinc_usearch_path,
            vectors_path=loinc_vectors_path,
            embedder=self.embedder,
            reranker=self.reranker,
        )

    def warmup(self, load_reranker: bool = DEFAULT_RERANK) -> None:
        """Eagerly load SQLite indexes, USearch maps, and neural models into memory."""
        self.snomed._ensure_loaded()
        self.loinc._ensure_loaded()
        if hasattr(self.embedder, "load"):
            self.embedder.load()
        if load_reranker and hasattr(self.reranker, "load"):
            self.reranker.load()

    def query_snomed(
        self,
        text: str,
        k: int = DEFAULT_TOP_K,
        semantic_tag: str | None = None,
        top_hierarchy: str | None = None,
        has_icd10: bool | None = None,
        rerank: bool = DEFAULT_RERANK,
        rerank_candidates: int = DEFAULT_RERANK_CANDIDATES,
    ) -> list[dict[str, Any]]:
        return self.snomed.query(
            text=text,
            k=k,
            semantic_tag=semantic_tag,
            top_hierarchy=top_hierarchy,
            has_icd10=has_icd10,
            rerank=rerank,
            rerank_candidates=rerank_candidates,
        )

    def query_loinc(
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
        return self.loinc.query(
            text=text,
            k=k,
            statuses=statuses,
            classtype=classtype,
            loinc_class=loinc_class,
            scale_typ=scale_typ,
            system=system,
            exclude_third_party_copyright=exclude_third_party_copyright,
            rerank=rerank,
            rerank_candidates=rerank_candidates,
        )
