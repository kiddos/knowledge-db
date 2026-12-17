#!/usr/bin/env python3
"""Build SQLite (relational/graph + FTS5) and USearch vector databases for SNOMED-CT, LOINC, and ICD-10-CM."""

from __future__ import annotations

import argparse

from knowledge_db.config import EMBED_MODEL_ID
from knowledge_db.embeddings import create_embedder
from knowledge_db.icd10cm.builder import build_icd10cm_sqlite, build_icd10cm_vectors
from knowledge_db.icd10pcs.builder import build_icd10pcs_sqlite, build_icd10pcs_vectors
from knowledge_db.loinc.builder import build_loinc_sqlite, build_loinc_vectors
from knowledge_db.rxnorm.builder import build_rxnorm_sqlite, build_rxnorm_vectors
from knowledge_db.snomed.builder import build_snomed_sqlite, build_snomed_vectors
from knowledge_db.ucum.builder import build_ucum_sqlite, build_ucum_vectors
from knowledge_db.icd11.builder import build_icd11_sqlite, build_icd11_vectors
from knowledge_db.hl7.builder import build_hl7_sqlite, build_hl7_vectors
from knowledge_db.hpo.builder import build_hpo_sqlite, build_hpo_vectors


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build SNOMED-CT, LOINC, and ICD-10-CM knowledge databases.")
    parser.add_argument(
        "--target",
        choices=("all", "snomed", "loinc", "icd10cm", "icd10pcs", "rxnorm", "ucum", "icd11", "hpo",
                 "hl7"),
        default="all",
        help="Which knowledge database(s) to build",
    )
    parser.add_argument(
        "--sqlite-only",
        action="store_true",
        help="Only build the SQLite + FTS5 relational/graph databases (skip vector embedding)",
    )
    parser.add_argument(
        "--vectors-only",
        action="store_true",
        help="Only build vector embeddings + USearch indexes from existing SQLite summary tables",
    )
    parser.add_argument("--batch-size", type=int, default=64, help="GPU embedding batch size")
    parser.add_argument("--chunk-size", type=int, default=4096, help="Checkpoint chunk size")
    parser.add_argument("--device", default=None, help="Torch device override (e.g. cuda, cpu)")
    parser.add_argument(
        "--embed-model",
        default=None,
        help=f"Embedding model ID for vector DB build (default: {EMBED_MODEL_ID})",
    )
    args = parser.parse_args()

    if args.sqlite_only and args.vectors_only:
        parser.error("--sqlite-only and --vectors-only cannot be used together")

    targets = (("loinc", "snomed", "icd10cm", "icd10pcs", "rxnorm", "ucum", "icd11", "hpo",
                "hl7") if args.target == "all" else (args.target,))

    if not args.vectors_only:
        if "loinc" in targets:
            build_loinc_sqlite()
        if "snomed" in targets:
            build_snomed_sqlite()
        if "icd10cm" in targets:
            build_icd10cm_sqlite()
        if "icd10pcs" in targets:
            build_icd10pcs_sqlite()
        if "rxnorm" in targets:
            build_rxnorm_sqlite()
        if "ucum" in targets:
            build_ucum_sqlite()
        if "icd11" in targets:
            build_icd11_sqlite()
        if "hpo" in targets:
            build_hpo_sqlite()
        if "hl7" in targets:
            build_hl7_sqlite()

    if not args.sqlite_only:
        embedder = create_embedder(
            model_id=args.embed_model or EMBED_MODEL_ID,
            device=args.device,
        )
        if "loinc" in targets:
            build_loinc_vectors(
                embedder=embedder,
                batch_size=args.batch_size,
                chunk_size=args.chunk_size,
            )
        if "snomed" in targets:
            build_snomed_vectors(
                embedder=embedder,
                batch_size=args.batch_size,
                chunk_size=args.chunk_size,
            )
        if "icd10cm" in targets:
            build_icd10cm_vectors(
                embedder=embedder,
                batch_size=args.batch_size,
                chunk_size=args.chunk_size,
            )
        if "icd10pcs" in targets:
            build_icd10pcs_vectors(
                embedder=embedder,
                batch_size=args.batch_size,
                chunk_size=args.chunk_size,
            )
        if "rxnorm" in targets:
            build_rxnorm_vectors(
                embedder=embedder,
                batch_size=args.batch_size,
                chunk_size=args.chunk_size,
            )
        if "ucum" in targets:
            build_ucum_vectors(
                embedder=embedder,
                batch_size=args.batch_size,
                chunk_size=args.chunk_size,
            )
        if "icd11" in targets:
            build_icd11_vectors(
                embedder=embedder,
                batch_size=args.batch_size,
                chunk_size=args.chunk_size,
            )
        if "hpo" in targets:
            build_hpo_vectors(
                embedder=embedder,
                batch_size=args.batch_size,
                chunk_size=args.chunk_size,
            )
        if "hl7" in targets:
            build_hl7_vectors(
                embedder=embedder,
                batch_size=args.batch_size,
                chunk_size=args.chunk_size,
            )


if __name__ == "__main__":
    main()
