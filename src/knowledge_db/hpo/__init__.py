"""Human Phenotype Ontology (HPO) SQLite + USearch vector database builder and service."""

from __future__ import annotations

from knowledge_db.hpo.builder import build_hpo_sqlite, build_hpo_vectors
from knowledge_db.hpo.service import HpoService

__all__ = ["HpoService", "build_hpo_sqlite", "build_hpo_vectors"]
