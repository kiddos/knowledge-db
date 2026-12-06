#!/usr/bin/env python3
"""Search and inspect LOINC terms across core tables, parts, mappings, answers, panels, and translations."""

from __future__ import annotations

import argparse
import pathlib
import sys

from loinc_common import DATA_DIR, iter_csv_rows


def search_terms(
    data_dir: pathlib.Path,
    query: str,
    status: str | None,
    loinc_class: str | None,
    limit: int,
) -> list[dict[str, str]]:
    needle = query.lower()
    matches: list[dict[str, str]] = []
    loinc_csv = data_dir / "LoincTable" / "Loinc.csv"
    for row in iter_csv_rows(loinc_csv):
        if status and row["STATUS"] != status:
            continue
        if loinc_class and row["CLASS"] != loinc_class:
            continue
        haystack = " ".join((
            row["LOINC_NUM"],
            row["LONG_COMMON_NAME"],
            row["SHORTNAME"],
            row["COMPONENT"],
            row["RELATEDNAMES2"],
        )).lower()
        if needle in haystack:
            matches.append(row)
            if len(matches) >= limit:
                break
    return matches


def inspect_codes(data_dir: pathlib.Path, codes: set[str], lang: str | None) -> dict[str, dict]:
    results: dict[str, dict] = {
        c: {
            "core": None,
            "map_to": [],
            "consumer_name": None,
            "primary_parts": [],
            "part_external_mappings": [],
            "answer_lists": [],
            "panels": [],
            "groups": [],
            "hierarchy_paths": [],
            "translation": None,
        } for c in codes
    }

    for row in iter_csv_rows(data_dir / "LoincTable" / "Loinc.csv"):
        if row["LOINC_NUM"] in codes:
            results[row["LOINC_NUM"]]["core"] = row

    for row in iter_csv_rows(data_dir / "LoincTable" / "MapTo.csv"):
        if row["LOINC"] in codes:
            results[row["LOINC"]]["map_to"].append(row)

    for row in iter_csv_rows(data_dir / "AccessoryFiles" / "ConsumerName" / "ConsumerName.csv"):
        if row["LoincNumber"] in codes:
            results[row["LoincNumber"]]["consumer_name"] = row["ConsumerName"]

    part_numbers_by_code: dict[str, set[str]] = {c: set() for c in codes}
    for row in iter_csv_rows(data_dir / "AccessoryFiles" / "PartFile" /
                             "LoincPartLink_Primary.csv"):
        num = row["LoincNumber"]
        if num in codes:
            results[num]["primary_parts"].append(row)
            part_numbers_by_code[num].add(row["PartNumber"])

    wanted_parts = {p for ps in part_numbers_by_code.values() for p in ps}
    if wanted_parts:
        part_maps: dict[str, list[dict[str, str]]] = {p: [] for p in wanted_parts}
        for row in iter_csv_rows(data_dir / "AccessoryFiles" / "PartFile" /
                                 "PartRelatedCodeMapping.csv"):
            if row["PartNumber"] in part_maps:
                part_maps[row["PartNumber"]].append(row)
        for code, part_set in part_numbers_by_code.items():
            for part_num in sorted(part_set):
                results[code]["part_external_mappings"].extend(part_maps[part_num])

    for row in iter_csv_rows(data_dir / "AccessoryFiles" / "AnswerFile" /
                             "LoincAnswerListLink.csv"):
        if row["LoincNumber"] in codes:
            results[row["LoincNumber"]]["answer_lists"].append(row)

    for row in iter_csv_rows(data_dir / "AccessoryFiles" / "PanelsAndForms" / "PanelsAndForms.csv"):
        if row["Loinc"] in codes or row["ParentLoinc"] in codes:
            if row["Loinc"] in codes:
                results[row["Loinc"]]["panels"].append({"role": "member", **row})
            elif row["ParentLoinc"] in codes and row["ParentId"] != row["ID"]:
                results[row["ParentLoinc"]]["panels"].append({"role": "parent_item", **row})

    for row in iter_csv_rows(data_dir / "AccessoryFiles" / "GroupFile" / "GroupLoincTerms.csv"):
        if row["LoincNumber"] in codes:
            results[row["LoincNumber"]]["groups"].append(row)

    for row in iter_csv_rows(data_dir / "AccessoryFiles" / "ComponentHierarchyBySystem" /
                             "ComponentHierarchyBySystem.csv"):
        if row["CODE"] in codes:
            results[row["CODE"]]["hierarchy_paths"].append(row)

    if lang:
        lv_path = data_dir / "AccessoryFiles" / "LinguisticVariants" / f"{lang}LinguisticVariant.csv"
        if not lv_path.exists():
            print(f"Warning: linguistic variant file not found: {lv_path}", file=sys.stderr)
        else:
            for row in iter_csv_rows(lv_path):
                if row["LOINC_NUM"] in codes:
                    results[row["LOINC_NUM"]]["translation"] = row

    return results


