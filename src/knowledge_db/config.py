"""Configuration paths, model identifiers, and retrieval defaults."""

from __future__ import annotations

import json
import os
import pathlib
import re
from typing import Any

ROOT_DIR = pathlib.Path(__file__).resolve().parent.parent.parent

SNOMED_DATA_DIR = ROOT_DIR / "SNOMED-CT" / "data"
SNOMED_DB_DIR = ROOT_DIR / "SNOMED-CT" / "db"
SNOMED_SQLITE_PATH = SNOMED_DB_DIR / "snomed_20261201.sqlite"
SNOMED_USEARCH_PATH = SNOMED_DB_DIR / "snomed_20261201.usearch"
SNOMED_VECTORS_PATH = SNOMED_DB_DIR / "snomed_20261201.vectors.f16.npy"
SNOMED_IDS_PATH = SNOMED_DB_DIR / "snomed_20261201.ids.npy"

LOINC_DATA_DIR = ROOT_DIR / "LOINC" / "data"
LOINC_DB_DIR = ROOT_DIR / "LOINC" / "db"
LOINC_SQLITE_PATH = LOINC_DB_DIR / "loinc_2.83.sqlite"
LOINC_USEARCH_PATH = LOINC_DB_DIR / "loinc_2.83.usearch"
LOINC_VECTORS_PATH = LOINC_DB_DIR / "loinc_2.83.vectors.f16.npy"
LOINC_IDS_PATH = LOINC_DB_DIR / "loinc_2.83.ids.json"

ICD10CM_DATA_DIR = ROOT_DIR / "ICD10-CM" / "data"
ICD10CM_DB_DIR = ROOT_DIR / "ICD10-CM" / "db"
ICD10CM_SQLITE_PATH = ICD10CM_DB_DIR / "icd10cm_2027.sqlite"
ICD10CM_USEARCH_PATH = ICD10CM_DB_DIR / "icd10cm_2027.usearch"
ICD10CM_VECTORS_PATH = ICD10CM_DB_DIR / "icd10cm_2027.vectors.f16.npy"

ICD10PCS_DATA_DIR = ROOT_DIR / "ICD10-PCS" / "data"
ICD10PCS_DB_DIR = ROOT_DIR / "ICD10-PCS" / "db"
ICD10PCS_SQLITE_PATH = ICD10PCS_DB_DIR / "icd10pcs_2027.sqlite"
ICD10PCS_USEARCH_PATH = ICD10PCS_DB_DIR / "icd10pcs_2027.usearch"
ICD10PCS_VECTORS_PATH = ICD10PCS_DB_DIR / "icd10pcs_2027.vectors.f16.npy"

RXNORM_DATA_DIR = ROOT_DIR / "RxNORM" / "data"
RXNORM_DB_DIR = ROOT_DIR / "RxNORM" / "db"
RXNORM_SQLITE_PATH = RXNORM_DB_DIR / "rxnorm_20261207.sqlite"
RXNORM_USEARCH_PATH = RXNORM_DB_DIR / "rxnorm_20261207.usearch"
RXNORM_VECTORS_PATH = RXNORM_DB_DIR / "rxnorm_20261207.vectors.f16.npy"

UCUM_DATA_DIR = ROOT_DIR / "UCUM" / "data"
UCUM_DB_DIR = ROOT_DIR / "UCUM" / "db"
UCUM_SQLITE_PATH = UCUM_DB_DIR / "ucum_2.3.sqlite"
UCUM_USEARCH_PATH = UCUM_DB_DIR / "ucum_2.3.usearch"
UCUM_VECTORS_PATH = UCUM_DB_DIR / "ucum_2.3.vectors.f16.npy"

ICD11_DATA_DIR = ROOT_DIR / "ICD11" / "data"
ICD11_DB_DIR = ROOT_DIR / "ICD11" / "db"
ICD11_SQLITE_PATH = ICD11_DB_DIR / "icd11_20261212.sqlite"
ICD11_USEARCH_PATH = ICD11_DB_DIR / "icd11_20261212.usearch"
ICD11_VECTORS_PATH = ICD11_DB_DIR / "icd11_20261212.vectors.f16.npy"

