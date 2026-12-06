"""Shared helpers and path definitions for LOINC data exploration scripts."""

from __future__ import annotations

import csv
import hashlib
import pathlib
from typing import Iterator

LOINC_DIR = pathlib.Path(__file__).resolve().parent.parent
DATA_DIR = LOINC_DIR / "data"

KEY_TABLES: dict[str, pathlib.Path] = {
    "loinc":
        DATA_DIR / "LoincTable" / "Loinc.csv",
    "loinc_core":
        DATA_DIR / "LoincTableCore" / "LoincTableCore.csv",
    "map_to":
        DATA_DIR / "LoincTable" / "MapTo.csv",
    "source_organization":
        DATA_DIR / "LoincTable" / "SourceOrganization.csv",
    "part":
        DATA_DIR / "AccessoryFiles" / "PartFile" / "Part.csv",
    "part_link_primary":
        DATA_DIR / "AccessoryFiles" / "PartFile" / "LoincPartLink_Primary.csv",
    "part_link_supplementary":
        DATA_DIR / "AccessoryFiles" / "PartFile" / "LoincPartLink_Supplementary.csv",
    "part_related_code":
        DATA_DIR / "AccessoryFiles" / "PartFile" / "PartRelatedCodeMapping.csv",
    "answer_list":
        DATA_DIR / "AccessoryFiles" / "AnswerFile" / "AnswerList.csv",
    "answer_list_link":
        DATA_DIR / "AccessoryFiles" / "AnswerFile" / "LoincAnswerListLink.csv",
    "panels_and_forms":
        DATA_DIR / "AccessoryFiles" / "PanelsAndForms" / "PanelsAndForms.csv",
    "parent_group":
        DATA_DIR / "AccessoryFiles" / "GroupFile" / "ParentGroup.csv",
    "parent_group_attr":
        DATA_DIR / "AccessoryFiles" / "GroupFile" / "ParentGroupAttributes.csv",
    "group":
        DATA_DIR / "AccessoryFiles" / "GroupFile" / "Group.csv",
    "group_attr":
        DATA_DIR / "AccessoryFiles" / "GroupFile" / "GroupAttributes.csv",
    "group_terms":
        DATA_DIR / "AccessoryFiles" / "GroupFile" / "GroupLoincTerms.csv",
    "component_hierarchy":
        DATA_DIR / "AccessoryFiles" / "ComponentHierarchyBySystem" /
        "ComponentHierarchyBySystem.csv",
    "consumer_name":
        DATA_DIR / "AccessoryFiles" / "ConsumerName" / "ConsumerName.csv",
    "document_ontology":
        DATA_DIR / "AccessoryFiles" / "DocumentOntology" / "DocumentOntology.csv",
    "imaging_documents":
        DATA_DIR / "AccessoryFiles" / "ImagingDocuments" / "ImagingDocumentCodes.csv",
    "radiology_playbook":
        DATA_DIR / "AccessoryFiles" / "LoincRsnaRadiologyPlaybook" /
        "LoincRsnaRadiologyPlaybook.csv",
    "ieee_device_mapping":
        DATA_DIR / "AccessoryFiles" / "LoincIeeeMedicalDeviceCodeMappingTable" /
        "LoincIeeeMedicalDeviceCodeMappingTable.csv",
    "universal_lab_orders":
        DATA_DIR / "AccessoryFiles" / "LoincUniversalLabOrdersValueSet" /
        "LoincUniversalLabOrdersValueSet.csv",
    "updates":
        DATA_DIR / "AccessoryFiles" / "Updates" / "Updates.csv",
    "updates_additional":
        DATA_DIR / "AccessoryFiles" / "Updates" / "UpdatesAdditionalFields.csv",
    "loinc_change_snapshot":
        DATA_DIR / "AccessoryFiles" / "ChangeSnapshot" / "LoincChangeSnapshot.csv",
    "part_change_snapshot":
        DATA_DIR / "AccessoryFiles" / "ChangeSnapshot" / "PartChangeSnapshot.csv",
    "names_history":
        DATA_DIR / "AccessoryFiles" / "LoincNamesEffectiveDateHistory" /
        "LoincNamesEffectiveDateHistory.csv",
    "linguistic_variants":
        DATA_DIR / "AccessoryFiles" / "LinguisticVariants" / "LinguisticVariants.csv",
}


def iter_csv_rows(path: pathlib.Path) -> Iterator[dict[str, str]]:
    """Yield rows from a UTF-8 (with optional BOM) CSV file as dictionaries."""
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        yield from reader


def read_csv_header(path: pathlib.Path) -> list[str]:
    """Return the header column names of a CSV file."""
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        return next(reader, [])


def count_csv_rows(path: pathlib.Path) -> tuple[list[str], int]:
    """Return (header, data_row_count) for a CSV file using proper CSV parsing."""
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        header = next(reader, [])
        row_count = sum(1 for _ in reader)
    return header, row_count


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
