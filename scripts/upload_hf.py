#!/usr/bin/env python3
"""Upload prepared SNOMED-CT, LOINC, and ICD-10-CM databases to Hugging Face Hub."""

from __future__ import annotations

import argparse
import os
import pathlib
import sys

from huggingface_hub import CommitOperationAdd, HfApi

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def _load_dotenv(env_path: pathlib.Path) -> None:
    """Load simple KEY=VALUE pairs from a .env file into os.environ if unset."""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export "):].strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key:
            os.environ.setdefault(key, value)


from knowledge_db.config import (
    EMBED_MODEL_ID,
    ICD10CM_SQLITE_PATH,
    LOINC_SQLITE_PATH,
    SNOMED_SQLITE_PATH,
    discover_vector_dbs,
    resolve_vector_paths,
    vector_meta_path,
)

_SQLITE_PATHS: dict[str, pathlib.Path] = {
    "snomed": SNOMED_SQLITE_PATH,
    "loinc": LOINC_SQLITE_PATH,
    "icd10cm": ICD10CM_SQLITE_PATH,
}


def collect_db_files(
    targets: tuple[str, ...],
    embed_model: str | None = None,
    all_models: bool = False,
    sqlite_only: bool = False,
    vectors_only: bool = False,
) -> list[pathlib.Path]:
    """Collect prepared SQLite and vector database files for the requested targets."""
    files: list[pathlib.Path] = []
    seen: set[pathlib.Path] = set()

    def _add(path: pathlib.Path, *, required: bool = True) -> None:
        if not path.exists():
            if required:
                raise FileNotFoundError(f"Required database file not found: {path}. "
                                        "Run scripts/build_all.py first.")
            return
        if path not in seen:
            seen.add(path)
            files.append(path)

    for target in targets:
        if not vectors_only:
            _add(_SQLITE_PATHS[target], required=True)

        if not sqlite_only:
            if all_models:
                discovered = discover_vector_dbs(target)
                if not discovered:
                    raise FileNotFoundError(
                        f"No built vector databases found for target '{target}'. "
                        "Run scripts/build_all.py first.")
                for entry in discovered:
                    usearch_path = pathlib.Path(entry["usearch_path"])
                    vectors_path = pathlib.Path(entry["vectors_path"])
                    _add(usearch_path, required=True)
                    _add(vectors_path, required=True)
                    _add(vector_meta_path(usearch_path), required=False)
            else:
                usearch_path, vectors_path = resolve_vector_paths(
                    target,
                    model_id=embed_model or EMBED_MODEL_ID,
                )
                _add(usearch_path, required=True)
                _add(vectors_path, required=True)
                _add(vector_meta_path(usearch_path), required=False)

    return files


def _format_size(num_bytes: int) -> str:
    """Format byte count as a human-readable string."""
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0 or unit == "TB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024.0
    return f"{num_bytes} B"


def main() -> None:
    _load_dotenv(ROOT / ".env")
    parser = argparse.ArgumentParser(
        description="Upload prepared SNOMED-CT, LOINC, and ICD-10-CM databases to Hugging Face Hub."
    )
    parser.add_argument(
        "repo_id",
        nargs="?",
        default=None,
        help="Target Hugging Face repository ID (default: HF_REPO_ID or <username>/knowledge-db)",
    )
    parser.add_argument(
        "--target",
        choices=("all", "snomed", "loinc", "icd10cm"),
        default="all",
        help="Which terminology database(s) to upload (default: all)",
    )
    parser.add_argument(
        "--repo-type",
        choices=("dataset", "model"),
        default="dataset",
        help="Hugging Face repository type (default: dataset)",
    )
    parser.add_argument(
        "--public",
        action="store_true",
        help="Create the repository as public instead of private (default: private)",
    )
    parser.add_argument(
        "--embed-model",
        default=None,
        help=f"Embedding model ID whose vector files to upload (default: {EMBED_MODEL_ID})",
    )
    parser.add_argument(
        "--all-models",
        action="store_true",
        help="Upload vector files for all discovered embedding models instead of only --embed-model",
    )
    parser.add_argument(
        "--sqlite-only",
        action="store_true",
        help="Only upload SQLite databases (skip USearch and vector files)",
    )
    parser.add_argument(
        "--vectors-only",
        action="store_true",
        help="Only upload USearch, vector, and metadata files (skip SQLite databases)",
    )
    parser.add_argument(
        "--path-prefix",
        default="",
        help="Optional subdirectory prefix inside the Hugging Face repository",
    )
    parser.add_argument(
        "--revision",
        default="main",
        help="Target branch or revision in the repository (default: main)",
    )
    parser.add_argument(
        "--commit-message",
        default=None,
        help="Custom commit message for the upload",
    )
    parser.add_argument(
        "--create-pr",
        action="store_true",
        help="Upload changes as a pull request instead of committing directly",
    )
    parser.add_argument(
        "--num-threads",
        type=int,
        default=5,
        help="Number of concurrent upload threads for LFS files (default: 5)",
    )
    parser.add_argument(
        "--token",
        default=None,
        help="Hugging Face API token (defaults to HF_TOKEN env var or cached login)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="List files and sizes that would be uploaded without contacting Hugging Face",
    )
    args = parser.parse_args()

    if args.sqlite_only and args.vectors_only:
        parser.error("--sqlite-only and --vectors-only cannot be used together")
    if args.all_models and args.embed_model is not None:
        parser.error("--all-models and --embed-model cannot be used together")

    targets = ("loinc", "snomed", "icd10cm") if args.target == "all" else (args.target,)
    files = collect_db_files(
        targets=targets,
        embed_model=args.embed_model,
        all_models=args.all_models,
        sqlite_only=args.sqlite_only,
        vectors_only=args.vectors_only,
    )

    prefix = args.path_prefix.strip("/")
    operations: list[CommitOperationAdd] = []
    total_bytes = 0
    for path in files:
        rel_path = path.relative_to(ROOT).as_posix()
        repo_path = f"{prefix}/{rel_path}" if prefix else rel_path
        size = path.stat().st_size
        total_bytes += size
        operations.append(CommitOperationAdd(path_in_repo=repo_path, path_or_fileobj=path))
        print(f"  {repo_path} ({_format_size(size)})")

    print(f"Total: {len(operations)} files, {_format_size(total_bytes)}")

    if args.dry_run:
        print("Dry run enabled; skipping Hugging Face upload.")
        return

    commit_message = args.commit_message or (f"Upload prepared knowledge-db ({', '.join(targets)})")

    api = HfApi(token=args.token)
    repo_id = args.repo_id or os.environ.get("HF_REPO_ID")
    if not repo_id:
        username = api.whoami()["name"]
        repo_id = f"{username}/knowledge-db"

    repo_url = api.create_repo(
        repo_id=repo_id,
        repo_type=args.repo_type,
        private=not args.public,
        exist_ok=True,
    )
    print(f"Target repository: {repo_url}")

    commit_info = api.create_commit(
        repo_id=repo_id,
        repo_type=args.repo_type,
        operations=operations,
        commit_message=commit_message,
        revision=args.revision,
        create_pr=args.create_pr,
        num_threads=args.num_threads,
    )
    print(f"Upload complete: {commit_info.commit_url}")


if __name__ == "__main__":
    main()
