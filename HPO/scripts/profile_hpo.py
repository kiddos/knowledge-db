#!/usr/bin/env python3
"""Deep quantitative profile of HPO (hp.obo, hp.json, and cross-DB xref overlap)."""

from __future__ import annotations

import argparse
import collections
import json
import sqlite3

import networkx as nx

from hpo_common import (
    HP_JSON,
    HP_OBO,
    ICD10CM_SQLITE,
    SNOMED_SQLITE,
    iri_to_curie,
    load_hp_json,
    parse_obo,
)


def profile_obo_and_dag() -> dict[str, object]:
    """Profile terms, obsoletes, DAG topology, synonyms, subsets, and xrefs from hp.obo."""
    ont = parse_obo(HP_OBO)
    terms = ont.terms

    active_ids = [tid for tid, t in terms.items() if not t.is_obsolete]
    obsolete_ids = [tid for tid, t in terms.items() if t.is_obsolete]

    # Obsolete replacement metadata
    obs_with_replaced_by = sum(1 for tid in obsolete_ids if terms[tid].replaced_by)
    obs_with_consider = sum(1 for tid in obsolete_ids if terms[tid].consider)
    obs_with_neither = sum(
        1 for tid in obsolete_ids if not terms[tid].replaced_by and not terms[tid].consider)

    # alt_id mapping & collision check
    alt_id_count = sum(len(t.alt_ids) for t in terms.values())
    alt_to_primary: dict[str, list[str]] = collections.defaultdict(list)
    for tid, t in terms.items():
        for aid in t.alt_ids:
            alt_to_primary[aid].append(tid)
    alt_collisions = {k: v for k, v in alt_to_primary.items() if len(v) > 1 or k in terms}

    # Build active is_a DAG (edge: child -> parent for parent lookup, parent -> child for traversal)
    dag = nx.DiGraph()
    for tid in active_ids:
        dag.add_node(tid)
    dangling_is_a = 0
    for tid in active_ids:
        for parent in terms[tid].is_a:
            if parent in terms and not terms[parent].is_obsolete:
                dag.add_edge(parent, tid)  # parent -> child
            else:
                dangling_is_a += 1

    is_dag = nx.is_directed_acyclic_graph(dag)
    root = "HP:0000001"
    reachable_from_root = nx.descendants(dag, root) | {root} if root in dag else set()
    unreachable_active = [tid for tid in active_ids if tid not in reachable_from_root]

    # Parent/child degree distributions
    in_degrees = collections.Counter(dag.in_degree(tid) for tid in active_ids)
    out_degrees = collections.Counter(dag.out_degree(tid) for tid in active_ids)
    leaf_count = sum(1 for tid in active_ids if dag.out_degree(tid) == 0)

    # Longest path depth from root
    max_depth = nx.dag_longest_path_length(dag) if is_dag else -1

    # Top-level branches (direct children of HP:0000001)
    branches = []
    if root in dag:
        for child in sorted(dag.successors(root)):
            desc = nx.descendants(dag, child) | {child}
            sub = dag.subgraph(desc)
            branch_leaves = sum(1 for n in desc if dag.out_degree(n) == 0)
            branch_depth = nx.dag_longest_path_length(sub) if nx.is_directed_acyclic_graph(
                sub) else -1
            branches.append({
                "id": child,
                "name": terms[child].name,
                "subtree_terms": len(desc),
                "leaf_terms": branch_leaves,
                "max_depth": branch_depth,
            })
        branches.sort(key=lambda x: x["subtree_terms"], reverse=True)

    # Relationships (non-is_a)
    rel_counts: collections.Counter[str] = collections.Counter()
    for tid in active_ids:
        for pred, _ in terms[tid].relationships:
            rel_counts[pred] += 1

    # Textual richness (active terms)
    with_def = sum(1 for tid in active_ids if terms[tid].definition)
    with_comment = sum(1 for tid in active_ids if terms[tid].comment)
    with_synonyms = sum(1 for tid in active_ids if terms[tid].synonyms)
    total_synonyms = sum(len(terms[tid].synonyms) for tid in active_ids)
    syn_scopes: collections.Counter[str] = collections.Counter()
    syn_types: collections.Counter[str] = collections.Counter()
    for tid in active_ids:
        for _, scope, stype in terms[tid].synonyms:
            syn_scopes[scope] += 1
            if stype:
                syn_types[stype] += 1

    # Subsets & property_value predicates
    subset_counts: collections.Counter[str] = collections.Counter()
    prop_preds: collections.Counter[str] = collections.Counter()
    non_ascii_names = 0
    for tid in active_ids:
        t = terms[tid]
        if not t.name.isascii():
            non_ascii_names += 1
        for s in t.subsets:
            subset_counts[s] += 1
        for pv in t.property_values:
            prop_preds[pv.split()[0]] += 1

    # Xrefs
    xref_prefixes: collections.Counter[str] = collections.Counter()
    terms_with_xref = 0
    snomed_codes: set[str] = set()
    icd10_codes: set[str] = set()
    for tid in active_ids:
        t = terms[tid]
        if t.xrefs:
            terms_with_xref += 1
        for x in t.xrefs:
            prefix = x.split(":", 1)[0] if ":" in x else "NO_PREFIX"
            xref_prefixes[prefix] += 1
            if prefix == "SNOMEDCT_US" and ":" in x:
                snomed_codes.add(x.split(":", 1)[1])
            elif prefix == "ICD-10" and ":" in x:
                icd10_codes.add(x.split(":", 1)[1])

    # Cross-DB linkage checks
    snomed_overlap = None
    if SNOMED_SQLITE.exists() and snomed_codes:
        conn = sqlite3.connect(f"file:{SNOMED_SQLITE}?mode=ro", uri=True)
        cur = conn.cursor()
        matched_active = 0
        matched_inactive = 0
        for code in snomed_codes:
            row = cur.execute("SELECT active FROM concept WHERE id = ?", (code,)).fetchone()
            if row is not None:
                if row[0] == 1:
                    matched_active += 1
                else:
                    matched_inactive += 1
        conn.close()
        snomed_overlap = {
            "unique_xref_codes": len(snomed_codes),
            "matched_active": matched_active,
            "matched_inactive": matched_inactive,
            "missing": len(snomed_codes) - matched_active - matched_inactive,
        }

    icd10_overlap = None
    if ICD10CM_SQLITE.exists() and icd10_codes:
        conn = sqlite3.connect(f"file:{ICD10CM_SQLITE}?mode=ro", uri=True)
        cur = conn.cursor()
        matched_diag = 0
        for code in icd10_codes:
            row = cur.execute("SELECT 1 FROM diag WHERE code = ?", (code,)).fetchone()
            if row is not None:
                matched_diag += 1
        conn.close()
        icd10_overlap = {
            "unique_xref_codes": len(icd10_codes),
            "matched_in_icd10cm_diag": matched_diag,
            "unmatched": len(icd10_codes) - matched_diag,
        }

    return {
        "terms_total": len(terms),
        "active_terms": len(active_ids),
        "obsolete_terms": len(obsolete_ids),
        "obsolete_breakdown": {
            "with_replaced_by": obs_with_replaced_by,
            "with_consider": obs_with_consider,
            "with_neither": obs_with_neither,
        },
        "alt_ids_total": alt_id_count,
        "alt_id_unique": len(alt_to_primary),
        "alt_id_collisions": len(alt_collisions),
        "dag": {
            "is_dag": is_dag,
            "is_a_edges": dag.number_of_edges(),
            "dangling_is_a_edges": dangling_is_a,
            "unreachable_from_root": len(unreachable_active),
            "unreachable_ids_sample": unreachable_active[:10],
            "leaf_terms": leaf_count,
            "internal_terms": len(active_ids) - leaf_count,
            "max_depth_from_root": max_depth,
            "parents_per_term_dist": dict(sorted(in_degrees.items())),
            "max_children_single_term": max(out_degrees.keys()) if out_degrees else 0,
            "multi_parent_terms": sum(cnt for deg, cnt in in_degrees.items() if deg > 1),
        },
        "top_level_branches": branches,
        "relationships": dict(rel_counts.most_common()),
        "annotations": {
            "active_with_def": with_def,
            "active_with_comment": with_comment,
            "active_with_synonyms": with_synonyms,
            "total_synonyms": total_synonyms,
            "synonym_scopes": dict(syn_scopes.most_common()),
            "synonym_types": dict(syn_types.most_common()),
            "subsets": dict(subset_counts.most_common()),
            "property_value_predicates": dict(prop_preds.most_common()),
            "non_ascii_names": non_ascii_names,
        },
        "xrefs": {
            "active_terms_with_xref": terms_with_xref,
            "total_xrefs": sum(xref_prefixes.values()),
            "by_prefix": dict(xref_prefixes.most_common()),
            "snomed_sqlite_overlap": snomed_overlap,
            "icd10cm_sqlite_overlap": icd10_overlap,
        },
        "typedefs": list(ont.typedefs.keys()),
    }


