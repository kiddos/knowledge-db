#!/usr/bin/env python3
"""Profile distributions, hierarchies, cross-references, and anomalies across HL7 THO 7.5.0."""

from __future__ import annotations

import argparse
import collections
import json
import pathlib
import re
from typing import Any

from hl7_common import (
    PACKAGE_DIR,
    classify_prefix,
    get_concept_properties,
    iter_concepts,
    iter_package_resources,
    load_json,
)

OID_RE = re.compile(r"urn:oid:([0-9.]+)")


def profile_codesystems(pkg_dir: pathlib.Path) -> dict[str, Any]:
    total = 0
    status_counts: collections.Counter[str] = collections.Counter()
    content_counts: collections.Counter[str] = collections.Counter()
    prefix_counts: collections.Counter[str] = collections.Counter()
    url_domain_counts: collections.Counter[str] = collections.Counter()
    hierarchy_counts: collections.Counter[str] = collections.Counter()
    case_sensitive_counts: collections.Counter[str] = collections.Counter()
    compositional_counts: collections.Counter[str] = collections.Counter()
    cs_language_counts: collections.Counter[str] = collections.Counter()
    cs_ext_counts: collections.Counter[str] = collections.Counter()
    wg_counts: collections.Counter[str] = collections.Counter()
    prop_def_counts: collections.Counter[str] = collections.Counter()

    total_concepts = 0
    concepts_with_display = 0
    concepts_with_definition = 0
    concepts_with_designation = 0
    concepts_non_ascii = 0
    nested_edges = 0
    subsumed_by_edges = 0
    max_nested_depth = 0
    not_selectable_count = 0
    concept_status_counts: collections.Counter[str] = collections.Counter()
    desig_lang_counts: collections.Counter[str] = collections.Counter()
    desig_use_counts: collections.Counter[str] = collections.Counter()

    with_identifier_oid = 0
    with_implicit_vs = 0
    no_concept_array: list[dict[str, Any]] = []
    fragment_or_not_present: list[dict[str, Any]] = []
    external_url_cs: list[dict[str, Any]] = []
    dup_code_systems: list[tuple[str, int]] = []
    size_ranking: list[tuple[int, int, str, str, str, str]] = []

    cs_by_url: dict[str, dict[str, Any]] = {}
    v2_tables_codes: set[str] = set()
    v2_cs_ids: set[str] = set()

    for path, d in iter_package_resources("CodeSystem", pkg_dir):
        total += 1
        url = d.get("url", "")
        cs_id = d.get("id", "")
        status = d.get("status", "<MISSING>")
        content = d.get("content", "<MISSING>")
        cs_by_url[url] = d

        status_counts[status] += 1
        content_counts[content] += 1
        pref = classify_prefix(path.stem)
        prefix_counts[pref] += 1
        if pref == "v2" and cs_id != "v2-tables":
            v2_cs_ids.add(cs_id)

        parts = url.split("/")
        domain = "/".join(parts[:4]) if len(parts) >= 4 else url
        url_domain_counts[domain] += 1
        if not url.startswith("http://terminology.hl7.org/"):
            external_url_cs.append({
                "file": path.name,
                "url": url,
                "status": status,
                "content": content,
            })

        hierarchy_counts[str(d.get("hierarchyMeaning", "<NONE>"))] += 1
        case_sensitive_counts[str(d.get("caseSensitive", "<NONE>"))] += 1
        compositional_counts[str(d.get("compositional", "<NONE>"))] += 1
        if "language" in d:
            cs_language_counts[d["language"]] += 1
        if "valueSet" in d:
            with_implicit_vs += 1

        has_oid = False
        for ident in d.get("identifier", []):
            val = ident.get("value", "")
            if val.startswith("urn:oid:") or OID_RE.match(val):
                has_oid = True
        if has_oid:
            with_identifier_oid += 1

        for ext in d.get("extension", []):
            eurl = ext.get("url", "")
            cs_ext_counts[eurl.rsplit("/", 1)[-1]] += 1
            if eurl.endswith("structuredefinition-wg"):
                wg_counts[ext.get("valueCode", "<NONE>")] += 1

        for pdef in d.get("property", []):
            prop_def_counts[f"{pdef.get('code')} ({pdef.get('type')})"] += 1

        if content in {"fragment", "not-present"}:
            fragment_or_not_present.append({
                "file": path.name,
                "url": url,
                "status": status,
                "content": content,
                "concepts": sum(1 for _ in iter_concepts(d.get("concept", []))),
            })

        if "concept" not in d:
            no_concept_array.append({
                "file": path.name,
                "url": url,
                "status": status,
                "content": content,
            })

        seen_codes: set[str] = set()
        dup_codes = 0
        cs_count = 0
        cs_depth = 0
        for concept, parent_code, depth in iter_concepts(d.get("concept", [])):
            cs_count += 1
            total_concepts += 1
            cs_depth = max(cs_depth, depth)
            max_nested_depth = max(max_nested_depth, depth)
            if parent_code is not None:
                nested_edges += 1

            code = concept.get("code", "")
            if cs_id == "v2-tables":
                v2_tables_codes.add(code)
            if code in seen_codes:
                dup_codes += 1
            seen_codes.add(code)

            disp = concept.get("display", "")
            defn = concept.get("definition", "")
            if disp:
                concepts_with_display += 1
            if defn:
                concepts_with_definition += 1
            if not (code + disp + defn).isascii():
                concepts_non_ascii += 1

            desigs = concept.get("designation", [])
            if desigs:
                concepts_with_designation += 1
                for desig in desigs:
                    desig_lang_counts[desig.get("language") or "<NONE>"] += 1
                    use = desig.get("use", {})
                    if use:
                        desig_use_counts[use.get("code") or "<NONE>"] += 1

            props = get_concept_properties(concept)
            for st_val in props.get("status", []):
                concept_status_counts[str(st_val)] += 1
            if any(bool(v) for v in props.get("notSelectable", [])):
                not_selectable_count += 1
            subsumed_by_edges += len(props.get("subsumedBy", []))

        if dup_codes:
            dup_code_systems.append((path.name, dup_codes))
        size_ranking.append((cs_count, cs_depth, path.name, url, content, status))

    size_ranking.sort(reverse=True)
    v2_table_nums_from_files = {cid.removeprefix("v2-") for cid in v2_cs_ids}
    return {
        "total_codesystems": total,
        "status": dict(status_counts.most_common()),
        "content": dict(content_counts.most_common()),
        "prefixes": dict(prefix_counts.most_common()),
        "url_domains": dict(url_domain_counts.most_common()),
        "external_url_codesystems": external_url_cs,
        "hierarchy_meaning": dict(hierarchy_counts.most_common()),
        "case_sensitive": dict(case_sensitive_counts.most_common()),
        "compositional": dict(compositional_counts.most_common()),
        "with_identifier_oid": with_identifier_oid,
        "with_implicit_valueset": with_implicit_vs,
        "cs_languages": dict(cs_language_counts.most_common()),
        "top_workgroups": wg_counts.most_common(15),
        "top_extensions": cs_ext_counts.most_common(10),
        "top_property_definitions": prop_def_counts.most_common(15),
        "total_concepts": total_concepts,
        "concepts_with_display": concepts_with_display,
        "concepts_with_definition": concepts_with_definition,
        "concepts_with_designation": concepts_with_designation,
        "concepts_non_ascii": concepts_non_ascii,
        "nested_parent_child_edges": nested_edges,
        "subsumed_by_edges": subsumed_by_edges,
        "max_nested_depth": max_nested_depth,
        "not_selectable_concepts": not_selectable_count,
        "concept_status_property": dict(concept_status_counts.most_common()),
        "designation_languages": dict(desig_lang_counts.most_common()),
        "designation_uses": dict(desig_use_counts.most_common()),
        "no_concept_array": no_concept_array,
        "fragment_or_not_present": fragment_or_not_present,
        "duplicate_code_systems": dup_code_systems,
        "top_15_largest": [{
            "concepts": c,
            "max_depth": d,
            "file": f,
            "url": u,
            "content": cnt,
            "status": st,
        } for c, d, f, u, cnt, st in size_ranking[:15]],
        "v2_tables_count": len(v2_tables_codes),
        "v2_codesystems_count": len(v2_cs_ids),
        "v2_tables_with_cs": len(v2_tables_codes & v2_table_nums_from_files),
        "v2_tables_without_cs": len(v2_tables_codes - v2_table_nums_from_files),
        "v2_cs_not_in_v2_tables": sorted(v2_table_nums_from_files - v2_tables_codes),
        "_cs_urls": set(cs_by_url),
    }


