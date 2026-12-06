#!/usr/bin/env python3
"""Profile distributions, coverages, hierarchies, and refsets across SNOMED CT RF2."""

from __future__ import annotations

import argparse
import collections
import json
import pathlib
import re
from typing import Any

from snomed_common import (
    ACCEPTABILITY_LABELS,
    CASE_SIGNIFICANCE_LABELS,
    CHARACTERISTIC_TYPE_LABELS,
    DATA_DIR,
    DEFINITION_STATUS_LABELS,
    DESCRIPTION_TYPE_LABELS,
    IS_A_TYPE_ID,
    LANGUAGE_REFSET_LABELS,
    MODIFIER_LABELS,
    ROOT_CONCEPT_ID,
    find_release_dir,
    get_release_tables,
    load_concept_labels,
)

SEMANTIC_TAG_RE = re.compile(r"\(([^()]+)\)\s*$")
OWL_HEAD_RE = re.compile(r"^([A-Za-z0-9_]+)\(")


def resolve_counter(
    counter: collections.Counter[str],
    labels: dict[str, str],
    limit: int | None = 20,
) -> list[dict[str, Any]]:
    items = counter.most_common(limit)
    return [{"id": k, "label": labels.get(k, ""), "count": v} for k, v in items]


def profile_concepts(tables: dict[str, pathlib.Path]) -> dict[str, Any]:
    total = 0
    active = 0
    inactive = 0
    def_status_all: collections.Counter[str] = collections.Counter()
    def_status_active: collections.Counter[str] = collections.Counter()
    module_all: collections.Counter[str] = collections.Counter()
    module_active: collections.Counter[str] = collections.Counter()
    eff_times: collections.Counter[str] = collections.Counter()
    active_ids: set[str] = set()

    with tables["concept"].open("r", encoding="utf-8") as fh:
        fh.readline()
        for line in fh:
            cid, eff, act, mod, dstat = line.rstrip("\r\n").split("\t")
            total += 1
            eff_times[eff] += 1
            def_status_all[dstat] += 1
            module_all[mod] += 1
            if act == "1":
                active += 1
                active_ids.add(cid)
                def_status_active[dstat] += 1
                module_active[mod] += 1
            else:
                inactive += 1

    return {
        "total_concepts": total,
        "active_concepts": active,
        "inactive_concepts": inactive,
        "definition_status_all": dict(def_status_all.most_common()),
        "definition_status_active": dict(def_status_active.most_common()),
        "module_all": dict(module_all.most_common()),
        "module_active": dict(module_active.most_common()),
        "effective_time_min": min(eff_times) if eff_times else None,
        "effective_time_max": max(eff_times) if eff_times else None,
        "effective_time_distinct": len(eff_times),
        "top_effective_times": eff_times.most_common(10),
        "_active_ids": active_ids,
    }


def profile_descriptions(tables: dict[str, pathlib.Path],
                         active_concepts: set[str]) -> dict[str, Any]:
    total = 0
    active = 0
    inactive = 0
    type_all: collections.Counter[str] = collections.Counter()
    type_active: collections.Counter[str] = collections.Counter()
    case_active: collections.Counter[str] = collections.Counter()
    lang_all: collections.Counter[str] = collections.Counter()
    module_active: collections.Counter[str] = collections.Counter()
    semantic_tags: collections.Counter[str] = collections.Counter()
    concepts_with_active_fsn: set[str] = set()
    concepts_with_active_syn: set[str] = set()
    active_desc_on_inactive_concept = 0
    active_desc_to_concept: dict[str, tuple[str, str]] = {}

    fsn_id = "900000000000003001"
    syn_id = "900000000000013009"

    with tables["description"].open("r", encoding="utf-8") as fh:
        fh.readline()
        for line in fh:
            did, _eff, act, mod, cid, lang, tid, term, csid = line.rstrip("\r\n").split("\t")
            total += 1
            type_all[tid] += 1
            lang_all[lang] += 1
            if act == "1":
                active += 1
                type_active[tid] += 1
                case_active[csid] += 1
                module_active[mod] += 1
                active_desc_to_concept[did] = (cid, tid)
                if cid not in active_concepts:
                    active_desc_on_inactive_concept += 1
                if tid == fsn_id:
                    concepts_with_active_fsn.add(cid)
                    if cid in active_concepts:
                        m = SEMANTIC_TAG_RE.search(term)
                        semantic_tags[m.group(1) if m else "<NO_TAG>"] += 1
                elif tid == syn_id:
                    concepts_with_active_syn.add(cid)
            else:
                inactive += 1

    return {
        "total_descriptions": total,
        "active_descriptions": active,
        "inactive_descriptions": inactive,
        "type_all": dict(type_all.most_common()),
        "type_active": dict(type_active.most_common()),
        "case_significance_active": dict(case_active.most_common()),
        "language_codes": dict(lang_all.most_common()),
        "module_active": dict(module_active.most_common()),
        "active_concepts_with_active_fsn": len(active_concepts & concepts_with_active_fsn),
        "active_concepts_without_active_fsn": len(active_concepts - concepts_with_active_fsn),
        "active_concepts_with_active_synonym": len(active_concepts & concepts_with_active_syn),
        "active_descriptions_on_inactive_concepts": active_desc_on_inactive_concept,
        "semantic_tags_top": semantic_tags.most_common(40),
        "semantic_tags_unique": len(semantic_tags),
        "_active_desc_to_concept": active_desc_to_concept,
    }