def compare_obo_and_json() -> dict[str, object]:
    """Compare hp.obo terms against hp.json nodes and logical axioms."""
    ont = parse_obo(HP_OBO)
    payload = load_hp_json(HP_JSON)
    graph = payload["graphs"][0]

    json_hp_nodes = {}
    other_nodes_by_ns: collections.Counter[str] = collections.Counter()
    for node in graph.get("nodes", []):
        curie = iri_to_curie(node.get("id", ""))
        if curie.startswith("HP:"):
            json_hp_nodes[curie] = node
        else:
            ns = curie.split(":", 1)[0] if ":" in curie else "OTHER"
            other_nodes_by_ns[ns] += 1

    obo_ids = set(ont.terms.keys())
    json_ids = set(json_hp_nodes.keys())

    label_mismatches = 0
    for tid in obo_ids & json_ids:
        if ont.terms[tid].name != json_hp_nodes[tid].get("lbl", ""):
            label_mismatches += 1

    logical_defs = graph.get("logicalDefinitionAxioms", [])
    genus_ns: collections.Counter[str] = collections.Counter()
    restr_props: collections.Counter[str] = collections.Counter()
    for ldef in logical_defs:
        for g in ldef.get("genusIds", []):
            curie = iri_to_curie(g)
            genus_ns[curie.split(":", 1)[0]] += 1
        for r in ldef.get("restrictions", []):
            restr_props[iri_to_curie(r.get("propertyId", ""))] += 1

    return {
        "obo_hp_terms": len(obo_ids),
        "json_hp_nodes": len(json_ids),
        "only_in_obo": sorted(obo_ids - json_ids)[:10],
        "only_in_json": sorted(json_ids - obo_ids)[:10],
        "only_in_obo_count": len(obo_ids - json_ids),
        "only_in_json_count": len(json_ids - obo_ids),
        "label_mismatches": label_mismatches,
        "json_non_hp_nodes_by_ns": dict(other_nodes_by_ns.most_common()),
        "logical_definition_axioms": len(logical_defs),
        "logical_def_genus_namespaces": dict(genus_ns.most_common()),
        "logical_def_restriction_props": dict(restr_props.most_common()),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Profile HPO ontology structure and metadata.")
    parser.add_argument("--json", action="store_true", help="Output full JSON report.")
    args = parser.parse_args()

    report = {
        "obo_profile": profile_obo_and_dag(),
        "obo_vs_json": compare_obo_and_json(),
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
