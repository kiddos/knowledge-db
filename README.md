# Bilingual SNOMED-CT, LOINC, ICD-10-CM, ICD-10-PCS & RxNorm Knowledge Databases and Query API

Embedded hybrid knowledge databases (SQLite relational/graph + FTS5 lexical + USearch `float16` dense vectors) and FastAPI query service for **SNOMED CT International Edition (2026-12-01)**, **LOINC (2.83)**, **ICD-10-CM (FY 2027)**, **ICD-10-PCS (FY 2027)**, and **RxNorm (2026-12-07)**, supporting **English** and **Traditional Chinese (`zh-TW`)** queries with **22–39 ms mean CPU-only query latency** and zero Docker dependencies.

## Architecture Overview

- **Embedding Models**: `Alibaba-NLP/gte-multilingual-base` (default, 768-d, `CLS` pooling; `float16` PyTorch on GPU for fast corpus indexing, and `onnx-community/gte-multilingual-base` FP32 `onnx/model.onnx` via ONNX Runtime on CPU with 1.00000 cosine parity). Additional model-specific USearch DBs (`NeuML/pubmedbert-base-embeddings`, `Qwen/Qwen3-Embedding-0.6B`, `intfloat/multilingual-e5-small`) are supported via `--embed-model` / `KNOWLEDGE_DB_EMBED_MODEL` and selectable per query.
- **Second-Stage Rerankers (Opt-In)**: `Qwen/Qwen3-Reranker-0.6B` (`float16`, defaults to `rerank=false` for sub-40 ms CPU latency; pass `rerank=true` when higher-precision reranking is needed) and `CrossEncoderReranker` (dual-backend ONNX Runtime CPU / PyTorch GPU-or-CPU supporting `Alibaba-NLP/gte-multilingual-reranker-base`, `jinaai/jina-reranker-v2-base-multilingual`, `BAAI/bge-reranker-v2-m3`, `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`, or custom Hugging Face / ONNX models via `--rerank-model` / `KNOWLEDGE_DB_RERANK_MODEL`).
- **Vector Store**: USearch `float16` HNSW inner-product indexes (`connectivity=32`, `expansion_search=384` restored on load; exact subset scan fallback for selective filters) + `.vectors.f16.npy` memmaps
- **Relational, Graph & Lexical Store**:
  - **SNOMED-CT** (`SNOMED-CT/db/snomed_20261201.sqlite`): Snapshot RF2 tables, materialized `concept_summary` for all `389,089` active concepts (`541,388` total), `description_fts` (CJK bigrams + English tokens), `Is-A` ancestor/descendant BFS traversal, defining attributes, `Is-A` graph centrality priors, `AssociationRefset` replacement links, and ICD-10 / CTV3 / ICD-O maps.
  - **LOINC** (`LOINC/db/loinc_2.83.sqlite`): Core + accessory tables (`Part`, `PanelsAndForms`, `GroupFile`, `ComponentHierarchyBySystem`, `AnswerList`, `ConsumerName`, `MapTo`, `PartRelatedCodeMapping`), OpenCC `s2twp` Taiwan Traditional Chinese conversion of `zhCN5LinguisticVariant.csv`, `loinc_fts` with Cross-Strait phrasing expansion & single-character analyte splitting, and `COMMON_TEST_RANK` / `COMMON_ORDER_RANK` / `universal_lab_orders` priors.
  - **ICD-10-CM** (`ICD10-CM/db/icd10cm_2027.sqlite`): FY 2027 tabular hierarchy (`22` chapters, `297` sections, `47,025` `<diag>` nodes), `46,780` indexed non-placeholder nodes (`icd10cm_summary`, using standalone `<desc>` for undiluted cross-lingual embeddings), `74,955` expanded `billable_codes` (with `508` `<sevenChrDef>` extension sets and `X` padding), `diag_notes` (`inclusionTerm`, `excludes1/2`, `codeFirst`, `useAdditionalCode`, `codeAlso`), `index_entries` (Alphabetic + External Cause indexes), `drug_table`, `neoplasm_table`, cleaned FY 2027 `conversion_table`, and `icd10cm_fts`.
  - **ICD-10-PCS** (`ICD10-PCS/db/icd10pcs_2027.sqlite`): FY 2027 CMS Order File (`17` sections, `920` 3-character table headers, `79,351` 7-character valid billable codes, `80,271` indexed records), `95` FY 2027 addenda additions (`order_addenda_2027.txt`), 7-axis decoding (Section, Body System, Root Operation, Body Part, Approach, Device, Qualifier), and `icd10pcs_fts`.
  - **RxNorm** (`RxNORM/db/rxnorm_20261207.sqlite`): NLM RxNorm 12/07/2026 Full Release (`230,946` total `RXNORM` concepts, `125,553` active indexed concepts, `82,013` prescribable concepts `CVF='4096'`), `SRL=0` public sources (`RXNORM`, `MTHSPL`, `VANDF`, `DRUGBANK`, `ATC`, `CVX`, `USP`, `MTHCMSFRF`) plus `SNOMEDCT_US` code links, `527,638` normalized 11-digit HIPAA `NDC` links, `1,690,010` drug-graph edges (`rxnorm_rel`), retired/merged `RXCUI` history, `rxnorm_fts`, and `prescribable`/`TTY`/`NDC`/`SPL` priors.

