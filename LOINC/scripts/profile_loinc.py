#!/usr/bin/env python3
"""Profile distributions, coverages, and cross-table statistics across LOINC 2.83."""

from __future__ import annotations

import argparse
import collections
import csv
import json
import pathlib
from typing import Any

from loinc_common import DATA_DIR, KEY_TABLES, iter_csv_rows


def counter_top(counter: collections.Counter[str], limit: int = 15) -> list[tuple[str, int]]:
    return counter.most_common(limit)


def profile_loinc_table(path: pathlib.Path) -> dict[str, Any]:
    total = 0
    status_counts: collections.Counter[str] = collections.Counter()
    classtype_counts: collections.Counter[str] = collections.Counter()
    class_counts: collections.Counter[str] = collections.Counter()
    scale_counts: collections.Counter[str] = collections.Counter()
    property_counts: collections.Counter[str] = collections.Counter()
    time_counts: collections.Counter[str] = collections.Counter()
    order_obs_counts: collections.Counter[str] = collections.Counter()
    panel_type_counts: collections.Counter[str] = collections.Counter()
    chng_type_counts: collections.Counter[str] = collections.Counter()
    first_ver_counts: collections.Counter[str] = collections.Counter()
    last_ver_counts: collections.Counter[str] = collections.Counter()
    non_empty_counts: collections.Counter[str] = collections.Counter()
    fieldnames: list[str] = []

    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        fieldnames = list(reader.fieldnames or [])
        for row in reader:
            total += 1
            status_counts[row["STATUS"] or "<EMPTY>"] += 1
            classtype_counts[row["CLASSTYPE"] or "<EMPTY>"] += 1
            class_counts[row["CLASS"] or "<EMPTY>"] += 1
            scale_counts[row["SCALE_TYP"] or "<EMPTY>"] += 1
            property_counts[row["PROPERTY"] or "<EMPTY>"] += 1
            time_counts[row["TIME_ASPCT"] or "<EMPTY>"] += 1
            order_obs_counts[row["ORDER_OBS"] or "<EMPTY>"] += 1
            panel_type_counts[row["PanelType"] or "<EMPTY>"] += 1
            chng_type_counts[row["CHNG_TYPE"] or "<EMPTY>"] += 1
            first_ver_counts[row["VersionFirstReleased"] or "<EMPTY>"] += 1
            last_ver_counts[row["VersionLastChanged"] or "<EMPTY>"] += 1
            for col in fieldnames:
                if row[col].strip():
                    non_empty_counts[col] += 1

    fill_rates = [{
        "column": col,
        "non_empty": non_empty_counts[col],
        "pct": round(100.0 * non_empty_counts[col] / total, 2)
    } for col in fieldnames]
    return {
        "total_terms": total,
        "status": dict(status_counts.most_common()),
        "classtype": dict(classtype_counts.most_common()),
        "top_classes": counter_top(class_counts, 20),
        "unique_classes": len(class_counts),
        "scale_typ": dict(scale_counts.most_common()),
        "top_properties": counter_top(property_counts, 15),
        "unique_properties": len(property_counts),
        "top_time_aspect": counter_top(time_counts, 15),
        "order_obs": dict(order_obs_counts.most_common()),
        "panel_type": dict(panel_type_counts.most_common()),
        "chng_type": dict(chng_type_counts.most_common()),
        "top_version_first_released": counter_top(first_ver_counts, 10),
        "top_version_last_changed": counter_top(last_ver_counts, 10),
        "column_fill_rates": fill_rates,
    }


