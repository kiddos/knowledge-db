"""FastAPI REST service for bilingual SNOMED-CT, LOINC, and ICD-10-CM knowledge databases."""

from __future__ import annotations

from contextlib import asynccontextmanager
import os
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from knowledge_db.client import KnowledgeDBClient
from knowledge_db.embeddings import configure_hf_ssl_verification
from knowledge_db.config import (
    DEFAULT_RERANK,
    DEFAULT_RERANK_CANDIDATES,
    DEFAULT_TOP_K,
    EMBED_MODEL_ID,
    MAX_TOP_K,
    RERANK_MODEL_ID,
)


class SnomedQueryRequest(BaseModel):
    text: str = Field(..., min_length=1, description="English or Traditional Chinese query text")
    k: int = Field(DEFAULT_TOP_K, ge=1, le=MAX_TOP_K, description="Number of top codes to return")
    semantic_tag: str | None = Field(
        None, description="Optional SNOMED semantic tag filter, e.g. 'disorder', 'procedure'")
    top_hierarchy: str | None = Field(
        None, description="Optional top-level SNOMED hierarchy branch, e.g. 'Clinical finding'")
    has_icd10: bool | None = Field(
        None, description="Optional filter requiring or excluding ICD-10 mapped concepts")
    rerank: bool = Field(
        DEFAULT_RERANK,
        description="Whether to apply optional second-stage cross-encoder reranking",
    )
    rerank_candidates: int = Field(DEFAULT_RERANK_CANDIDATES,
                                   ge=1,
                                   le=120,
                                   description="Candidate pool size for reranker")
    embed_model: str | None = Field(
        None,
        description="Optional embedding model ID selecting a specific built USearch DB",
    )


class LoincQueryRequest(BaseModel):
    text: str = Field(..., min_length=1, description="English or Traditional Chinese query text")
    k: int = Field(DEFAULT_TOP_K, ge=1, le=MAX_TOP_K, description="Number of top codes to return")
    statuses: list[str] | None = Field(
        None,
        description="LOINC statuses to include (defaults to ['ACTIVE']; pass [] for all statuses)",
    )
    classtype: str | None = Field(
        None, description="LOINC ClassType ('1'=Lab, '2'=Clinical, '3'=Claims, '4'=Surveys)")
    loinc_class: str | None = Field(None,
                                    description="LOINC CLASS filter, e.g. 'CHEM', 'MICRO', 'RAD'")
    scale_typ: str | None = Field(
        None, description="LOINC SCALE_TYP filter, e.g. 'Qn', 'Ord', 'Doc', 'Nom'")
    system: str | None = Field(None,
                               description="LOINC SYSTEM filter, e.g. 'Ser/Plas', 'Bld', 'Urine'")
    exclude_third_party_copyright: bool = Field(
        False, description="Exclude terms carrying third-party copyright notices")
    rerank: bool = Field(
        DEFAULT_RERANK,
        description="Whether to apply optional second-stage cross-encoder reranking",
    )
    rerank_candidates: int = Field(DEFAULT_RERANK_CANDIDATES,
                                   ge=1,
                                   le=120,
                                   description="Candidate pool size for reranker")
    embed_model: str | None = Field(
        None,
        description="Optional embedding model ID selecting a specific built USearch DB",
    )


class Icd10cmQueryRequest(BaseModel):
    text: str = Field(..., min_length=1, description="English or Traditional Chinese query text")
    k: int = Field(DEFAULT_TOP_K, ge=1, le=MAX_TOP_K, description="Number of top codes to return")
    chapter: str | None = Field(
        None,
        description="Optional ICD-10-CM chapter number or range filter, e.g. '4' or 'E00-E89'",
    )
    section: str | None = Field(
        None,
        description="Optional ICD-10-CM section range filter, e.g. 'E08-E13'",
    )
    billable_only: bool | None = Field(
        None,
        description="Filter to leaf billable codes/stems (True) or category headers (False)",
    )
    has_7th_char: bool | None = Field(
        None,
        description="Filter to codes requiring a 7th-character extension (True) or not (False)",
    )
    rerank: bool = Field(
        DEFAULT_RERANK,
        description="Whether to apply optional second-stage cross-encoder reranking",
    )
    rerank_candidates: int = Field(DEFAULT_RERANK_CANDIDATES,
                                   ge=1,
                                   le=120,
                                   description="Candidate pool size for reranker")
    embed_model: str | None = Field(
        None,
        description="Optional embedding model ID selecting a specific built USearch DB",
    )


class Icd10pcsQueryRequest(BaseModel):
    text: str = Field(..., min_length=1, description="English or Traditional Chinese query text")
    k: int = Field(DEFAULT_TOP_K, ge=1, le=MAX_TOP_K, description="Number of top codes to return")
    section: str | None = Field(
        None,
        description="Optional ICD-10-PCS section code or name, e.g. '0' or 'Medical and Surgical'",
    )
    table: str | None = Field(
        None,
        description="Optional 3-character ICD-10-PCS table prefix, e.g. '021' or '3E0'",
    )
    body_system: str | None = Field(
        None,
        description="Optional body system code or name, e.g. '02' or 'Heart and Great Vessels'",
    )
    root_operation: str | None = Field(
        None,
        description="Optional root operation code or name, e.g. '1' or 'Bypass'",
    )
    approach: str | None = Field(
        None,
        description="Optional approach code or name, e.g. '0', '3', 'Percutaneous'",
    )
    billable_only: bool | None = Field(
        None,
        description=
        "Filter to valid 7-character billable codes (True) or 3-character headers (False)",
    )
    new_tech_group: int | None = Field(
        None,
        ge=1,
        le=99,
        description="Optional New Technology Group number filter (Section X, e.g. 12)",
    )
    is_addendum: bool | None = Field(
        None,
        description="Filter to FY 2027 addenda additions (True) or baseline codes (False)",
    )
    rerank: bool = Field(
        DEFAULT_RERANK,
        description="Whether to apply optional second-stage cross-encoder reranking",
    )
    rerank_candidates: int = Field(DEFAULT_RERANK_CANDIDATES,
                                   ge=1,
                                   le=120,
                                   description="Candidate pool size for reranker")
    embed_model: str | None = Field(
        None,
        description="Optional embedding model ID selecting a specific built USearch DB",
    )