## Prerequisites & Data Layout

- **Python environment**: `.venv/` (Python 3.12.12 with `torch` CUDA 12.6, `onnxruntime`, `transformers`, `usearch`, `fastapi`, `uvicorn`, `opencc-python-reimplemented`, `python-dotenv`).
- **Raw datasets**:
  - `SNOMED-CT/data/SnomedCT_InternationalRF2_PRODUCTION_20261201T120000Z/Snapshot/`
  - `LOINC/data/` (`LoincTable/`, `AccessoryFiles/`)
  - `ICD10-CM/data/` (`icd10cm-table-and-index-2027.zip`, `ICD-10-CM-CONVERSION-TABLE-FY2027.xlsx`)
  - `ICD10-PCS/data/` (`icd10pcs_order_2027.txt`, `order_addenda_2027.txt`)
  - `RxNORM/data/` (`rrf/`, `prescribe/rrf/`)
- **Model cache**: `models/` (or override via `KNOWLEDGE_DB_MODELS_DIR`). Embedders and rerankers try `local_files_only=True` first and fall back to Hugging Face Hub if not cached.

---

## Generating the Knowledge Databases

Use `scripts/build_all.py` to build the SQLite databases, encode `search_doc` texts into `float16` memmaps, and construct USearch HNSW indexes.

### Full Build (SQLite + Vectors for All Terminologies)

```bash
.venv/bin/python scripts/build_all.py --target all
```

### Targeted or Staged Builds

```bash
# Build only SQLite + FTS5 relational/graph databases (CPU-only, no GPU needed)
.venv/bin/python scripts/build_all.py --target all --sqlite-only
.venv/bin/python scripts/build_all.py --target loinc --sqlite-only
.venv/bin/python scripts/build_all.py --target snomed --sqlite-only
.venv/bin/python scripts/build_all.py --target icd10cm --sqlite-only
.venv/bin/python scripts/build_all.py --target icd10pcs --sqlite-only
.venv/bin/python scripts/build_all.py --target rxnorm --sqlite-only

# Generate only vector embeddings + USearch indexes from existing SQLite summary tables
.venv/bin/python scripts/build_all.py --target loinc --vectors-only --batch-size 64 --chunk-size 4096
.venv/bin/python scripts/build_all.py --target snomed --vectors-only --batch-size 64 --chunk-size 4096
.venv/bin/python scripts/build_all.py --target icd10cm --vectors-only --batch-size 64 --chunk-size 4096
.venv/bin/python scripts/build_all.py --target icd10pcs --vectors-only --batch-size 64 --chunk-size 4096
.venv/bin/python scripts/build_all.py --target rxnorm --vectors-only --batch-size 64 --chunk-size 4096
```

### Build Options & Resumability

- `--target {all,snomed,loinc,icd10cm,icd10pcs,rxnorm}`: Select which terminology database(s) to build.
- `--sqlite-only` / `--vectors-only`: Run either the SQLite/FTS5 build or GPU vector indexing independently.
- `--embed-model`: Embedding model ID for vector DB build (writes `<prefix>.<model_slug>.{usearch,vectors.f16.npy,meta.json}`).
- `--batch-size` (default `64`) & `--chunk-size` (default `4096`): Vector encoding uses token-budget batching (`max_tokens_per_batch=8192` for GTE on GPU) to stay within 8 GB VRAM and writes `.ckpt.json` checkpoints after each chunk so interrupted runs resume automatically.
- `--device`: Optional device override (e.g. `cuda` or `cpu`).