def profile_valuesets(pkg_dir: pathlib.Path, known_cs_urls: set[str]) -> dict[str, Any]:
    total = 0
    status_counts: collections.Counter[str] = collections.Counter()
    prefix_counts: collections.Counter[str] = collections.Counter()
    url_domain_counts: collections.Counter[str] = collections.Counter()
    filter_ops: collections.Counter[str] = collections.Counter()
    ref_systems: collections.Counter[str] = collections.Counter()
    ref_vs_urls: collections.Counter[str] = collections.Counter()

    with_expansion = 0
    with_exclude = 0
    with_explicit_concepts = 0
    with_filter = 0
    with_vs_import = 0
    with_oid = 0
    total_explicit_concepts = 0
    largest_explicit: list[tuple[int, str, str]] = []
    vs_urls: set[str] = set()

    for path, d in iter_package_resources("ValueSet", pkg_dir):
        total += 1
        url = d.get("url", "")
        vs_urls.add(url)
        status_counts[d.get("status", "<MISSING>")] += 1
        prefix_counts[classify_prefix(path.stem)] += 1

        parts = url.split("/")
        url_domain_counts["/".join(parts[:4]) if len(parts) >= 4 else url] += 1

        if any(ident.get("value", "").startswith("urn:oid:") for ident in d.get("identifier", [])):
            with_oid += 1
        if "expansion" in d:
            with_expansion += 1

        comp = d.get("compose", {})
        inc = comp.get("include", [])
        exc = comp.get("exclude", [])
        if exc:
            with_exclude += 1

        has_c = has_f = has_v = False
        explicit_in_vs = 0
        for item in inc + exc:
            if "system" in item:
                ref_systems[item["system"]] += 1
            if "concept" in item:
                has_c = True
                n = len(item["concept"])
                explicit_in_vs += n
                total_explicit_concepts += n
            if "filter" in item:
                has_f = True
                for flt in item["filter"]:
                    filter_ops[flt.get("op", "<MISSING>")] += 1
            if "valueSet" in item:
                has_v = True
                for vref in item["valueSet"]:
                    ref_vs_urls[vref.split("|")[0]] += 1
        if has_c:
            with_explicit_concepts += 1
            largest_explicit.append((explicit_in_vs, path.name, url))
        if has_f:
            with_filter += 1
        if has_v:
            with_vs_import += 1

    largest_explicit.sort(reverse=True)
    internal_sys = {s: n for s, n in ref_systems.items() if s in known_cs_urls}
    external_sys = {s: n for s, n in ref_systems.items() if s not in known_cs_urls}
    missing_vs = sorted(v for v in ref_vs_urls if v not in vs_urls)

    return {
        "total_valuesets":
            total,
        "status":
            dict(status_counts.most_common()),
        "prefixes":
            dict(prefix_counts.most_common()),
        "url_domains":
            dict(url_domain_counts.most_common()),
        "with_identifier_oid":
            with_oid,
        "with_precomputed_expansion":
            with_expansion,
        "with_exclude":
            with_exclude,
        "with_explicit_concepts":
            with_explicit_concepts,
        "total_explicit_concept_refs":
            total_explicit_concepts,
        "with_filter":
            with_filter,
        "filter_operators":
            dict(filter_ops.most_common()),
        "with_valueset_import":
            with_vs_import,
        "unique_referenced_systems":
            len(ref_systems),
        "internal_referenced_systems":
            len(internal_sys),
        "external_referenced_systems":
            len(external_sys),
        "top_15_referenced_internal_systems":
            sorted(internal_sys.items(), key=lambda x: -x[1])[:15],
        "top_20_referenced_external_systems":
            sorted(external_sys.items(), key=lambda x: -x[1])[:20],
        "unique_imported_valuesets":
            len(ref_vs_urls),
        "missing_imported_valuesets":
            missing_vs,
        "top_10_largest_explicit": [{
            "explicit_concepts": n,
            "file": f,
            "url": u,
        } for n, f, u in largest_explicit[:10]],
    }


