#!/usr/bin/env python3
"""Inventory HL7/data: package.tgz vs extracted package/, .index.json/.index.db, and resource counts."""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import pathlib
import sqlite3
import tarfile
from dataclasses import asdict, dataclass
from typing import Any

from hl7_common import (
    DATA_DIR,
    PACKAGE_DIR,
    PACKAGE_TGZ,
    format_bytes,
    load_json,
    sha256_file,
)


@dataclass
class CategoryStats:
    category: str
    file_count: int
    total_bytes: int
    size_human: str


def verify_tar_vs_disk(
    tgz_path: pathlib.Path,
    pkg_dir: pathlib.Path,
    verify_sha256: bool = True,
) -> dict[str, Any]:
    """Compare package.tgz entries against extracted files under package/."""
    tar_entries: dict[str, tuple[int, str | None]] = {}
    with tarfile.open(tgz_path, "r:gz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            rel = member.name.removeprefix("package/")
            digest: str | None = None
            if verify_sha256:
                fh = tf.extractfile(member)
                assert fh is not None
                h = hashlib.sha256()
                while chunk := fh.read(1024 * 1024):
                    h.update(chunk)
                digest = h.hexdigest()
            tar_entries[rel] = (member.size, digest)

    disk_entries: dict[str, tuple[int, str | None]] = {}
    for path in sorted(pkg_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(pkg_dir).as_posix()
        digest = sha256_file(path) if verify_sha256 else None
        disk_entries[rel] = (path.stat().st_size, digest)

    missing_on_disk = sorted(set(tar_entries) - set(disk_entries))
    extra_on_disk = sorted(set(disk_entries) - set(tar_entries))
    size_mismatches = sorted(
        k for k in set(tar_entries) & set(disk_entries) if tar_entries[k][0] != disk_entries[k][0])
    hash_mismatches = []
    if verify_sha256:
        hash_mismatches = sorted(k for k in set(tar_entries) & set(disk_entries)
                                 if tar_entries[k][1] != disk_entries[k][1])

    return {
        "tgz_file_count": len(tar_entries),
        "disk_file_count": len(disk_entries),
        "missing_on_disk": missing_on_disk,
        "extra_on_disk": extra_on_disk,
        "size_mismatches": size_mismatches,
        "hash_mismatches": hash_mismatches,
    }


def categorize_path(rel_path: str) -> str:
    """Assign a human-readable category to a file relative to package/."""
    if rel_path.startswith("other/"):
        return "other/*"
    if rel_path.startswith("xml/"):
        return "xml/*.sch"
    if rel_path in {"package.json", ".index.json", ".index.db"}:
        return "metadata (package.json/.index.*)"
    if "-" in rel_path and rel_path.endswith(".json"):
        return rel_path.split("-", 1)[0]
    return "misc"


def inspect_index_files(pkg_dir: pathlib.Path) -> dict[str, Any]:
    """Inspect .index.json and .index.db consistency with files on disk."""
    index_json = load_json(pkg_dir / ".index.json")
    entries = index_json.get("files", [])
    rt_counts = collections.Counter(e.get("resourceType") for e in entries)
    indexed_names = {e.get("filename") for e in entries}
    top_json_files = {
        p.name
        for p in pkg_dir.glob("*.json")
        if p.is_file() and p.name not in {"package.json", ".index.json"}
    }

    db_path = pkg_dir / ".index.db"
    db_tables: dict[str, int] = {}
    if db_path.exists():
        conn = sqlite3.connect(str(db_path))
        try:
            for (name,
                ) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
                db_tables[name] = conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
        finally:
            conn.close()

    return {
        "index_version": index_json.get("index-version"),
        "indexed_count": len(entries),
        "indexed_resource_types": dict(rt_counts.most_common()),
        "missing_from_index": sorted(top_json_files - indexed_names),
        "missing_from_disk": sorted(indexed_names - top_json_files),
        "index_db_tables": db_tables,
    }


def scan_catalog(
    data_dir: pathlib.Path = DATA_DIR,
    verify_sha256: bool = True,
) -> dict[str, Any]:
    """Build full inventory of HL7/data."""
    tgz_path = data_dir / "package.tgz"
    pkg_dir = data_dir / "package"

    cat_counts: collections.Counter[str] = collections.Counter()
    cat_bytes: collections.Counter[str] = collections.Counter()
    ext_counts: collections.Counter[str] = collections.Counter()
    all_pkg_files = [p for p in sorted(pkg_dir.rglob("*")) if p.is_file()]

    for path in all_pkg_files:
        rel = path.relative_to(pkg_dir).as_posix()
        cat = categorize_path(rel)
        size = path.stat().st_size
        cat_counts[cat] += 1
        cat_bytes[cat] += size
        ext_counts[path.suffix.lower() or "<none>"] += 1

    categories = [
        CategoryStats(
            category=cat,
            file_count=cat_counts[cat],
            total_bytes=cat_bytes[cat],
            size_human=format_bytes(cat_bytes[cat]),
        ) for cat in sorted(cat_counts, key=lambda c: -cat_bytes[c])
    ]

    pkg_meta = load_json(pkg_dir / "package.json")
    tgz_size = tgz_path.stat().st_size if tgz_path.exists() else 0
    pkg_total_bytes = sum(cat_bytes.values())

    return {
        "package_metadata": pkg_meta,
        "tgz_size_bytes": tgz_size,
        "tgz_size_human": format_bytes(tgz_size),
        "tgz_sha256": sha256_file(tgz_path) if (verify_sha256 and tgz_path.exists()) else None,
        "package_file_count": len(all_pkg_files),
        "package_total_bytes": pkg_total_bytes,
        "package_total_human": format_bytes(pkg_total_bytes),
        "total_disk_bytes": tgz_size + pkg_total_bytes,
        "total_disk_human": format_bytes(tgz_size + pkg_total_bytes),
        "extension_counts": dict(ext_counts.most_common()),
        "categories": [asdict(c) for c in categories],
        "tar_verification": verify_tar_vs_disk(tgz_path, pkg_dir, verify_sha256=verify_sha256),
        "index_inspection": inspect_index_files(pkg_dir),
    }


def render_markdown(report: dict[str, Any]) -> str:
    """Render catalog inventory as Markdown."""
    meta = report["package_metadata"]
    tar_v = report["tar_verification"]
    idx = report["index_inspection"]

    lines = [
        "# HL7/data File Catalog",
        "",
        f"- **Package**: `{meta.get('name')}` version `{meta.get('version')}` "
        f"(FHIR `{', '.join(meta.get('fhirVersions', []))}`)",
        f"- **Archive (`package.tgz`)**: **{report['tgz_size_human']}** "
        f"({report['tgz_size_bytes']:,} bytes), **{tar_v['tgz_file_count']:,}** regular files",
        f"- **Extracted (`package/`)**: **{report['package_total_human']}** "
        f"({report['package_total_bytes']:,} bytes), **{report['package_file_count']:,}** files",
        f"- **Total on disk**: **{report['total_disk_human']}** "
        f"({report['total_disk_bytes']:,} bytes)",
        f"- **Tar vs disk parity**: missing={len(tar_v['missing_on_disk'])}, "
        f"extra={len(tar_v['extra_on_disk'])}, "
        f"size_mismatches={len(tar_v['size_mismatches'])}, "
        f"hash_mismatches={len(tar_v['hash_mismatches'])}",
        f"- **`.index.json`**: version `{idx['index_version']}`, "
        f"**{idx['indexed_count']:,}** entries "
        f"(missing_from_index={len(idx['missing_from_index'])}, "
        f"missing_from_disk={len(idx['missing_from_disk'])})",
        f"- **`.index.db`**: tables `{idx['index_db_tables']}`",
        "",
        "## File Categories under `package/`",
        "",
        "| Category | Files | Total Size | Share |",
        "| --- | ---: | ---: | ---: |",
    ]
    total_b = report["package_total_bytes"] or 1
    for cat in report["categories"]:
        pct = 100.0 * cat["total_bytes"] / total_b
        lines.append(
            f"| `{cat['category']}` | {cat['file_count']:,} | {cat['size_human']} | {pct:.2f}% |")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect HL7/data package catalog and integrity.")
    parser.add_argument("--data-dir", type=pathlib.Path, default=DATA_DIR)
    parser.add_argument("--no-hash", action="store_true", help="Skip SHA-256 verification.")
    parser.add_argument("--json", action="store_true", help="Emit JSON output.")
    args = parser.parse_args()

    report = scan_catalog(args.data_dir, verify_sha256=not args.no_hash)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(render_markdown(report))


if __name__ == "__main__":
    main()
