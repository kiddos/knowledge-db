#!/usr/bin/env python3
"""Launch the FastAPI knowledge database query server."""

from __future__ import annotations

import argparse
import pathlib
import sys

import uvicorn

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from knowledge_db.api import create_app
from knowledge_db.embeddings import configure_hf_ssl_verification


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve SNOMED-CT and LOINC bilingual query API.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument(
        "--warmup",
        action="store_true",
        help="Preload SQLite, USearch, and default embedding model on startup",
    )
    parser.add_argument(
        "--embed-model",
        default=None,
        help="Default embedding model ID / vector DB to serve",
    )
    parser.add_argument(
        "--rerank-model",
        default=None,
        help="Default reranker model ID to serve",
    )
    parser.add_argument(
        "--ignore-ssl",
        "--insecure",
        action="store_true",
        dest="ignore_ssl",
        help="Ignore SSL certificate verification when downloading models from Hugging Face",
    )
    args = parser.parse_args()

    if args.ignore_ssl:
        configure_hf_ssl_verification(verify=False)

    application = create_app(
        warmup_on_startup=args.warmup,
        embed_model=args.embed_model,
        rerank_model=args.rerank_model,
    )
    uvicorn.run(application, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
