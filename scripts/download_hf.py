#!/usr/bin/env python3
"""Download prepared SNOMED-CT, LOINC, ICD-10-CM, and ICD-10-PCS databases from Hugging Face Hub."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import sqlite3
from typing import Any

from dotenv import load_dotenv
from huggingface_hub import HfApi, hf_hub_download
from huggingface_hub.hf_api import RepoFile
import numpy as np
from usearch.index import Index

from knowledge_db.config import (
    EMBED_MODEL_ID,
    ICD10CM_SQLITE_PATH,
    ICD10PCS_SQLITE_PATH,
    ICD11_SQLITE_PATH,
    LOINC_SQLITE_PATH,
    RXNORM_SQLITE_PATH,
    SNOMED_SQLITE_PATH,
    UCUM_SQLITE_PATH,
    embed_model_slug,
    resolve_vector_paths,
)

ROOT = pathlib.Path(__file__).resolve().parent.parent

_SQLITE_MAGIC = b"SQLite format 3\x00"
_NUMPY_MAGIC = b"\x93NUMPY"
_CHUNK_BYTES = 8 * 1024 * 1024
DEFAULT_HF_REPO_ID = "kiddoos/knowledge-db"

_SQLITE_PATHS: dict[str, pathlib.Path] = {
    "snomed": SNOMED_SQLITE_PATH,
    "loinc": LOINC_SQLITE_PATH,
    "icd10cm": ICD10CM_SQLITE_PATH,
    "icd10pcs": ICD10PCS_SQLITE_PATH,
    "rxnorm": RXNORM_SQLITE_PATH,
    "ucum": UCUM_SQLITE_PATH,
    "icd11": ICD11_SQLITE_PATH,
}

_SQLITE_REL_PATHS: dict[str, str] = {
    key: path.relative_to(ROOT).as_posix()
    for key, path in _SQLITE_PATHS.items()
}

_DB_PREFIXES: dict[str, tuple[str, str]] = {
    key: (path.parent.relative_to(ROOT).as_posix(), path.stem)
    for key, path in _SQLITE_PATHS.items()
}


def _format_size(num_bytes: int) -> str:
    """Format byte count as a human-readable string."""
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0 or unit == "TB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024.0
    return f"{num_bytes} B"


def _sha256_file(path: pathlib.Path) -> str:
    """Compute SHA-256 hex digest of a file in streaming chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def _git_blob_sha1(path: pathlib.Path) -> str:
    """Compute the Git blob SHA-1 hash for a non-LFS file."""
    data = path.read_bytes()
    header = f"blob {len(data)}\0".encode("ascii")
    return hashlib.sha1(header + data).hexdigest()


def _expected_rel_paths(
    targets: tuple[str, ...],
    embed_model: str | None = None,
    sqlite_only: bool = False,
    vectors_only: bool = False,
) -> list[str]:
    """Return expected repository-relative paths for the requested targets and model."""
    rel_paths: list[str] = []
    seen: set[str] = set()

    def _add(rel: str) -> None:
        if rel not in seen:
            seen.add(rel)
            rel_paths.append(rel)

    eff_model = embed_model or EMBED_MODEL_ID
    slug = embed_model_slug(eff_model)
    for target in targets:
        if not vectors_only:
            _add(_SQLITE_REL_PATHS[target])
        if not sqlite_only:
            db_rel_dir, prefix = _DB_PREFIXES[target]
            usearch_path, vectors_path = resolve_vector_paths(
                target,
                model_id=eff_model,
                for_build=True,
            )
            _add(f"{db_rel_dir}/{usearch_path.name}")
            _add(f"{db_rel_dir}/{vectors_path.name}")
            _add(f"{db_rel_dir}/{prefix}.{slug}.meta.json")
    return rel_paths


def _discover_remote_paths(
    api: HfApi,
    repo_id: str,
    repo_type: str,
    revision: str,
    targets: tuple[str, ...],
    path_prefix: str,
    embed_model: str | None,
    all_models: bool,
    sqlite_only: bool,
    vectors_only: bool,
) -> list[RepoFile]:
    """Discover matching RepoFile entries on Hugging Face Hub."""
    prefix = path_prefix.strip("/")
    if not all_models:
        expected = _expected_rel_paths(
            targets=targets,
            embed_model=embed_model,
            sqlite_only=sqlite_only,
            vectors_only=vectors_only,
        )
        remote_paths = [f"{prefix}/{p}" if prefix else p for p in expected]
        infos = api.get_paths_info(
            repo_id=repo_id,
            paths=remote_paths,
            repo_type=repo_type,
            revision=revision,
        )
        by_path = {
            item.path: item
            for item in infos if isinstance(item, RepoFile)
        }
        missing = [
            p for p in remote_paths
            if p not in by_path and not p.endswith(".meta.json")
        ]
        if missing:
            raise FileNotFoundError(
                f"Required files missing in {repo_id}@{revision}: {', '.join(missing)}"
            )
        return [by_path[p] for p in remote_paths if p in by_path]

    selected: list[RepoFile] = []
    for target in targets:
        db_rel_dir, file_prefix = _DB_PREFIXES[target]
        remote_dir = f"{prefix}/{db_rel_dir}" if prefix else db_rel_dir
        entries = list(
            api.list_repo_tree(
                repo_id=repo_id,
                path_in_repo=remote_dir,
                recursive=False,
                repo_type=repo_type,
                revision=revision,
            ))
        for item in entries:
            if not isinstance(item, RepoFile):
                continue
            name = pathlib.PurePosixPath(item.path).name
            if not name.startswith(file_prefix):
                continue
            is_sqlite = name == f"{file_prefix}.sqlite"
            is_vector = name.endswith(
                (".usearch", ".vectors.f16.npy", ".meta.json"))
            if is_sqlite and not vectors_only:
                selected.append(item)
            elif is_vector and not sqlite_only:
                selected.append(item)
    return selected


