"""Unit and FastAPI integration tests for HPO builder, service, and API."""

from __future__ import annotations

import pathlib

from fastapi.testclient import TestClient
import numpy as np
import pytest

from knowledge_db.api import create_app
from knowledge_db.client import KnowledgeDBClient
from knowledge_db.config import EMBED_DIM, resolve_vector_paths
from knowledge_db.hpo.builder import build_hpo_sqlite, build_hpo_vectors

_SYNTHETIC_OBO = """\
format-version: 1.2
data-version: hp/releases/test
ontology: hp.obo

[Term]
id: HP:0000001
name: All
comment: Root of all terms.

[Term]
id: HP:0000118
name: Phenotypic abnormality
def: "A phenotypic abnormality." [HPO:curators]
is_a: HP:0000001 ! All

[Term]
id: HP:0000005
name: Mode of inheritance
alt_id: HP:0001425
def: "The pattern in which a particular genetic trait is passed." [HPO:curators]
is_a: HP:0000001 ! All

[Term]
id: HP:0000007
name: Autosomal recessive inheritance
def: "A mode of inheritance that is observed for traits related to a gene on an autosome." [HPO:curators]
synonym: "Autosomal recessive" EXACT []
is_a: HP:0000005 ! Mode of inheritance

[Term]
id: HP:0000707
name: Abnormality of the nervous system
def: "An abnormality of the nervous system." [HPO:curators]
is_a: HP:0000118 ! Phenotypic abnormality

[Term]
id: HP:0001626
name: Abnormality of the cardiovascular system
is_a: HP:0000118 ! Phenotypic abnormality

[Term]
id: HP:0001250
name: Seizure
alt_id: HP:0002373
def: "A seizure is an intermittent abnormality of nervous system physiology." [HPO:curators]
comment: Seizures may be focal or generalized.
synonym: "Seizures" EXACT layperson []
synonym: "Epileptic seizure" EXACT []
xref: MEDDRA:10039906
is_a: HP:0000707 ! Abnormality of the nervous system

[Term]
id: HP:0002069
name: Bilateral tonic-clonic seizure
def: "A generalized tonic-clonic seizure." [HPO:curators]
synonym: "Grand mal seizure" RELATED layperson []
is_a: HP:0001250 ! Seizure

[Term]
id: HP:0001629
name: Ventricular septal defect
def: "A hole between the two bottom chambers of the heart." [HPO:curators]
synonym: "VSD" EXACT abbreviation []
xref: Fyler:1300
xref: ICD-10:Q21.0
is_a: HP:0001626 ! Abnormality of the cardiovascular system

[Term]
id: HP:0001425
name: obsolete Heterogeneous
is_obsolete: true
replaced_by: HP:0000005

[Term]
id: HP:0099999
name: obsolete Old seizure term
is_obsolete: true
consider: HP:0001250
"""


class _FakeEmbedder:
    model_id = "fake-hpo-embedding"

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
def hpo_client(tmp_path: pathlib.Path) -> KnowledgeDBClient:
    data_dir = tmp_path / "hpo_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "hp.obo").write_text(_SYNTHETIC_OBO, encoding="utf-8")

    db_dir = tmp_path / "hpo_db"
    db_dir.mkdir(parents=True, exist_ok=True)
    sqlite_path = db_dir / "hpo_20261209.sqlite"
    embedder = _FakeEmbedder()
    usearch_path, vectors_path = resolve_vector_paths(
        "hpo",
        model_id=embedder.model_id,
        db_dir=db_dir,
        for_build=True,
    )
    active_count = build_hpo_sqlite(data_dir=data_dir, sqlite_path=sqlite_path)
    assert active_count == 9
    build_hpo_vectors(
        sqlite_path=sqlite_path,
        vectors_path=vectors_path,
        usearch_path=usearch_path,
        embedder=embedder,
        batch_size=8,
        chunk_size=64,
    )
    return KnowledgeDBClient(
        hpo_sqlite_path=sqlite_path,
        hpo_usearch_path=usearch_path,
        hpo_vectors_path=vectors_path,
        embedder=embedder,
    )


