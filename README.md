# Bilingual SNOMED-CT, LOINC & ICD-10-CM Knowledge Databases and Query API

Embedded hybrid knowledge databases (SQLite relational/graph + FTS5 lexical + USearch `float16` dense vectors) and FastAPI query service for **SNOMED CT International Edition (2023-01-31)**, **LOINC (2.83)**, and **ICD-10-CM (FY 2027)**, supporting **English** and **Traditional Chinese (`zh-TW`)** queries with **22–39 ms mean CPU-only query latency** and zero Docker dependencies.

## Architecture Overview

- **Embedding Model**: `Alibaba-NLP/gte-multilingual-base` (768-d, `CLS` pooling; `float16` PyTorch on GPU for fast corpus indexing, and `onnx-community/gte-multilingual-base` FP32 `onnx/model.onnx` via ONNX Runtime on CPU with 1.00000 cosine parity)
- **Second-Stage Reranker (Opt-In)**: `Qwen/Qwen3-Reranker-0.6B` (`float16`, defaults to `rerank=false` for sub-40 ms CPU latency; pass `rerank=true` when higher-precision cross-encoder reranking is needed)
- **Vector Store**: USearch `float16` HNSW inner-product indexes (`connectivity=32`, `expansion_search=384` restored on load; exact subset scan fallback for selective filters) + `.vectors.f16.npy` memmaps
- **Relational, Graph & Lexical Store**:
  - **SNOMED-CT** (`SNOMED-CT/db/snomed_20230131.sqlite`): Snapshot RF2 tables, materialized `concept_summary` for all `359,110` active concepts, `description_fts` (CJK bigrams + English tokens), `Is-A` ancestor/descendant BFS traversal, defining attributes, `Is-A` graph centrality priors, `AssociationRefset` replacement links, and ICD-10 / CTV3 / ICD-O maps.
  - **LOINC** (`LOINC/db/loinc_2.83.sqlite`): Core + accessory tables (`Part`, `PanelsAndForms`, `GroupFile`, `ComponentHierarchyBySystem`, `AnswerList`, `ConsumerName`, `MapTo`, `PartRelatedCodeMapping`), OpenCC `s2twp` Taiwan Traditional Chinese conversion of `zhCN5LinguisticVariant.csv`, `loinc_fts` with Cross-Strait phrasing expansion & single-character analyte splitting, and `COMMON_TEST_RANK` / `COMMON_ORDER_RANK` / `universal_lab_orders` priors.
  - **ICD-10-CM** (`ICD10-CM/db/icd10cm_2027.sqlite`): FY 2027 tabular hierarchy (`22` chapters, `297` sections, `47,025` `<diag>` nodes), `46,780` indexed non-placeholder nodes (`icd10cm_summary`, using standalone `<desc>` for undiluted cross-lingual embeddings), `74,955` expanded `billable_codes` (with `508` `<sevenChrDef>` extension sets and `X` padding), `diag_notes` (`inclusionTerm`, `excludes1/2`, `codeFirst`, `useAdditionalCode`, `codeAlso`), `index_entries` (Alphabetic + External Cause indexes), `drug_table`, `neoplasm_table`, cleaned FY 2027 `conversion_table`, and `icd10cm_fts`.

## Prerequisites & Data Layout

- **Python environment**: `.venv/` (Python 3.12.12 with `torch` CUDA 12.6, `onnxruntime`, `transformers`, `usearch`, `fastapi`, `uvicorn`, `opencc-python-reimplemented`).
- **Raw datasets**:
  - `SNOMED-CT/data/SnomedCT_InternationalRF2_PRODUCTION_20230131T120000Z/Snapshot/`
  - `LOINC/data/` (`LoincTable/`, `AccessoryFiles/`)
  - `ICD10-CM/data/` (`icd10cm-table-and-index-2027.zip`, `ICD-10-CM-CONVERSION-TABLE-FY2027.xlsx`)
