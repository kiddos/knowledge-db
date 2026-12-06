#!/usr/bin/env python3
"""Inventory all files in LOINC/data: sizes, CSV row/column counts, and duplicate detection."""

from __future__ import annotations

import argparse
import collections
import json
import pathlib
from dataclasses import asdict, dataclass

from loinc_common import DATA_DIR, count_csv_rows, format_bytes, sha256_file


@dataclass
class FileEntry:
    rel_path: str
    suffix: str
    size_bytes: int
    size_human: str
    sha256: str | None = None
    columns: int | None = None
    rows: int | None = None
    header: list[str] | None = None


def scan_data_dir(data_dir: pathlib.Path, compute_hashes: bool = True) -> list[FileEntry]:
    """Scan all files under data_dir and collect metadata."""
    entries: list[FileEntry] = []
    for path in sorted(data_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(data_dir).as_posix()
        size = path.stat().st_size
        entry = FileEntry(
            rel_path=rel,
            suffix=path.suffix.lower(),
            size_bytes=size,
            size_human=format_bytes(size),
        )
        if compute_hashes and entry.suffix != ".zip":
            entry.sha256 = sha256_file(path)
        if entry.suffix == ".csv":
            header, row_count = count_csv_rows(path)
            entry.columns = len(header)
            entry.rows = row_count
            entry.header = header
        entries.append(entry)
    return entries


def find_duplicates(entries: list[FileEntry]) -> list[list[FileEntry]]:
    """Group non-empty files sharing an identical SHA-256 digest."""
    by_hash: dict[str, list[FileEntry]] = collections.defaultdict(list)
    for entry in entries:
        if entry.sha256:
            by_hash[entry.sha256].append(entry)
    return [group for group in by_hash.values() if len(group) > 1]


def render_markdown(entries: list[FileEntry], duplicates: list[list[FileEntry]]) -> str:
    """Format the catalog inventory as Markdown."""
    total_size = sum(e.size_bytes for e in entries)
    csv_entries = [e for e in entries if e.suffix == ".csv"]
    total_csv_rows = sum(e.rows or 0 for e in csv_entries)

    lines = [
        "# LOINC/data File Catalog",
        "",
        f"- Total files: **{len(entries)}** ({len(csv_entries)} CSVs)",
        f"- Total disk size (including zip): **{format_bytes(total_size)}**",
        f"- Total CSV data rows (across all CSV files): **{total_csv_rows:,}**",
        "",
        "## Duplicate Files (Identical SHA-256)",
        "",
    ]
    if duplicates:
        for group in duplicates:
            paths = " == ".join(f"`{e.rel_path}`" for e in group)
            lines.append(f"- {paths} ({group[0].size_human}, SHA-256 `{group[0].sha256[:12]}...`)")
    else:
        lines.append("- None found.")

    lines.extend([
        "",
        "## File Inventory",
        "",
        "| Relative Path | Type | Size | Columns | Rows |",
        "| --- | --- | ---: | ---: | ---: |",
    ])
    for e in entries:
        cols = str(e.columns) if e.columns is not None else "-"
        rows = f"{e.rows:,}" if e.rows is not None else "-"
        lines.append(
            f"| `{e.rel_path}` | `{e.suffix or 'none'}` | {e.size_human} | {cols} | {rows} |")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect all files in LOINC/data.")
    parser.add_argument("--data-dir",
                        type=pathlib.Path,
                        default=DATA_DIR,
                        help="Path to LOINC/data")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    parser.add_argument("--no-hash", action="store_true", help="Skip SHA-256 duplicate detection")
    args = parser.parse_args()

    entries = scan_data_dir(args.data_dir, compute_hashes=not args.no_hash)
    duplicates = find_duplicates(entries)

    if args.format == "json":
        payload = {
            "files": [asdict(e) for e in entries],
            "duplicates": [[e.rel_path for e in g] for g in duplicates],
        }
        print(json.dumps(payload, indent=2))
    else:
        print(render_markdown(entries, duplicates))


if __name__ == "__main__":
    main()
