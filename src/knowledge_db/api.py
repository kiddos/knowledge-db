"""FastAPI REST service for bilingual SNOMED-CT, LOINC, and ICD-10-CM knowledge databases."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from knowledge_db.client import KnowledgeDBClient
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
        description="Whether to apply optional Qwen3-Reranker-0.6B second-stage reranking",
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
        description="Whether to apply optional Qwen3-Reranker-0.6B second-stage reranking",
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
        description="Whether to apply optional Qwen3-Reranker-0.6B second-stage reranking",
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
    warmup_on_startup: bool = False,
    embed_model: str | None = None,
) -> FastAPI:
    """Create a FastAPI application wired to a KnowledgeDBClient."""

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        if getattr(app_instance.state, "client", None) is None:
            app_instance.state.client = (client if client is not None else KnowledgeDBClient(
                embed_model=embed_model))
        if warmup_on_startup:
            app_instance.state.client.warmup()
        yield

    application = FastAPI(
        title="SNOMED-CT, LOINC & ICD-10-CM Bilingual Knowledge Database API",
        version="0.2.0",
        description=(
            "Bilingual (English + Traditional Chinese) hybrid vector + FTS5 + graph/hierarchy "
            "retrieval API for SNOMED CT (2023-01-31), LOINC (2.83), and ICD-10-CM (FY 2027)."),
        lifespan=lifespan,
    )
    if client is not None:
        application.state.client = client

    def get_client() -> KnowledgeDBClient:
        c = getattr(application.state, "client", None)
        if c is None:
            c = KnowledgeDBClient(embed_model=embed_model)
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
                RERANK_MODEL_ID,
            "snomed_ready":
                db.snomed.sqlite_path.exists() and db.snomed.vectors.index_path.exists(),
            "loinc_ready":
                db.loinc.sqlite_path.exists() and db.loinc.vectors.index_path.exists(),
            "icd10cm_ready":
                db.icd10cm.sqlite_path.exists() and db.icd10cm.vectors.index_path.exists(),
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

    return application


app = create_app()