### Built Database Footprint (`Alibaba-NLP/gte-multilingual-base`)

- `SNOMED-CT/db/`: `snomed_20261201.sqlite` (2.6 GiB), `snomed_20261201.Alibaba-NLP__gte-multilingual-base.usearch` (673 MiB), `snomed_20261201.Alibaba-NLP__gte-multilingual-base.vectors.f16.npy` (570 MiB)
- `LOINC/db/`: `loinc_2.83.sqlite` (1.1 GiB), `loinc_2.83.Alibaba-NLP__gte-multilingual-base.usearch` (195 MiB), `loinc_2.83.Alibaba-NLP__gte-multilingual-base.vectors.f16.npy` (165 MiB)
- `ICD10-CM/db/`: `icd10cm_2027.sqlite` (137 MiB), `icd10cm_2027.Alibaba-NLP__gte-multilingual-base.usearch` (81 MiB), `icd10cm_2027.Alibaba-NLP__gte-multilingual-base.vectors.f16.npy` (69 MiB)
- `ICD10-PCS/db/`: `icd10pcs_2027.sqlite` (99 MiB), `icd10pcs_2027.Alibaba-NLP__gte-multilingual-base.usearch` (139 MiB), `icd10pcs_2027.Alibaba-NLP__gte-multilingual-base.vectors.f16.npy` (118 MiB)
- `RxNORM/db/`: `rxnorm_20261207.sqlite` (450 MiB), `rxnorm_20261207.Alibaba-NLP__gte-multilingual-base.usearch` (218 MiB), `rxnorm_20261207.Alibaba-NLP__gte-multilingual-base.vectors.f16.npy` (184 MiB)

### Syncing Prebuilt Databases with Hugging Face Hub

Use `scripts/download_hf.py` (downloads anonymously from the public `kiddoos/knowledge-db` dataset without requiring `HF_TOKEN`) and `scripts/upload_hf.py` (reads `HF_TOKEN` and `HF_REPO_ID` from `.env` or environment variables):

```bash
# Download & verify prebuilt SQLite + vector DBs
.venv/bin/python scripts/download_hf.py --target all

# Upload prepared DBs (all targets and all built embedding models)
.venv/bin/python scripts/upload_hf.py --target all --all-models
```

---

## Starting the API Service

Launch the FastAPI server with `scripts/serve.py`:

```bash
.venv/bin/python scripts/serve.py --host 127.0.0.1 --port 8000 --warmup
```

- `--host` (default `127.0.0.1`): Bind address.
- `--port` (default `8000`): TCP port.
- `--workers` (default `1`): Number of Uvicorn worker processes.
- `--warmup`: Preloads SQLite indexes, USearch memmaps, and the default embedding model on startup so the first request has no cold-start delay.
- `--embed-model`: Default embedding model ID / vector DB to serve.
- `--rerank-model`: Default reranker model ID to serve (`Qwen/Qwen3-Reranker-0.6B` or a `CrossEncoderReranker` model ID).