HPO_DATA_DIR = ROOT_DIR / "HPO" / "data"
HPO_DB_DIR = ROOT_DIR / "HPO" / "db"
HPO_SQLITE_PATH = HPO_DB_DIR / "hpo_20261209.sqlite"
HPO_USEARCH_PATH = HPO_DB_DIR / "hpo_20261209.usearch"
HPO_VECTORS_PATH = HPO_DB_DIR / "hpo_20261209.vectors.f16.npy"

HL7_DATA_DIR = ROOT_DIR / "HL7" / "data"
HL7_DB_DIR = ROOT_DIR / "HL7" / "db"
HL7_SQLITE_PATH = HL7_DB_DIR / "hl7_7.5.0.sqlite"
HL7_USEARCH_PATH = HL7_DB_DIR / "hl7_7.5.0.usearch"
HL7_VECTORS_PATH = HL7_DB_DIR / "hl7_7.5.0.vectors.f16.npy"

MODELS_DIR = pathlib.Path(os.environ.get("KNOWLEDGE_DB_MODELS_DIR", str(ROOT_DIR / "models")))

DEFAULT_EMBED_MODEL_ID = "Alibaba-NLP/gte-multilingual-base"
EMBED_MODEL_ID = os.environ.get("KNOWLEDGE_DB_EMBED_MODEL", DEFAULT_EMBED_MODEL_ID)
ONNX_EMBED_MODEL_ID = os.environ.get("KNOWLEDGE_DB_ONNX_EMBED_MODEL",
                                     "onnx-community/gte-multilingual-base")
ONNX_EMBED_FILE = os.environ.get("KNOWLEDGE_DB_ONNX_EMBED_FILE", "onnx/model.onnx")
DEFAULT_RERANK_MODEL_ID = "Qwen/Qwen3-Reranker-0.6B"
RERANK_MODEL_ID = os.environ.get("KNOWLEDGE_DB_RERANK_MODEL", DEFAULT_RERANK_MODEL_ID)
ONNX_RERANK_FILE = os.environ.get("KNOWLEDGE_DB_ONNX_RERANK_FILE", "")


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return int(raw)


EMBED_DIM = 768
DEFAULT_TOP_K = 10
MAX_TOP_K = 100
DEFAULT_RERANK = False
DEFAULT_RERANK_CANDIDATES = 40
RRF_K = 60

# SQLite slow-disk IO tuning (runtime read-only + build-time layout)
SQLITE_IMMUTABLE = _env_bool("KNOWLEDGE_DB_SQLITE_IMMUTABLE", True)
SQLITE_MMAP_MB = max(0, _env_int("KNOWLEDGE_DB_SQLITE_MMAP_MB", 1024))
SQLITE_CACHE_KB = max(0, _env_int("KNOWLEDGE_DB_SQLITE_CACHE_KB", 16384))
SQLITE_BUILD_PAGE_SIZE = _env_int("KNOWLEDGE_DB_SQLITE_PAGE_SIZE", 8192)

SNOMED_QUERY_INSTRUCTION = (
    "Given a clinical term, symptom, diagnosis, procedure, anatomy, or substance query "
    "(in English or Traditional Chinese), retrieve the matching SNOMED CT concept.")
LOINC_QUERY_INSTRUCTION = (
    "Given a laboratory test, clinical observation, panel, or measurement query "
    "(in English or Traditional Chinese), retrieve the matching LOINC term.")
SNOMED_RERANK_INSTRUCTION = (
    "Determine whether the SNOMED CT concept accurately represents the clinical meaning "
    "of the user query (supporting English and Traditional Chinese).")
LOINC_RERANK_INSTRUCTION = (
    "Determine whether the LOINC term accurately matches the clinical laboratory test, "
    "measurement, specimen, property, or panel requested in the query "
    "(supporting English and Traditional Chinese).")
ICD10CM_QUERY_INSTRUCTION = (
    "Given a diagnosis, symptom, injury, neoplasm, poisoning, or clinical condition query "
    "(in English or Traditional Chinese), retrieve the matching ICD-10-CM code.")