def profile_namingsystems(pkg_dir: pathlib.Path, known_cs_urls: set[str]) -> dict[str, Any]:
    total = 0
    status_counts: collections.Counter[str] = collections.Counter()
    kind_counts: collections.Counter[str] = collections.Counter()
    uid_type_counts: collections.Counter[str] = collections.Counter()
    preferred_counts: collections.Counter[str] = collections.Counter()
    oid_owners: dict[str, list[tuple[str, str, str]]] = collections.defaultdict(list)
    uri_owners: dict[str, list[tuple[str, str, str]]] = collections.defaultdict(list)

    total_uids = 0
    cs_kind_matches_pkg = 0
    cs_kind_external = 0

    for path, d in iter_package_resources("NamingSystem", pkg_dir):
        total += 1
        st = d.get("status", "<MISSING>")
        kd = d.get("kind", "<MISSING>")
        ns_id = d.get("id", "")
        status_counts[st] += 1
        kind_counts[kd] += 1

        uris: list[str] = []
        for uid in d.get("uniqueId", []):
            total_uids += 1
            utype = uid.get("type", "<MISSING>")
            uval = uid.get("value", "")
            uid_type_counts[utype] += 1
            preferred_counts[str(uid.get("preferred", "<NONE>"))] += 1
            if utype == "oid":
                oid_owners[uval].append((ns_id, st, kd))
            elif utype == "uri":
                uris.append(uval)
                uri_owners[uval].append((ns_id, st, kd))

        if kd == "codesystem":
            if any(u in known_cs_urls for u in uris):
                cs_kind_matches_pkg += 1
            else:
                cs_kind_external += 1

    dup_oids = {k: v for k, v in oid_owners.items() if len(v) > 1}
    dup_uris = {k: v for k, v in uri_owners.items() if len(v) > 1}
    return {
        "total_namingsystems": total,
        "status": dict(status_counts.most_common()),
        "kind": dict(kind_counts.most_common()),
        "total_unique_ids": total_uids,
        "unique_id_types": dict(uid_type_counts.most_common()),
        "unique_id_preferred": dict(preferred_counts.most_common()),
        "codesystem_kind_in_package": cs_kind_matches_pkg,
        "codesystem_kind_external": cs_kind_external,
        "duplicate_oids_count": len(dup_oids),
        "duplicate_oids_sample": list(dup_oids.items())[:10],
        "duplicate_uris_count": len(dup_uris),
        "duplicate_uris_sample": list(dup_uris.items())[:10],
    }