def print_code_report(code: str, info: dict) -> None:
    core = info["core"]
    print(f"=== LOINC {code} ===")
    if not core:
        print("  Not found in LoincTable/Loinc.csv")
        return

    print(f"  Long Common Name : {core['LONG_COMMON_NAME']}")
    print(f"  Short Name       : {core['SHORTNAME']}")
    print(
        f"  Status / Version : {core['STATUS']} (first {core['VersionFirstReleased']}, last {core['VersionLastChanged']})"
    )
    print(
        f"  Class / Type     : {core['CLASS']} (CLASSTYPE={core['CLASSTYPE']}, ORDER_OBS={core['ORDER_OBS']})"
    )
    print("  6-Part FSN       : "
          f"{core['COMPONENT']} : {core['PROPERTY']} : {core['TIME_ASPCT']} : "
          f"{core['SYSTEM']} : {core['SCALE_TYP']} : {core['METHOD_TYP']}")
    if core["EXAMPLE_UCUM_UNITS"] or core["EXAMPLE_UNITS"]:
        print(
            f"  Example Units    : UCUM={core['EXAMPLE_UCUM_UNITS'] or '-'} | Display={core['EXAMPLE_UNITS'] or '-'}"
        )
    if info["consumer_name"]:
        print(f"  Consumer Name    : {info['consumer_name']}")
    if core["DefinitionDescription"]:
        print(f"  Definition       : {core['DefinitionDescription']}")
    if info["map_to"]:
        print("  MapTo            :")
        for m in info["map_to"]:
            print(f"    -> {m['MAP_TO']} ({m['COMMENT'] or 'no comment'})")

    if info["primary_parts"]:
        print("  Primary Parts    :")
        for p in info["primary_parts"]:
            print(
                f"    - [{p['LinkTypeName']}] {p['PartTypeName']}: {p['PartNumber']} ({p['PartName']})"
            )

    if info["part_external_mappings"]:
        print("  Part Ext Mappings:")
        for m in info["part_external_mappings"]:
            print(f"    - {m['PartNumber']} ({m['PartName']}) -> {m['ExtCodeSystem']} "
                  f"{m['ExtCodeId']} ({m['ExtCodeDisplayName']}) [{m['Equivalence']}]")

    if info["answer_lists"]:
        print("  Answer Lists     :")
        for a in info["answer_lists"]:
            ctx = f" [context panel: {a['ApplicableContext']}]" if a["ApplicableContext"] else ""
            print(
                f"    - {a['AnswerListId']} ({a['AnswerListName']}) [{a['AnswerListLinkType']}]{ctx}"
            )

    if info["groups"]:
        print(f"  Groups ({len(info['groups'])})      :")
        for g in info["groups"][:10]:
            print(f"    - {g['GroupId']} [{g['Category']}] (archetype={g['Archetype'] or '-'})")

    if info["panels"]:
        seen_panels: set[tuple[str, str, str, str]] = set()
        unique_panels = []
        for p in info["panels"]:
            key = (p["role"], p["ParentLoinc"], p["Loinc"], p["SEQUENCE"])
            if key not in seen_panels:
                seen_panels.add(key)
                unique_panels.append(p)
        print(f"  Panels ({len(unique_panels)} unique, {len(info['panels'])} total rows):")
        for p in unique_panels[:10]:
            if p["role"] == "member":
                print(f"    - Member of {p['ParentLoinc']} ({p['ParentName']}) seq={p['SEQUENCE']}")
            else:
                print(f"    - Contains {p['Loinc']} ({p['LoincName']}) seq={p['SEQUENCE']}")

    if info["hierarchy_paths"]:
        print("  Hierarchy Paths  :")
        for h in info["hierarchy_paths"]:
            print(f"    - {h['PATH_TO_ROOT']} -> {h['CODE']} ({h['CODE_TEXT']})")

    if info["translation"]:
        tr = info["translation"]
        print("  Translation      :")
        for field in (
                "COMPONENT",
                "PROPERTY",
                "TIME_ASPCT",
                "SYSTEM",
                "SCALE_TYP",
                "METHOD_TYP",
                "CLASS",
                "SHORTNAME",
                "LONG_COMMON_NAME",
                "LinguisticVariantDisplayName",
                "ConsumerName",
        ):
            val = tr.get(field, "").strip()
            if val:
                print(f"    - {field:28s}: {val}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Search or inspect LOINC 2.83 codes.")
    parser.add_argument("--data-dir",
                        type=pathlib.Path,
                        default=DATA_DIR,
                        help="Path to LOINC/data")
    parser.add_argument("--code", action="append", help="Exact LOINC_NUM to inspect (repeatable)")
    parser.add_argument("--search",
                        help="Case-insensitive substring search in names/component/relatednames")
    parser.add_argument("--status", help="Filter search by STATUS (e.g. ACTIVE, DEPRECATED)")
    parser.add_argument("--class",
                        dest="loinc_class",
                        help="Filter search by exact CLASS (e.g. CHEM)")
    parser.add_argument("--limit", type=int, default=20, help="Max search results (default: 20)")
    parser.add_argument("--lang", help="Linguistic variant code prefix, e.g. zhCN5, frFR18, deDE15")
    args = parser.parse_args()

    if not args.code and not args.search:
        parser.error("Provide at least one --code or --search.")

    if args.search:
        hits = search_terms(args.data_dir, args.search, args.status, args.loinc_class, args.limit)
        print(f"Found {len(hits)} matching LOINC term(s) (limit={args.limit}):")
        for row in hits:
            print(f"  {row['LOINC_NUM']:10s} [{row['STATUS']:10s}] {row['CLASS']:16s} "
                  f"{row['LONG_COMMON_NAME']}")
        if not args.code:
            return

    if args.code:
        report = inspect_codes(args.data_dir, set(args.code), args.lang)
        for c in args.code:
            print_code_report(c, report[c])


if __name__ == "__main__":
    main()
