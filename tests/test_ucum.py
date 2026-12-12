"""Unit and FastAPI integration tests for UCUM builder, parser/converter, service, and API."""

from __future__ import annotations

import pathlib

from fastapi.testclient import TestClient
import numpy as np
import pytest

from knowledge_db.api import create_app
from knowledge_db.client import KnowledgeDBClient
from knowledge_db.config import EMBED_DIM, UCUM_DATA_DIR, resolve_vector_paths
from knowledge_db.ucum.builder import build_ucum_sqlite, build_ucum_vectors


class _FakeEmbedder:
    model_id = "fake-ucum-embedding"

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


@pytest.fixture()
def ucum_client(tmp_path: pathlib.Path) -> KnowledgeDBClient:
    db_dir = tmp_path / "ucum_db"
    db_dir.mkdir(parents=True, exist_ok=True)
    sqlite_path = db_dir / "ucum_2.3.sqlite"
    embedder = _FakeEmbedder()
    usearch_path, vectors_path = resolve_vector_paths(
        "ucum",
        model_id=embedder.model_id,
        db_dir=db_dir,
        for_build=True,
    )
    build_ucum_sqlite(data_dir=UCUM_DATA_DIR, sqlite_path=sqlite_path)
    build_ucum_vectors(
        sqlite_path=sqlite_path,
        vectors_path=vectors_path,
        usearch_path=usearch_path,
        embedder=embedder,
        embed_model=embedder.model_id,
    )
    return KnowledgeDBClient(
        snomed_sqlite_path=tmp_path / "missing_snomed.sqlite",
        loinc_sqlite_path=tmp_path / "missing_loinc.sqlite",
        icd10cm_sqlite_path=tmp_path / "missing_icd10cm.sqlite",
        icd10pcs_sqlite_path=tmp_path / "missing_icd10pcs.sqlite",
        rxnorm_sqlite_path=tmp_path / "missing_rxnorm.sqlite",
        ucum_sqlite_path=sqlite_path,
        ucum_usearch_path=usearch_path,
        ucum_vectors_path=vectors_path,
        embedder=embedder,
    )


def test_ucum_stats_and_hybrid_query(ucum_client: KnowledgeDBClient) -> None:
    stats = ucum_client.ucum.stats()
    assert stats["version"] == "2.3"
    assert stats["prefixes"] == 24
    assert stats["essence_units"] == 320
    assert stats["common_units"] == 848
    assert stats["total_indexed"] == 1192

    # Exact code match
    res = ucum_client.query_ucum("mg/dL", k=5)
    assert res
    assert res[0]["code"] == "mg/dL"
    assert res[0]["scores"]["exact_match"] is True

    # Filter by entry_type
    prefixes = ucum_client.query_ucum("kilo", k=5, entry_type="prefix")
    assert prefixes
    assert all(r["entry_type"] == "prefix" for r in prefixes)
    assert prefixes[0]["code"] == "k"


def test_ucum_code_lookup_cs_and_ci(ucum_client: KnowledgeDBClient) -> None:
    # Case-sensitive match for 'l' vs 'L'
    cs_l = ucum_client.ucum.get_code("l", case_sensitive=True)
    assert cs_l is not None
    assert cs_l["matched_mode"] == "case-sensitive"
    assert [u["code"] for u in cs_l["units"]] == ["l"]

    # Case-insensitive collision for 'L' -> returns both 'L' and 'l'
    ci_l = ucum_client.ucum.get_code("L", case_sensitive=False)
    assert ci_l is not None
    assert ci_l["matched_mode"] == "case-insensitive"
    assert {u["code"] for u in ci_l["units"]} == {"l", "L"}

    # Duplicate common-unit code 'nmol/mmol{creat}' returns both rows
    cu = ucum_client.ucum.get_code("nmol/mmol{creat}")
    assert cu is not None
    assert len(cu["common_units"]) == 2


def test_ucum_validate_and_convert(ucum_client: KnowledgeDBClient) -> None:
    # Compound expression with annotation + power-of-ten + forward-ref units
    v1 = ucum_client.ucum.validate("nmol/mmol{creat}")
    assert v1["valid"] is True
    assert v1["annotations"] == ["creat"]
    assert v1["is_dimensionless"] is True

    v2 = ucum_client.ucum.validate("10*3/uL")
    assert v2["valid"] is True
    assert v2["dim_str"] == "L-3"

    # Forward-referenced v2.3 unit [acr_ft]
    v3 = ucum_client.ucum.validate("[acr_ft]")
    assert v3["valid"] is True
    assert v3["dim_str"] == "L3"

    # Bad expression
    bad = ucum_client.ucum.validate("not_a_unit/foo")
    assert bad["valid"] is False

    # Linear conversion: 100 mg/dL == 1.0 g/L
    conv = ucum_client.ucum.convert(100.0, "mg/dL", "g/L")
    assert conv["result"] == pytest.approx(1.0)
    assert conv["special_conversion"] is False

    # Special temperature conversion: 100 Cel == 212 [degF]
    temp = ucum_client.ucum.convert(100.0, "Cel", "[degF]")
    assert temp["result"] == pytest.approx(212.0)
    assert temp["special_conversion"] is True

    # Incompatible dimensions -> ValueError
    with pytest.raises(ValueError, match="Incompatible dimensions"):
        ucum_client.ucum.convert(1.0, "mg/dL", "m/s")

    # Arbitrary units -> ValueError
    with pytest.raises(ValueError, match="arbitrary"):
        ucum_client.ucum.convert(1.0, "[IU]", "[UA]")


def test_ucum_fastapi_endpoints(ucum_client: KnowledgeDBClient) -> None:
    app = create_app(client=ucum_client, warmup_on_startup=False)
    with TestClient(app) as http:
        health = http.get("/health")
        assert health.status_code == 200
        assert health.json()["ucum_ready"] is True

        stats = http.get("/api/v1/stats")
        assert stats.status_code == 200
        assert stats.json()["ucum"]["total_indexed"] == 1192

        q = http.post("/api/v1/ucum/query", json={"text": "mg/dL", "k": 3})
        assert q.status_code == 200
        payload = q.json()
        assert payload["terminology"] == "UCUM"
        assert payload["results"][0]["code"] == "mg/dL"

        # Route with '/' inside code
        code_resp = http.get("/api/v1/ucum/codes/mg/dL")
        assert code_resp.status_code == 200
        assert code_resp.json()["common_units"][0]["code"] == "mg/dL"

        val_resp = http.get("/api/v1/ucum/validate", params={"expr": "mg/dL"})
        assert val_resp.status_code == 200
        assert val_resp.json()["valid"] is True

        conv_resp = http.get(
            "/api/v1/ucum/convert",
            params={
                "value": 100,
                "from_expr": "mg/dL",
                "to_expr": "g/L"
            },
        )
        assert conv_resp.status_code == 200
        assert conv_resp.json()["result"] == pytest.approx(1.0)

        bad_conv = http.get(
            "/api/v1/ucum/convert",
            params={
                "value": 1,
                "from_expr": "m",
                "to_expr": "s"
            },
        )
        assert bad_conv.status_code == 422

        pref_resp = http.get("/api/v1/ucum/prefixes")
        assert pref_resp.status_code == 200
        assert pref_resp.json()["count"] == 24

        cls_resp = http.get("/api/v1/ucum/classes")
        assert cls_resp.status_code == 200
        assert len(cls_resp.json()["classes"]) == 21
