"""Shared helpers, constants, and path definitions for SNOMED CT RF2 exploration scripts."""

from __future__ import annotations

import hashlib
import pathlib
from typing import Iterator

SNOMED_DIR = pathlib.Path(__file__).resolve().parent.parent
DATA_DIR = SNOMED_DIR / "data"
DEFAULT_RELEASE_NAME = "SnomedCT_InternationalRF2_PRODUCTION_20230131T120000Z"


def find_release_dir(data_dir: pathlib.Path = DATA_DIR) -> pathlib.Path:
    """Locate the extracted SNOMED CT RF2 release directory under data_dir."""
    default_dir = data_dir / DEFAULT_RELEASE_NAME
    if default_dir.is_dir():
        return default_dir
    candidates = sorted(p for p in data_dir.iterdir() if p.is_dir() and (p / "Snapshot").is_dir())
    if not candidates:
        raise FileNotFoundError(f"No extracted SNOMED CT RF2 directory found in {data_dir}")
    return candidates[0]


def get_release_tables(release_dir: pathlib.Path,
                       edition_type: str = "Snapshot") -> dict[str, pathlib.Path]:
    """Return a logical-name -> file-path mapping for Snapshot or Full RF2 tables."""
    if edition_type not in ("Snapshot", "Full"):
        raise ValueError(f"edition_type must be 'Snapshot' or 'Full', got {edition_type!r}")
    base = release_dir / edition_type
    suffix = f"{edition_type}_INT_20230131.txt"
    en_suffix = f"{edition_type}-en_INT_20230131.txt"

    # Discover dynamically in case release date differs, falling back to standard RF2 prefixes.
    patterns = {
        "concept": ("Terminology", f"sct2_Concept_{edition_type}_"),
        "description": ("Terminology", f"sct2_Description_{edition_type}-"),
        "identifier": ("Terminology", f"sct2_Identifier_{edition_type}_"),
        "relationship": ("Terminology", f"sct2_Relationship_{edition_type}_"),
        "stated_relationship": ("Terminology", f"sct2_StatedRelationship_{edition_type}_"),
        "relationship_concrete_values":
            ("Terminology", f"sct2_RelationshipConcreteValues_{edition_type}_"),
        "text_definition": ("Terminology", f"sct2_TextDefinition_{edition_type}-"),
        "owl_expression": ("Terminology", f"sct2_sRefset_OWLExpression{edition_type}_"),
        "simple_refset": ("Refset/Content", f"der2_Refset_Simple{edition_type}_"),
        "association_refset": ("Refset/Content", f"der2_cRefset_Association{edition_type}_"),
        "attribute_value_refset": ("Refset/Content", f"der2_cRefset_AttributeValue{edition_type}_"),
        "language_refset": ("Refset/Language", f"der2_cRefset_Language{edition_type}-"),
        "simple_map": ("Refset/Map", f"der2_sRefset_SimpleMap{edition_type}_"),
        "extended_map": ("Refset/Map", f"der2_iisssccRefset_ExtendedMap{edition_type}_"),
        "refset_descriptor": ("Refset/Metadata", f"der2_cciRefset_RefsetDescriptor{edition_type}_"),
        "module_dependency": ("Refset/Metadata", f"der2_ssRefset_ModuleDependency{edition_type}_"),
        "description_type": ("Refset/Metadata", f"der2_ciRefset_DescriptionType{edition_type}_"),
        "mrcm_domain": ("Refset/Metadata", f"der2_sssssssRefset_MRCMDomain{edition_type}_"),
        "mrcm_attribute_domain":
            ("Refset/Metadata", f"der2_cissccRefset_MRCMAttributeDomain{edition_type}_"),
        "mrcm_attribute_range":
            ("Refset/Metadata", f"der2_ssccRefset_MRCMAttributeRange{edition_type}_"),
        "mrcm_module_scope": ("Refset/Metadata", f"der2_cRefset_MRCMModuleScope{edition_type}_"),
    }
    tables: dict[str, pathlib.Path] = {}
    for key, (subdir, prefix) in patterns.items():
        folder = base / subdir
        matches = sorted(folder.glob(f"{prefix}*.txt")) if folder.is_dir() else []
        if matches:
            tables[key] = matches[0]
    _ = (suffix, en_suffix)
    return tables