def profile_text_definitions(tables: dict[str, pathlib.Path]) -> dict[str, Any]:
    total = 0
    active = 0
    inactive = 0
    concepts_active: set[str] = set()
    module_active: collections.Counter[str] = collections.Counter()
    with tables["text_definition"].open("r", encoding="utf-8") as fh:
        fh.readline()
        for line in fh:
            _id, _eff, act, mod, cid, _lang, _tid, _term, _csid = line.rstrip("\r\n").split("\t")
            total += 1
            if act == "1":
                active += 1
                concepts_active.add(cid)
                module_active[mod] += 1
            else:
                inactive += 1
    return {
        "total_rows": total,
        "active_rows": active,
        "inactive_rows": inactive,
        "distinct_concepts_with_active_definition": len(concepts_active),
        "module_active": dict(module_active.most_common()),
    }


def profile_language_refset(
    tables: dict[str, pathlib.Path],
    active_concepts: set[str],
    active_desc_to_concept: dict[str, tuple[str, str]],
) -> dict[str, Any]:
    total = 0
    active = 0
    inactive = 0
    refset_acceptability: collections.Counter[tuple[str, str]] = collections.Counter()
    pt_concepts_by_refset: dict[str, set[str]] = collections.defaultdict(set)
    fsn_pref_by_refset: dict[str, set[str]] = collections.defaultdict(set)

    pref_id = "900000000000548007"
    syn_id = "900000000000013009"
    fsn_id = "900000000000003001"

    with tables["language_refset"].open("r", encoding="utf-8") as fh:
        fh.readline()
        for line in fh:
            _id, _eff, act, _mod, refset_id, ref_comp_id, acc_id = line.rstrip("\r\n").split("\t")
            total += 1
            if act == "1":
                active += 1
                refset_acceptability[(refset_id, acc_id)] += 1
                if acc_id == pref_id and ref_comp_id in active_desc_to_concept:
                    cid, tid = active_desc_to_concept[ref_comp_id]
                    if cid in active_concepts:
                        if tid == syn_id:
                            pt_concepts_by_refset[refset_id].add(cid)
                        elif tid == fsn_id:
                            fsn_pref_by_refset[refset_id].add(cid)
            else:
                inactive += 1

    breakdown = [{
        "refsetId": r,
        "refsetLabel": LANGUAGE_REFSET_LABELS.get(r, r),
        "acceptabilityId": a,
        "acceptabilityLabel": ACCEPTABILITY_LABELS.get(a, a),
        "count": c,
    } for (r, a), c in refset_acceptability.most_common()]
    return {
        "total_rows": total,
        "active_rows": active,
        "inactive_rows": inactive,
        "active_breakdown": breakdown,
        "active_concepts_with_preferred_synonym": {
            LANGUAGE_REFSET_LABELS.get(r, r): len(cids)
            for r, cids in sorted(pt_concepts_by_refset.items())
        },
        "active_concepts_with_preferred_fsn": {
            LANGUAGE_REFSET_LABELS.get(r, r): len(cids)
            for r, cids in sorted(fsn_pref_by_refset.items())
        },
    }