def verify_remote_signature(local_path: pathlib.Path,
                            remote_file: RepoFile) -> dict[str, Any]:
    """Verify local file size and cryptographic hash against Hugging Face metadata."""
    actual_size = local_path.stat().st_size
    if remote_file.size is not None and actual_size != remote_file.size:
        raise ValueError(
            f"Size mismatch for {local_path}: expected {remote_file.size} bytes, got {actual_size}"
        )

    if remote_file.lfs is not None and remote_file.lfs.sha256:
        actual_sha256 = _sha256_file(local_path)
        if actual_sha256 != remote_file.lfs.sha256:
            raise ValueError(
                f"LFS SHA-256 mismatch for {local_path}: "
                f"expected {remote_file.lfs.sha256}, got {actual_sha256}")
        return {
            "hash_type": "lfs-sha256",
            "hash": actual_sha256,
            "size": actual_size
        }

    if remote_file.blob_id:
        actual_blob_id = _git_blob_sha1(local_path)
        if actual_blob_id != remote_file.blob_id:
            raise ValueError(
                f"Git blob SHA-1 mismatch for {local_path}: "
                f"expected {remote_file.blob_id}, got {actual_blob_id}")
        return {
            "hash_type": "git-sha1",
            "hash": actual_blob_id,
            "size": actual_size
        }

    return {"hash_type": "size-only", "hash": None, "size": actual_size}


def verify_file_format(local_path: pathlib.Path) -> str:
    """Verify database/index magic bytes and structural readability."""
    name = local_path.name
    if name.endswith(".sqlite"):
        with local_path.open("rb") as fh:
            magic = fh.read(len(_SQLITE_MAGIC))
        if magic != _SQLITE_MAGIC:
            raise ValueError(
                f"Invalid SQLite header in {local_path}: {magic!r}")
        conn = sqlite3.connect(f"file:{local_path}?mode=ro", uri=True)
        try:
            schema_ver = conn.execute("PRAGMA schema_version;").fetchone()[0]
            table_count = conn.execute(
                "SELECT count(*) FROM sqlite_master WHERE type='table';"
            ).fetchone()[0]
        finally:
            conn.close()
        if table_count <= 0:
            raise ValueError(f"SQLite database has no tables: {local_path}")
        return f"sqlite(tables={table_count}, schema_v={schema_ver})"

    if name.endswith(".vectors.f16.npy"):
        with local_path.open("rb") as fh:
            magic = fh.read(len(_NUMPY_MAGIC))
        if magic != _NUMPY_MAGIC:
            raise ValueError(
                f"Invalid NumPy header in {local_path}: {magic!r}")
        arr = np.load(local_path, mmap_mode="r")
        if arr.ndim != 2 or arr.dtype != np.float16 or arr.shape[0] <= 0:
            raise ValueError(
                f"Unexpected vector array shape/dtype in {local_path}: "
                f"shape={arr.shape}, dtype={arr.dtype}")
        return f"npy(shape={arr.shape}, dtype={arr.dtype})"

    if name.endswith(".usearch"):
        meta = Index.metadata(str(local_path))
        if not meta or meta.get("dimensions", 0) <= 0:
            raise ValueError(
                f"Invalid USearch index metadata in {local_path}: {meta}")
        idx = Index.restore(str(local_path), view=True)
        count = len(idx)
        ndim = idx.ndim
        if count <= 0 or ndim <= 0:
            raise ValueError(
                f"Empty or invalid USearch index {local_path}: len={count}, ndim={ndim}"
            )
        return f"usearch(count={count}, ndim={ndim})"

    if name.endswith(".meta.json"):
        parsed = json.loads(local_path.read_text(encoding="utf-8"))
        if not isinstance(parsed, dict):
            raise ValueError(f"Expected JSON object in {local_path}")
        return f"json(model={parsed.get('model_id', 'unknown')})"

    raise ValueError(f"Unsupported file type for verification: {local_path}")


