"""Unit and FastAPI integration tests for HL7 THO builder, service, and REST API."""

from __future__ import annotations

import pathlib

from fastapi.testclient import TestClient
import numpy as np
import pytest

from knowledge_db.api import create_app
from knowledge_db.client import KnowledgeDBClient
from knowledge_db.config import EMBED_DIM, HL7_DATA_DIR, resolve_vector_paths
from knowledge_db.hl7.builder import build_hl7_sqlite, build_hl7_vectors


class _FakeEmbedder:
    model_id = "fake-hl7-embedding"

    def encode(
        self,
        texts,
        batch_size=64,
        sort_by_length=True,
        return_dtype=np.float16,
    ):
        vecs = np.zeros((len(texts), EMBED_DIM), dtype=np.float32)
        for i, text in enumerate(texts):
            low = text.lower()
            for j in range(len(low)):
                ch = ord(low[j]) % EMBED_DIM
                vecs[i, ch] += 1.0
                if j + 1 < len(low):
                    bg = (ord(low[j]) * 131 + ord(low[j + 1])) % EMBED_DIM
                    vecs[i, bg] += 2.0
            norm = np.linalg.norm(vecs[i])
            if norm > 0:
                vecs[i] /= norm
        return vecs.astype(return_dtype)

    def encode_query(self, query: str, instruction: str) -> np.ndarray:
        return self.encode([query], return_dtype=np.float32)[0]


@pytest.fixture(scope="module")
def hl7_client(tmp_path_factory: pytest.TempPathFactory) -> KnowledgeDBClient:
    db_dir = tmp_path_factory.mktemp("hl7_db")
    sqlite_path = db_dir / "hl7_7.5.0.sqlite"
    embedder = _FakeEmbedder()
    usearch_path, vectors_path = resolve_vector_paths(
        "hl7",
        model_id=embedder.model_id,
        db_dir=db_dir,
        for_build=True,
    )
    build_hl7_sqlite(data_dir=HL7_DATA_DIR, sqlite_path=sqlite_path)
    build_hl7_vectors(
        sqlite_path=sqlite_path,
        vectors_path=vectors_path,
        usearch_path=usearch_path,
        embedder=embedder,
        embed_model=embedder.model_id,
    )
    return KnowledgeDBClient(
        snomed_sqlite_path=db_dir / "missing_snomed.sqlite",
        loinc_sqlite_path=db_dir / "missing_loinc.sqlite",
        icd10cm_sqlite_path=db_dir / "missing_icd10cm.sqlite",
        icd10pcs_sqlite_path=db_dir / "missing_icd10pcs.sqlite",
        rxnorm_sqlite_path=db_dir / "missing_rxnorm.sqlite",
        ucum_sqlite_path=db_dir / "missing_ucum.sqlite",
        icd11_sqlite_path=db_dir / "missing_icd11.sqlite",
        hpo_sqlite_path=db_dir / "missing_hpo.sqlite",
        hl7_sqlite_path=sqlite_path,
        hl7_usearch_path=usearch_path,
        hl7_vectors_path=vectors_path,
        embedder=embedder,
    )


def test_hl7_stats_and_hybrid_queries(hl7_client: KnowledgeDBClient) -> None:
    stats = hl7_client.hl7.stats()
    assert stats["package_name"] == "hl7.terminology"
    assert stats["package_version"] == "7.5.0"
    assert stats["codesystems"] == 935
    assert stats["valuesets"] == 2540
    assert stats["concepts"] == 20476
    assert stats["namingsystems"] == 705
    assert stats["v2_tables"] == 628
    assert stats["total_indexed"] == 23951
    assert stats["valueset_expanded_rows"] > 50000

    # Exact qualified concept code match
    res = hl7_client.query_hl7("v3-ActCode#ACCTRECEIVABLE", k=5)
    assert res
    assert res[0]["record_id"] == "concept:v3-ActCode#ACCTRECEIVABLE"
    assert res[0]["scores"]["exact_match"] is True

    # Filter by entry_type and domain
    vs_hits = hl7_client.query_hl7("Administrative Sex", k=5, entry_type="valueset", domain="v2")
    assert vs_hits
    assert all(r["entry_type"] == "valueset" and r["domain"] == "v2" for r in vs_hits)
    assert any(r["resource_id"] == "v2-0001" for r in vs_hits)

    # Filter concepts by expanded ValueSet membership
    enc_hits = hl7_client.query_hl7(
        "emergency",
        k=5,
        valueset_id="v3-ActEncounterCode",
        selectable_only=True,
    )
    assert enc_hits
    assert all(r["entry_type"] == "concept" and r["is_selectable"] for r in enc_hits)
    assert any(r["code"] == "EMER" for r in enc_hits)