ICD10CM_RERANK_INSTRUCTION = (
    "Determine whether the ICD-10-CM diagnosis code and description accurately represent "
    "the clinical condition, injury, poisoning, or reason for encounter in the user query "
    "(supporting English and Traditional Chinese).")
ICD10PCS_QUERY_INSTRUCTION = (
    "Given an inpatient surgical or medical procedure, body system, root operation, approach, "
    "device, imaging, or therapy query (in English or Traditional Chinese), retrieve the "
    "matching ICD-10-PCS code or table header.")
ICD10PCS_RERANK_INSTRUCTION = (
    "Determine whether the ICD-10-PCS procedure code and description accurately represent "
    "the inpatient procedure, body part, approach, device, or clinical intervention in the "
    "user query (supporting English and Traditional Chinese).")
RXNORM_QUERY_INSTRUCTION = (
    "Given a medication, active ingredient, brand name, clinical drug, dose form, "
    "or NDC query (in English or Traditional Chinese), retrieve the matching RxNorm concept.")
RXNORM_RERANK_INSTRUCTION = (
    "Determine whether the RxNorm drug, ingredient, brand name, or dose form concept "
    "accurately matches the medication query (supporting English and Traditional Chinese).")
UCUM_QUERY_INSTRUCTION = (
    "Given a unit of measure, prefix, physical property, or clinical laboratory unit expression "
    "query (in English or Traditional Chinese), retrieve the matching UCUM unit or expression.")
UCUM_RERANK_INSTRUCTION = (
    "Determine whether the UCUM unit, prefix, or clinical unit expression accurately represents "
    "the unit of measure or physical property requested in the query "
    "(supporting English and Traditional Chinese).")
ICD11_QUERY_INSTRUCTION = (
    "Given a disease, syndrome, symptom, injury, traditional medicine condition, functioning "
    "assessment, or extension code query (in English or Traditional Chinese), retrieve the "
    "matching ICD-11 MMS entity.")
ICD11_RERANK_INSTRUCTION = (
    "Determine whether the ICD-11 MMS category, definition, inclusion terms, and index terms "
    "accurately represent the clinical condition or extension concept in the user query "
    "(supporting English and Traditional Chinese).")
HPO_QUERY_INSTRUCTION = (
    "Given a human phenotype, clinical feature, congenital anomaly, mode of inheritance, "
    "or clinical modifier query (in English or Traditional Chinese), retrieve the matching "
    "Human Phenotype Ontology (HPO) term.")
HPO_RERANK_INSTRUCTION = (
    "Determine whether the HPO term, synonyms, and clinical definition accurately represent "
    "the phenotypic abnormality, inheritance mode, or clinical feature in the user query "
    "(supporting English and Traditional Chinese).")
HL7_QUERY_INSTRUCTION = (
    "Given an HL7 FHIR terminology, CodeSystem, ValueSet, v2 table, v3 act/role code, "
    "or clinical interoperability concept query (in English or Traditional Chinese), retrieve "
    "the matching HL7 CodeSystem, ValueSet, or coded concept.")
HL7_RERANK_INSTRUCTION = (
    "Determine whether the HL7 CodeSystem, ValueSet, or coded concept accurately matches "
    "the interoperability terminology, table, value set, or coded meaning requested in the "
    "user query (supporting English and Traditional Chinese).")

_TERMINOLOGY_DB_DEFAULTS: dict[str, tuple[str, pathlib.Path]] = {
    "snomed": ("snomed_20261201", SNOMED_DB_DIR),
    "loinc": ("loinc_2.83", LOINC_DB_DIR),
    "icd10cm": ("icd10cm_2027", ICD10CM_DB_DIR),
    "icd10pcs": ("icd10pcs_2027", ICD10PCS_DB_DIR),
    "rxnorm": ("rxnorm_20261207", RXNORM_DB_DIR),
    "ucum": ("ucum_2.3", UCUM_DB_DIR),
    "icd11": ("icd11_20261212", ICD11_DB_DIR),
    "hpo": ("hpo_20261209", HPO_DB_DIR),
    "hl7": ("hl7_7.5.0", HL7_DB_DIR),
}