def profile_bundles(pkg_dir: pathlib.Path) -> dict[str, Any]:
    bundle_rows: list[dict[str, Any]] = []
    total_entries = 0
    activity_counts: collections.Counter[str] = collections.Counter()
    target_prefixes: collections.Counter[str] = collections.Counter()
    reason_counts: collections.Counter[str] = collections.Counter()
    min_date: str | None = None
    max_date: str | None = None

    for path, d in iter_package_resources("Bundle", pkg_dir):
        entries = d.get("entry", [])
        total_entries += len(entries)
        bundle_rows.append({
            "file": path.name,
            "type": d.get("type"),
            "entries": len(entries),
        })
        for entry in entries:
            res = entry.get("resource", {})
            rec = res.get("recorded")
            if rec:
                min_date = rec if min_date is None or rec < min_date else min_date
                max_date = rec if max_date is None or rec > max_date else max_date
            for coding in res.get("activity", {}).get("coding", []):
                activity_counts[coding.get("code", "<NONE>")] += 1
            for target in res.get("target", []):
                ref = target.get("reference", "")
                if ref.startswith("http"):
                    target_prefixes["external/canonical URL"] += 1
                elif "/" in ref:
                    target_prefixes[ref.split("/", 1)[0]] += 1
                else:
                    target_prefixes["other"] += 1
            for rsn in res.get("reason", []):
                if isinstance(rsn, dict):
                    txt = rsn.get("text")
                    if txt:
                        reason_counts[txt[:80]] += 1
                    for c in rsn.get("coding", []):
                        reason_counts[c.get("code", "<NONE>")] += 1

    return {
        "total_bundles": len(bundle_rows),
        "total_provenance_entries": total_entries,
        "recorded_min": min_date,
        "recorded_max": max_date,
        "activities": dict(activity_counts.most_common()),
        "target_types": dict(target_prefixes.most_common()),
        "top_reasons": reason_counts.most_common(10),
        "bundles": bundle_rows,
    }


