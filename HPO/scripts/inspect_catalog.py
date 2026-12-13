#!/usr/bin/env python3
"""Inventory all files in HPO/data: sizes, line counts, SHA-256, and top-level structure."""

from __future__ import annotations

import argparse
import collections
import json
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass

from hpo_common import (
    DATA_DIR,
    HP_JSON,
    HP_OBO,
    HP_OWL,
    count_lines,
    format_bytes,
    iri_to_curie,
    load_hp_json,
    parse_obo,
    sha256_file,
)


@dataclass
class FileInventory:
    name: str
    size_bytes: int
    size_human: str
    line_count: int
    sha256: str


def inspect_obo_summary() -> dict[str, object]:
    """Summarize hp.obo header and stanza counts."""
    ont = parse_obo(HP_OBO)
    header_map: dict[str, list[str]] = collections.defaultdict(list)
    for k, v in ont.header:
        header_map[k].append(v)
    return {
        "format_version": header_map.get("format-version", [""])[0],
        "data_version": header_map.get("data-version", [""])[0],
        "ontology": header_map.get("ontology", [""])[0],
        "terms_total": len(ont.terms),
        "terms_obsolete": sum(1 for t in ont.terms.values() if t.is_obsolete),
        "typedefs_total": len(ont.typedefs),
        "subsetdefs": len(header_map.get("subsetdef", [])),
        "synonymtypedefs": len(header_map.get("synonymtypedef", [])),
    }


def inspect_json_summary() -> dict[str, object]:
    """Summarize hp.json OBO Graphs structure."""
    payload = load_hp_json(HP_JSON)
    graphs = payload.get("graphs", [])
    graph = graphs[0] if graphs else {}
    nodes = graph.get("nodes", [])
    edges = graph.get("edges", [])
    node_types = collections.Counter(n.get("type", "UNKNOWN") for n in nodes)
    node_ns = collections.Counter(iri_to_curie(n.get("id", "")).split(":", 1)[0] for n in nodes)
    edge_preds = collections.Counter(iri_to_curie(e.get("pred", "")) for e in edges)
    return {
        "graph_count": len(graphs),
        "graph_id": graph.get("id"),
        "version": graph.get("meta", {}).get("version"),
        "nodes_total": len(nodes),
        "node_types": dict(node_types),
        "node_namespaces": dict(node_ns.most_common()),
        "edges_total": len(edges),
        "edge_predicates": dict(edge_preds.most_common()),
        "logical_definition_axioms": len(graph.get("logicalDefinitionAxioms", [])),
        "property_chain_axioms": len(graph.get("propertyChainAxioms", [])),
    }


def inspect_owl_summary() -> dict[str, object]:
    """Stream-parse hp.owl to count OWL classes, properties, and namespace prefixes."""
    owl_ns = "http://www.w3.org/2002/07/owl#"
    rdf_about = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}about"
    class_tag = f"{{{owl_ns}}}Class"
    obj_prop_tag = f"{{{owl_ns}}}ObjectProperty"
    ann_prop_tag = f"{{{owl_ns}}}AnnotationProperty"
    deprecated_tag = f"{{{owl_ns}}}deprecated"
    version_iri_tag = f"{{{owl_ns}}}versionIRI"
    rdf_resource = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}resource"

    version_iri = None
    classes_by_ns: collections.Counter[str] = collections.Counter()
    deprecated_classes = 0
    obj_props = 0
    ann_props = 0

    for event, elem in ET.iterparse(HP_OWL, events=("end",)):
        tag = elem.tag
        if tag == version_iri_tag and version_iri is None:
            version_iri = elem.attrib.get(rdf_resource)
        elif tag == class_tag:
            about = elem.attrib.get(rdf_about)
            if about:
                curie = iri_to_curie(about)
                ns = curie.split(":", 1)[0] if ":" in curie else "OTHER"
                classes_by_ns[ns] += 1
                for child in elem:
                    if child.tag == deprecated_tag and (child.text or "").lower() == "true":
                        deprecated_classes += 1
                        break
            elem.clear()
        elif tag == obj_prop_tag:
            if elem.attrib.get(rdf_about):
                obj_props += 1
            elem.clear()
        elif tag == ann_prop_tag:
            if elem.attrib.get(rdf_about):
                ann_props += 1
            elem.clear()

    return {
        "version_iri": version_iri,
        "named_classes_total": sum(classes_by_ns.values()),
        "deprecated_classes": deprecated_classes,
        "named_classes_by_namespace": dict(classes_by_ns.most_common()),
        "object_properties": obj_props,
        "annotation_properties": ann_props,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect HPO/data files and structure.")
    parser.add_argument("--json", action="store_true", help="Output JSON report.")
    args = parser.parse_args()

    files = []
    for path in sorted(DATA_DIR.iterdir()):
        if path.is_file():
            size = path.stat().st_size
            files.append(
                FileInventory(
                    name=path.name,
                    size_bytes=size,
                    size_human=format_bytes(size),
                    line_count=count_lines(path),
                    sha256=sha256_file(path),
                ))

    report = {
        "files": [asdict(f) for f in files],
        "hp_obo": inspect_obo_summary(),
        "hp_json": inspect_json_summary(),
        "hp_owl": inspect_owl_summary(),
    }

    if args.json:
        print(json.dumps(report, indent=2))
        return

    print("=== HPO/data File Inventory ===")
    for f in files:
        print(f"  {f.name:<10} {f.size_human:>10} ({f.size_bytes:,} B) | "
              f"{f.line_count:>10,} lines | sha256={f.sha256[:16]}...")
    print("\n=== hp.obo ===")
    print(json.dumps(report["hp_obo"], indent=2))
    print("\n=== hp.json ===")
    print(json.dumps(report["hp_json"], indent=2))
    print("\n=== hp.owl ===")
    print(json.dumps(report["hp_owl"], indent=2))


if __name__ == "__main__":
    main()