def profile_part_files(data_dir: pathlib.Path) -> dict[str, Any]:
    part_dir = data_dir / "AccessoryFiles" / "PartFile"
    part_status: collections.Counter[str] = collections.Counter()
    part_type: collections.Counter[str] = collections.Counter()
    parts_total = 0
    for row in iter_csv_rows(part_dir / "Part.csv"):
        parts_total += 1
        part_status[row["Status"] or "<EMPTY>"] += 1
        part_type[row["PartTypeName"] or "<EMPTY>"] += 1

    primary_links = 0
    primary_link_type: collections.Counter[str] = collections.Counter()
    primary_part_type: collections.Counter[str] = collections.Counter()
    primary_terms: set[str] = set()
    for row in iter_csv_rows(part_dir / "LoincPartLink_Primary.csv"):
        primary_links += 1
        primary_link_type[row["LinkTypeName"]] += 1
        primary_part_type[row["PartTypeName"]] += 1
        primary_terms.add(row["LoincNumber"])

    supp_links = 0
    supp_link_type: collections.Counter[str] = collections.Counter()
    supp_terms: set[str] = set()
    for row in iter_csv_rows(part_dir / "LoincPartLink_Supplementary.csv"):
        supp_links += 1
        supp_link_type[row["LinkTypeName"]] += 1
        supp_terms.add(row["LoincNumber"])

    ext_rows = 0
    ext_systems: collections.Counter[str] = collections.Counter()
    ext_equiv: collections.Counter[str] = collections.Counter()
    ext_origin: collections.Counter[str] = collections.Counter()
    ext_parts: set[str] = set()
    for row in iter_csv_rows(part_dir / "PartRelatedCodeMapping.csv"):
        ext_rows += 1
        ext_systems[row["ExtCodeSystem"] or "<EMPTY>"] += 1
        ext_equiv[row["Equivalence"] or "<EMPTY>"] += 1
        ext_origin[row["ContentOrigin"] or "<EMPTY>"] += 1
        ext_parts.add(row["PartNumber"])

    return {
        "part_total": parts_total,
        "part_status": dict(part_status.most_common()),
        "part_types_count": len(part_type),
        "top_part_types": counter_top(part_type, 20),
        "primary_links_total": primary_links,
        "primary_unique_loinc_terms": len(primary_terms),
        "primary_link_types": dict(primary_link_type.most_common()),
        "top_primary_part_types": counter_top(primary_part_type, 15),
        "supplementary_links_total": supp_links,
        "supplementary_unique_loinc_terms": len(supp_terms),
        "supplementary_link_types": dict(supp_link_type.most_common()),
        "external_mappings_total": ext_rows,
        "external_unique_parts": len(ext_parts),
        "external_code_systems": dict(ext_systems.most_common()),
        "external_equivalence": dict(ext_equiv.most_common()),
        "external_content_origin": dict(ext_origin.most_common()),
    }


def profile_answers_and_panels(data_dir: pathlib.Path) -> dict[str, Any]:
    ans_dir = data_dir / "AccessoryFiles" / "AnswerFile"
    ans_rows = 0
    unique_lists: set[str] = set()
    unique_ans_strings: set[str] = set()
    ext_defined: collections.Counter[str] = collections.Counter()
    ans_ext_sys: collections.Counter[str] = collections.Counter()
    scored_rows = 0
    for row in iter_csv_rows(ans_dir / "AnswerList.csv"):
        ans_rows += 1
        unique_lists.add(row["AnswerListId"])
        if row["AnswerStringId"]:
            unique_ans_strings.add(row["AnswerStringId"])
        ext_defined[row["ExtDefinedYN"] or "<EMPTY>"] += 1
        if row["ExtCodeSystem"]:
            ans_ext_sys[row["ExtCodeSystem"]] += 1
        if row["Score"].strip():
            scored_rows += 1

    link_rows = 0
    link_terms: set[str] = set()
    link_types: collections.Counter[str] = collections.Counter()
    context_overrides = 0
    for row in iter_csv_rows(ans_dir / "LoincAnswerListLink.csv"):
        link_rows += 1
        link_terms.add(row["LoincNumber"])
        link_types[row["AnswerListLinkType"] or "<EMPTY>"] += 1
        if row["ApplicableContext"].strip():
            context_overrides += 1

    pf_rows = 0
    root_panels = 0
    parent_loincs: set[str] = set()
    child_loincs: set[str] = set()
    entry_types: collections.Counter[str] = collections.Counter()
    obs_req: collections.Counter[str] = collections.Counter()
    for row in iter_csv_rows(data_dir / "AccessoryFiles" / "PanelsAndForms" / "PanelsAndForms.csv"):
        pf_rows += 1
        if row["ParentId"] == row["ID"]:
            root_panels += 1
        parent_loincs.add(row["ParentLoinc"])
        child_loincs.add(row["Loinc"])
        entry_types[row["EntryType"] or "<EMPTY>"] += 1
        obs_req[row["ObservationRequiredInPanel"] or "<EMPTY>"] += 1

    return {
        "answer_list_rows": ans_rows,
        "unique_answer_lists": len(unique_lists),
        "unique_answer_strings": len(unique_ans_strings),
        "ext_defined_yn": dict(ext_defined.most_common()),
        "answer_external_code_systems": dict(ans_ext_sys.most_common()),
        "scored_answer_rows": scored_rows,
        "answer_link_rows": link_rows,
        "answer_linked_loinc_terms": len(link_terms),
        "answer_link_types": dict(link_types.most_common()),
        "answer_context_specific_rows": context_overrides,
        "panels_rows": pf_rows,
        "panels_root_rows": root_panels,
        "panels_unique_parent_loincs": len(parent_loincs),
        "panels_unique_child_loincs": len(child_loincs),
        "panels_entry_types": dict(entry_types.most_common()),
        "panels_observation_required": dict(obs_req.most_common()),
    }


