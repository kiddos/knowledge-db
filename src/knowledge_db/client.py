"""Importable Python client coordinating SNOMED-CT, LOINC, and ICD-10-CM knowledge databases."""

from __future__ import annotations

import pathlib
import threading
from typing import Any, Callable, Sequence

from knowledge_db.config import (
    DEFAULT_RERANK,
    DEFAULT_RERANK_CANDIDATES,
    DEFAULT_TOP_K,
    EMBED_MODEL_ID,
    HL7_SQLITE_PATH,
    HPO_SQLITE_PATH,
    ICD10CM_SQLITE_PATH,
    ICD10PCS_SQLITE_PATH,
    ICD11_SQLITE_PATH,
    LOINC_SQLITE_PATH,
    RERANK_MODEL_ID,
    RXNORM_SQLITE_PATH,
    SNOMED_SQLITE_PATH,
    UCUM_SQLITE_PATH,
    discover_vector_dbs,
    resolve_vector_paths,
)
from knowledge_db.embeddings import create_embedder, create_reranker
from knowledge_db.hl7.service import Hl7Service
from knowledge_db.hpo.service import HpoService
from knowledge_db.icd10cm.service import Icd10cmService
from knowledge_db.icd10pcs.service import Icd10pcsService
from knowledge_db.icd11.service import Icd11Service
from knowledge_db.loinc.service import LoincService
from knowledge_db.rxnorm.service import RxnormService
from knowledge_db.snomed.service import SnomedService
from knowledge_db.ucum.service import UcumService