def test_hl7_hierarchy_valueset_expand_v2_and_oid(hl7_client: KnowledgeDBClient) -> None:
    # Unified subsumedBy hierarchy on v3-ActCode
    concept = hl7_client.hl7.get_concept("v3-ActCode", "ACCTRECEIVABLE")
    assert concept is not None
    assert any(
        p["code"] == "_ActAccountCode" and p["source"] == "subsumedBy" for p in concept["parents"])

    hier = hl7_client.hl7.get_concept_hierarchy("v3-ActCode",
                                                "ACCTRECEIVABLE",
                                                direction="ancestors")
    assert hier is not None
    assert any(a["code"] == "_ActAccountCode" for a in hier["ancestors"])

    # Nested hierarchy on conceptdomains
    cd_hier = hl7_client.hl7.get_concept_hierarchy("conceptdomains",
                                                   "ActCredentialedCareProvisionPersonCode",
                                                   direction="ancestors")
    assert cd_hier is not None
    assert any(a["code"] == "ActCode" for a in cd_hier["ancestors"])

    # Materialized ValueSet expansion (is-a + exclude)
    exp = hl7_client.hl7.expand_valueset("v3-ActEncounterCode", filter_text="EMER")
    assert exp is not None
    assert any(item["code"] == "EMER" for item in exp["contains"])

    # V2 table lookup with numeric normalization
    v2 = hl7_client.hl7.lookup_v2_table("1")
    assert v2 is not None
    assert v2["table_id"] == "0001"
    assert v2["display"] == "Administrative Sex"
    assert v2["has_codesystem"] is True

    # OID resolution across CodeSystem / ValueSet / NamingSystem
    oid_cs = hl7_client.hl7.lookup_oid("urn:oid:2.16.840.1.113883.5.4")
    assert oid_cs is not None
    assert any(c["id"] == "v3-ActCode" for c in oid_cs["codesystems"])

    oid_ns = hl7_client.hl7.lookup_oid("2.16.840.1.113883.6.96")
    assert oid_ns is not None
    assert any(n["id"] == "v3-snomed-CT" for n in oid_ns["namingsystems"])


def test_hl7_fastapi_endpoints(hl7_client: KnowledgeDBClient) -> None:
    app = create_app(client=hl7_client, warmup_on_startup=False)
    with TestClient(app) as tc:
        health = tc.get("/health")
        assert health.status_code == 200
        assert health.json()["hl7_ready"] is True

        stats = tc.get("/api/v1/stats")
        assert stats.status_code == 200
        assert stats.json()["hl7"]["codesystems"] == 935

        q = tc.post(
            "/api/v1/hl7/query",
            json={
                "text": "v3-ActCode#EMER",
                "k": 5,
                "entry_type": "concept"
            },
        )
        assert q.status_code == 200
        body = q.json()
        assert body["terminology"] == "HL7"
        assert body["results"][0]["code"] == "EMER"

        cs_resp = tc.get("/api/v1/hl7/codesystems/v2-0001")
        assert cs_resp.status_code == 200
        assert cs_resp.json()["id"] == "v2-0001"

        c_resp = tc.get("/api/v1/hl7/codesystems/v3-ActCode/concepts/ACCTRECEIVABLE")
        assert c_resp.status_code == 200
        assert c_resp.json()["code"] == "ACCTRECEIVABLE"

        h_resp = tc.get("/api/v1/hl7/codesystems/v3-ActCode/concepts/ACCTRECEIVABLE/hierarchy")
        assert h_resp.status_code == 200
        assert any(a["code"] == "_ActAccountCode" for a in h_resp.json()["ancestors"])

        vs_resp = tc.get("/api/v1/hl7/valuesets/v3-ActEncounterCode")
        assert vs_resp.status_code == 200
        assert vs_resp.json()["expanded_count"] > 0

        exp_resp = tc.get("/api/v1/hl7/valuesets/v3-ActEncounterCode/expand?count=10")
        assert exp_resp.status_code == 200
        assert exp_resp.json()["total"] > 0

        v2_resp = tc.get("/api/v1/hl7/v2-tables/0001")
        assert v2_resp.status_code == 200
        assert v2_resp.json()["table_id"] == "0001"

        oid_resp = tc.get("/api/v1/hl7/oid/2.16.840.1.113883.6.96")
        assert oid_resp.status_code == 200
        assert oid_resp.json()["namingsystems"][0]["id"] == "v3-snomed-CT"

        missing = tc.get("/api/v1/hl7/codesystems/does-not-exist")
        assert missing.status_code == 404