def profile_groups_and_hierarchy(data_dir: pathlib.Path) -> dict[str, Any]:
    grp_dir = data_dir / "AccessoryFiles" / "GroupFile"
    pg_status: collections.Counter[str] = collections.Counter()
    for row in iter_csv_rows(grp_dir / "ParentGroup.csv"):
        pg_status[row["Status"] or "<EMPTY>"] += 1

    g_status: collections.Counter[str] = collections.Counter()
    g_with_archetype = 0
    for row in iter_csv_rows(grp_dir / "Group.csv"):
        g_status[row["Status"] or "<EMPTY>"] += 1
        if row["Archetype"].strip():
            g_with_archetype += 1

    gt_rows = 0
    gt_categories: collections.Counter[str] = collections.Counter()
    gt_terms: set[str] = set()
    for row in iter_csv_rows(grp_dir / "GroupLoincTerms.csv"):
        gt_rows += 1
        gt_categories[row["Category"] or "<EMPTY>"] += 1
        gt_terms.add(row["LoincNumber"])

    hier_rows = 0
    max_depth = 0
    root_branches: collections.Counter[str] = collections.Counter()
    leaf_loinc_codes = 0
    part_nodes = 0
    not_yet_cat = 0
    for row in iter_csv_rows(data_dir / "AccessoryFiles" / "ComponentHierarchyBySystem" /
                             "ComponentHierarchyBySystem.csv"):
        hier_rows += 1
        path = row["PATH_TO_ROOT"]
        code = row["CODE"]
        parts = path.split(".") if path else []
        max_depth = max(max_depth, len(parts) + 1)
        if not path:
            root_branches[f"{code} ({row['CODE_TEXT']})"] += 1
        if code.startswith("LP"):
            part_nodes += 1
            if "NotYetCategorized" in row["CODE_TEXT"]:
                not_yet_cat += 1
        else:
            leaf_loinc_codes += 1

    return {
        "parent_groups": dict(pg_status.most_common()),
        "groups_status": dict(g_status.most_common()),
        "groups_with_archetype": g_with_archetype,
        "group_loinc_term_links": gt_rows,
        "group_unique_loinc_terms": len(gt_terms),
        "group_categories": dict(gt_categories.most_common()),
        "hierarchy_rows": hier_rows,
        "hierarchy_part_nodes": part_nodes,
        "hierarchy_leaf_loinc_nodes": leaf_loinc_codes,
        "hierarchy_max_depth": max_depth,
        "hierarchy_roots": list(root_branches.keys()),
        "hierarchy_not_yet_categorized_part_nodes": not_yet_cat,
    }