class RxnormQueryRequest(BaseModel):
    text: str = Field(..., min_length=1, description="English or Traditional Chinese query text")
    k: int = Field(DEFAULT_TOP_K, ge=1, le=MAX_TOP_K, description="Number of top codes to return")
    tty: str | None = Field(
        None, description="Optional single RxNorm Term Type filter, e.g. 'IN', 'BN', 'SCD', 'SBD'")
    ttys: list[str] | None = Field(
        None, description="Optional list of RxNorm Term Types, e.g. ['SCD', 'SBD']")
    prescribable_only: bool | None = Field(
        None, description="Filter to Current Prescribable Content (CVF='4096') when True")
    is_brand: bool | None = Field(
        None, description="Filter to branded concepts (BN/SBD/SBDC/SBDF/SBDG/BPCK) when True")
    has_ndc: bool | None = Field(
        None, description="Filter to concepts with at least one linked 11-digit NDC when True")
    rerank: bool = Field(
        DEFAULT_RERANK,
        description="Whether to apply optional second-stage cross-encoder reranking",
    )
    rerank_candidates: int = Field(DEFAULT_RERANK_CANDIDATES,
                                   ge=1,
                                   le=120,
                                   description="Candidate pool size for reranker")
    embed_model: str | None = Field(
        None,
        description="Optional embedding model ID selecting a specific built USearch DB",
    )


class UcumQueryRequest(BaseModel):
    text: str = Field(..., min_length=1, description="English or Traditional Chinese query text")
    k: int = Field(DEFAULT_TOP_K, ge=1, le=MAX_TOP_K, description="Number of top codes to return")
    entry_type: str | None = Field(
        None,
        description="Optional UCUM entry type: 'prefix', 'base-unit', 'unit', or 'common-unit'",
    )
    class_name: str | None = Field(
        None,
        description="Optional UCUM class filter, e.g. 'si', 'chemical', 'clinical', 'common-units'",
    )
    property_name: str | None = Field(
        None,
        description="Optional UCUM property filter, e.g. 'length', 'mass', 'volume', 'pressure'",
    )
    is_metric: bool | None = Field(None,
                                   description="Filter to metric (prefixable) units when True")
    is_arbitrary: bool | None = Field(None, description="Filter to arbitrary units when True")
    is_special: bool | None = Field(None, description="Filter to special scale units when True")
    is_common: bool | None = Field(
        None, description="Filter to common clinical/lab expressions when True")
    rerank: bool = Field(
        DEFAULT_RERANK,
        description="Whether to apply optional second-stage cross-encoder reranking",
    )
    rerank_candidates: int = Field(DEFAULT_RERANK_CANDIDATES,
                                   ge=1,
                                   le=120,
                                   description="Candidate pool size for reranker")
    embed_model: str | None = Field(
        None,
        description="Optional embedding model ID selecting a specific built USearch DB",
    )


class Icd11QueryRequest(BaseModel):
    text: str = Field(..., min_length=1, description="English or Traditional Chinese query text")
    k: int = Field(DEFAULT_TOP_K, ge=1, le=MAX_TOP_K, description="Number of top codes to return")
    chapter: str | None = Field(
        None,
        description="Optional ICD-11 chapter filter, e.g. '01', '05', '26', 'V', or 'X'",
    )
    primary_tabulation: bool | None = Field(
        None,
        description="Filter to Primary tabulation categories (True) or non-primary (False)",
    )
    is_residual: bool | None = Field(
        None,
        description="Filter to residual categories (.Y/.Z) when True or non-residuals when False",
    )
    is_extension: bool | None = Field(
        None,
        description="Filter to Chapter X extension codes when True or stem/core codes when False",
    )
    is_leaf: bool | None = Field(
        None,
        description="Filter to leaf categories when True or non-leaf parent categories when False",
    )
    exclude_residuals: bool = Field(
        False,
        description="Exclude residual (.Y/.Z) categories when True",
    )
    exclude_extension: bool = Field(
        False,
        description="Exclude Chapter X extension codes when True",
    )
    rerank: bool = Field(
        DEFAULT_RERANK,
        description="Whether to apply optional second-stage cross-encoder reranking",
    )
    rerank_candidates: int = Field(DEFAULT_RERANK_CANDIDATES,
                                   ge=1,
                                   le=120,
                                   description="Candidate pool size for reranker")
    embed_model: str | None = Field(
        None,
        description="Optional embedding model ID selecting a specific built USearch DB",
    )


class HpoQueryRequest(BaseModel):
    text: str = Field(..., min_length=1, description="English or Traditional Chinese query text")
    k: int = Field(DEFAULT_TOP_K, ge=1, le=MAX_TOP_K, description="Number of top codes to return")
    branch: str | None = Field(
        None,
        description=
        "Optional top-level HPO branch ID or name, e.g. 'HP:0000118' or 'Mode of inheritance'",
    )
    organ_system: str | None = Field(
        None,
        description="Optional organ-system sub-branch ID or name under Phenotypic abnormality",
    )
    ancestor: str | None = Field(
        None,
        description="Optional ancestor HPO ID (e.g. 'HP:0001250') to restrict search to its subtree",
    )
    leaf_only: bool | None = Field(
        None,
        description="Filter to leaf terms (True) or internal grouping terms (False)",
    )
    has_xref: bool | None = Field(
        None,
        description="Filter to terms with external cross-references when True",
    )
    rerank: bool = Field(
        DEFAULT_RERANK,
        description="Whether to apply optional second-stage cross-encoder reranking",
    )
    rerank_candidates: int = Field(DEFAULT_RERANK_CANDIDATES,
                                   ge=1,
                                   le=120,
                                   description="Candidate pool size for reranker")
    embed_model: str | None = Field(
        None,
        description="Optional embedding model ID selecting a specific built USearch DB",
    )