def profile_relationship_table(path: pathlib.Path, is_concrete: bool = False) -> dict[str, Any]:
    total = 0
    active = 0
    inactive = 0
    char_active: collections.Counter[str] = collections.Counter()
    mod_active: collections.Counter[str] = collections.Counter()
    type_active: collections.Counter[str] = collections.Counter()
    groups_active = 0
    ungrouped_active = 0
    max_group = 0
    concrete_prefix: collections.Counter[str] = collections.Counter()

    with path.open("r", encoding="utf-8") as fh:
        fh.readline()
        for line in fh:
            parts = line.rstrip("\r\n").split("\t")
            # id, effectiveTime, active, moduleId, sourceId, (destinationId|value), relationshipGroup, typeId, characteristicTypeId, modifierId
            total += 1
            if parts[2] != "1":
                inactive += 1
                continue
            active += 1
            val_or_dest = parts[5]
            grp = int(parts[6])
            if grp == 0:
                ungrouped_active += 1
            else:
                groups_active += 1
                if grp > max_group:
                    max_group = grp
            type_active[parts[7]] += 1
            char_active[parts[8]] += 1
            mod_active[parts[9]] += 1
            if is_concrete:
                if val_or_dest.startswith("#"):
                    concrete_prefix["numeric (#)"] += 1
                elif val_or_dest.startswith('"'):
                    concrete_prefix["string (\")"] += 1
                else:
                    concrete_prefix[val_or_dest[:1] or "<EMPTY>"] += 1

    res: dict[str, Any] = {
        "total_rows": total,
        "active_rows": active,
        "inactive_rows": inactive,
        "characteristic_type_active": dict(char_active.most_common()),
        "modifier_active": dict(mod_active.most_common()),
        "ungrouped_active_group0": ungrouped_active,
        "grouped_active_gt0": groups_active,
        "max_relationship_group": max_group,
        "unique_active_types": len(type_active),
        "_type_active": type_active,
    }
    if is_concrete:
        res["concrete_value_kinds"] = dict(concrete_prefix.most_common())
    return res


def profile_owl(tables: dict[str, pathlib.Path]) -> dict[str, Any]:
    total = 0
    active = 0
    inactive = 0
    refset_active: collections.Counter[str] = collections.Counter()
    heads_active: collections.Counter[str] = collections.Counter()
    distinct_comp_active: set[str] = set()

    with tables["owl_expression"].open("r", encoding="utf-8") as fh:
        fh.readline()
        for line in fh:
            _id, _eff, act, _mod, refset_id, ref_comp_id, expr = line.rstrip("\r\n").split("\t")
            total += 1
            if act == "1":
                active += 1
                refset_active[refset_id] += 1
                distinct_comp_active.add(ref_comp_id)
                m = OWL_HEAD_RE.match(expr)
                heads_active[m.group(1) if m else "<OTHER>"] += 1
            else:
                inactive += 1

    return {
        "total_rows": total,
        "active_rows": active,
        "inactive_rows": inactive,
        "distinct_active_components": len(distinct_comp_active),
        "owl_constructors_active": dict(heads_active.most_common()),
        "_refset_active": refset_active,
    }


def profile_simple_refset(path: pathlib.Path) -> dict[str, Any]:
    total = 0
    active = 0
    inactive = 0
    refset_active: collections.Counter[str] = collections.Counter()
    with path.open("r", encoding="utf-8") as fh:
        fh.readline()
        for line in fh:
            parts = line.rstrip("\r\n").split("\t")
            total += 1
            if parts[2] == "1":
                active += 1
                refset_active[parts[4]] += 1
            else:
                inactive += 1
    return {
        "total_rows": total,
        "active_rows": active,
        "inactive_rows": inactive,
        "_refset_active": refset_active,
    }