def main() -> None:
    load_dotenv(ROOT / ".env")
    parser = argparse.ArgumentParser(
        description=
        "Download and verify prepared SNOMED-CT, LOINC, ICD-10-CM, and ICD-10-PCS databases from Hugging Face Hub."
    )
    parser.add_argument(
        "repo_id",
        nargs="?",
        default=None,
        help=
        f"Source Hugging Face repository ID (default: HF_REPO_ID or {DEFAULT_HF_REPO_ID})",
    )
    parser.add_argument(
        "--target",
        choices=("all", "snomed", "loinc", "icd10cm", "icd10pcs", "rxnorm",
                 "ucum", "icd11"),
        default="all",
        help="Which terminology database(s) to download (default: all)",
    )
    parser.add_argument(
        "--repo-type",
        choices=("dataset", "model"),
        default="dataset",
        help="Hugging Face repository type (default: dataset)",
    )
    parser.add_argument(
        "--revision",
        default="main",
        help="Source branch or revision in the repository (default: main)",
    )
    parser.add_argument(
        "--embed-model",
        default=None,
        help=
        f"Embedding model ID whose vector files to download (default: {EMBED_MODEL_ID})",
    )
    parser.add_argument(
        "--all-models",
        action="store_true",
        help=
        "Download vector files for all models present in the remote repository",
    )
    parser.add_argument(
        "--sqlite-only",
        action="store_true",
        help="Only download SQLite databases (skip USearch and vector files)",
    )
    parser.add_argument(
        "--vectors-only",
        action="store_true",
        help=
        "Only download USearch, vector, and metadata files (skip SQLite databases)",
    )
    parser.add_argument(
        "--path-prefix",
        default="",
        help="Optional subdirectory prefix inside the Hugging Face repository",
    )
    parser.add_argument(
        "--output-dir",
        type=pathlib.Path,
        default=ROOT,
        help=f"Local root directory to download into (default: {ROOT})",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force re-download even if local files already exist",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help=
        "Do not download; verify existing local files against remote HF signatures and format headers",
    )
    parser.add_argument(
        "--skip-remote-hash",
        action="store_true",
        help=
        "Skip SHA-256 / Git SHA-1 check against remote HF metadata (only check local file formats)",
    )
    parser.add_argument(
        "--token",
        default=None,
        help=
        "Optional Hugging Face API token for private repositories (not required for the public dataset)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="List remote files and sizes without downloading",
    )
    args = parser.parse_args()

    if args.sqlite_only and args.vectors_only:
        parser.error(
            "--sqlite-only and --vectors-only cannot be used together")
    if args.all_models and args.embed_model is not None:
        parser.error("--all-models and --embed-model cannot be used together")

    targets = (("loinc", "snomed", "icd10cm", "icd10pcs", "rxnorm", "ucum",
                "icd11") if args.target == "all" else (args.target, ))
    output_dir = args.output_dir.resolve()

    token: str | bool = args.token if args.token is not None else False
    api = HfApi(token=token)
    repo_id = args.repo_id or os.environ.get(
        "HF_REPO_ID") or DEFAULT_HF_REPO_ID

    remote_files = _discover_remote_paths(
        api=api,
        repo_id=repo_id,
        repo_type=args.repo_type,
        revision=args.revision,
        targets=targets,
        path_prefix=args.path_prefix,
        embed_model=args.embed_model,
        all_models=args.all_models,
        sqlite_only=args.sqlite_only,
        vectors_only=args.vectors_only,
    )

    total_bytes = sum(f.size or 0 for f in remote_files)
    print(f"Source repository: {repo_id} ({args.repo_type}@{args.revision})")
    for rf in remote_files:
        sig = (f"sha256:{rf.lfs.sha256[:12]}..." if rf.lfs and rf.lfs.sha256
               else f"blob:{(rf.blob_id or '')[:12]}...")
        print(f"  {rf.path} ({_format_size(rf.size or 0)}, {sig})")
    print(f"Total: {len(remote_files)} files, {_format_size(total_bytes)}")

    if args.dry_run:
        print("Dry run enabled; skipping download and verification.")
        return

    for rf in remote_files:
        if args.verify_only:
            local_path = output_dir / rf.path
            if not local_path.exists():
                raise FileNotFoundError(
                    f"Local file missing for --verify-only: {local_path}")
        else:
            downloaded = hf_hub_download(
                repo_id=repo_id,
                filename=rf.path,
                repo_type=args.repo_type,
                revision=args.revision,
                local_dir=output_dir,
                force_download=args.force,
                token=token,
            )
            local_path = pathlib.Path(downloaded)

        fmt_info = verify_file_format(local_path)
        if args.skip_remote_hash:
            print(f"  OK {rf.path}: {fmt_info}")
        else:
            sig_info = verify_remote_signature(local_path, rf)
            hash_short = sig_info["hash"][:12] if sig_info["hash"] else "n/a"
            print(
                f"  OK {rf.path}: {sig_info['hash_type']}={hash_short}... | {fmt_info}"
            )

    print("All files verified successfully.")


if __name__ == "__main__":
    main()
