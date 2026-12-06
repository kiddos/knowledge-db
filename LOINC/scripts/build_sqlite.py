#!/usr/bin/env python3
"""Load LOINC 2.83 CSV tables into an indexed SQLite database for fast SQL exploration."""

from __future__ import annotations

import argparse
import csv
import pathlib
import re
import sqlite3

from loinc_common import DATA_DIR, KEY_TABLES

DEFAULT_TABLES = (
    "loinc",
    "map_to",
    "source_organization",
    "part",
    "part_link_primary",
    "part_related_code",
    "answer_list",
    "answer_list_link",
    "panels_and_forms",
    "parent_group",
    "group",
    "group_terms",
    "component_hierarchy",
    "consumer_name",
    "document_ontology",
    "radiology_playbook",
    "ieee_device_mapping",
    "universal_lab_orders",
)

TABLE_INDEXES: dict[str, list[tuple[str, ...]]] = {
    "loinc": [("LOINC_NUM",), ("CLASS",), ("STATUS",), ("CLASSTYPE",)],
    "map_to": [("LOINC",), ("MAP_TO",)],
    "part": [("PartNumber",), ("PartTypeName",)],
    "part_link_primary": [("LoincNumber",), ("PartNumber",), ("LinkTypeName",)],
    "part_link_supplementary": [("LoincNumber",), ("PartNumber",), ("LinkTypeName",)],
    "part_related_code": [("PartNumber",), ("ExtCodeSystem",), ("ExtCodeId",)],
    "answer_list": [("AnswerListId",), ("AnswerStringId",)],
    "answer_list_link": [("LoincNumber",), ("AnswerListId",)],
    "panels_and_forms": [("ParentLoinc",), ("Loinc",)],
    "parent_group": [("ParentGroupId",)],
    "group": [("GroupId",), ("ParentGroupId",)],
    "group_terms": [("GroupId",), ("LoincNumber",)],
    "component_hierarchy": [("CODE",), ("IMMEDIATE_PARENT",)],
    "consumer_name": [("LoincNumber",)],
    "document_ontology": [("LoincNumber",), ("PartNumber",)],
    "radiology_playbook": [("LoincNumber",), ("PartNumber",), ("RPID",)],
    "ieee_device_mapping": [("LOINC_NUM",)],
    "universal_lab_orders": [("LOINC_NUM",)],
}

IDENT_RE = re.compile(r"[^A-Za-z0-9_]")


def sanitize_ident(name: str) -> str:
    return IDENT_RE.sub("_", name)


def import_csv_table(conn: sqlite3.Connection, table_name: str, csv_path: pathlib.Path) -> int:
    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        header = next(reader, None)
        if not header:
            return 0
        cols = [sanitize_ident(c) for c in header]
        col_defs = ", ".join(f'"{c}" TEXT' for c in cols)
        placeholders = ", ".join("?" for _ in cols)
        conn.execute(f'DROP TABLE IF EXISTS "{table_name}"')
        conn.execute(f'CREATE TABLE "{table_name}" ({col_defs})')

        batch: list[list[str]] = []
        total = 0
        insert_sql = f'INSERT INTO "{table_name}" VALUES ({placeholders})'
        for row in reader:
            if len(row) < len(cols):
                row = row + [""] * (len(cols) - len(row))
            batch.append(row[:len(cols)])
            if len(batch) >= 10000:
                conn.executemany(insert_sql, batch)
                total += len(batch)
                batch.clear()
        if batch:
            conn.executemany(insert_sql, batch)
            total += len(batch)

    for idx_cols in TABLE_INDEXES.get(table_name, []):
        safe_cols = [sanitize_ident(c) for c in idx_cols]
        idx_name = f"idx_{table_name}_{'_'.join(safe_cols)}"
        col_list = ", ".join(f'"{c}"' for c in safe_cols)
        conn.execute(f'CREATE INDEX IF NOT EXISTS "{idx_name}" ON "{table_name}" ({col_list})')
    return total


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build an indexed SQLite database from LOINC/data.")
    parser.add_argument("--data-dir",
                        type=pathlib.Path,
                        default=DATA_DIR,
                        help="Path to LOINC/data")
    parser.add_argument(
        "--out",
        type=pathlib.Path,
        default=pathlib.Path("LOINC/loinc_2.83.sqlite"),
        help="Output SQLite file path",
    )
    parser.add_argument(
        "--include-supplementary",
        action="store_true",
        help="Also import LoincPartLink_Supplementary.csv (236 MiB, slower)",
    )
    parser.add_argument(
        "--lang",
        action="append",
        default=[],
        help="Optional linguistic variant code(s) to import, e.g. --lang zhCN5",
    )
    args = parser.parse_args()

    tables = list(DEFAULT_TABLES)
    if args.include_supplementary:
        tables.append("part_link_supplementary")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    if args.out.exists():
        args.out.unlink()

    conn = sqlite3.connect(args.out)
    conn.execute("PRAGMA journal_mode = OFF")
    conn.execute("PRAGMA synchronous = OFF")
    conn.execute("PRAGMA temp_store = MEMORY")

    try:
        for name in tables:
            rel_path = KEY_TABLES[name].relative_to(DATA_DIR)
            csv_path = args.data_dir / rel_path
            count = import_csv_table(conn, name, csv_path)
            print(f"Imported {name:22s}: {count:>10,d} rows")

        for lang in args.lang:
            csv_path = args.data_dir / "AccessoryFiles" / "LinguisticVariants" / f"{lang}LinguisticVariant.csv"
            if not csv_path.exists():
                raise FileNotFoundError(f"Linguistic variant CSV not found: {csv_path}")
            tname = f"lv_{sanitize_ident(lang)}"
            count = import_csv_table(conn, tname, csv_path)
            conn.execute(
                f'CREATE INDEX IF NOT EXISTS "idx_{tname}_LOINC_NUM" ON "{tname}" ("LOINC_NUM")')
            print(f"Imported {tname:22s}: {count:>10,d} rows")

        conn.commit()
    finally:
        conn.close()
    print(f"SQLite database ready: {args.out}")


if __name__ == "__main__":
    main()