def profile_attribute_value(path: pathlib.Path) -> dict[str, Any]:
    total = 0
    active = 0
    inactive = 0
    refset_active: collections.Counter[str] = collections.Counter()
    value_active: collections.Counter[str] = collections.Counter()
    with path.open("r", encoding="utf-8") as fh:
        fh.readline()
        for line in fh:
            _id, _eff, act, _mod, refset_id, _comp_id, val_id = line.rstrip("\r\n").split("\t")
            total += 1
            if act == "1":
                active += 1
                refset_active[refset_id] += 1
                value_active[val_id] += 1
            else:
                inactive += 1
    return {
        "total_rows": total,
        "active_rows": active,
        "inactive_rows": inactive,
        "_refset_active": refset_active,
        "_value_active": value_active,
    }


def profile_extended_map(path: pathlib.Path) -> dict[str, Any]:
    total = 0
    active = 0
    inactive = 0
    refset_active: collections.Counter[str] = collections.Counter()
    category_active: collections.Counter[str] = collections.Counter()
    correlation_active: collections.Counter[str] = collections.Counter()
    conditional_rules = 0
    empty_targets = 0
    max_group = 0
    max_priority = 0
    distinct_concepts: set[str] = set()

    with path.open("r", encoding="utf-8") as fh:
        fh.readline()
        for line in fh:
            parts = line.rstrip("\r\n").split("\t")
            # id, eff, act, mod, refsetId, refCompId, mapGroup, mapPriority, mapRule, mapAdvice, mapTarget, correlationId, mapCategoryId
            total += 1
            if parts[2] != "1":
                inactive += 1
                continue
            active += 1
            refset_active[parts[4]] += 1
            distinct_concepts.add(parts[5])
            grp = int(parts[6])
            pri = int(parts[7])
            if grp > max_group:
                max_group = grp
            if pri > max_priority:
                max_priority = pri
            rule = parts[8].strip()
            if rule and rule != "TRUE" and rule != "OTHERWISE TRUE":
                conditional_rules += 1
            if not parts[10].strip():
                empty_targets += 1
            correlation_active[parts[11]] += 1
            category_active[parts[12]] += 1

    return {
        "total_rows": total,
        "active_rows": active,
        "inactive_rows": inactive,
        "distinct_active_concepts_mapped": len(distinct_concepts),
        "conditional_rule_rows": conditional_rules,
        "empty_map_target_rows": empty_targets,
        "max_map_group": max_group,
        "max_map_priority": max_priority,
        "_refset_active": refset_active,
        "_category_active": category_active,
        "_correlation_active": correlation_active,
    }


def profile_metadata_tables(tables: dict[str, pathlib.Path]) -> dict[str, Any]:
    meta_keys = (
        "refset_descriptor",
        "module_dependency",
        "description_type",
        "mrcm_domain",
        "mrcm_attribute_domain",
        "mrcm_attribute_range",
        "mrcm_module_scope",
    )
    out: dict[str, Any] = {}
    for key in meta_keys:
        if key not in tables:
            continue
        total = 0
        active = 0
        with tables[key].open("r", encoding="utf-8") as fh:
            fh.readline()
            for line in fh:
                parts = line.rstrip("\r\n").split("\t")
                total += 1
                if parts[2] == "1":
                    active += 1
        out[key] = {"total_rows": total, "active_rows": active, "inactive_rows": total - active}
    return out


def profile_hierarchy(
    tables: dict[str, pathlib.Path],
    active_concepts: set[str],
    labels: dict[str, str],
) -> dict[str, Any]:
    children: dict[str, list[str]] = collections.defaultdict(list)
    parents_count: collections.Counter[str] = collections.Counter()

    with tables["relationship"].open("r", encoding="utf-8") as fh:
        fh.readline()
        for line in fh:
            parts = line.rstrip("\r\n").split("\t")
            if parts[2] == "1" and parts[7] == IS_A_TYPE_ID:
                src = parts[4]
                dst = parts[5]
                children[dst].append(src)
                parents_count[src] += 1

    top_branches: list[dict[str, Any]] = []
    for top_id in children.get(ROOT_CONCEPT_ID, []):
        if top_id not in active_concepts:
            continue
        # BFS for unique active descendants (including top_id itself)
        seen: set[str] = {top_id}
        queue = collections.deque([top_id])
        while queue:
            cur = queue.popleft()
            for nxt in children.get(cur, []):
                if nxt in active_concepts and nxt not in seen:
                    seen.add(nxt)
                    queue.append(nxt)
        top_branches.append({
            "conceptId":
                top_id,
            "label":
                labels.get(top_id, ""),
            "direct_active_children":
                sum(1 for c in children.get(top_id, []) if c in active_concepts),
            "total_active_concepts_in_subtree":
                len(seen),
        })

    top_branches.sort(key=lambda x: x["total_active_concepts_in_subtree"], reverse=True)
    active_without_parent = [
        cid for cid in active_concepts if cid != ROOT_CONCEPT_ID and parents_count.get(cid, 0) == 0
    ]

    return {
        "root_concept_id": ROOT_CONCEPT_ID,
        "root_label": labels.get(ROOT_CONCEPT_ID, ""),
        "top_level_branch_count": len(top_branches),
        "top_level_branches": top_branches,
        "active_non_root_concepts_without_inferred_isa_parent": len(active_without_parent),
    }


