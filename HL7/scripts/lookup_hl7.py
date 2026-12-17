#!/usr/bin/env python3
"""Search and inspect HL7 THO CodeSystems, ValueSets, NamingSystems, and concepts."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
from typing import Any

from hl7_common import (
    PACKAGE_DIR,
    get_concept_properties,
    iter_concepts,
    iter_package_resources,
    load_json,
)


def find_resource(
    pkg_dir: pathlib.Path,
    resource_type: str,
    identifier: str,
) -> tuple[pathlib.Path, dict[str, Any]] | None:
    """Resolve a resource by id, filename, or canonical URL."""
    direct = pkg_dir / f"{resource_type}-{identifier}.json"
    if direct.exists():
        return direct, load_json(direct)

    candidate = pkg_dir / identifier
    if candidate.exists() and candidate.is_file():
        return candidate, load_json(candidate)

    for path, data in iter_package_resources(resource_type, pkg_dir):
        if data.get("id") == identifier or data.get("url") == identifier:
            return path, data
        if resource_type == "NamingSystem":
            for uid in data.get("uniqueId", []):
                if uid.get("value") == identifier:
                    return path, data
    return None


def search_resources(
    pkg_dir: pathlib.Path,
    query: str,
    resource_type: str | None = None,
    status: str | None = None,
    include_concepts: bool = True,
    limit: int = 25,
) -> dict[str, Any]:
    """Search across THO CodeSystem, ValueSet, and NamingSystem metadata and concepts."""
    needle = query.lower()
    resource_matches: list[dict[str, Any]] = []
    concept_matches: list[dict[str, Any]] = []

    prefixes = [resource_type] if resource_type else ["CodeSystem", "ValueSet", "NamingSystem"]
    for rt in prefixes:
        for path, data in iter_package_resources(rt, pkg_dir):
            if status and data.get("status") != status:
                continue

            if len(resource_matches) < limit:
                haystack_parts = [
                    data.get("id", ""),
                    data.get("url", ""),
                    data.get("name", ""),
                    data.get("title", ""),
                    data.get("description", ""),
                ]
                for ident in data.get("identifier", []):
                    haystack_parts.append(ident.get("value", ""))
                for uid in data.get("uniqueId", []):
                    haystack_parts.append(uid.get("value", ""))
                if needle in " ".join(haystack_parts).lower():
                    resource_matches.append({
                        "resourceType": rt,
                        "id": data.get("id"),
                        "url": data.get("url"),
                        "title": data.get("title") or data.get("name"),
                        "status": data.get("status"),
                        "file": path.name,
                    })

            if include_concepts and rt == "CodeSystem" and len(concept_matches) < limit:
                for concept, parent_code, _ in iter_concepts(data.get("concept", [])):
                    c_parts = [
                        concept.get("code", ""),
                        concept.get("display", ""),
                        concept.get("definition", ""),
                    ]
                    for desig in concept.get("designation", []):
                        c_parts.append(desig.get("value", ""))
                    if needle in " ".join(c_parts).lower():
                        props = get_concept_properties(concept)
                        concept_matches.append({
                            "codeSystem": data.get("id"),
                            "code": concept.get("code"),
                            "display": concept.get("display"),
                            "parent": parent_code,
                            "subsumedBy": props.get("subsumedBy", []),
                            "status": props.get("status", []),
                        })
                        if len(concept_matches) >= limit:
                            break

    return {
        "query": query,
        "resource_matches": resource_matches,
        "concept_matches": concept_matches,
    }


def inspect_codesystem(
    pkg_dir: pathlib.Path,
    identifier: str,
    concept_code: str | None = None,
    max_concepts: int = 25,
) -> dict[str, Any]:
    """Inspect a CodeSystem, its referencing ValueSets, and optional concept details."""
    found = find_resource(pkg_dir, "CodeSystem", identifier)
    if not found:
        return {"error": f"CodeSystem not found: {identifier}"}
    path, cs = found
    url = cs.get("url", "")

    concepts_list: list[dict[str, Any]] = []
    children_by_subsumed: dict[str, list[str]] = {}
    concept_by_code: dict[str, tuple[dict[str, Any], str | None, int]] = {}
    total_concepts = 0

    for c, parent_code, depth in iter_concepts(cs.get("concept", [])):
        total_concepts += 1
        code = c.get("code", "")
        concept_by_code[code] = (c, parent_code, depth)
        props = get_concept_properties(c)
        for sup in props.get("subsumedBy", []):
            children_by_subsumed.setdefault(sup, []).append(code)
        if len(concepts_list) < max_concepts:
            concepts_list.append({
                "code": code,
                "display": c.get("display"),
                "depth": depth,
                "parent": parent_code,
                "status": props.get("status"),
                "subsumedBy": props.get("subsumedBy"),
            })

    referencing_vs = []
    for _, vs in iter_package_resources("ValueSet", pkg_dir):
        comp = vs.get("compose", {})
        systems = {
            item.get("system")
            for item in comp.get("include", []) + comp.get("exclude", [])
            if "system" in item
        }
        if url in systems:
            referencing_vs.append(vs.get("id"))

    result: dict[str, Any] = {
        "file": path.name,
        "id": cs.get("id"),
        "url": url,
        "version": cs.get("version"),
        "title": cs.get("title"),
        "status": cs.get("status"),
        "content": cs.get("content"),
        "hierarchyMeaning": cs.get("hierarchyMeaning"),
        "identifiers": cs.get("identifier", []),
        "total_concepts": total_concepts,
        "referencing_valuesets": referencing_vs,
        "concepts_preview": concepts_list,
    }

    if concept_code:
        entry = concept_by_code.get(concept_code)
        if entry is None:
            result["concept_detail"] = {"error": f"Code {concept_code!r} not found"}
        else:
            c, parent_code, depth = entry
            result["concept_detail"] = {
                "concept": c,
                "nested_parent": parent_code,
                "nested_depth": depth,
                "subsumes_via_property": children_by_subsumed.get(concept_code, []),
            }
    return result


def inspect_valueset(pkg_dir: pathlib.Path, identifier: str) -> dict[str, Any]:
    """Inspect a ValueSet and its compose rules."""
    found = find_resource(pkg_dir, "ValueSet", identifier)
    if not found:
        return {"error": f"ValueSet not found: {identifier}"}
    path, vs = found
    return {
        "file": path.name,
        "id": vs.get("id"),
        "url": vs.get("url"),
        "version": vs.get("version"),
        "title": vs.get("title"),
        "status": vs.get("status"),
        "description": vs.get("description"),
        "identifiers": vs.get("identifier", []),
        "compose": vs.get("compose"),
    }


def inspect_namingsystem(pkg_dir: pathlib.Path, identifier: str) -> dict[str, Any]:
    """Inspect a NamingSystem and any matching package CodeSystem."""
    found = find_resource(pkg_dir, "NamingSystem", identifier)
    if not found:
        return {"error": f"NamingSystem not found: {identifier}"}
    path, ns = found
    uris = [u.get("value") for u in ns.get("uniqueId", []) if u.get("type") == "uri"]
    linked_cs = None
    for uri in uris:
        cs_match = find_resource(pkg_dir, "CodeSystem", uri) if uri else None
        if cs_match:
            linked_cs = cs_match[1].get("id")
            break
    return {
        "file": path.name,
        "id": ns.get("id"),
        "url": ns.get("url"),
        "name": ns.get("name"),
        "title": ns.get("title"),
        "status": ns.get("status"),
        "kind": ns.get("kind"),
        "uniqueId": ns.get("uniqueId"),
        "linked_package_codesystem": linked_cs,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Search and inspect HL7 THO resources.")
    parser.add_argument("--package-dir", type=pathlib.Path, default=PACKAGE_DIR)
    sub = parser.add_subparsers(dest="command", required=True)

    p_search = sub.add_parser("search", help="Search resources and concepts by keyword.")
    p_search.add_argument("query")
    p_search.add_argument("--type", choices=["CodeSystem", "ValueSet", "NamingSystem"])
    p_search.add_argument("--status", choices=["active", "draft", "retired"])
    p_search.add_argument("--no-concepts", action="store_true")
    p_search.add_argument("-k", "--limit", type=int, default=20)

    p_cs = sub.add_parser("cs", help="Inspect a CodeSystem by id, filename, or URL.")
    p_cs.add_argument("identifier")
    p_cs.add_argument("--code", help="Inspect a specific concept code within the CodeSystem.")
    p_cs.add_argument("--max-concepts", type=int, default=25)

    p_vs = sub.add_parser("vs", help="Inspect a ValueSet by id, filename, or URL.")
    p_vs.add_argument("identifier")

    p_ns = sub.add_parser("ns", help="Inspect a NamingSystem by id, URL, OID, or URI.")
    p_ns.add_argument("identifier")

    args = parser.parse_args()
    if args.command == "search":
        res = search_resources(
            args.package_dir,
            query=args.query,
            resource_type=args.type,
            status=args.status,
            include_concepts=not args.no_concepts,
            limit=args.limit,
        )
    elif args.command == "cs":
        res = inspect_codesystem(
            args.package_dir,
            identifier=args.identifier,
            concept_code=args.code,
            max_concepts=args.max_concepts,
        )
    elif args.command == "vs":
        res = inspect_valueset(args.package_dir, identifier=args.identifier)
    elif args.command == "ns":
        res = inspect_namingsystem(args.package_dir, identifier=args.identifier)
    else:
        sys.exit(1)

    print(json.dumps(res, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
