#!/usr/bin/env python3
"""Shared paths, formatting helpers, and parsers for HPO data exploration scripts."""

from __future__ import annotations

import hashlib
import json
import pathlib
import re
from dataclasses import dataclass, field
from typing import Any

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
HPO_DIR = REPO_ROOT / "HPO"
DATA_DIR = HPO_DIR / "data"

HP_OBO = DATA_DIR / "hp.obo"
HP_JSON = DATA_DIR / "hp.json"
HP_OWL = DATA_DIR / "hp.owl"

SNOMED_SQLITE = REPO_ROOT / "SNOMED-CT" / "db" / "snomed_20261201.sqlite"
ICD10CM_SQLITE = REPO_ROOT / "ICD10-CM" / "db" / "icd10cm_2027.sqlite"


def format_bytes(size: int) -> str:
    """Format byte count into a human-readable IEC string."""
    value = float(size)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024.0 or unit == "TiB":
            return f"{value:.2f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return f"{size} B"


def sha256_file(path: pathlib.Path, chunk_size: int = 1 << 20) -> str:
    """Compute SHA-256 hex digest for a file."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def count_lines(path: pathlib.Path) -> int:
    """Count newline-delimited lines in a text file."""
    count = 0
    with path.open("rb") as handle:
        while chunk := handle.read(1 << 20):
            count += chunk.count(b"\n")
    return count


def iri_to_curie(iri: str) -> str:
    """Convert an OBO PURL IRI like http://purl.obolibrary.org/obo/HP_0000001 to HP:0000001."""
    prefix = "http://purl.obolibrary.org/obo/"
    if iri.startswith(prefix):
        tail = iri[len(prefix):]
        if "_" in tail:
            ns, local = tail.split("_", 1)
            return f"{ns}:{local}"
        return tail
    return iri


_OBO_QUOTED_RE = re.compile(r'^"((?:[^"\\]|\\.)*)"\s*(.*)$')
_OBO_SYNONYM_RE = re.compile(r'^"((?:[^"\\]|\\.)*)"\s+(EXACT|BROAD|NARROW|RELATED)\s*(.*)$')


def _unescape_obo(text: str) -> str:
    return text.replace('\\"', '"').replace("\\n", "\n").replace("\\\\", "\\")


@dataclass
class OboTerm:
    """Parsed OBO [Term] or [Typedef] stanza."""

    stanza_type: str
    id: str = ""
    name: str = ""
    definition: str | None = None
    def_xrefs: list[str] = field(default_factory=list)
    comment: str | None = None
    is_obsolete: bool = False
    alt_ids: list[str] = field(default_factory=list)
    is_a: list[str] = field(default_factory=list)
    relationships: list[tuple[str, str]] = field(default_factory=list)
    synonyms: list[tuple[str, str, str | None]] = field(default_factory=list)
    xrefs: list[str] = field(default_factory=list)
    subsets: list[str] = field(default_factory=list)
    replaced_by: list[str] = field(default_factory=list)
    consider: list[str] = field(default_factory=list)
    property_values: list[str] = field(default_factory=list)
    other_tags: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class OboOntology:
    """Parsed OBO file header and stanzas."""

    header: list[tuple[str, str]]
    terms: dict[str, OboTerm]
    typedefs: dict[str, OboTerm]


def _strip_obo_comment(val: str) -> str:
    """Strip trailing ' ! comment' outside quotes in OBO tag values."""
    in_quotes = False
    escaped = False
    for idx, ch in enumerate(val):
        if escaped:
            escaped = False
            continue
        if ch == "\\":
            escaped = True
            continue
        if ch == '"':
            in_quotes = not in_quotes
        elif not in_quotes and ch == "!" and idx > 0 and val[idx - 1] == " ":
            return val[:idx].rstrip()
    return val.strip()


def _parse_synonym(val: str) -> tuple[str, str, str | None]:
    match = _OBO_SYNONYM_RE.match(val)
    if not match:
        return (val, "UNKNOWN", None)
    text = _unescape_obo(match.group(1))
    scope = match.group(2)
    rest = match.group(3).strip()
    # Optional synonymtypedef before [...]
    syn_type: str | None = None
    if rest and not rest.startswith("["):
        syn_type = rest.split("[", 1)[0].strip() or None
    return (text, scope, syn_type)


def _parse_def(val: str) -> tuple[str, list[str]]:
    match = _OBO_QUOTED_RE.match(val)
    if not match:
        return (val, [])
    text = _unescape_obo(match.group(1))
    rest = match.group(2).strip()
    xrefs: list[str] = []
    if rest.startswith("[") and "]" in rest:
        bracket_content = rest[1:rest.index("]")]
        if bracket_content.strip():
            xrefs = [item.strip() for item in bracket_content.split(",") if item.strip()]
    return (text, xrefs)


def parse_obo(path: pathlib.Path = HP_OBO) -> OboOntology:
    """Parse an OBO 1.2/1.4 file into header, terms, and typedefs."""
    header: list[tuple[str, str]] = []
    terms: dict[str, OboTerm] = {}
    typedefs: dict[str, OboTerm] = {}

    current: OboTerm | None = None

    def _flush() -> None:
        nonlocal current
        if current is None or not current.id:
            current = None
            return
        if current.stanza_type == "Term":
            terms[current.id] = current
        elif current.stanza_type == "Typedef":
            typedefs[current.id] = current
        current = None

    with path.open("r", encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.rstrip("\r\n")
            if not line:
                continue
            if line.startswith("[") and line.endswith("]"):
                _flush()
                current = OboTerm(stanza_type=line[1:-1])
                continue
            if ":" not in line:
                continue
            tag, raw_val = line.split(":", 1)
            tag = tag.strip()
            val = raw_val.lstrip()
            if current is None:
                header.append((tag, val))
                continue

            clean_val = _strip_obo_comment(val)
            if tag == "id":
                current.id = clean_val
            elif tag == "name":
                current.name = clean_val
            elif tag == "def":
                current.definition, current.def_xrefs = _parse_def(clean_val)
            elif tag == "comment":
                current.comment = clean_val
            elif tag == "is_obsolete":
                current.is_obsolete = clean_val.lower() == "true"
            elif tag == "alt_id":
                current.alt_ids.append(clean_val)
            elif tag == "is_a":
                current.is_a.append(clean_val.split()[0])
            elif tag == "relationship":
                parts = clean_val.split()
                if len(parts) >= 2:
                    current.relationships.append((parts[0], parts[1]))
            elif tag == "synonym":
                current.synonyms.append(_parse_synonym(clean_val))
            elif tag == "xref":
                current.xrefs.append(clean_val.split()[0])
            elif tag == "subset":
                current.subsets.append(clean_val)
            elif tag == "replaced_by":
                current.replaced_by.append(clean_val)
            elif tag == "consider":
                current.consider.append(clean_val)
            elif tag == "property_value":
                current.property_values.append(clean_val)
            else:
                current.other_tags.append((tag, clean_val))

    _flush()
    return OboOntology(header=header, terms=terms, typedefs=typedefs)


def load_hp_json(path: pathlib.Path = HP_JSON) -> dict[str, Any]:
    """Load OBO Graphs JSON (hp.json) and return the primary graph dict."""
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    return payload