def profile_full_history(release_dir: pathlib.Path,
                         snapshot_tables: dict[str, pathlib.Path]) -> dict[str, Any]:
    full_tables = get_release_tables(release_dir, "Full")
    table_comparison: list[dict[str, Any]] = []
    for key, fpath in full_tables.items():
        with fpath.open("r", encoding="utf-8") as fh:
            fh.readline()
            full_rows = sum(1 for _ in fh)
        snap_rows = 0
        if key in snapshot_tables:
            with snapshot_tables[key].open("r", encoding="utf-8") as fh:
                fh.readline()
                snap_rows = sum(1 for _ in fh)
        ratio = round(full_rows / snap_rows, 2) if snap_rows else None
        table_comparison.append({
            "table": key,
            "snapshot_rows": snap_rows,
            "full_rows": full_rows,
            "full_to_snapshot_ratio": ratio,
        })

    concept_eff_times: collections.Counter[str] = collections.Counter()
    with full_tables["concept"].open("r", encoding="utf-8") as fh:
        fh.readline()
        for line in fh:
            parts = line.rstrip("\r\n").split("\t")
            concept_eff_times[parts[1]] += 1

    return {
        "table_row_comparison": table_comparison,
        "concept_full_effective_time_min": min(concept_eff_times) if concept_eff_times else None,
        "concept_full_effective_time_max": max(concept_eff_times) if concept_eff_times else None,
        "concept_full_distinct_release_dates": len(concept_eff_times),
        "concept_full_top_release_dates": concept_eff_times.most_common(12),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Profile SNOMED CT RF2 tables and hierarchies.")
    parser.add_argument("--data-dir",
                        type=pathlib.Path,
                        default=DATA_DIR,
                        help="Path to SNOMED-CT/data")
    parser.add_argument("--include-full",
                        action="store_true",
                        help="Also profile Full/ historical row counts")
    parser.add_argument("--out", type=pathlib.Path, help="Optional path to write JSON report")
    args = parser.parse_args()

    release_dir = find_release_dir(args.data_dir)
    tables = get_release_tables(release_dir, "Snapshot")

    concepts = profile_concepts(tables)
    active_ids: set[str] = concepts.pop("_active_ids")

    descriptions = profile_descriptions(tables, active_ids)
    active_desc_to_concept = descriptions.pop("_active_desc_to_concept")

    text_defs = profile_text_definitions(tables)
    lang_refset = profile_language_refset(tables, active_ids, active_desc_to_concept)
    inferred_rels = profile_relationship_table(tables["relationship"], is_concrete=False)
    stated_rels = profile_relationship_table(tables["stated_relationship"], is_concrete=False)
    concrete_rels = profile_relationship_table(tables["relationship_concrete_values"],
                                               is_concrete=True)
    owl = profile_owl(tables)
    simple_ref = profile_simple_refset(tables["simple_refset"])
    attr_val = profile_attribute_value(tables["attribute_value_refset"])
    assoc_ref = profile_simple_refset(tables["association_refset"])
    simple_map = profile_simple_refset(tables["simple_map"])
    ext_map = profile_extended_map(tables["extended_map"])
    metadata = profile_metadata_tables(tables)

    # Collect all metadata / type / refset / module / top-level IDs we want labeled
    ids_to_label: set[str] = {ROOT_CONCEPT_ID}
    for k in concepts["module_all"]:
        ids_to_label.add(k)
    for k in descriptions["module_active"]:
        ids_to_label.add(k)
    for d in (inferred_rels, stated_rels, concrete_rels):
        ids_to_label.update(d["_type_active"].keys())
    for d in (owl, simple_ref, attr_val, assoc_ref, simple_map, ext_map):
        ids_to_label.update(d["_refset_active"].keys())
    ids_to_label.update(attr_val["_value_active"].keys())
    ids_to_label.update(ext_map["_category_active"].keys())
    ids_to_label.update(ext_map["_correlation_active"].keys())

    # Add direct children of root for top-level branch labeling
    with tables["relationship"].open("r", encoding="utf-8") as fh:
        fh.readline()
        for line in fh:
            parts = line.rstrip("\r\n").split("\t")
            if parts[2] == "1" and parts[7] == IS_A_TYPE_ID and parts[5] == ROOT_CONCEPT_ID:
                ids_to_label.add(parts[4])

    labels = load_concept_labels(tables, target_ids=ids_to_label, active_only=False)

    # Replace internal raw counters with resolved lists
    concepts["definition_status_active_labeled"] = resolve_counter(
        collections.Counter(concepts["definition_status_active"]), DEFINITION_STATUS_LABELS, None)
    concepts["module_active_labeled"] = resolve_counter(
        collections.Counter(concepts["module_active"]), labels, None)
    descriptions["type_active_labeled"] = resolve_counter(
        collections.Counter(descriptions["type_active"]), DESCRIPTION_TYPE_LABELS, None)
    descriptions["case_significance_active_labeled"] = resolve_counter(
        collections.Counter(descriptions["case_significance_active"]), CASE_SIGNIFICANCE_LABELS,
        None)

    for rel_dict in (inferred_rels, stated_rels, concrete_rels):
        type_ctr = rel_dict.pop("_type_active")
        rel_dict["top_types_active"] = resolve_counter(type_ctr, labels, 25)
        rel_dict["characteristic_type_active_labeled"] = resolve_counter(
            collections.Counter(rel_dict["characteristic_type_active"]), CHARACTERISTIC_TYPE_LABELS,
            None)
        rel_dict["modifier_active_labeled"] = resolve_counter(
            collections.Counter(rel_dict["modifier_active"]), MODIFIER_LABELS, None)

    owl["refsets_active"] = resolve_counter(owl.pop("_refset_active"), labels, None)
    simple_ref["refsets_active"] = resolve_counter(simple_ref.pop("_refset_active"), labels, None)
    assoc_ref["refsets_active"] = resolve_counter(assoc_ref.pop("_refset_active"), labels, None)
    simple_map["refsets_active"] = resolve_counter(simple_map.pop("_refset_active"), labels, None)

    attr_val["refsets_active"] = resolve_counter(attr_val.pop("_refset_active"), labels, None)
    attr_val["values_active"] = resolve_counter(attr_val.pop("_value_active"), labels, 30)

    ext_map["refsets_active"] = resolve_counter(ext_map.pop("_refset_active"), labels, None)
    ext_map["categories_active"] = resolve_counter(ext_map.pop("_category_active"), labels, None)
    ext_map["correlations_active"] = resolve_counter(ext_map.pop("_correlation_active"), labels,
                                                     None)

    hierarchy = profile_hierarchy(tables, active_ids, labels)

    report: dict[str, Any] = {
        "release_dir": release_dir.name,
        "concepts": concepts,
        "descriptions": descriptions,
        "text_definitions": text_defs,
        "language_refset": lang_refset,
        "inferred_relationships": inferred_rels,
        "stated_relationships": stated_rels,
        "concrete_value_relationships": concrete_rels,
        "owl_expressions": owl,
        "simple_refset": simple_ref,
        "attribute_value_refset": attr_val,
        "association_refset": assoc_ref,
        "simple_map": simple_map,
        "extended_map": ext_map,
        "metadata_refsets": metadata,
        "hierarchy": hierarchy,
    }

    if args.include_full:
        report["full_history"] = profile_full_history(release_dir, tables)

    payload = json.dumps(report, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(payload, encoding="utf-8")
        print(f"Wrote profile report to {args.out}")
    else:
        print(payload)


if __name__ == "__main__":
    main()