def profile_lists_and_governance(pkg_dir: pathlib.Path) -> dict[str, Any]:
    lists = []
    for path, d in iter_package_resources("List", pkg_dir):
        item_types: collections.Counter[str] = collections.Counter()
        for e in d.get("entry", []):
            ref = e.get("item", {}).get("reference", "")
            item_types[ref.split("/", 1)[0] if "/" in ref else ref] += 1
        lists.append({
            "file": path.name,
            "id": d.get("id"),
            "title": d.get("title"),
            "status": d.get("status"),
            "mode": d.get("mode"),
            "entries": len(d.get("entry", [])),
            "item_types": dict(item_types.most_common()),
        })

    sds = []
    for path, d in iter_package_resources("StructureDefinition", pkg_dir):
        sds.append({
            "file": path.name,
            "url": d.get("url"),
            "type": d.get("type"),
            "status": d.get("status"),
            "contexts": [c.get("expression") for c in d.get("context", [])],
        })

    ig = load_json(pkg_dir / "ImplementationGuide-hl7.terminology.json")
    ig_res_types = collections.Counter(
        r.get("reference", {}).get("reference", "").split("/", 1)[0]
        for r in ig.get("definition", {}).get("resource", []))

    return {
        "lists": lists,
        "structure_definitions": sds,
        "implementation_guide": {
            "url": ig.get("url"),
            "version": ig.get("version"),
            "status": ig.get("status"),
            "fhirVersion": ig.get("fhirVersion"),
            "resource_count": len(ig.get("definition", {}).get("resource", [])),
            "resource_types": dict(ig_res_types.most_common()),
        },
    }


def run_profile(pkg_dir: pathlib.Path, section: str = "all") -> dict[str, Any]:
    report: dict[str, Any] = {}
    cs = profile_codesystems(pkg_dir)
    known_cs_urls = cs.pop("_cs_urls")
    if section in {"all", "codesystem"}:
        report["codesystems"] = cs
    if section in {"all", "valueset"}:
        report["valuesets"] = profile_valuesets(pkg_dir, known_cs_urls)
    if section in {"all", "namingsystem"}:
        report["namingsystems"] = profile_namingsystems(pkg_dir, known_cs_urls)
    if section in {"all", "bundle"}:
        report["bundles"] = profile_bundles(pkg_dir)
    if section in {"all", "governance"}:
        report["governance"] = profile_lists_and_governance(pkg_dir)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Profile HL7 THO FHIR resources.")
    parser.add_argument("--package-dir", type=pathlib.Path, default=PACKAGE_DIR)
    parser.add_argument(
        "--section",
        choices=["all", "codesystem", "valueset", "namingsystem", "bundle", "governance"],
        default="all",
    )
    args = parser.parse_args()
    report = run_profile(args.package_dir, section=args.section)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
