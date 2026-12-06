#!/usr/bin/env python3
"""Load SNOMED CT RF2 Snapshot (and optionally Full) tables into an indexed SQLite database."""

from __future__ import annotations

import argparse
import pathlib
import sqlite3
import time

from snomed_common import DATA_DIR, find_release_dir, get_release_tables

TABLE_INDEXES: dict[str, list[tuple[str, ...]]] = {
    "concept": [("id",), ("active",), ("moduleId",), ("definitionStatusId",)],
    "description": [("id",), ("conceptId", "active"), ("typeId",)],
    "text_definition": [("conceptId", "active")],
    "language_refset": [("referencedComponentId", "active"), ("refsetId", "acceptabilityId")],
    "relationship": [("sourceId", "active"), ("destinationId", "active"), ("typeId",)],
    "stated_relationship": [("sourceId", "active"), ("destinationId", "active"), ("typeId",)],
    "relationship_concrete_values": [("sourceId", "active"), ("typeId",)],
    "owl_expression": [("referencedComponentId", "active"), ("refsetId",)],
    "simple_refset": [("referencedComponentId", "active"), ("refsetId",)],
    "association_refset": [("referencedComponentId", "active"), ("targetComponentId", "active"),
                           ("refsetId",)],
    "attribute_value_refset": [("referencedComponentId", "active"), ("refsetId", "valueId")],
    "simple_map": [("referencedComponentId", "active"), ("mapTarget",), ("refsetId",)],
    "extended_map": [("referencedComponentId", "active"), ("mapTarget",), ("refsetId",)],
    "refset_descriptor": [("referencedComponentId",), ("refsetId",)],
    "module_dependency": [("referencedComponentId",), ("refsetId",)],
    "description_type": [("referencedComponentId",), ("refsetId",)],
    "mrcm_domain": [("referencedComponentId",), ("refsetId",)],
    "mrcm_attribute_domain": [("referencedComponentId",), ("domainId",)],
    "mrcm_attribute_range": [("referencedComponentId",)],
    "mrcm_module_scope": [("referencedComponentId",)],
}

CORE_TABLES = (
    "concept",
    "description",
    "text_definition",
    "language_refset",
    "relationship",
    "stated_relationship",
    "relationship_concrete_values",
    "owl_expression",
    "simple_refset",
    "association_refset",
    "attribute_value_refset",
    "simple_map",
    "extended_map",
    "refset_descriptor",
    "module_dependency",
    "description_type",
    "mrcm_domain",
    "mrcm_attribute_domain",
    "mrcm_attribute_range",
    "mrcm_module_scope",
)

INTEGER_COLS = {
    "active", "relationshipGroup", "mapGroup", "mapPriority", "grouped", "attributeOrder",
    "descriptionLength"
}


def import_rf2_table(conn: sqlite3.Connection, table_name: str, path: pathlib.Path) -> int:
    """Import a tab-delimited RF2 file into SQLite and create configured indexes."""
    with path.open("r", encoding="utf-8") as fh:
        header_line = fh.readline()
        if not header_line:
            return 0
        cols = header_line.rstrip("\r\n").split("\t")
        col_defs = ", ".join(f'"{c}" INTEGER' if c in INTEGER_COLS else f'"{c}" TEXT' for c in cols)
        placeholders = ", ".join("?" for _ in cols)
        conn.execute(f'DROP TABLE IF EXISTS "{table_name}"')
        conn.execute(f'CREATE TABLE "{table_name}" ({col_defs})')

        insert_sql = f'INSERT INTO "{table_name}" VALUES ({placeholders})'
        batch: list[list[object]] = []
        int_indices = [i for i, c in enumerate(cols) if c in INTEGER_COLS]
        total = 0

        for line in fh:
            parts: list[object] = line.rstrip("\r\n").split("\t")
            for idx in int_indices:
                val = parts[idx]
                parts[idx] = int(val) if val != "" else None
            batch.append(parts)
            if len(batch) >= 25000:
                conn.executemany(insert_sql, batch)
                total += len(batch)
                batch.clear()
        if batch:
            conn.executemany(insert_sql, batch)
            total += len(batch)

    for idx_cols in TABLE_INDEXES.get(table_name, []):
        if all(c in cols for c in idx_cols):
            idx_name = f"idx_{table_name}_{'_'.join(idx_cols)}"
            col_list = ", ".join(f'"{c}"' for c in idx_cols)
            conn.execute(f'CREATE INDEX IF NOT EXISTS "{idx_name}" ON "{table_name}" ({col_list})')
    return total


def build_fts_index(conn: sqlite3.Connection) -> bool:
    """Create an FTS5 index over active descriptions if SQLite FTS5 is available."""
    try:
        conn.execute("DROP TABLE IF EXISTS description_fts")
        conn.execute(
            "CREATE VIRTUAL TABLE description_fts USING fts5(conceptId UNINDEXED, typeId UNINDEXED, term)"
        )
        conn.execute("""
            INSERT INTO description_fts (conceptId, typeId, term)
            SELECT conceptId, typeId, term
            FROM description
            WHERE active = 1
            """)
        return True
    except sqlite3.OperationalError:
        return False


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build an indexed SQLite database from SNOMED CT RF2.")
    parser.add_argument("--data-dir",
                        type=pathlib.Path,
                        default=DATA_DIR,
                        help="Path to SNOMED-CT/data")
    parser.add_argument(
        "--out",
        type=pathlib.Path,
        default=pathlib.Path("SNOMED-CT/snomed_20230131.sqlite"),
        help="Output SQLite file path",
    )
    parser.add_argument(
        "--skip-tables",
        nargs="*",
        default=[],
        help="Optional logical table names to skip (e.g. stated_relationship)",
    )
    parser.add_argument(
        "--no-fts",
        action="store_true",
        help="Skip building FTS5 full-text search table on active descriptions",
    )
    args = parser.parse_args()

    release_dir = find_release_dir(args.data_dir)
    tables = get_release_tables(release_dir, "Snapshot")
    skip_set = set(args.skip_tables)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    if args.out.exists():
        args.out.unlink()

    t0 = time.monotonic()
    conn = sqlite3.connect(args.out)
    conn.execute("PRAGMA journal_mode = OFF")
    conn.execute("PRAGMA synchronous = OFF")
    conn.execute("PRAGMA temp_store = MEMORY")
    conn.execute("PRAGMA cache_size = -131072")

    try:
        for name in CORE_TABLES:
            if name in skip_set or name not in tables:
                continue
            t_start = time.monotonic()
            count = import_rf2_table(conn, name, tables[name])
            elapsed = time.monotonic() - t_start
            print(f"Imported {name:30s}: {count:>10,d} rows ({elapsed:.1f}s)")

        if not args.no_fts and "description" not in skip_set:
            t_start = time.monotonic()
            ok = build_fts_index(conn)
            elapsed = time.monotonic() - t_start
            status = f"built ({elapsed:.1f}s)" if ok else "skipped (FTS5 unavailable)"
            print(f"FTS5 description_fts          : {status}")

        conn.commit()
    finally:
        conn.close()

    total_elapsed = time.monotonic() - t0
    print(f"SQLite database ready: {args.out} ({total_elapsed:.1f}s)")


if __name__ == "__main__":
    main()