# Well-known SNOMED CT Foundation / Core Metadata SCTIDs
ROOT_CONCEPT_ID = "138875005"
IS_A_TYPE_ID = "116680003"

DESCRIPTION_TYPE_LABELS: dict[str, str] = {
    "900000000000003001": "FSN",
    "900000000000013009": "Synonym",
    "900000000000550004": "Definition",
}

ACCEPTABILITY_LABELS: dict[str, str] = {
    "900000000000548007": "Preferred",
    "900000000000549004": "Acceptable",
}

LANGUAGE_REFSET_LABELS: dict[str, str] = {
    "900000000000508004": "en-GB",
    "900000000000509007": "en-US",
}

DEFINITION_STATUS_LABELS: dict[str, str] = {
    "900000000000073002": "Sufficiently defined",
    "900000000000074008": "Primitive",
}

CASE_SIGNIFICANCE_LABELS: dict[str, str] = {
    "900000000000448009": "Entire term case insensitive (ci)",
    "900000000000020002": "Initial character case insensitive (cI)",
    "900000000000017005": "Entire term case sensitive (CS)",
}

CHARACTERISTIC_TYPE_LABELS: dict[str, str] = {
    "900000000000010007": "Stated relationship",
    "900000000000011006": "Inferred relationship",
    "900000000000227009": "Additional relationship",
}

MODIFIER_LABELS: dict[str, str] = {
    "900000000000451002": "Existential restriction (Some)",
    "900000000000450001": "Universal restriction (All)",
}


def read_rf2_header(path: pathlib.Path) -> list[str]:
    """Return the tab-delimited header columns of an RF2 file."""
    with path.open("r", encoding="utf-8") as fh:
        first = fh.readline()
    return first.rstrip("\r\n").split("\t") if first else []


def iter_rf2_rows(path: pathlib.Path) -> Iterator[dict[str, str]]:
    """Yield rows from a UTF-8 tab-delimited RF2 file (no CSV quoting)."""
    with path.open("r", encoding="utf-8") as fh:
        header_line = fh.readline()
        if not header_line:
            return
        header = header_line.rstrip("\r\n").split("\t")
        for line in fh:
            parts = line.rstrip("\r\n").split("\t")
            yield dict(zip(header, parts))


def iter_rf2_tuples(path: pathlib.Path) -> Iterator[tuple[list[str], list[str]]]:
    """Yield (header, row_values) pairs quickly without allocating a dict per row."""
    with path.open("r", encoding="utf-8") as fh:
        header_line = fh.readline()
        if not header_line:
            return
        header = header_line.rstrip("\r\n").split("\t")
        for line in fh:
            yield header, line.rstrip("\r\n").split("\t")


def count_rf2_rows(path: pathlib.Path) -> tuple[list[str], int]:
    """Return (header, data_row_count) for a tab-delimited RF2 file."""
    with path.open("r", encoding="utf-8") as fh:
        header_line = fh.readline()
        if not header_line:
            return [], 0
        header = header_line.rstrip("\r\n").split("\t")
        row_count = sum(1 for _ in fh)
    return header, row_count


def load_concept_labels(
    tables: dict[str, pathlib.Path],
    target_ids: set[str] | None = None,
    active_only: bool = True,
) -> dict[str, str]:
    """Load conceptId -> FSN (or fallback term) from Snapshot description table."""
    desc_path = tables["description"]
    labels: dict[str, str] = {}
    fsn_type = "900000000000003001"
    with desc_path.open("r", encoding="utf-8") as fh:
        fh.readline()
        for line in fh:
            parts = line.rstrip("\r\n").split("\t")
            # id, effectiveTime, active, moduleId, conceptId, languageCode, typeId, term, caseSignificanceId
            active = parts[2]
            if active_only and active != "1":
                continue
            cid = parts[4]
            if target_ids is not None and cid not in target_ids:
                continue
            type_id = parts[6]
            term = parts[7]
            if type_id == fsn_type:
                labels[cid] = term
            elif cid not in labels:
                labels[cid] = term
    return labels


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