Interactive OpenAPI / Swagger UI is available at `http://127.0.0.1:8000/docs`. See [API.md](file:///storage/knowledge-db/API.md) for the full REST API reference.

---

## API Endpoints & Usage Examples

### Top-k Query Endpoints

- `POST /api/v1/snomed/query` (alias: `POST /snomed/query`)
- `POST /api/v1/loinc/query` (alias: `POST /loinc/query`)
- `POST /api/v1/icd10cm/query` (alias: `POST /icd10cm/query`)
- `POST /api/v1/icd10pcs/query` (alias: `POST /icd10pcs/query`)
- `POST /api/v1/rxnorm/query` (alias: `POST /rxnorm/query`)
- `POST /api/v1/icd11/query` (alias: `POST /icd11/query`)

Queries default to `"rerank": false` for fast sub-40 ms CPU latency; set `"rerank": true` to enable optional second-stage reranker scoring.

```bash
# Query SNOMED-CT (Traditional Chinese, fast default)
curl -X POST http://127.0.0.1:8000/api/v1/snomed/query \
  -H "Content-Type: application/json" \
  -d '{"text": "第二型糖尿病", "k": 5, "semantic_tag": "disorder"}'

# Query LOINC (Traditional Chinese, opt-in reranking)
curl -X POST http://127.0.0.1:8000/api/v1/loinc/query \
  -H "Content-Type: application/json" \
  -d '{"text": "糖化血色素", "k": 5, "classtype": "1", "rerank": true}'

# Query ICD-10-CM (Traditional Chinese, leaf billable filter)
curl -X POST http://127.0.0.1:8000/api/v1/icd10cm/query \
  -H "Content-Type: application/json" \
  -d '{"text": "急性心肌梗塞", "k": 5, "billable_only": true}'

# Query ICD-10-PCS (Traditional Chinese, valid 7-char billable filter)
curl -X POST http://127.0.0.1:8000/api/v1/icd10pcs/query \
  -H "Content-Type: application/json" \
  -d '{"text": "冠狀動脈繞道手術", "k": 5, "billable_only": true}'

# Query RxNorm (English or NDC/ATC/RxCUI, prescribable filter)
curl -X POST http://127.0.0.1:8000/api/v1/rxnorm/query \
  -H "Content-Type: application/json" \
  -d '{"text": "acetaminophen 500 mg tablet", "k": 5, "prescribable_only": true}'
```

*(If `HTTP_PROXY` is set in your shell, pass `--noproxy 127.0.0.1` to `curl` or `httpx.Client(trust_env=False)` in Python.)*

### Knowledge Graph & Cross-Mapping Endpoints

- `GET /api/v1/snomed/concepts/{sctid}` — full concept details, descriptions, ancestors/descendants, defining attributes, ICD-10/simple maps, and historical replacement links
- `GET /api/v1/snomed/concepts/{sctid}/hierarchy?direction=both&max_depth=3&limit=50`
- `GET /api/v1/snomed/maps/icd10/{icd10_code}` — reverse lookup SNOMED CT concepts mapped to an ICD-10 target
- `GET /api/v1/loinc/codes/{loinc_num}` — full LOINC term, 6 axes, `zh_tw` axes, parts, SNOMED CT mappings, hierarchy, panels, groups, answer lists, and `MapTo`
- `GET /api/v1/loinc/panels/{loinc_num}` — panel membership expansion
- `GET /api/v1/loinc/maps/snomed/{sctid}` — reverse lookup LOINC terms mapped to a SNOMED CT concept
- `GET /api/v1/icd10cm/codes/{code}` — full ICD-10-CM code details (supports dotless and 7th-character billable codes), ancestors/children, clinical notes, `sevenChrDef` extensions, index entries, conversion history, and SNOMED CT cross-mappings
- `GET /api/v1/icd10cm/codes/{code}/hierarchy?direction=both&max_depth=3&limit=50`
- `GET /api/v1/icd10cm/conversion/{code}` — FY 2027 historical conversion lookup (`current <-> previous`)
- `GET /api/v1/icd10cm/drugs?q=...&limit=25` — search Table of Drugs and Chemicals
- `GET /api/v1/icd10cm/neoplasms?q=...&limit=25` — search Table of Neoplasms
- `GET /api/v1/icd10pcs/codes/{code}` — full ICD-10-PCS code or 3-character table header details, 7-axis breakdown, and addenda/new-tech flags
- `GET /api/v1/icd10pcs/codes/{code}/hierarchy?direction=both&limit=50` — section/table ancestors and 7-char valid code descendants
- `GET /api/v1/icd10pcs/range?start=...&end=...&billable_only=true&limit=200` — CMS tabular order range lookup
- `GET /api/v1/icd10pcs/addenda?section=...&limit=200` — FY 2027 Order File addenda additions
- `GET /api/v1/rxnorm/codes/{rxcui}` — full RxNorm concept details, synonyms, attributes, normalized NDCs, external mappings (`ATC`, `SNOMEDCT_US`, `DRUGBANK`, `VANDF`, `USP`, `CVX`), drug-graph relations, and retired/merged CUI resolution
- `GET /api/v1/rxnorm/codes/{rxcui}/relations?rela=...&limit=100` — outgoing RxNorm drug-graph relationships (`has_ingredient`, `has_tradename`, `dose_form_of`, `consists_of`, `inverse_isa`, etc.)
- `GET /api/v1/rxnorm/ndc/{ndc}?limit=50` — 11-digit HIPAA / hyphenated FDA NDC lookup
- `GET /api/v1/rxnorm/maps/snomed/{sctid}?limit=50` — reverse lookup RxNorm concepts mapped to a SNOMED CT concept
- `GET /api/v1/rxnorm/maps/atc/{atc_code}?limit=50` — reverse lookup RxNorm concepts mapped to an ATC code or prefix
- `GET /api/v1/icd11/chapters` — list all 28 ICD-11 MMS chapters (`01`–`26`, `V`, `X`)
- `GET /api/v1/icd11/codes/{code}` — full ICD-11 code, entity, or postcoordination lookup (bilingual `en` + `zh-TW`, definitions, inclusions, exclusions, index terms, postcoordination axes)
- `GET /api/v1/icd11/codes/{code}/hierarchy?direction=both&max_depth=3&limit=50`
- `GET /api/v1/icd11/entities/{entity_id}` — look up any chapter, block, residual, or category by WHO entity ID/tail
- `GET /api/v1/icd11/postcoordination?expr=...` — offline postcoordination expression parser & validator
- `GET /health`, `GET /api/v1/models`, & `GET /api/v1/stats`

### CLI & Python Client Usage

```bash
.venv/bin/python scripts/query.py snomed "急性心肌梗塞" -k 5
.venv/bin/python scripts/query.py loinc "血清肌酸酐" -k 5
.venv/bin/python scripts/query.py icd10cm "第二型糖尿病" -k 5
.venv/bin/python scripts/query.py icd10pcs "冠狀動脈繞道手術" -k 5 --billable-only
.venv/bin/python scripts/query.py rxnorm "acetaminophen" -k 5 --prescribable-only
.venv/bin/python scripts/query.py icd11 "第二型糖尿病" -k 5 --exclude-extension
```

```python
from knowledge_db.client import KnowledgeDBClient

client = KnowledgeDBClient()
snomed_hits = client.query_snomed("高血壓", k=5)
loinc_hits = client.query_loinc("空腹血糖 血清", k=5)
icd10cm_hits = client.query_icd10cm("急性心肌梗塞", k=5, billable_only=True)
icd10pcs_hits = client.query_icd10pcs("冠狀動脈繞道手術", k=5, billable_only=True)
rxnorm_hits = client.query_rxnorm("acetaminophen", k=5, prescribable_only=True)
icd11_hits = client.query_icd11("第二型糖尿病", k=5, exclude_extension=True)
```

---

## Testing & Benchmarking

```bash
# Run unit and FastAPI integration tests
.venv/bin/pytest -v

# Measure CPU-only latency & bilingual recall (165 runs across 55 EN + zh-TW queries per terminology)
.venv/bin/python scripts/benchmark_cpu.py --target all --mode no-rerank --repeat 3

# Evaluate bilingual benchmark (tests/benchmark_queries.json)
.venv/bin/python scripts/evaluate.py            # fast default (rerank=False)
.venv/bin/python scripts/evaluate.py --rerank   # opt-in Qwen3-Reranker-0.6B
```

### Measured CPU Performance (`Intel i7-9700`, ONNX Runtime FP32, `rerank=false`)

| Terminology | Mean Latency | p50 | p95 | Throughput | R@1 | R@5 | R@10 | MRR |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| SNOMED-CT (`n=55`) | `22.6 ms` | `21.4 ms` | `27.8 ms` | `44.3 QPS` | `70.91%` | `81.82%` | `89.09%` | `0.768` |
| LOINC (`n=55`) | `30.6 ms` | `25.0 ms` | `53.5 ms` | `32.7 QPS` | `87.27%` | `94.55%` | `94.55%` | `0.904` |
| ICD-10-CM (`n=21`) | `38.9 ms` | `35.9 ms` | `59.6 ms` | `25.7 QPS` | `66.67%` | `76.19%` | `85.71%` | `0.704` |