class Hl7QueryRequest(BaseModel):
    text: str = Field(..., min_length=1, description="English or Traditional Chinese query text")
    k: int = Field(DEFAULT_TOP_K, ge=1, le=MAX_TOP_K, description="Number of top matches to return")
    entry_type: str | None = Field(
        None,
        description="Optional entry type filter: 'codesystem', 'valueset', or 'concept'",
    )
    domain: str | None = Field(
        None,
        description="Optional HL7 domain filter: 'v2', 'v3', 'cda', 'fhir', 'unified', or 'other'",
    )
    codesystem_id: str | None = Field(
        None,
        description="Optional CodeSystem/resource ID filter, e.g. 'v3-ActCode' or 'v2-0001'",
    )
    valueset_id: str | None = Field(
        None,
        description="Optional ValueSet ID filter restricting concepts to its expanded membership",
    )
    status: str | None = Field(
        None,
        description="Optional status filter: 'active', 'retired', 'draft', 'deprecated', 'N', 'B'",
    )
    active_only: bool | None = Field(
        None,
        description="Filter to active items (True) or inactive/retired/deprecated items (False)",
    )
    selectable_only: bool | None = Field(
        None,
        description="Filter to selectable concepts (True) or abstract/notSelectable nodes (False)",
    )
    content: str | None = Field(
        None,
        description=
        "Optional content mode filter: 'complete', 'fragment', 'not-present', or 'compose'",
    )
    oid: str | None = Field(
        None,
        description="Optional OID filter (with or without 'urn:oid:' prefix)",
    )
    rerank: bool = Field(
        DEFAULT_RERANK,
        description="Whether to apply optional second-stage cross-encoder reranking",
    )
    rerank_candidates: int = Field(DEFAULT_RERANK_CANDIDATES,
                                   ge=1,
                                   le=120,
                                   description="Candidate pool size for reranker")
    embed_model: str | None = Field(
        None,
        description="Optional embedding model ID selecting a specific built USearch DB",
    )


class QueryResponse(BaseModel):
    terminology: str
    query: str
    k: int
    reranked: bool
    embed_model: str
    count: int
    results: list[dict[str, Any]]


