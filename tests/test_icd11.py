"""Unit and FastAPI integration tests for ICD-11 builder, postcoordination, service, and API."""

from __future__ import annotations

import csv
import json
import pathlib
import sqlite3

from fastapi.testclient import TestClient
import numpy as np
import pytest

from knowledge_db.api import create_app
from knowledge_db.client import KnowledgeDBClient
from knowledge_db.config import EMBED_DIM, resolve_vector_paths
from knowledge_db.icd11.builder import build_icd11_sqlite, build_icd11_vectors


class _FakeEmbedder:
    model_id = "fake-icd11-embedding"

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


def _write_synthetic_icd11_fixture(data_dir: pathlib.Path) -> pathlib.Path:
    data_dir.mkdir(parents=True, exist_ok=True)
    header = [
        "Foundation URI",
        "Linearization URI",
        "Code",
        "BlockId",
        "Title",
        "ClassKind",
        "DepthInKind",
        "IsResidual",
        "ChapterNo",
        "BrowserLink",
        "isLeaf",
        "noOfNonResidualChildren",
        "Primary tabulation",
        "Grouping1",
        "Grouping2",
        "Grouping3",
        "Grouping4",
        "Grouping5",
        "Version:2026 Dec 12 - 18:58 UTC",
    ]
    rows = [
        [
            "http://id.who.int/icd/entity/1435254666",
            "http://id.who.int/icd/release/11/mms/1435254666",
            "",
            "",
            "Certain infectious or parasitic diseases",
            "chapter",
            "1",
            "False",
            "01",
            '=hyperlink("https://icd.who.int/dev11/l-m/en#/http%3A%2F%2Fid.who.int%2Ficd%2Fentity%2F1435254666","browser")',
            "False",
            "2",
            "",
            "",
            "",
            "",
            "",
            "",
        ],
        [
            "http://id.who.int/icd/entity/588616678",
            "http://id.who.int/icd/release/11/mms/588616678",
            "",
            "BlockL1-1A0",
            "- Gastroenteritis or colitis of infectious origin",
            "block",
            "1",
            "False",
            "01",
            '=hyperlink("https://icd.who.int/dev11/l-m/en#/http%3A%2F%2Fid.who.int%2Ficd%2Fentity%2F588616678","browser")',
            "False",
            "2",
            "",
            "",
            "",
            "",
            "",
            "",
        ],
        [
            "http://id.who.int/icd/entity/257068234",
            "http://id.who.int/icd/release/11/mms/257068234",
            "1A00",
            "",
            "- - Cholera",
            "category",
            "1",
            "False",
            "01",
            '=hyperlink("https://icd.who.int/dev11/l-m/en#/http%3A%2F%2Fid.who.int%2Ficd%2Fentity%2F257068234","browser")',
            "True",
            "0",
            "True",
            "BlockL1-1A0",
            "",
            "",
            "",
            "",
        ],
        [
            "http://id.who.int/icd/entity/344162786",
            "http://id.who.int/icd/release/11/mms/344162786",
            "1A03",
            "",
            "- - Intestinal infections due to Escherichia coli",
            "category",
            "1",
            "False",
            "01",
            '=hyperlink("https://icd.who.int/dev11/l-m/en#/http%3A%2F%2Fid.who.int%2Ficd%2Fentity%2F344162786","browser")',
            "False",
            "1",
            "True",
            "BlockL1-1A0",
            "",
            "",
            "",
            "",
        ],
        [
            "http://id.who.int/icd/entity/2099226249",
            "http://id.who.int/icd/release/11/mms/2099226249",
            "1A03.0",
            "",
            "- - - Enteropathogenic Escherichia coli infection",
            "category",
            "2",
            "False",
            "01",
            '=hyperlink("https://icd.who.int/dev11/l-m/en#/http%3A%2F%2Fid.who.int%2Ficd%2Fentity%2F2099226249","browser")',
            "True",
            "0",
            "True",
            "BlockL1-1A0",
            "",
            "",
            "",
            "",
        ],
        [
            "",
            "http://id.who.int/icd/release/11/mms/344162786/other",
            "1A03.Y",
            "",
            "- - - Other specified intestinal infections due to Escherichia coli",
            "category",
            "2",
            "True",
            "01",
            '=hyperlink("https://icd.who.int/dev11/l-m/en#/http%3A%2F%2Fid.who.int%2Ficd%2Fentity%2F344162786%2Fmms%2Fother","browser")',
            "True",
            "0",
            "True",
            "BlockL1-1A0",
            "",
            "",
            "",
            "",
        ],
        [
            "",
            "http://id.who.int/icd/release/11/mms/1561949126/other",
            "_NOCODEASSIGNED",
            "",
            "- - - Intestinal infections due to other specified Salmonella",
            "category",
            "2",
            "True",
            "01",
            '=hyperlink("https://icd.who.int/dev11/l-m/en#/http%3A%2F%2Fid.who.int%2Ficd%2Fentity%2F1561949126%2Fmms%2Fother","browser")',
            "True",
            "0",
            "True",
            "BlockL1-1A0",
            "",
            "",
            "",
            "",
        ],
        [
            "http://id.who.int/icd/entity/1473673350",
            "http://id.who.int/icd/release/11/mms/1473673350",
            "",
            "",
            "Neoplasms",
            "chapter",
            "1",
            "False",
            "02",
            '=hyperlink("https://icd.who.int/dev11/l-m/en#/http%3A%2F%2Fid.who.int%2Ficd%2Fentity%2F1473673350","browser")',
            "False",
            "1",
            "",
            "",
            "",
            "",
            "",
            "",
        ],
        [
            "http://id.who.int/icd/entity/152069362",
            "http://id.who.int/icd/release/11/mms/152069362",
            "2A20.4",
            "",
            "- Polycythaemia vera",
            "category",
            "1",
            "False",
            "02",
            '=hyperlink("https://icd.who.int/dev11/l-m/en#/http%3A%2F%2Fid.who.int%2Ficd%2Fentity%2F152069362","browser")',
            "True",
            "0",
            "True",
            "",
            "",
            "",
            "",
            "",
        ],
        [
            "http://id.who.int/icd/entity/979408586",
            "http://id.who.int/icd/release/11/mms/979408586",
            "",
            "",
            "Extension Codes",
            "chapter",
            "1",
            "False",
            "X",
            '=hyperlink("https://icd.who.int/dev11/l-m/en#/http%3A%2F%2Fid.who.int%2Ficd%2Fentity%2F979408586","browser")',
            "False",
            "2",
            "",
            "",
            "",
            "",
            "",
            "",
        ],
        [
            "http://id.who.int/icd/entity/1221199813",
            "http://id.who.int/icd/release/11/mms/1221199813",
            "XH0453",
            "",
            "- Polycythaemia vera",
            "category",
            "1",
            "False",
            "X",
            '=hyperlink("https://icd.who.int/dev11/l-m/en#/http%3A%2F%2Fid.who.int%2Ficd%2Fentity%2F1221199813","browser")',
            "True",
            "0",
            "False",
            "",
            "",
            "",
            "",
            "",
        ],
        [
            "http://id.who.int/icd/entity/1234567890",
            "http://id.who.int/icd/release/11/mms/1234567890",
            "XN62R",
            "",
            "- Vibrio cholerae",
            "category",
            "1",
            "False",
            "X",
            '=hyperlink("https://icd.who.int/dev11/l-m/en#/http%3A%2F%2Fid.who.int%2Ficd%2Fentity%2F1234567890","browser")',
            "True",
            "0",
            "False",
            "",
            "",
            "",
            "",
            "",
        ],
    ]

    txt_path = data_dir / "SimpleTabulation-ICD-11-MMS-en.txt"
    with txt_path.open("w", encoding="utf-8-sig", newline="\r\n") as fh:
        fh.write("\t".join(header) + "\n")
        for r in rows:
            out_cells = []
            for idx, val in enumerate(r):
                if idx in (4, 9):
                    escaped = val.replace('"', '""')
                    out_cells.append(f'"{escaped}"')
                else:
                    out_cells.append(val)
            fh.write("\t".join(out_cells) + "\n")

    cache_path = data_dir / "api_cache_2026-01.sqlite"
    conn = sqlite3.connect(str(cache_path))
    conn.execute("CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    conn.execute("""
        CREATE TABLE mms_entities (
            tail TEXT PRIMARY KEY,
            linearization_uri TEXT NOT NULL,
            foundation_uri TEXT NOT NULL,
            local_code TEXT NOT NULL,
            status_en INTEGER NOT NULL,
            json_en TEXT NOT NULL,
            status_zh INTEGER NOT NULL,
            json_zh TEXT NOT NULL,
            fetched_at TEXT NOT NULL
        )
        """)
    conn.execute("INSERT INTO metadata VALUES ('release_id', '2026-01')")

    cache_entries = [
        (
            "257068234",
            "http://id.who.int/icd/release/11/mms/257068234",
            "http://id.who.int/icd/entity/257068234",
            "1A00",
            200,
            json.dumps({
                "title": {
                    "@language": "en",
                    "@value": "Cholera"
                },
                "definition": {
                    "@language": "en",
                    "@value": "Acute secretory diarrhoea caused by Vibrio cholerae."
                },
                "fullySpecifiedName": {
                    "@language": "en",
                    "@value": "Intestinal infection due to Vibrio cholerae"
                },
                "inclusion": [{
                    "label": {
                        "@language": "en",
                        "@value": "cholera syndrome"
                    }
                }],
                "exclusion": [{
                    "label": {
                        "@language": "en",
                        "@value": "typhoid fever"
                    }
                }],
                "indexTerm": [{
                    "label": {
                        "@language": "en",
                        "@value": "asiatic cholera"
                    }
                }],
                "postcoordinationScale": [{
                    "axisName": "http://id.who.int/icd/schema/infectiousAgent",
                    "requiredPostcoordination": "false",
                    "allowMultipleValues": "AllowAlways",
                    "scaleEntity": ["http://id.who.int/icd/release/11/2026-01/mms/1234567890"],
                }],
            }),
            200,
            json.dumps({
                "title": {
                    "@language": "zh",
                    "@value": "霍乱"
                },
                "definition": {
                    "@language": "zh",
                    "@value": "由霍乱弧菌引起的急性肠道感染。"
                },
                "inclusion": [{
                    "label": {
                        "@language": "zh",
                        "@value": "霍乱综合征"
                    }
                }],
                "indexTerm": [{
                    "label": {
                        "@language": "zh",
                        "@value": "真性霍乱"
                    }
                }],
            }),
        ),
        (
            "152069362",
            "http://id.who.int/icd/release/11/mms/152069362",
            "http://id.who.int/icd/entity/152069362",
            "2A20.4",
            200,
            json.dumps({
                "title": {
                    "@language": "en",
                    "@value": "Polycythaemia vera"
                },
                "definition": {
                    "@language": "en",
                    "@value": "Myeloproliferative neoplasm with elevated red cell mass."
                },
            }),
            200,
            json.dumps({
                "title": {
                    "@language": "zh",
                    "@value": "真性红细胞增多症"
                },
            }),
        ),
        (
            "1221199813",
            "http://id.who.int/icd/release/11/mms/1221199813",
            "http://id.who.int/icd/entity/1221199813",
            "XH0453",
            200,
            json.dumps({
                "title": {
                    "@language": "en",
                    "@value": "Polycythaemia vera"
                },
            }),
            200,
            json.dumps({
                "title": {
                    "@language": "zh",
                    "@value": "真性红细胞增多症"
                },
            }),
        ),
        (
            "1234567890",
            "http://id.who.int/icd/release/11/mms/1234567890",
            "http://id.who.int/icd/entity/1234567890",
            "XN62R",
            200,
            json.dumps({
                "title": {
                    "@language": "en",
                    "@value": "Vibrio cholerae"
                },
            }),
            200,
            json.dumps({
                "title": {
                    "@language": "zh",
                    "@value": "霍乱弧菌"
                },
            }),
        ),
    ]
    for tail, lin_uri, f_uri, code, st_en, j_en, st_zh, j_zh in cache_entries:
        conn.execute(
            "INSERT INTO mms_entities VALUES (?, ?, ?, ?, ?, ?, ?, ?, '2026-12-13T00:00:00+00:00')",
            (tail, lin_uri, f_uri, code, st_en, j_en, st_zh, j_zh),
        )
    conn.commit()
    conn.close()
    return cache_path


@pytest.fixture()
def icd11_client(tmp_path: pathlib.Path) -> KnowledgeDBClient:
    data_dir = tmp_path / "icd11_data"
    cache_path = _write_synthetic_icd11_fixture(data_dir)
    db_dir = tmp_path / "icd11_db"
    db_dir.mkdir(parents=True, exist_ok=True)
    sqlite_path = db_dir / "icd11_20261212.sqlite"
    embedder = _FakeEmbedder()
    usearch_path, vectors_path = resolve_vector_paths(
        "icd11",
        model_id=embedder.model_id,
        db_dir=db_dir,
        for_build=True,
    )
    build_icd11_sqlite(data_dir=data_dir, sqlite_path=sqlite_path, api_cache_path=cache_path)
    build_icd11_vectors(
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
        ucum_sqlite_path=tmp_path / "missing_ucum.sqlite",
        icd11_sqlite_path=sqlite_path,
        icd11_usearch_path=usearch_path,
        icd11_vectors_path=vectors_path,
        embedder=embedder,
    )


def test_icd11_build_bilingual_and_query(icd11_client: KnowledgeDBClient) -> None:
    stats = icd11_client.icd11.stats()
    assert stats["chapters"] == 3
    assert stats["total_nodes"] == 12
    assert stats["indexed_nodes"] == 7  # skips 3 chapters, 1 block, 1 _NOCODEASSIGNED
    assert stats["residual_codes"] == 1
    assert stats["extension_codes"] == 2

    # Bilingual OpenCC s2twp conversion check: 真性红细胞增多症 -> 真性紅細胞增多症
    pv = icd11_client.icd11.get_code("2A20.4")
    assert pv is not None
    assert pv["title_zh_tw"] == "真性紅細胞增多症"

    # Domain prior places Ch 02 primary disease 2A20.4 ahead of Ch X XH0453 for identical title
    poly_res = icd11_client.query_icd11("Polycythaemia vera", k=5)
    assert [r["code"] for r in poly_res[:2]] == ["2A20.4", "XH0453"]

    # Dotless code exact lookup (1A030 -> 1A03.0)
    dotless_res = icd11_client.query_icd11("1A030", k=3)
    assert dotless_res[0]["code"] == "1A03.0"
    assert dotless_res[0]["scores"]["exact_match"] is True

    # Chinese query via zh-TW index term / title, plus Taiwan <-> Mainland bridging (紅血球 -> 紅細胞)
    zh_res = icd11_client.query_icd11("霍亂", k=3)
    assert zh_res[0]["code"] == "1A00"
    tw_bridge = icd11_client.query_icd11("真性紅血球增多症", k=3, exclude_extension=True)
    assert tw_bridge[0]["code"] == "2A20.4"

    # Exclusions are NOT indexed into FTS (searching 'typhoid fever' does not lexical-match 1A00)
    typhoid_hits = icd11_client.query_icd11("typhoid fever", k=5)
    assert all(r["scores"]["lexical"] is None for r in typhoid_hits)

    # Filters: exclude_extension + exclude_residuals
    ch1_core = icd11_client.query_icd11(
        "Escherichia coli",
        k=5,
        chapter="1",
        exclude_residuals=True,
        exclude_extension=True,
    )
    assert ch1_core
    assert all(r["chapter_no"] == "01" and not r["is_residual"] and not r["is_extension"]
               for r in ch1_core)


def test_icd11_hierarchy_entities_and_postcoordination(icd11_client: KnowledgeDBClient) -> None:
    hier = icd11_client.icd11.get_hierarchy("1A03", direction="both", max_depth=3)
    assert hier is not None
    assert [a["class_kind"] for a in hier["ancestors"]] == ["block", "chapter"]
    assert {d["code"] for d in hier["descendants"]} == {"1A03.0", "1A03.Y", "_NOCODEASSIGNED"}

    # Residual entity lookup by tail
    res_ent = icd11_client.icd11.get_entity("344162786/other")
    assert res_ent is not None
    assert res_ent["code"] == "1A03.Y"
    assert res_ent["is_residual"] is True

    # Postcoordination expression parsing (stem & extension)
    parsed = icd11_client.icd11.parse_postcoordination("1A00&XN62R")
    assert parsed["valid"] is True
    assert parsed["is_postcoordinated"] is True
    assert parsed["normalized_expression"] == "1A00&XN62R"
    assert parsed["clusters"][0]["stem"]["title_zh_tw"] == "霍亂"
    assert parsed["clusters"][0]["extensions"][0]["title_en"] == "Vibrio cholerae"
    assert parsed["clusters"][0]["allowed_postcoordination_axes"][0]["axis"] == "infectiousAgent"


def test_icd11_fastapi_endpoints(icd11_client: KnowledgeDBClient) -> None:
    app = create_app(client=icd11_client, warmup_on_startup=False)
    with TestClient(app) as http:
        health = http.get("/health")
        assert health.status_code == 200
        assert health.json()["icd11_ready"] is True

        stats = http.get("/api/v1/stats")
        assert stats.status_code == 200
        assert stats.json()["icd11"]["indexed_nodes"] == 7

        q = http.post("/api/v1/icd11/query", json={"text": "霍亂", "k": 3})
        assert q.status_code == 200
        assert q.json()["terminology"] == "ICD-11"
        assert q.json()["results"][0]["code"] == "1A00"

        alias_q = http.post("/icd11/query", json={"text": "1A030", "k": 3})
        assert alias_q.status_code == 200
        assert alias_q.json()["results"][0]["code"] == "1A03.0"

        chapters = http.get("/api/v1/icd11/chapters")
        assert chapters.status_code == 200
        assert chapters.json()["count"] == 3

        code_resp = http.get("/api/v1/icd11/codes/1A00")
        assert code_resp.status_code == 200
        assert code_resp.json()["title_zh_tw"] == "霍亂"

        hier_resp = http.get("/api/v1/icd11/codes/1A03/hierarchy")
        assert hier_resp.status_code == 200
        assert len(hier_resp.json()["descendants"]) == 3

        ent_resp = http.get("/api/v1/icd11/entities/344162786/other")
        assert ent_resp.status_code == 200
        assert ent_resp.json()["code"] == "1A03.Y"

        pc_resp = http.get("/api/v1/icd11/postcoordination", params={"expr": "1A00&XN62R"})
        assert pc_resp.status_code == 200
        assert pc_resp.json()["valid"] is True

        cluster_resp = http.get("/api/v1/icd11/codes/2A20.4/1A00&XN62R")
        assert cluster_resp.status_code == 200
        assert cluster_resp.json()["cluster_count"] == 2
