"""Configuration paths, model identifiers, and retrieval defaults."""

from __future__ import annotations

import os
import pathlib

ROOT_DIR = pathlib.Path(__file__).resolve().parent.parent.parent

SNOMED_DATA_DIR = ROOT_DIR / "SNOMED-CT" / "data"
SNOMED_DB_DIR = ROOT_DIR / "SNOMED-CT" / "db"
SNOMED_SQLITE_PATH = SNOMED_DB_DIR / "snomed_20230131.sqlite"
SNOMED_USEARCH_PATH = SNOMED_DB_DIR / "snomed_20230131.usearch"
SNOMED_VECTORS_PATH = SNOMED_DB_DIR / "snomed_20230131.vectors.f16.npy"
SNOMED_IDS_PATH = SNOMED_DB_DIR / "snomed_20230131.ids.npy"

LOINC_DATA_DIR = ROOT_DIR / "LOINC" / "data"
LOINC_DB_DIR = ROOT_DIR / "LOINC" / "db"
LOINC_SQLITE_PATH = LOINC_DB_DIR / "loinc_2.83.sqlite"
LOINC_USEARCH_PATH = LOINC_DB_DIR / "loinc_2.83.usearch"
LOINC_VECTORS_PATH = LOINC_DB_DIR / "loinc_2.83.vectors.f16.npy"
LOINC_IDS_PATH = LOINC_DB_DIR / "loinc_2.83.ids.json"

MODELS_DIR = pathlib.Path(os.environ.get("KNOWLEDGE_DB_MODELS_DIR", str(ROOT_DIR / "models")))

EMBED_MODEL_ID = os.environ.get("KNOWLEDGE_DB_EMBED_MODEL", "Alibaba-NLP/gte-multilingual-base")
ONNX_EMBED_MODEL_ID = os.environ.get("KNOWLEDGE_DB_ONNX_EMBED_MODEL",
                                     "onnx-community/gte-multilingual-base")
ONNX_EMBED_FILE = os.environ.get("KNOWLEDGE_DB_ONNX_EMBED_FILE", "onnx/model.onnx")
RERANK_MODEL_ID = os.environ.get("KNOWLEDGE_DB_RERANK_MODEL", "Qwen/Qwen3-Reranker-0.6B")

EMBED_DIM = 768
DEFAULT_TOP_K = 10
MAX_TOP_K = 100
DEFAULT_RERANK = False
DEFAULT_RERANK_CANDIDATES = 40
RRF_K = 60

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