- **Model cache**: `models/` (or override via `KNOWLEDGE_DB_MODELS_DIR`). `GteMultilingualEmbedder`, `Qwen3Embedder`, and `Qwen3Reranker` try `local_files_only=True` first and fall back to Hugging Face Hub if not cached.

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

# Generate only vector embeddings + USearch indexes from existing SQLite summary tables
.venv/bin/python scripts/build_all.py --target loinc --vectors-only --batch-size 64 --chunk-size 4096
.venv/bin/python scripts/build_all.py --target snomed --vectors-only --batch-size 64 --chunk-size 4096
.venv/bin/python scripts/build_all.py --target icd10cm --vectors-only --batch-size 64 --chunk-size 4096
```

### Build Options & Resumability

- `--target {all,snomed,loinc,icd10cm}`: Select which terminology database(s) to build.
- `--sqlite-only` / `--vectors-only`: Run either the SQLite/FTS5 build or GPU vector indexing independently.
- `--batch-size` (default `64`) & `--chunk-size` (default `4096`): Vector encoding uses token-budget batching (`max_tokens_per_batch=8192` for GTE on GPU) to stay within 8 GB VRAM and writes `.ckpt.json` checkpoints after each chunk so interrupted runs resume automatically.
- `--device`: Optional device override (e.g. `cuda` or `cpu`).

### Built Database Footprint

- `SNOMED-CT/db/`: `snomed_20230131.sqlite` (2.4 GiB), `snomed_20230131.usearch` (621 MiB), `snomed_20230131.vectors.f16.npy` (527 MiB)
- `LOINC/db/`: `loinc_2.83.sqlite` (1.1 GiB), `loinc_2.83.usearch` (195 MiB), `loinc_2.83.vectors.f16.npy` (165 MiB)
- `ICD10-CM/db/`: `icd10cm_2027.sqlite` (137 MiB), `icd10cm_2027.Alibaba-NLP__gte-multilingual-base.usearch` (81 MiB), `icd10cm_2027.Alibaba-NLP__gte-multilingual-base.vectors.f16.npy` (69 MiB)

---

## Starting the API Service

Launch the FastAPI server with `scripts/serve.py`:

```bash
.venv/bin/python scripts/serve.py --host 127.0.0.1 --port 8000 --warmup
```

- `--host` (default `127.0.0.1`): Bind address.
- `--port` (default `8000`): TCP port.
- `--warmup`: Preloads SQLite indexes, USearch memmaps, and the default embedding model on startup so the first request has no cold-start delay.

Interactive OpenAPI / Swagger UI is available at `http://127.0.0.1:8000/docs`.

---

## API Endpoints & Usage Examples

### Top-k Query Endpoints

- `POST /api/v1/snomed/query` (alias: `POST /snomed/query`)
- `POST /api/v1/loinc/query` (alias: `POST /loinc/query`)
- `POST /api/v1/icd10cm/query` (alias: `POST /icd10cm/query`)

Queries default to `"rerank": false` for fast sub-40 ms CPU latency; set `"rerank": true` to enable optional second-stage `Qwen3-Reranker-0.6B` scoring.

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
- `GET /health`, `GET /api/v1/models`, & `GET /api/v1/stats`

### CLI & Python Client Usage

```bash
.venv/bin/python scripts/query.py snomed "急性心肌梗塞" -k 5
.venv/bin/python scripts/query.py loinc "血清肌酸酐" -k 5
.venv/bin/python scripts/query.py icd10cm "第二型糖尿病" -k 5
```

```python
from knowledge_db.client import KnowledgeDBClient

client = KnowledgeDBClient()
snomed_hits = client.query_snomed("高血壓", k=5)
loinc_hits = client.query_loinc("空腹血糖 血清", k=5)
icd10_hits = client.query_icd10cm("急性心肌梗塞", k=5, billable_only=True)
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