def profile_other_artifacts(data_dir: pathlib.Path) -> dict[str, Any]:
    doc_terms: set[str] = set()
    doc_part_types: collections.Counter[str] = collections.Counter()
    for row in iter_csv_rows(data_dir / "AccessoryFiles" / "DocumentOntology" /
                             "DocumentOntology.csv"):
        doc_terms.add(row["LoincNumber"])
        doc_part_types[row["PartTypeName"]] += 1

    rad_terms: set[str] = set()
    rad_rids: set[str] = set()
    rad_rpids: set[str] = set()
    rad_part_types: collections.Counter[str] = collections.Counter()
    for row in iter_csv_rows(data_dir / "AccessoryFiles" / "LoincRsnaRadiologyPlaybook" /
                             "LoincRsnaRadiologyPlaybook.csv"):
        rad_terms.add(row["LoincNumber"])
        rad_part_types[row["PartTypeName"]] += 1
        if row["RID"].strip():
            rad_rids.add(row["RID"])
        if row["RPID"].strip():
            rad_rpids.add(row["RPID"])

    upd_counts: collections.Counter[str] = collections.Counter()
    for row in iter_csv_rows(data_dir / "AccessoryFiles" / "Updates" / "Updates.csv"):
        upd_counts[row["RecType"]] += 1

    upd_add_counts: collections.Counter[str] = collections.Counter()
    for row in iter_csv_rows(data_dir / "AccessoryFiles" / "Updates" /
                             "UpdatesAdditionalFields.csv"):
        upd_add_counts[row["RecType"]] += 1

    cs_loinc_props: collections.Counter[str] = collections.Counter()
    for row in iter_csv_rows(data_dir / "AccessoryFiles" / "ChangeSnapshot" /
                             "LoincChangeSnapshot.csv"):
        cs_loinc_props[row["Property"]] += 1

    cs_part_props: collections.Counter[str] = collections.Counter()
    for row in iter_csv_rows(data_dir / "AccessoryFiles" / "ChangeSnapshot" /
                             "PartChangeSnapshot.csv"):
        prop = row.get("PROPERTY") or row.get("Property") or "<EMPTY>"
        cs_part_props[prop] += 1

    lv_dir = data_dir / "AccessoryFiles" / "LinguisticVariants"
    lv_meta = list(iter_csv_rows(lv_dir / "LinguisticVariants.csv"))
    lv_stats = []
    for meta in lv_meta:
        code = f"{meta['ISO_LANGUAGE']}{meta['ISO_COUNTRY']}{meta['ID']}"
        csv_path = lv_dir / f"{code}LinguisticVariant.csv"
        rows = 0
        has_lcn = 0
        has_disp = 0
        has_cons = 0
        if csv_path.exists():
            for row in iter_csv_rows(csv_path):
                rows += 1
                if row["LONG_COMMON_NAME"].strip():
                    has_lcn += 1
                if row["LinguisticVariantDisplayName"].strip():
                    has_disp += 1
                if row["ConsumerName"].strip():
                    has_cons += 1
        lv_stats.append({
            "code": code,
            "language": meta["LANGUAGE_NAME"],
            "producer": meta["PRODUCER"],
            "rows": rows,
            "with_long_common_name": has_lcn,
            "with_display_name": has_disp,
            "with_consumer_name": has_cons,
        })

    map_to_rows = sum(1 for _ in iter_csv_rows(KEY_TABLES["map_to"]))
    consumer_rows = sum(1 for _ in iter_csv_rows(KEY_TABLES["consumer_name"]))
    imaging_rows = sum(1 for _ in iter_csv_rows(KEY_TABLES["imaging_documents"]))
    ieee_rows = sum(1 for _ in iter_csv_rows(KEY_TABLES["ieee_device_mapping"]))
    ulab_counts: collections.Counter[str] = collections.Counter()
    for row in iter_csv_rows(KEY_TABLES["universal_lab_orders"]):
        ulab_counts[row["ORDER_OBS"]] += 1

    return {
        "map_to_rows": map_to_rows,
        "consumer_name_rows": consumer_rows,
        "imaging_document_rows": imaging_rows,
        "ieee_device_mapping_rows": ieee_rows,
        "universal_lab_orders": dict(ulab_counts.most_common()),
        "document_ontology_unique_terms": len(doc_terms),
        "document_ontology_part_types": dict(doc_part_types.most_common()),
        "radiology_unique_terms": len(rad_terms),
        "radiology_unique_rids": len(rad_rids),
        "radiology_unique_rpids": len(rad_rpids),
        "radiology_top_part_types": counter_top(rad_part_types, 10),
        "updates_rec_type": dict(upd_counts.most_common()),
        "updates_additional_rec_type": dict(upd_add_counts.most_common()),
        "change_snapshot_loinc_properties": dict(cs_loinc_props.most_common()),
        "change_snapshot_part_properties": dict(cs_part_props.most_common()),
        "linguistic_variants": sorted(lv_stats, key=lambda x: x["rows"], reverse=True),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Profile LOINC 2.83 data distributions.")
    parser.add_argument("--data-dir",
                        type=pathlib.Path,
                        default=DATA_DIR,
                        help="Path to LOINC/data")
    parser.add_argument("--out", type=pathlib.Path, help="Optional output JSON file path")
    args = parser.parse_args()

    loinc_csv = args.data_dir / "LoincTable" / "Loinc.csv"
    profile = {
        "loinc_table": profile_loinc_table(loinc_csv),
        "part_files": profile_part_files(args.data_dir),
        "answers_and_panels": profile_answers_and_panels(args.data_dir),
        "groups_and_hierarchy": profile_groups_and_hierarchy(args.data_dir),
        "other_artifacts": profile_other_artifacts(args.data_dir),
    }
    text = json.dumps(profile, indent=2, ensure_ascii=False)
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")
        print(f"Wrote profile JSON to {args.out}")
    else:
        print(text)


if __name__ == "__main__":
    main()
