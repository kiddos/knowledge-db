"""FastAPI REST service for bilingual SNOMED-CT and LOINC knowledge databases."""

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
        title="SNOMED-CT & LOINC Bilingual Knowledge Database API",
        version="0.1.0",
        description=("Bilingual (English + Traditional Chinese) hybrid vector + FTS5 + graph "
                     "retrieval API for SNOMED CT (2023-01-31) and LOINC (2.83)."),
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
            "available_models":
                db.available_models(),
        }

    @application.get("/api/v1/models")
    def list_models(db: KnowledgeDBClient = Depends(get_client)) -> dict[str, Any]:
        return db.available_models()

    @application.get("/api/v1/stats")
    def stats(db: KnowledgeDBClient = Depends(get_client)) -> dict[str, Any]:
        return {
            "snomed": db.snomed.stats(),
            "loinc": db.loinc.stats(),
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

    # Convenience aliases matching /snomed/query and /loinc/query
    application.add_api_route("/snomed/query",
                              query_snomed,
                              methods=["POST"],
                              response_model=QueryResponse)
    application.add_api_route("/loinc/query",
                              query_loinc,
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

    return application


app = create_app()