def embed_model_slug(model_id: str) -> str:
    """Convert an embedding model identifier into a filesystem-safe slug."""
    cleaned = model_id.strip().replace("/", "__").replace("\\", "__")
    return re.sub(r"[^A-Za-z0-9._-]+", "_", cleaned).strip("_") or "default"


def vector_meta_path(usearch_path: pathlib.Path) -> pathlib.Path:
    """Return the metadata JSON path paired with a USearch index file."""
    return usearch_path.with_suffix(".meta.json")


def resolve_vector_paths(
    terminology: str,
    model_id: str | None = None,
    db_dir: pathlib.Path | None = None,
    for_build: bool = False,
) -> tuple[pathlib.Path, pathlib.Path]:
    """Resolve (usearch_path, vectors_path) for a terminology and embedding model."""
    key = terminology.lower()
    if key not in _TERMINOLOGY_DB_DEFAULTS:
        raise ValueError(f"Unsupported terminology: {terminology!r}")
    prefix, default_dir = _TERMINOLOGY_DB_DEFAULTS[key]
    base_dir = db_dir if db_dir is not None else default_dir
    eff_model = model_id or EMBED_MODEL_ID
    slug = embed_model_slug(eff_model)

    model_usearch = base_dir / f"{prefix}.{slug}.usearch"
    model_vectors = base_dir / f"{prefix}.{slug}.vectors.f16.npy"
    if for_build:
        return model_usearch, model_vectors

    if model_usearch.exists() and model_vectors.exists():
        return model_usearch, model_vectors

    legacy_usearch = base_dir / f"{prefix}.usearch"
    legacy_vectors = base_dir / f"{prefix}.vectors.f16.npy"
    if eff_model == DEFAULT_EMBED_MODEL_ID and legacy_usearch.exists() and legacy_vectors.exists():
        return legacy_usearch, legacy_vectors

    return model_usearch, model_vectors


def discover_vector_dbs(
    terminology: str,
    db_dir: pathlib.Path | None = None,
) -> list[dict[str, Any]]:
    """Discover all built USearch vector databases available for a terminology."""
    key = terminology.lower()
    if key not in _TERMINOLOGY_DB_DEFAULTS:
        raise ValueError(f"Unsupported terminology: {terminology!r}")
    prefix, default_dir = _TERMINOLOGY_DB_DEFAULTS[key]
    base_dir = db_dir if db_dir is not None else default_dir
    if not base_dir.exists():
        return []

    by_model: dict[str, dict[str, Any]] = {}
    for usearch_path in sorted(base_dir.glob(f"{prefix}*.usearch")):
        vectors_path = usearch_path.with_suffix(".vectors.f16.npy")
        if not vectors_path.exists():
            continue

        is_legacy = usearch_path.name == f"{prefix}.usearch"
        if is_legacy:
            model_id = DEFAULT_EMBED_MODEL_ID
            meta: dict[str, Any] = {}
        elif usearch_path.name.startswith(f"{prefix}.") and usearch_path.name.endswith(".usearch"):
            slug = usearch_path.name[len(prefix) + 1:-len(".usearch")]
            meta_path = vector_meta_path(usearch_path)
            meta = {}
            if meta_path.exists():
                try:
                    meta = json.loads(meta_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    meta = {}
            model_id = str(meta.get("model_id") or slug.replace("__", "/"))
        else:
            continue

        entry: dict[str, Any] = {
            "model_id": model_id,
            "usearch_path": str(usearch_path),
            "vectors_path": str(vectors_path),
            "ndim": meta.get("ndim"),
            "count": meta.get("count"),
            "legacy": is_legacy,
        }
        # Prefer model-specific suffixed DB over legacy unsuffixed DB for the same model_id.
        if model_id not in by_model or (by_model[model_id]["legacy"] and not is_legacy):
            by_model[model_id] = entry

    return list(by_model.values())