class KnowledgeDBClient:
    """Unified high-level Python client for SNOMED-CT, LOINC, ICD-10-CM, ICD-10-PCS, ICD-11, RxNorm & UCUM DBs."""

    def __init__(
        self,
        snomed_sqlite_path: pathlib.Path = SNOMED_SQLITE_PATH,
        snomed_usearch_path: pathlib.Path | None = None,
        snomed_vectors_path: pathlib.Path | None = None,
        loinc_sqlite_path: pathlib.Path = LOINC_SQLITE_PATH,
        loinc_usearch_path: pathlib.Path | None = None,
        loinc_vectors_path: pathlib.Path | None = None,
        embed_model: str | None = None,
        embedder: object | None = None,
        rerank_model: str | None = None,
        reranker: object | None = None,
        embedder_factory: Callable[[str], object] | None = None,
        icd10cm_sqlite_path: pathlib.Path = ICD10CM_SQLITE_PATH,
        icd10cm_usearch_path: pathlib.Path | None = None,
        icd10cm_vectors_path: pathlib.Path | None = None,
        icd10pcs_sqlite_path: pathlib.Path = ICD10PCS_SQLITE_PATH,
        icd10pcs_usearch_path: pathlib.Path | None = None,
        icd10pcs_vectors_path: pathlib.Path | None = None,
        rxnorm_sqlite_path: pathlib.Path = RXNORM_SQLITE_PATH,
        rxnorm_usearch_path: pathlib.Path | None = None,
        rxnorm_vectors_path: pathlib.Path | None = None,
        ucum_sqlite_path: pathlib.Path = UCUM_SQLITE_PATH,
        ucum_usearch_path: pathlib.Path | None = None,
        ucum_vectors_path: pathlib.Path | None = None,
        icd11_sqlite_path: pathlib.Path = ICD11_SQLITE_PATH,
        icd11_usearch_path: pathlib.Path | None = None,
        icd11_vectors_path: pathlib.Path | None = None,
        hpo_sqlite_path: pathlib.Path = HPO_SQLITE_PATH,
        hpo_usearch_path: pathlib.Path | None = None,
        hpo_vectors_path: pathlib.Path | None = None,
        hl7_sqlite_path: pathlib.Path = HL7_SQLITE_PATH,
        hl7_usearch_path: pathlib.Path | None = None,
        hl7_vectors_path: pathlib.Path | None = None,
    ) -> None:
        self.embed_model_id = str(embed_model or getattr(embedder, "model_id", None) or
                                  EMBED_MODEL_ID)
        self._embedder_factory = embedder_factory or (lambda m: create_embedder(model_id=m))
        self.embedder = embedder if embedder is not None else self._embedder_factory(
            self.embed_model_id)
        self.rerank_model_id = str(rerank_model or getattr(reranker, "model_id", None) or
                                   RERANK_MODEL_ID)
        self.reranker = (reranker if reranker is not None else create_reranker(
            model_id=self.rerank_model_id))

        def_snomed_usearch, def_snomed_vectors = resolve_vector_paths(
            "snomed",
            model_id=self.embed_model_id,
            db_dir=snomed_sqlite_path.parent,
            for_build=False,
        )
        def_loinc_usearch, def_loinc_vectors = resolve_vector_paths(
            "loinc",
            model_id=self.embed_model_id,
            db_dir=loinc_sqlite_path.parent,
            for_build=False,
        )
        def_icd10cm_usearch, def_icd10cm_vectors = resolve_vector_paths(
            "icd10cm",
            model_id=self.embed_model_id,
            db_dir=icd10cm_sqlite_path.parent,
            for_build=False,
        )
        def_icd10pcs_usearch, def_icd10pcs_vectors = resolve_vector_paths(
            "icd10pcs",
            model_id=self.embed_model_id,
            db_dir=icd10pcs_sqlite_path.parent,
            for_build=False,
        )
        def_rxnorm_usearch, def_rxnorm_vectors = resolve_vector_paths(
            "rxnorm",
            model_id=self.embed_model_id,
            db_dir=rxnorm_sqlite_path.parent,
            for_build=False,
        )
        def_ucum_usearch, def_ucum_vectors = resolve_vector_paths(
            "ucum",
            model_id=self.embed_model_id,
            db_dir=ucum_sqlite_path.parent,
            for_build=False,
        )
        def_icd11_usearch, def_icd11_vectors = resolve_vector_paths(
            "icd11",
            model_id=self.embed_model_id,
            db_dir=icd11_sqlite_path.parent,
            for_build=False,
        )
        def_hpo_usearch, def_hpo_vectors = resolve_vector_paths(
            "hpo",
            model_id=self.embed_model_id,
            db_dir=hpo_sqlite_path.parent,
            for_build=False,
        )
        def_hl7_usearch, def_hl7_vectors = resolve_vector_paths(
            "hl7",
            model_id=self.embed_model_id,
            db_dir=hl7_sqlite_path.parent,
            for_build=False,
        )

        self.snomed = SnomedService(
            sqlite_path=snomed_sqlite_path,
            usearch_path=snomed_usearch_path
            if snomed_usearch_path is not None else def_snomed_usearch,
            vectors_path=snomed_vectors_path
            if snomed_vectors_path is not None else def_snomed_vectors,
            embedder=self.embedder,
            reranker=self.reranker,
        )
        self.loinc = LoincService(
            sqlite_path=loinc_sqlite_path,
            usearch_path=loinc_usearch_path
            if loinc_usearch_path is not None else def_loinc_usearch,
            vectors_path=loinc_vectors_path
            if loinc_vectors_path is not None else def_loinc_vectors,
            embedder=self.embedder,
            reranker=self.reranker,
        )
        self.icd10cm = Icd10cmService(
            sqlite_path=icd10cm_sqlite_path,
            usearch_path=icd10cm_usearch_path
            if icd10cm_usearch_path is not None else def_icd10cm_usearch,
            vectors_path=icd10cm_vectors_path
            if icd10cm_vectors_path is not None else def_icd10cm_vectors,
            snomed_sqlite_path=snomed_sqlite_path,
            embedder=self.embedder,
            reranker=self.reranker,
        )
        self.icd10pcs = Icd10pcsService(
            sqlite_path=icd10pcs_sqlite_path,
            usearch_path=icd10pcs_usearch_path
            if icd10pcs_usearch_path is not None else def_icd10pcs_usearch,
            vectors_path=icd10pcs_vectors_path
            if icd10pcs_vectors_path is not None else def_icd10pcs_vectors,
            embedder=self.embedder,
            reranker=self.reranker,
        )
        self.rxnorm = RxnormService(
            sqlite_path=rxnorm_sqlite_path,
            usearch_path=rxnorm_usearch_path
            if rxnorm_usearch_path is not None else def_rxnorm_usearch,
            vectors_path=rxnorm_vectors_path
            if rxnorm_vectors_path is not None else def_rxnorm_vectors,
            snomed_sqlite_path=snomed_sqlite_path,
            embedder=self.embedder,
            reranker=self.reranker,
        )
        self.ucum = UcumService(
            sqlite_path=ucum_sqlite_path,
            usearch_path=ucum_usearch_path if ucum_usearch_path is not None else def_ucum_usearch,
            vectors_path=ucum_vectors_path if ucum_vectors_path is not None else def_ucum_vectors,
            embedder=self.embedder,
            reranker=self.reranker,
        )
        self.icd11 = Icd11Service(
            sqlite_path=icd11_sqlite_path,
            usearch_path=icd11_usearch_path
            if icd11_usearch_path is not None else def_icd11_usearch,
            vectors_path=icd11_vectors_path
            if icd11_vectors_path is not None else def_icd11_vectors,
            embedder=self.embedder,
            reranker=self.reranker,
        )
        self.hpo = HpoService(
            sqlite_path=hpo_sqlite_path,
            usearch_path=hpo_usearch_path if hpo_usearch_path is not None else def_hpo_usearch,
            vectors_path=hpo_vectors_path if hpo_vectors_path is not None else def_hpo_vectors,
            embedder=self.embedder,
            reranker=self.reranker,
        )
        self.hl7 = Hl7Service(
            sqlite_path=hl7_sqlite_path,
            usearch_path=hl7_usearch_path if hl7_usearch_path is not None else def_hl7_usearch,
            vectors_path=hl7_vectors_path if hl7_vectors_path is not None else def_hl7_vectors,
            embedder=self.embedder,
            reranker=self.reranker,
        )
        self._lock = threading.Lock()
        self._model_bundles: dict[str, tuple[object, SnomedService, LoincService, Icd10cmService,
                                             Icd10pcsService, RxnormService, UcumService,
                                             Icd11Service, HpoService, Hl7Service]] = {
                                                 self.embed_model_id:
                                                     (self.embedder, self.snomed, self.loinc,
                                                      self.icd10cm, self.icd10pcs, self.rxnorm,
                                                      self.ucum, self.icd11, self.hpo, self.hl7),
                                             }

    def _get_service_for_model(
        self,
        terminology: str,
        embed_model: str | None = None,
    ) -> tuple[str, SnomedService | LoincService | Icd10cmService | Icd10pcsService |
               RxnormService | UcumService | Icd11Service | HpoService | Hl7Service]:
        target_model = embed_model or self.embed_model_id
        service_map = {
            "snomed": self.snomed,
            "loinc": self.loinc,
            "icd10cm": self.icd10cm,
            "icd10pcs": self.icd10pcs,
            "rxnorm": self.rxnorm,
            "ucum": self.ucum,
            "icd11": self.icd11,
            "hpo": self.hpo,
            "hl7": self.hl7,
        }
        if target_model == self.embed_model_id:
            return target_model, service_map[terminology]

        db_dir = service_map[terminology].sqlite_path.parent
        target_usearch, target_vectors = resolve_vector_paths(
            terminology,
            model_id=target_model,
            db_dir=db_dir,
            for_build=False,
        )
        if not target_usearch.exists() or not target_vectors.exists():
            available = [d["model_id"] for d in discover_vector_dbs(terminology, db_dir=db_dir)]
            raise FileNotFoundError(
                f"No built {terminology.upper()} vector database for embed_model={target_model!r}. "
                f"Available models: {available}")

        with self._lock:
            bundle = self._model_bundles.get(target_model)
            if bundle is None:
                model_embedder = self._embedder_factory(target_model)
                s_usearch, s_vectors = resolve_vector_paths(
                    "snomed",
                    model_id=target_model,
                    db_dir=self.snomed.sqlite_path.parent,
                    for_build=False,
                )
                l_usearch, l_vectors = resolve_vector_paths(
                    "loinc",
                    model_id=target_model,
                    db_dir=self.loinc.sqlite_path.parent,
                    for_build=False,
                )
                i_usearch, i_vectors = resolve_vector_paths(
                    "icd10cm",
                    model_id=target_model,
                    db_dir=self.icd10cm.sqlite_path.parent,
                    for_build=False,
                )
                p_usearch, p_vectors = resolve_vector_paths(
                    "icd10pcs",
                    model_id=target_model,
                    db_dir=self.icd10pcs.sqlite_path.parent,
                    for_build=False,
                )
                r_usearch, r_vectors = resolve_vector_paths(
                    "rxnorm",
                    model_id=target_model,
                    db_dir=self.rxnorm.sqlite_path.parent,
                    for_build=False,
                )
                u_usearch, u_vectors = resolve_vector_paths(
                    "ucum",
                    model_id=target_model,
                    db_dir=self.ucum.sqlite_path.parent,
                    for_build=False,
                )
                i11_usearch, i11_vectors = resolve_vector_paths(
                    "icd11",
                    model_id=target_model,
                    db_dir=self.icd11.sqlite_path.parent,
                    for_build=False,
                )
                hpo_usearch, hpo_vectors = resolve_vector_paths(
                    "hpo",
                    model_id=target_model,
                    db_dir=self.hpo.sqlite_path.parent,
                    for_build=False,
                )
                hl7_usearch, hl7_vectors = resolve_vector_paths(
                    "hl7",
                    model_id=target_model,
                    db_dir=self.hl7.sqlite_path.parent,
                    for_build=False,
                )
                snomed_svc = SnomedService(
                    sqlite_path=self.snomed.sqlite_path,
                    usearch_path=s_usearch,
                    vectors_path=s_vectors,
                    embedder=model_embedder,
                    reranker=self.reranker,
                )
                loinc_svc = LoincService(
                    sqlite_path=self.loinc.sqlite_path,
                    usearch_path=l_usearch,
                    vectors_path=l_vectors,
                    embedder=model_embedder,
                    reranker=self.reranker,
                )
                icd10cm_svc = Icd10cmService(
                    sqlite_path=self.icd10cm.sqlite_path,
                    usearch_path=i_usearch,
                    vectors_path=i_vectors,
                    snomed_sqlite_path=self.snomed.sqlite_path,
                    embedder=model_embedder,
                    reranker=self.reranker,
                )
                icd10pcs_svc = Icd10pcsService(
                    sqlite_path=self.icd10pcs.sqlite_path,
                    usearch_path=p_usearch,
                    vectors_path=p_vectors,
                    embedder=model_embedder,
                    reranker=self.reranker,
                )
                rxnorm_svc = RxnormService(
                    sqlite_path=self.rxnorm.sqlite_path,
                    usearch_path=r_usearch,
                    vectors_path=r_vectors,
                    snomed_sqlite_path=self.snomed.sqlite_path,
                    embedder=model_embedder,
                    reranker=self.reranker,
                )
                ucum_svc = UcumService(
                    sqlite_path=self.ucum.sqlite_path,
                    usearch_path=u_usearch,
                    vectors_path=u_vectors,
                    embedder=model_embedder,
                    reranker=self.reranker,
                )
                icd11_svc = Icd11Service(
                    sqlite_path=self.icd11.sqlite_path,
                    usearch_path=i11_usearch,
                    vectors_path=i11_vectors,
                    embedder=model_embedder,
                    reranker=self.reranker,
                )
                hpo_svc = HpoService(
                    sqlite_path=self.hpo.sqlite_path,
                    usearch_path=hpo_usearch,
                    vectors_path=hpo_vectors,
                    embedder=model_embedder,
                    reranker=self.reranker,
                )
                hl7_svc = Hl7Service(
                    sqlite_path=self.hl7.sqlite_path,
                    usearch_path=hl7_usearch,
                    vectors_path=hl7_vectors,
                    embedder=model_embedder,
                    reranker=self.reranker,
                )
                bundle = (model_embedder, snomed_svc, loinc_svc, icd10cm_svc, icd10pcs_svc,
                          rxnorm_svc, ucum_svc, icd11_svc, hpo_svc, hl7_svc)
                self._model_bundles[target_model] = bundle

        idx_map = {
            "snomed": 1,
            "loinc": 2,
            "icd10cm": 3,
            "icd10pcs": 4,
            "rxnorm": 5,
            "ucum": 6,
            "icd11": 7,
            "hpo": 8,
            "hl7": 9,
        }
        return target_model, bundle[idx_map[terminology]]

    def available_models(self) -> dict[str, Any]:
        """List available built vector databases per terminology."""
        return {
            "default_embed_model": self.embed_model_id,
            "snomed": discover_vector_dbs("snomed", db_dir=self.snomed.sqlite_path.parent),
            "loinc": discover_vector_dbs("loinc", db_dir=self.loinc.sqlite_path.parent),
            "icd10cm": discover_vector_dbs("icd10cm", db_dir=self.icd10cm.sqlite_path.parent),
            "icd10pcs": discover_vector_dbs("icd10pcs", db_dir=self.icd10pcs.sqlite_path.parent),
            "rxnorm": discover_vector_dbs("rxnorm", db_dir=self.rxnorm.sqlite_path.parent),
            "ucum": discover_vector_dbs("ucum", db_dir=self.ucum.sqlite_path.parent),
            "icd11": discover_vector_dbs("icd11", db_dir=self.icd11.sqlite_path.parent),
            "hpo": discover_vector_dbs("hpo", db_dir=self.hpo.sqlite_path.parent),
            "hl7": discover_vector_dbs("hl7", db_dir=self.hl7.sqlite_path.parent),
        }

    def warmup(self, load_reranker: bool = DEFAULT_RERANK) -> None:
        """Eagerly load SQLite indexes, USearch maps, and neural models into memory."""
        if self.snomed.sqlite_path.exists():
            self.snomed.warm_cache()
        if self.loinc.sqlite_path.exists():
            self.loinc.warm_cache()
        if self.icd10cm.sqlite_path.exists():
            self.icd10cm.warm_cache()
        if self.icd10pcs.sqlite_path.exists():
            self.icd10pcs.warm_cache()
        if self.rxnorm.sqlite_path.exists():
            self.rxnorm.warm_cache()
        if self.ucum.sqlite_path.exists():
            self.ucum.warm_cache()
        if self.icd11.sqlite_path.exists() and self.icd11.vectors.index_path.exists():
            self.icd11.warm_cache()
        if self.hpo.sqlite_path.exists() and self.hpo.vectors.index_path.exists():
            self.hpo.warm_cache()
        if self.hl7.sqlite_path.exists() and self.hl7.vectors.index_path.exists():
            self.hl7.warm_cache()
        if hasattr(self.embedder, "load"):
            self.embedder.load()
        if load_reranker and hasattr(self.reranker, "load"):
            self.reranker.load()

    def query_snomed(
        self,
        text: str,
        k: int = DEFAULT_TOP_K,
        semantic_tag: str | None = None,
        top_hierarchy: str | None = None,
        has_icd10: bool | None = None,
        rerank: bool = DEFAULT_RERANK,
        rerank_candidates: int = DEFAULT_RERANK_CANDIDATES,
        embed_model: str | None = None,
    ) -> list[dict[str, Any]]:
        _, service = self._get_service_for_model("snomed", embed_model)
        return service.query(  # type: ignore[union-attr]
            text=text,
            k=k,
            semantic_tag=semantic_tag,
            top_hierarchy=top_hierarchy,
            has_icd10=has_icd10,
            rerank=rerank,
            rerank_candidates=rerank_candidates,
        )

    def query_loinc(
        self,
        text: str,
        k: int = DEFAULT_TOP_K,
        statuses: Sequence[str] | None = None,
        classtype: str | None = None,
        loinc_class: str | None = None,
        scale_typ: str | None = None,
        system: str | None = None,
        exclude_third_party_copyright: bool = False,
        rerank: bool = DEFAULT_RERANK,
        rerank_candidates: int = DEFAULT_RERANK_CANDIDATES,
        embed_model: str | None = None,
    ) -> list[dict[str, Any]]:
        _, service = self._get_service_for_model("loinc", embed_model)
        return service.query(  # type: ignore[union-attr]
            text=text,
            k=k,
            statuses=statuses,
            classtype=classtype,
            loinc_class=loinc_class,
            scale_typ=scale_typ,
            system=system,
            exclude_third_party_copyright=exclude_third_party_copyright,
            rerank=rerank,
            rerank_candidates=rerank_candidates,
        )

    def query_icd10cm(
        self,
        text: str,
        k: int = DEFAULT_TOP_K,
        chapter: str | None = None,
        section: str | None = None,
        billable_only: bool | None = None,
        has_7th_char: bool | None = None,
        rerank: bool = DEFAULT_RERANK,
        rerank_candidates: int = DEFAULT_RERANK_CANDIDATES,
        embed_model: str | None = None,
    ) -> list[dict[str, Any]]:
        _, service = self._get_service_for_model("icd10cm", embed_model)
        return service.query(  # type: ignore[union-attr]
            text=text,
            k=k,
            chapter=chapter,
            section=section,
            billable_only=billable_only,
            has_7th_char=has_7th_char,
            rerank=rerank,
            rerank_candidates=rerank_candidates,
        )

    def query_icd10pcs(
        self,
        text: str,
        k: int = DEFAULT_TOP_K,
        section: str | None = None,
        table: str | None = None,
        body_system: str | None = None,
        root_operation: str | None = None,
        approach: str | None = None,
        billable_only: bool | None = None,
        new_tech_group: int | None = None,
        is_addendum: bool | None = None,
        rerank: bool = DEFAULT_RERANK,
        rerank_candidates: int = DEFAULT_RERANK_CANDIDATES,
        embed_model: str | None = None,
    ) -> list[dict[str, Any]]:
        _, service = self._get_service_for_model("icd10pcs", embed_model)
        return service.query(  # type: ignore[union-attr]
            text=text,
            k=k,
            section=section,
            table=table,
            body_system=body_system,
            root_operation=root_operation,
            approach=approach,
            billable_only=billable_only,
            new_tech_group=new_tech_group,
            is_addendum=is_addendum,
            rerank=rerank,
            rerank_candidates=rerank_candidates,
        )

    def query_rxnorm(
        self,
        text: str,
        k: int = DEFAULT_TOP_K,
        tty: str | None = None,
        ttys: Sequence[str] | None = None,
        prescribable_only: bool | None = None,
        is_brand: bool | None = None,
        has_ndc: bool | None = None,
        rerank: bool = DEFAULT_RERANK,
        rerank_candidates: int = DEFAULT_RERANK_CANDIDATES,
        embed_model: str | None = None,
    ) -> list[dict[str, Any]]:
        _, service = self._get_service_for_model("rxnorm", embed_model)
        return service.query(  # type: ignore[union-attr]
            text=text,
            k=k,
            tty=tty,
            ttys=ttys,
            prescribable_only=prescribable_only,
            is_brand=is_brand,
            has_ndc=has_ndc,
            rerank=rerank,
            rerank_candidates=rerank_candidates,
        )

    def query_ucum(
        self,
        text: str,
        k: int = DEFAULT_TOP_K,
        entry_type: str | None = None,
        class_name: str | None = None,
        property_name: str | None = None,
        is_metric: bool | None = None,
        is_arbitrary: bool | None = None,
        is_special: bool | None = None,
        is_common: bool | None = None,
        rerank: bool = DEFAULT_RERANK,
        rerank_candidates: int = DEFAULT_RERANK_CANDIDATES,
        embed_model: str | None = None,
    ) -> list[dict[str, Any]]:
        _, service = self._get_service_for_model("ucum", embed_model)
        return service.query(  # type: ignore[union-attr]
            text=text,
            k=k,
            entry_type=entry_type,
            class_name=class_name,
            property_name=property_name,
            is_metric=is_metric,
            is_arbitrary=is_arbitrary,
            is_special=is_special,
            is_common=is_common,
            rerank=rerank,
            rerank_candidates=rerank_candidates,
        )

    def query_icd11(
        self,
        text: str,
        k: int = DEFAULT_TOP_K,
        chapter: str | None = None,
        primary_tabulation: bool | None = None,
        is_residual: bool | None = None,
        is_extension: bool | None = None,
        is_leaf: bool | None = None,
        exclude_residuals: bool = False,
        exclude_extension: bool = False,
        rerank: bool = DEFAULT_RERANK,
        rerank_candidates: int = DEFAULT_RERANK_CANDIDATES,
        embed_model: str | None = None,
    ) -> list[dict[str, Any]]:
        _, service = self._get_service_for_model("icd11", embed_model)
        return service.query(  # type: ignore[union-attr]
            text=text,
            k=k,
            chapter=chapter,
            primary_tabulation=primary_tabulation,
            is_residual=is_residual,
            is_extension=is_extension,
            is_leaf=is_leaf,
            exclude_residuals=exclude_residuals,
            exclude_extension=exclude_extension,
            rerank=rerank,
            rerank_candidates=rerank_candidates,
        )

    def query_hpo(
        self,
        text: str,
        k: int = DEFAULT_TOP_K,
        branch: str | None = None,
        organ_system: str | None = None,
        ancestor: str | None = None,
        leaf_only: bool | None = None,
        has_xref: bool | None = None,
        rerank: bool = DEFAULT_RERANK,
        rerank_candidates: int = DEFAULT_RERANK_CANDIDATES,
        embed_model: str | None = None,
    ) -> list[dict[str, Any]]:
        _, service = self._get_service_for_model("hpo", embed_model)
        return service.query(  # type: ignore[union-attr]
            text=text,
            k=k,
            branch=branch,
            organ_system=organ_system,
            ancestor=ancestor,
            leaf_only=leaf_only,
            has_xref=has_xref,
            rerank=rerank,
            rerank_candidates=rerank_candidates,
        )

    def query_hl7(
        self,
        text: str,
        k: int = DEFAULT_TOP_K,
        entry_type: str | None = None,
        domain: str | None = None,
        codesystem_id: str | None = None,
        valueset_id: str | None = None,
        status: str | None = None,
        active_only: bool | None = None,
        selectable_only: bool | None = None,
        content: str | None = None,
        oid: str | None = None,
        rerank: bool = DEFAULT_RERANK,
        rerank_candidates: int = DEFAULT_RERANK_CANDIDATES,
        embed_model: str | None = None,
    ) -> list[dict[str, Any]]:
        _, service = self._get_service_for_model("hl7", embed_model)
        return service.query(  # type: ignore[union-attr]
            text=text,
            k=k,
            entry_type=entry_type,
            domain=domain,
            codesystem_id=codesystem_id,
            valueset_id=valueset_id,
            status=status,
            active_only=active_only,
            selectable_only=selectable_only,
            content=content,
            oid=oid,
            rerank=rerank,
            rerank_candidates=rerank_candidates,
        )
