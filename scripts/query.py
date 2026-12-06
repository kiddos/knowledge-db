#!/usr/bin/env python3
"""Quick CLI wrapper to query SNOMED-CT or LOINC from the built knowledge databases."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from knowledge_db.client import KnowledgeDBClient
from knowledge_db.config import DEFAULT_RERANK


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Query SNOMED-CT or LOINC top-k codes from the built knowledge DB.")
    parser.add_argument("target", choices=("snomed", "loinc"), help="Terminology to query")
    parser.add_argument("text", help="English or Traditional Chinese query text")
    parser.add_argument("-k", type=int, default=10, help="Number of results to return")
    rerank_group = parser.add_mutually_exclusive_group()
    rerank_group.add_argument(
        "--rerank",
        dest="rerank",
        action="store_true",
        help="Enable optional Qwen3 reranker (higher precision, slower)",
    )
    rerank_group.add_argument(
        "--no-rerank",
        dest="rerank",
        action="store_false",
        help="Disable Qwen3 reranker (default fast mode)",
    )
    parser.set_defaults(rerank=DEFAULT_RERANK)
    parser.add_argument("--semantic-tag", default=None, help="SNOMED semantic tag filter")
    parser.add_argument("--branch", default=None, help="SNOMED top-level hierarchy filter")
    parser.add_argument("--classtype", default=None, help="LOINC ClassType (1..4)")
    parser.add_argument("--loinc-class", default=None, help="LOINC CLASS (e.g. CHEM)")
    parser.add_argument("--scale", default=None, help="LOINC SCALE_TYP (e.g. Qn)")
    parser.add_argument("--embed-model", default=None, help="Embedding model ID / vector DB")
    args = parser.parse_args()

    client = KnowledgeDBClient(embed_model=args.embed_model)
    if args.target == "snomed":
        results = client.query_snomed(
            text=args.text,
            k=args.k,
            semantic_tag=args.semantic_tag,
            top_hierarchy=args.branch,
            rerank=args.rerank,
        )
    else:
        results = client.query_loinc(
            text=args.text,
            k=args.k,
            classtype=args.classtype,
            loinc_class=args.loinc_class,
            scale_typ=args.scale,
            rerank=args.rerank,
        )
    print(json.dumps(results, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
