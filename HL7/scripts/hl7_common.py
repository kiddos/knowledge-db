"""Shared helpers and path definitions for HL7 THO data exploration scripts."""

from __future__ import annotations

import hashlib
import json
import pathlib
from typing import Any, Iterator

HL7_DIR = pathlib.Path(__file__).resolve().parent.parent
DATA_DIR = HL7_DIR / "data"
PACKAGE_DIR = DATA_DIR / "package"
PACKAGE_TGZ = DATA_DIR / "package.tgz"


def load_json(path: pathlib.Path) -> Any:
    """Load and parse a UTF-8 JSON file."""
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def iter_package_resources(
    prefix: str | None = None,
    package_dir: pathlib.Path = PACKAGE_DIR,
) -> Iterator[tuple[pathlib.Path, dict[str, Any]]]:
    """Yield (path, parsed_json) for top-level FHIR resource JSON files in package/."""
    pattern = f"{prefix}-*.json" if prefix else "*.json"
    for path in sorted(package_dir.glob(pattern)):
        if not path.is_file() or path.name in {"package.json", ".index.json"}:
            continue
        data = load_json(path)
        if isinstance(data, dict) and "resourceType" in data:
            yield path, data


def iter_concepts(
    concepts: list[dict[str, Any]],
    parent_code: str | None = None,
    depth: int = 1,
) -> Iterator[tuple[dict[str, Any], str | None, int]]:
    """Depth-first iterator yielding (concept_dict, parent_code, depth) over nested concepts."""
    for concept in concepts:
        code = concept.get("code")
        yield concept, parent_code, depth
        children = concept.get("concept")
        if children:
            yield from iter_concepts(children, parent_code=code, depth=depth + 1)


def get_concept_properties(concept: dict[str, Any]) -> dict[str, list[Any]]:
    """Collect a concept's property values keyed by property code."""
    props: dict[str, list[Any]] = {}
    for prop in concept.get("property", []):
        code = prop.get("code")
        if not code:
            continue
        val: Any = None
        for key, value in prop.items():
            if key.startswith("value"):
                val = value
                break
        props.setdefault(code, []).append(val)
    return props


def classify_prefix(resource_id_or_stem: str) -> str:
    """Classify a THO resource filename/id into v2, v3, cda, fhir, or other."""
    stem = resource_id_or_stem
    for rt in ("CodeSystem-", "ValueSet-", "NamingSystem-", "List-", "Bundle-"):
        if stem.startswith(rt):
            stem = stem[len(rt):]
            break
    if stem.startswith("v2-"):
        return "v2"
    if stem.startswith("v3-"):
        return "v3"
    if stem.startswith("cda-"):
        return "cda"
    if stem.startswith("fhir-"):
        return "fhir"
    return "other"


def sha256_file(path: pathlib.Path, chunk_size: int = 1024 * 1024) -> str:
    """Compute SHA-256 hex digest of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def format_bytes(num_bytes: int) -> str:
    """Format byte size in human-readable binary units."""
    value = float(num_bytes)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if value < 1024.0 or unit == "GiB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return f"{num_bytes} B"