def create_app(
    client: KnowledgeDBClient | None = None,
    warmup_on_startup: bool | None = None,
    embed_model: str | None = None,
    rerank_model: str | None = None,
) -> FastAPI:
    """Create a FastAPI application wired to a KnowledgeDBClient."""
    if warmup_on_startup is None:
        warmup_on_startup = os.environ.get("KNOWLEDGE_DB_WARMUP", "").strip().lower() in {
            "1",
            "true",
            "yes",
        }
    if os.environ.get("KNOWLEDGE_DB_IGNORE_SSL", "").strip().lower() in {"1", "true", "yes"}:
        configure_hf_ssl_verification(verify=False)

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        if getattr(app_instance.state, "client", None) is None:
            app_instance.state.client = (client if client is not None else KnowledgeDBClient(
                embed_model=embed_model,
                rerank_model=rerank_model,
            ))
        if warmup_on_startup:
            app_instance.state.client.warmup()
        yield

    application = FastAPI(
        title=
        "SNOMED-CT, LOINC, ICD-10-CM, ICD-10-PCS, RxNorm & UCUM Bilingual Knowledge Database API",
        version="0.5.0",
        description=(
            "Bilingual (English + Traditional Chinese) hybrid vector + FTS5 + graph/hierarchy "
            "retrieval API for SNOMED CT (2026-12-01), LOINC (2.83), ICD-10-CM (FY 2027), "
            "ICD-10-PCS (FY 2027), and RxNorm (2026-12-07)."),
        lifespan=lifespan,
    )
    if client is not None:
        application.state.client = client

    def get_client() -> KnowledgeDBClient:
        c = getattr(application.state, "client", None)
        if c is None:
            c = KnowledgeDBClient(embed_model=embed_model, rerank_model=rerank_model)
            application.state.client = c
        return c

    @application.get("/health")
    def health(db: KnowledgeDBClient = Depends(get_client)) -> dict[str, Any]:
        return {
            "status":
                "ok",
            "embed_model":
                db.embed_model_id or EMBED_MODEL_ID,
            "rerank_model":
                getattr(db, "rerank_model_id", RERANK_MODEL_ID),
            "snomed_ready":
                db.snomed.sqlite_path.exists() and db.snomed.vectors.index_path.exists(),
            "loinc_ready":
                db.loinc.sqlite_path.exists() and db.loinc.vectors.index_path.exists(),
            "icd10cm_ready":
                db.icd10cm.sqlite_path.exists() and db.icd10cm.vectors.index_path.exists(),
            "icd10pcs_ready":
                db.icd10pcs.sqlite_path.exists() and db.icd10pcs.vectors.index_path.exists(),
            "rxnorm_ready":
                db.rxnorm.sqlite_path.exists() and db.rxnorm.vectors.index_path.exists(),
            "ucum_ready":
                db.ucum.sqlite_path.exists() and db.ucum.vectors.index_path.exists(),
            "icd11_ready":
                db.icd11.sqlite_path.exists() and db.icd11.vectors.index_path.exists(),
            "hpo_ready":
                db.hpo.sqlite_path.exists() and db.hpo.vectors.index_path.exists(),
            "hl7_ready":
                db.hl7.sqlite_path.exists() and db.hl7.vectors.index_path.exists(),
            "available_models":
                db.available_models(),
        }

    @application.get("/api/v1/models")
    def list_models(db: KnowledgeDBClient = Depends(get_client)) -> dict[str, Any]:
        return db.available_models()

    @application.get("/api/v1/stats")
    def stats(db: KnowledgeDBClient = Depends(get_client)) -> dict[str, Any]:
        return {
            "snomed": db.snomed.stats() if db.snomed.sqlite_path.exists() else None,
            "loinc": db.loinc.stats() if db.loinc.sqlite_path.exists() else None,
            "icd10cm": db.icd10cm.stats() if db.icd10cm.sqlite_path.exists() else None,
            "icd10pcs": db.icd10pcs.stats() if db.icd10pcs.sqlite_path.exists() else None,
            "rxnorm": db.rxnorm.stats() if db.rxnorm.sqlite_path.exists() else None,
            "ucum": db.ucum.stats() if db.ucum.sqlite_path.exists() else None,
            "icd11": db.icd11.stats() if db.icd11.sqlite_path.exists() else None,
            "hpo": db.hpo.stats() if db.hpo.sqlite_path.exists() else None,
            "hl7": db.hl7.stats() if db.hl7.sqlite_path.exists() else None,
        }

    @application.post("/api/v1/snomed/query", response_model=QueryResponse)
    def query_snomed(
        req: SnomedQueryRequest, db: KnowledgeDBClient = Depends(get_client)) -> QueryResponse:
        if not req.text.strip():
            raise HTTPException(status_code=422, detail="text must not be blank")
        try:
            results = db.query_snomed(
                text=req.text,
                k=req.k,
                semantic_tag=req.semantic_tag,
                top_hierarchy=req.top_hierarchy,
                has_icd10=req.has_icd10,
                rerank=req.rerank,
                rerank_candidates=req.rerank_candidates,
                embed_model=req.embed_model,
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return QueryResponse(
            terminology="SNOMED-CT",
            query=req.text,
            k=req.k,
            reranked=req.rerank,
            embed_model=req.embed_model or db.embed_model_id,
            count=len(results),
            results=results,
        )

    @application.post("/api/v1/loinc/query", response_model=QueryResponse)
    def query_loinc(
        req: LoincQueryRequest, db: KnowledgeDBClient = Depends(get_client)) -> QueryResponse:
        if not req.text.strip():
            raise HTTPException(status_code=422, detail="text must not be blank")
        try:
            results = db.query_loinc(
                text=req.text,
                k=req.k,
                statuses=req.statuses,
                classtype=req.classtype,
                loinc_class=req.loinc_class,
                scale_typ=req.scale_typ,
                system=req.system,
                exclude_third_party_copyright=req.exclude_third_party_copyright,
                rerank=req.rerank,
                rerank_candidates=req.rerank_candidates,
                embed_model=req.embed_model,
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return QueryResponse(
            terminology="LOINC",
            query=req.text,
            k=req.k,
            reranked=req.rerank,
            embed_model=req.embed_model or db.embed_model_id,
            count=len(results),
            results=results,
        )

    # Convenience aliases matching /snomed/query, /loinc/query, and /icd10cm/query
    application.add_api_route("/snomed/query",
                              query_snomed,
                              methods=["POST"],
                              response_model=QueryResponse)
    application.add_api_route("/loinc/query",
                              query_loinc,
                              methods=["POST"],
                              response_model=QueryResponse)

    @application.post("/api/v1/icd10cm/query", response_model=QueryResponse)
    def query_icd10cm(
        req: Icd10cmQueryRequest, db: KnowledgeDBClient = Depends(get_client)) -> QueryResponse:
        if not req.text.strip():
            raise HTTPException(status_code=422, detail="text must not be blank")
        try:
            results = db.query_icd10cm(
                text=req.text,
                k=req.k,
                chapter=req.chapter,
                section=req.section,
                billable_only=req.billable_only,
                has_7th_char=req.has_7th_char,
                rerank=req.rerank,
                rerank_candidates=req.rerank_candidates,
                embed_model=req.embed_model,
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return QueryResponse(
            terminology="ICD-10-CM",
            query=req.text,
            k=req.k,
            reranked=req.rerank,
            embed_model=req.embed_model or db.embed_model_id,
            count=len(results),
            results=results,
        )

    application.add_api_route("/icd10cm/query",
                              query_icd10cm,
                              methods=["POST"],
                              response_model=QueryResponse)

    @application.post("/api/v1/icd10pcs/query", response_model=QueryResponse)
    def query_icd10pcs(
        req: Icd10pcsQueryRequest, db: KnowledgeDBClient = Depends(get_client)) -> QueryResponse:
        if not req.text.strip():
            raise HTTPException(status_code=422, detail="text must not be blank")
        try:
            results = db.query_icd10pcs(
                text=req.text,
                k=req.k,
                section=req.section,
                table=req.table,
                body_system=req.body_system,
                root_operation=req.root_operation,
                approach=req.approach,
                billable_only=req.billable_only,
                new_tech_group=req.new_tech_group,
                is_addendum=req.is_addendum,
                rerank=req.rerank,
                rerank_candidates=req.rerank_candidates,
                embed_model=req.embed_model,
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return QueryResponse(
            terminology="ICD-10-PCS",
            query=req.text,
            k=req.k,
            reranked=req.rerank,
            embed_model=req.embed_model or db.embed_model_id,
            count=len(results),
            results=results,
        )

    application.add_api_route("/icd10pcs/query",
                              query_icd10pcs,
                              methods=["POST"],
                              response_model=QueryResponse)

    @application.post("/api/v1/rxnorm/query", response_model=QueryResponse)
    def query_rxnorm(
        req: RxnormQueryRequest, db: KnowledgeDBClient = Depends(get_client)) -> QueryResponse:
        if not req.text.strip():
            raise HTTPException(status_code=422, detail="text must not be blank")
        try:
            results = db.query_rxnorm(
                text=req.text,
                k=req.k,
                tty=req.tty,
                ttys=req.ttys,
                prescribable_only=req.prescribable_only,
                is_brand=req.is_brand,
                has_ndc=req.has_ndc,
                rerank=req.rerank,
                rerank_candidates=req.rerank_candidates,
                embed_model=req.embed_model,
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return QueryResponse(
            terminology="RxNorm",
            query=req.text,
            k=req.k,
            reranked=req.rerank,
            embed_model=req.embed_model or db.embed_model_id,
            count=len(results),
            results=results,
        )

    application.add_api_route("/rxnorm/query",
                              query_rxnorm,
                              methods=["POST"],
                              response_model=QueryResponse)

    @application.post("/api/v1/ucum/query", response_model=QueryResponse)
    def query_ucum(
        req: UcumQueryRequest, db: KnowledgeDBClient = Depends(get_client)) -> QueryResponse:
        if not req.text.strip():
            raise HTTPException(status_code=422, detail="text must not be blank")
        try:
            results = db.query_ucum(
                text=req.text,
                k=req.k,
                entry_type=req.entry_type,
                class_name=req.class_name,
                property_name=req.property_name,
                is_metric=req.is_metric,
                is_arbitrary=req.is_arbitrary,
                is_special=req.is_special,
                is_common=req.is_common,
                rerank=req.rerank,
                rerank_candidates=req.rerank_candidates,
                embed_model=req.embed_model,
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return QueryResponse(
            terminology="UCUM",
            query=req.text,
            k=req.k,
            reranked=req.rerank,
            embed_model=req.embed_model or db.embed_model_id,
            count=len(results),
            results=results,
        )

    application.add_api_route("/ucum/query",
                              query_ucum,
                              methods=["POST"],
                              response_model=QueryResponse)

    @application.post("/api/v1/icd11/query", response_model=QueryResponse)
    def query_icd11(
        req: Icd11QueryRequest, db: KnowledgeDBClient = Depends(get_client)) -> QueryResponse:
        if not req.text.strip():
            raise HTTPException(status_code=422, detail="text must not be blank")
        try:
            results = db.query_icd11(
                text=req.text,
                k=req.k,
                chapter=req.chapter,
                primary_tabulation=req.primary_tabulation,
                is_residual=req.is_residual,
                is_extension=req.is_extension,
                is_leaf=req.is_leaf,
                exclude_residuals=req.exclude_residuals,
                exclude_extension=req.exclude_extension,
                rerank=req.rerank,
                rerank_candidates=req.rerank_candidates,
                embed_model=req.embed_model,
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return QueryResponse(
            terminology="ICD-11",
            query=req.text,
            k=req.k,
            reranked=req.rerank,
            embed_model=req.embed_model or db.embed_model_id,
            count=len(results),
            results=results,
        )

    application.add_api_route("/icd11/query",
                              query_icd11,
                              methods=["POST"],
                              response_model=QueryResponse)

    @application.post("/api/v1/hpo/query", response_model=QueryResponse)
    def query_hpo(
        req: HpoQueryRequest, db: KnowledgeDBClient = Depends(get_client)) -> QueryResponse:
        if not req.text.strip():
            raise HTTPException(status_code=422, detail="text must not be blank")
        try:
            results = db.query_hpo(
                text=req.text,
                k=req.k,
                branch=req.branch,
                organ_system=req.organ_system,
                ancestor=req.ancestor,
                leaf_only=req.leaf_only,
                has_xref=req.has_xref,
                rerank=req.rerank,
                rerank_candidates=req.rerank_candidates,
                embed_model=req.embed_model,
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return QueryResponse(
            terminology="HPO",
            query=req.text,
            k=req.k,
            reranked=req.rerank,
            embed_model=req.embed_model or db.embed_model_id,
            count=len(results),
            results=results,
        )

    application.add_api_route("/hpo/query",
                              query_hpo,
                              methods=["POST"],
                              response_model=QueryResponse)

    @application.post("/api/v1/hl7/query", response_model=QueryResponse)
    def query_hl7(
        req: Hl7QueryRequest, db: KnowledgeDBClient = Depends(get_client)) -> QueryResponse:
        if not req.text.strip():
            raise HTTPException(status_code=422, detail="text must not be blank")
        try:
            results = db.query_hl7(
                text=req.text,
                k=req.k,
                entry_type=req.entry_type,
                domain=req.domain,
                codesystem_id=req.codesystem_id,
                valueset_id=req.valueset_id,
                status=req.status,
                active_only=req.active_only,
                selectable_only=req.selectable_only,
                content=req.content,
                oid=req.oid,
                rerank=req.rerank,
                rerank_candidates=req.rerank_candidates,
                embed_model=req.embed_model,
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return QueryResponse(
            terminology="HL7",
            query=req.text,
            k=req.k,
            reranked=req.rerank,
            embed_model=req.embed_model or db.embed_model_id,
            count=len(results),
            results=results,
        )

    application.add_api_route("/hl7/query",
                              query_hl7,
                              methods=["POST"],
                              response_model=QueryResponse)

    @application.get("/api/v1/snomed/concepts/{sctid}")
    def get_snomed_concept(
            sctid: str,
            max_depth: int = Query(3, ge=1, le=6),
            descendant_limit: int = Query(50, ge=1, le=200),
            db: KnowledgeDBClient = Depends(get_client),
    ) -> dict[str, Any]:
        concept = db.snomed.get_concept(sctid,
                                        max_depth=max_depth,
                                        descendant_limit=descendant_limit)
        if concept is None:
            raise HTTPException(status_code=404, detail=f"SNOMED-CT concept {sctid!r} not found")
        return concept

    @application.get("/api/v1/snomed/concepts/{sctid}/hierarchy")
    def get_snomed_hierarchy(
            sctid: str,
            direction: str = Query("both", pattern="^(ancestors|descendants|both)$"),
            max_depth: int = Query(3, ge=1, le=6),
            limit: int = Query(50, ge=1, le=200),
            db: KnowledgeDBClient = Depends(get_client),
    ) -> dict[str, Any]:
        hier = db.snomed.get_hierarchy(sctid, direction=direction, max_depth=max_depth, limit=limit)
        if hier is None:
            raise HTTPException(status_code=404, detail=f"SNOMED-CT concept {sctid!r} not found")
        return hier

    @application.get("/api/v1/snomed/maps/icd10/{icd10_code}")
    def lookup_snomed_by_icd10(
            icd10_code: str,
            limit: int = Query(20, ge=1, le=100),
            db: KnowledgeDBClient = Depends(get_client),
    ) -> dict[str, Any]:
        matches = db.snomed.lookup_by_icd10(icd10_code, limit=limit)
        return {"icd10_code": icd10_code, "count": len(matches), "results": matches}

    @application.get("/api/v1/loinc/codes/{loinc_num}")
    def get_loinc_code(
        loinc_num: str, db: KnowledgeDBClient = Depends(get_client)) -> dict[str, Any]:
        code_info = db.loinc.get_code(loinc_num)
        if code_info is None:
            raise HTTPException(status_code=404, detail=f"LOINC code {loinc_num!r} not found")
        return code_info

    @application.get("/api/v1/loinc/panels/{loinc_num}")
    def get_loinc_panel(
        loinc_num: str, db: KnowledgeDBClient = Depends(get_client)) -> dict[str, Any]:
        panel = db.loinc.get_panel(loinc_num)
        if panel is None:
            raise HTTPException(status_code=404, detail=f"LOINC panel/code {loinc_num!r} not found")
        return panel

    @application.get("/api/v1/loinc/maps/snomed/{sctid}")
    def lookup_loinc_by_snomed(
            sctid: str,
            limit: int = Query(50, ge=1, le=200),
            db: KnowledgeDBClient = Depends(get_client),
    ) -> dict[str, Any]:
        matches = db.loinc.lookup_by_snomed(sctid, limit=limit)
        return {"snomed_id": sctid, "count": len(matches), "results": matches}

    @application.get("/api/v1/icd10cm/codes/{code}")
    def get_icd10cm_code(code: str, db: KnowledgeDBClient = Depends(get_client)) -> dict[str, Any]:
        code_info = db.icd10cm.get_code(code)
        if code_info is None:
            raise HTTPException(status_code=404, detail=f"ICD-10-CM code {code!r} not found")
        return code_info

    @application.get("/api/v1/icd10cm/codes/{code}/hierarchy")
    def get_icd10cm_hierarchy(
            code: str,
            direction: str = Query("both", pattern="^(ancestors|descendants|both)$"),
            max_depth: int = Query(3, ge=1, le=6),
            limit: int = Query(50, ge=1, le=200),
            db: KnowledgeDBClient = Depends(get_client),
    ) -> dict[str, Any]:
        hier = db.icd10cm.get_hierarchy(code, direction=direction, max_depth=max_depth, limit=limit)
        if hier is None:
            raise HTTPException(status_code=404, detail=f"ICD-10-CM code {code!r} not found")
        return hier

    @application.get("/api/v1/icd10cm/conversion/{code}")
    def lookup_icd10cm_conversion(
        code: str, db: KnowledgeDBClient = Depends(get_client)) -> dict[str, Any]:
        return db.icd10cm.lookup_conversion(code)

    @application.get("/api/v1/icd10cm/drugs")
    def search_icd10cm_drugs(
            q: str = Query(..., min_length=1, description="Substance name or T-code"),
            limit: int = Query(25, ge=1, le=100),
            db: KnowledgeDBClient = Depends(get_client),
    ) -> dict[str, Any]:
        if not q.strip():
            raise HTTPException(status_code=422, detail="q must not be blank")
        results = db.icd10cm.search_drugs(q, limit=limit)
        return {"query": q, "count": len(results), "results": results}

    @application.get("/api/v1/icd10cm/neoplasms")
    def search_icd10cm_neoplasms(
            q: str = Query(..., min_length=1, description="Anatomical site or C/D code"),
            limit: int = Query(25, ge=1, le=100),
            db: KnowledgeDBClient = Depends(get_client),
    ) -> dict[str, Any]:
        if not q.strip():
            raise HTTPException(status_code=422, detail="q must not be blank")
        results = db.icd10cm.search_neoplasms(q, limit=limit)
        return {"query": q, "count": len(results), "results": results}

    @application.get("/api/v1/icd10pcs/codes/{code}")
    def get_icd10pcs_code(code: str, db: KnowledgeDBClient = Depends(get_client)) -> dict[str, Any]:
        code_info = db.icd10pcs.get_code(code)
        if code_info is None:
            raise HTTPException(status_code=404, detail=f"ICD-10-PCS code {code!r} not found")
        return code_info

    @application.get("/api/v1/icd10pcs/codes/{code}/hierarchy")
    def get_icd10pcs_hierarchy(
            code: str,
            direction: str = Query("both", pattern="^(ancestors|descendants|both)$"),
            limit: int = Query(50, ge=1, le=500),
            db: KnowledgeDBClient = Depends(get_client),
    ) -> dict[str, Any]:
        hier = db.icd10pcs.get_hierarchy(code, direction=direction, limit=limit)
        if hier is None:
            raise HTTPException(status_code=404, detail=f"ICD-10-PCS code {code!r} not found")
        return hier

    @application.get("/api/v1/icd10pcs/range")
    def lookup_icd10pcs_range(
            start: str = Query(..., min_length=1, max_length=7),
            end: str = Query(..., min_length=1, max_length=7),
            billable_only: bool | None = Query(True),
            limit: int = Query(200, ge=1, le=1000),
            db: KnowledgeDBClient = Depends(get_client),
    ) -> dict[str, Any]:
        try:
            res = db.icd10pcs.lookup_range(start=start,
                                           end=end,
                                           billable_only=billable_only,
                                           limit=limit)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if res is None:
            raise HTTPException(
                status_code=404,
                detail=f"No ICD-10-PCS range match for start={start!r}, end={end!r}",
            )
        return res

    @application.get("/api/v1/icd10pcs/addenda")
    def list_icd10pcs_addenda(
            section: str | None = Query(None),
            limit: int = Query(200, ge=1, le=1000),
            db: KnowledgeDBClient = Depends(get_client),
    ) -> dict[str, Any]:
        return db.icd10pcs.list_addenda(section=section, limit=limit)

    @application.get("/api/v1/rxnorm/codes/{rxcui}")
    def get_rxnorm_code(rxcui: str, db: KnowledgeDBClient = Depends(get_client)) -> dict[str, Any]:
        code_info = db.rxnorm.get_code(rxcui)
        if code_info is None:
            raise HTTPException(status_code=404, detail=f"RxNorm RxCUI {rxcui!r} not found")
        return code_info

    @application.get("/api/v1/rxnorm/codes/{rxcui}/relations")
    def get_rxnorm_relations(
            rxcui: str,
            rela: str | None = Query(None,
                                     description="Optional RELA filter, e.g. 'has_ingredient'"),
            limit: int = Query(100, ge=1, le=500),
            db: KnowledgeDBClient = Depends(get_client),
    ) -> dict[str, Any]:
        rels = db.rxnorm.get_relations(rxcui, rela=rela, limit=limit)
        if rels is None:
            raise HTTPException(status_code=404, detail=f"RxNorm RxCUI {rxcui!r} not found")
        return rels

    @application.get("/api/v1/rxnorm/ndc/{ndc}")
    def lookup_rxnorm_ndc(
            ndc: str,
            limit: int = Query(50, ge=1, le=200),
            db: KnowledgeDBClient = Depends(get_client),
    ) -> dict[str, Any]:
        try:
            return db.rxnorm.lookup_ndc(ndc, limit=limit)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @application.get("/api/v1/rxnorm/maps/snomed/{sctid}")
    def lookup_rxnorm_by_snomed(
            sctid: str,
            limit: int = Query(50, ge=1, le=200),
            db: KnowledgeDBClient = Depends(get_client),
    ) -> dict[str, Any]:
        matches = db.rxnorm.lookup_by_snomed(sctid, limit=limit)
        return {"snomed_id": sctid, "count": len(matches), "results": matches}

    @application.get("/api/v1/rxnorm/maps/atc/{atc_code}")
    def lookup_rxnorm_by_atc(
            atc_code: str,
            limit: int = Query(50, ge=1, le=200),
            db: KnowledgeDBClient = Depends(get_client),
    ) -> dict[str, Any]:
        matches = db.rxnorm.lookup_by_atc(atc_code, limit=limit)
        return {"atc_code": atc_code, "count": len(matches), "results": matches}

    @application.get("/api/v1/ucum/validate")
    def validate_ucum_expr(
            expr: str = Query(..., min_length=1, description="UCUM expression to validate"),
            case_sensitive: bool = Query(True, description="Use case-sensitive UCUM parsing"),
            db: KnowledgeDBClient = Depends(get_client),
    ) -> dict[str, Any]:
        return db.ucum.validate(expr, case_sensitive=case_sensitive)

    @application.get("/api/v1/ucum/convert")
    def convert_ucum_value(
            value: float = Query(..., description="Numeric value to convert"),
            from_expr: str = Query(..., min_length=1, description="Source UCUM unit expression"),
            to_expr: str = Query(..., min_length=1, description="Target UCUM unit expression"),
            case_sensitive: bool = Query(True, description="Use case-sensitive UCUM parsing"),
            db: KnowledgeDBClient = Depends(get_client),
    ) -> dict[str, Any]:
        try:
            return db.ucum.convert(
                value=value,
                from_expr=from_expr,
                to_expr=to_expr,
                case_sensitive=case_sensitive,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @application.get("/api/v1/ucum/prefixes")
    def list_ucum_prefixes(db: KnowledgeDBClient = Depends(get_client)) -> dict[str, Any]:
        prefixes = db.ucum.list_prefixes()
        return {"count": len(prefixes), "prefixes": prefixes}

    @application.get("/api/v1/ucum/classes")
    def list_ucum_classes(db: KnowledgeDBClient = Depends(get_client)) -> dict[str, Any]:
        return db.ucum.list_classes()

    @application.get("/api/v1/ucum/codes/{code:path}")
    def get_ucum_code(
            code: str,
            case_sensitive: bool = Query(True, description="Match case-sensitive Code first"),
            db: KnowledgeDBClient = Depends(get_client),
    ) -> dict[str, Any]:
        code_info = db.ucum.get_code(code, case_sensitive=case_sensitive)
        if code_info is None:
            raise HTTPException(status_code=404, detail=f"UCUM code {code!r} not found")
        return code_info

    @application.get("/api/v1/icd11/chapters")
    def list_icd11_chapters(db: KnowledgeDBClient = Depends(get_client)) -> dict[str, Any]:
        chapters = db.icd11.list_chapters()
        return {"count": len(chapters), "chapters": chapters}

    @application.get("/api/v1/icd11/postcoordination")
    def parse_icd11_postcoordination(
            expr: str = Query(
                ..., min_length=1, description="ICD-11 code or postcoordination expression"),
            db: KnowledgeDBClient = Depends(get_client),
    ) -> dict[str, Any]:
        try:
            return db.icd11.parse_postcoordination(expr)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @application.get("/api/v1/icd11/codes/{code}/hierarchy")
    def get_icd11_hierarchy(
            code: str,
            direction: str = Query("both", pattern="^(ancestors|descendants|both)$"),
            max_depth: int = Query(3, ge=1, le=10),
            limit: int = Query(50, ge=1, le=500),
            db: KnowledgeDBClient = Depends(get_client),
    ) -> dict[str, Any]:
        hier = db.icd11.get_hierarchy(code, direction=direction, max_depth=max_depth, limit=limit)
        if hier is None:
            raise HTTPException(status_code=404, detail=f"ICD-11 code {code!r} not found")
        return hier

    @application.get("/api/v1/icd11/codes/{code:path}")
    def get_icd11_code(code: str, db: KnowledgeDBClient = Depends(get_client)) -> dict[str, Any]:
        try:
            code_info = db.icd11.get_code(code)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if code_info is None:
            raise HTTPException(status_code=404, detail=f"ICD-11 code {code!r} not found")
        return code_info

    @application.get("/api/v1/icd11/entities/{entity_id:path}")
    def get_icd11_entity(
        entity_id: str, db: KnowledgeDBClient = Depends(get_client)) -> dict[str, Any]:
        ent = db.icd11.get_entity(entity_id)
        if ent is None:
            raise HTTPException(status_code=404, detail=f"ICD-11 entity {entity_id!r} not found")
        return ent

    @application.get("/api/v1/hpo/branches")
    def list_hpo_branches(db: KnowledgeDBClient = Depends(get_client)) -> dict[str, Any]:
        return db.hpo.list_branches()

    @application.get("/api/v1/hpo/xref/{xref_code:path}")
    def lookup_hpo_xref(
        xref_code: str, db: KnowledgeDBClient = Depends(get_client)) -> dict[str, Any]:
        return db.hpo.lookup_xref(xref_code)

    @application.get("/api/v1/hpo/terms/{hp_id}/ancestors")
    def get_hpo_ancestors(
            hp_id: str,
            max_depth: int = Query(5, ge=1, le=20),
            limit: int = Query(200, ge=1, le=1000),
            db: KnowledgeDBClient = Depends(get_client),
    ) -> dict[str, Any]:
        hier = db.hpo.get_hierarchy(hp_id, direction="ancestors", max_depth=max_depth, limit=limit)
        if hier is None:
            raise HTTPException(status_code=404, detail=f"HPO term {hp_id!r} not found")
        return hier

    @application.get("/api/v1/hpo/terms/{hp_id}/descendants")
    def get_hpo_descendants(
            hp_id: str,
            max_depth: int = Query(5, ge=1, le=20),
            limit: int = Query(200, ge=1, le=1000),
            db: KnowledgeDBClient = Depends(get_client),
    ) -> dict[str, Any]:
        hier = db.hpo.get_hierarchy(hp_id,
                                    direction="descendants",
                                    max_depth=max_depth,
                                    limit=limit)
        if hier is None:
            raise HTTPException(status_code=404, detail=f"HPO term {hp_id!r} not found")
        return hier

    @application.get("/api/v1/hpo/terms/{hp_id}")
    def get_hpo_term(hp_id: str, db: KnowledgeDBClient = Depends(get_client)) -> dict[str, Any]:
        term = db.hpo.get_term(hp_id)
        if term is None:
            raise HTTPException(status_code=404, detail=f"HPO term {hp_id!r} not found")
        return term

    @application.get("/api/v1/hl7/codesystems/{cs_id}/concepts/{code}/hierarchy")
    def get_hl7_concept_hierarchy(
            cs_id: str,
            code: str,
            direction: str = Query("both", pattern="^(ancestors|descendants|both)$"),
            max_depth: int = Query(3, ge=1, le=10),
            limit: int = Query(50, ge=1, le=500),
            db: KnowledgeDBClient = Depends(get_client),
    ) -> dict[str, Any]:
        hier = db.hl7.get_concept_hierarchy(
            cs_id,
            code,
            direction=direction,
            max_depth=max_depth,
            limit=limit,
        )
        if hier is None:
            raise HTTPException(status_code=404, detail=f"HL7 concept {cs_id!r}#{code!r} not found")
        return hier

    @application.get("/api/v1/hl7/codesystems/{cs_id}/concepts/{code}")
    def get_hl7_concept(
            cs_id: str,
            code: str,
            db: KnowledgeDBClient = Depends(get_client),
    ) -> dict[str, Any]:
        concept = db.hl7.get_concept(cs_id, code)
        if concept is None:
            raise HTTPException(status_code=404, detail=f"HL7 concept {cs_id!r}#{code!r} not found")
        return concept

    @application.get("/api/v1/hl7/codesystems/{cs_id}")
    def get_hl7_codesystem(
            cs_id: str,
            concept_limit: int = Query(100, ge=1, le=500),
            db: KnowledgeDBClient = Depends(get_client),
    ) -> dict[str, Any]:
        cs = db.hl7.get_codesystem(cs_id, concept_limit=concept_limit)
        if cs is None:
            raise HTTPException(status_code=404, detail=f"HL7 CodeSystem {cs_id!r} not found")
        return cs

    @application.get("/api/v1/hl7/valuesets/{vs_id}/expand")
    def expand_hl7_valueset(
            vs_id: str,
            filter_text: str | None = Query(None),
            offset: int = Query(0, ge=0),
            count: int = Query(100, ge=1, le=500),
            db: KnowledgeDBClient = Depends(get_client),
    ) -> dict[str, Any]:
        exp = db.hl7.expand_valueset(
            vs_id,
            filter_text=filter_text,
            offset=offset,
            count=count,
        )
        if exp is None:
            raise HTTPException(status_code=404, detail=f"HL7 ValueSet {vs_id!r} not found")
        return exp

    @application.get("/api/v1/hl7/valuesets/{vs_id}")
    def get_hl7_valueset(
            vs_id: str,
            db: KnowledgeDBClient = Depends(get_client),
    ) -> dict[str, Any]:
        vs = db.hl7.get_valueset(vs_id)
        if vs is None:
            raise HTTPException(status_code=404, detail=f"HL7 ValueSet {vs_id!r} not found")
        return vs

    @application.get("/api/v1/hl7/v2-tables/{table_id}")
    def get_hl7_v2_table(
            table_id: str,
            db: KnowledgeDBClient = Depends(get_client),
    ) -> dict[str, Any]:
        tbl = db.hl7.lookup_v2_table(table_id)
        if tbl is None:
            raise HTTPException(status_code=404, detail=f"HL7 v2 table {table_id!r} not found")
        return tbl

    @application.get("/api/v1/hl7/oid/{oid_or_uri:path}")
    def lookup_hl7_oid(
            oid_or_uri: str,
            db: KnowledgeDBClient = Depends(get_client),
    ) -> dict[str, Any]:
        res = db.hl7.lookup_oid(oid_or_uri)
        if res is None:
            raise HTTPException(status_code=404, detail=f"No HL7 resource found for {oid_or_uri!r}")
        return res

    return application


app = create_app()