def test_hpo_stats_query_and_filters(hpo_client: KnowledgeDBClient) -> None:
    stats = hpo_client.hpo.stats()
    assert stats["total_terms"] == 11
    assert stats["active_terms_indexed"] == 9
    assert stats["obsolete_terms"] == 2

    # Exact code match (canonical, colonless, alt_id, and xref)
    res_exact = hpo_client.query_hpo("HP:0001629", k=3)
    assert res_exact and res_exact[0]["code"] == "HP:0001629"
    assert res_exact[0]["scores"]["exact_match"] is True

    res_alt = hpo_client.query_hpo("0002373", k=3)
    assert res_alt and res_alt[0]["code"] == "HP:0001250"
    assert res_alt[0]["scores"]["exact_match"] is True

    res_xref = hpo_client.query_hpo("ICD-10:Q21.0", k=3)
    assert res_xref and res_xref[0]["code"] == "HP:0001629"

    # Lexical / semantic search + filters
    res_seizure = hpo_client.query_hpo("Seizure",
                                       k=5,
                                       organ_system="Abnormality of the nervous system")
    assert any(r["code"] == "HP:0001250" for r in res_seizure)
    assert all(
        "Abnormality of the nervous system" in r["branches"]["organ_system"] for r in res_seizure)

    res_leaf = hpo_client.query_hpo("seizure", k=5, ancestor="HP:0001250", leaf_only=True)
    assert [r["code"] for r in res_leaf] == ["HP:0002069"]

    res_inh = hpo_client.query_hpo("Autosomal recessive", k=3, branch="Mode of inheritance")
    assert res_inh and res_inh[0]["code"] == "HP:0000007"

    res_has_xref = hpo_client.query_hpo("defect", k=5, has_xref=True)
    assert all(r["xrefs"] for r in res_has_xref)


def test_hpo_term_hierarchy_and_xref_lookup(hpo_client: KnowledgeDBClient) -> None:
    # alt_id redirect
    term = hpo_client.hpo.get_term("HP:0001425")
    assert term is not None
    assert term["id"] == "HP:0000005"
    assert term["resolved_from_alt_id"] == "HP:0001425"
    assert term["is_obsolete"] is False

    # Obsolete term with consider
    obs = hpo_client.hpo.get_term("HP:0099999")
    assert obs is not None
    assert obs["is_obsolete"] is True
    assert obs["consider"] == ["HP:0001250"]

    # Ancestors & descendants
    anc = hpo_client.hpo.get_hierarchy("HP:0002069", direction="ancestors", max_depth=5)
    assert anc is not None
    anc_ids = {n["id"] for n in anc["nodes"]}
    assert {"HP:0001250", "HP:0000707", "HP:0000118", "HP:0000001"} <= anc_ids

    desc = hpo_client.hpo.get_hierarchy("HP:0001250", direction="descendants", max_depth=2)
    assert desc is not None
    assert [n["id"] for n in desc["nodes"]] == ["HP:0002069"]

    # Reverse xref lookup
    xr = hpo_client.hpo.lookup_xref("ICD-10:Q21.0")
    assert len(xr["matches"]) == 1
    assert xr["matches"][0]["id"] == "HP:0001629"

    xr_bare = hpo_client.hpo.lookup_xref("10039906")
    assert len(xr_bare["matches"]) == 1
    assert xr_bare["matches"][0]["id"] == "HP:0001250"


def test_hpo_fastapi_endpoints(hpo_client: KnowledgeDBClient) -> None:
    app = create_app(hpo_client)
    with TestClient(app) as tc:
        health = tc.get("/health").json()
        assert health["hpo_ready"] is True

        stats = tc.get("/api/v1/stats").json()
        assert stats["hpo"]["active_terms_indexed"] == 9

        q = tc.post("/api/v1/hpo/query", json={"text": "Ventricular septal defect", "k": 3})
        assert q.status_code == 200
        body = q.json()
        assert body["terminology"] == "HPO"
        assert body["results"][0]["code"] == "HP:0001629"

        q_legacy = tc.post("/hpo/query", json={"text": "HP:0000007", "k": 1})
        assert q_legacy.status_code == 200
        assert q_legacy.json()["results"][0]["code"] == "HP:0000007"

        term_resp = tc.get("/api/v1/hpo/terms/HP:0001250")
        assert term_resp.status_code == 200
        assert term_resp.json()["name"] == "Seizure"

        anc_resp = tc.get("/api/v1/hpo/terms/HP:0002069/ancestors")
        assert anc_resp.status_code == 200
        assert any(n["id"] == "HP:0001250" for n in anc_resp.json()["nodes"])

        desc_resp = tc.get("/api/v1/hpo/terms/HP:0001250/descendants")
        assert desc_resp.status_code == 200
        assert desc_resp.json()["nodes"][0]["id"] == "HP:0002069"

        xref_resp = tc.get("/api/v1/hpo/xref/ICD-10:Q21.0")
        assert xref_resp.status_code == 200
        assert xref_resp.json()["matches"][0]["id"] == "HP:0001629"

        branches_resp = tc.get("/api/v1/hpo/branches")
        assert branches_resp.status_code == 200
        assert len(branches_resp.json()["top_branches"]) >= 2

        missing = tc.get("/api/v1/hpo/terms/HP:9998887")
        assert missing.status_code == 404
