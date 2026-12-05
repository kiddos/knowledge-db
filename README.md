# Bilingual SNOMED-CT & LOINC Knowledge Databases and Query API

Embedded hybrid knowledge databases (SQLite relational/graph + FTS5 lexical + USearch `float16` dense vectors) and FastAPI query service for **SNOMED CT International Edition (2023-01-31)** and **LOINC (2.83)**, supporting **English** and **Traditional Chinese (`zh-TW`)** queries on a local GPU (RTX 2080 SUPER, 8 GB VRAM) with zero Docker dependencies.

## Architecture Overview

- **Embedding Model**: `Qwen/Qwen3-Embedding-0.6B` (`float16`, 1024-d, instruction-aware)
- **Second-Stage Reranker**: `Qwen/Qwen3-Reranker-0.6B` (`float16`, toggleable via `rerank=true|false`)
- **Vector Store**: USearch `float16` inner-product indexes + `.vectors.f16.npy` memmaps (`exact=True` search / subset dot-product)
- **Relational, Graph & Lexical Store**:
  - **SNOMED-CT** (`SNOMED-CT/db/snomed_20230131.sqlite`): Snapshot RF2 tables, materialized `concept_summary` for all `359,110` active concepts, `description_fts` (CJK bigrams + English tokens), `Is-A` ancestor/descendant BFS traversal, defining attributes, `Is-A` graph centrality priors, `AssociationRefset` replacement links, and ICD-10 / CTV3 / ICD-O maps.
  - **LOINC** (`LOINC/db/loinc_2.83.sqlite`): Core + accessory tables (`Part`, `PanelsAndForms`, `GroupFile`, `ComponentHierarchyBySystem`, `AnswerList`, `ConsumerName`, `MapTo`, `PartRelatedCodeMapping`), OpenCC `s2twp` Taiwan Traditional Chinese conversion of `zhCN5LinguisticVariant.csv`, `loinc_fts` with Cross-Strait medical phrasing expansion, and `COMMON_TEST_RANK` / `COMMON_ORDER_RANK` / `universal_lab_orders` priors.

## Prerequisites & Data Layout

- **Python environment**: `.venv/` (Python 3.12.12 with `torch` CUDA 12.6, `transformers`, `usearch`, `fastapi`, `uvicorn`, `opencc-python-reimplemented`).
- **Raw datasets**:
  - `SNOMED-CT/data/SnomedCT_InternationalRF2_PRODUCTION_20230131T120000Z/Snapshot/`
  - `LOINC/data/` (`LoincTable/`, `AccessoryFiles/`)
- **Model cache**: `models/` (or override via `KNOWLEDGE_DB_MODELS_DIR`). `Qwen3Embedder` and `Qwen3Reranker` try `local_files_only=True` first and fall back to Hugging Face Hub if not cached.

---

## Generating the Knowledge Databases

Use `scripts/build_all.py` to build the SQLite databases, encode `search_doc` texts into `float16` memmaps, and construct USearch HNSW indexes.

### Full Build (SQLite + Vectors for Both Terminologies)

```bash
.venv/bin/python scripts/build_all.py --target all
```

### Targeted or Staged Builds

```bash
# Build only SQLite + FTS5 relational/graph databases (CPU-only, no GPU needed)
.venv/bin/python scripts/build_all.py --target all --sqlite-only
.venv/bin/python scripts/build_all.py --target loinc --sqlite-only
.venv/bin/python scripts/build_all.py --target snomed --sqlite-only

# Generate only vector embeddings + USearch indexes from existing SQLite summary tables
.venv/bin/python scripts/build_all.py --target loinc --vectors-only --batch-size 96 --chunk-size 4096
.venv/bin/python scripts/build_all.py --target snomed --vectors-only --batch-size 96 --chunk-size 4096
```

### Build Options & Resumability

- `--target {all,snomed,loinc}`: Select which terminology database(s) to build.
- `--sqlite-only` / `--vectors-only`: Run either the SQLite/FTS5 build or GPU vector indexing independently.
- `--batch-size` (default `96`) & `--chunk-size` (default `4096`): Vector encoding uses token-budget batching (`max_tokens_per_batch=16384`, `use_cache=False`) to stay within 8 GB VRAM and writes `.ckpt.json` checkpoints after each chunk so interrupted runs resume automatically.
- `--device`: Optional PyTorch device override (e.g. `cuda` or `cpu`).

### Built Database Footprint

- `SNOMED-CT/db/`: `snomed_20230131.sqlite` (2.4 GiB), `snomed_20230131.usearch` (753 MiB), `snomed_20230131.vectors.f16.npy` (702 MiB)
- `LOINC/db/`: `loinc_2.83.sqlite` (1.1 GiB), `loinc_2.83.usearch` (236 MiB), `loinc_2.83.vectors.f16.npy` (220 MiB)

---

## Starting the API Service

Launch the FastAPI server with `scripts/serve.py`:

```bash
.venv/bin/python scripts/serve.py --host 127.0.0.1 --port 8000 --warmup
```

- `--host` (default `127.0.0.1`): Bind address.
- `--port` (default `8000`): TCP port.
- `--warmup`: Preloads SQLite indexes, USearch memmaps, `Qwen3-Embedding-0.6B`, and `Qwen3-Reranker-0.6B` on startup so the first request has no cold-start delay.

Interactive OpenAPI / Swagger UI is available at `http://127.0.0.1:8000/docs`.

---

## API Endpoints & Usage Examples

### Top-k Query Endpoints

- `POST /api/v1/snomed/query` (alias: `POST /snomed/query`)
- `POST /api/v1/loinc/query` (alias: `POST /loinc/query`)

```bash
# Query SNOMED-CT (Traditional Chinese)
curl -X POST http://127.0.0.1:8000/api/v1/snomed/query \
  -H "Content-Type: application/json" \
  -d '{"text": "第二型糖尿病", "k": 5, "semantic_tag": "disorder", "rerank": true}'

# Query LOINC (Traditional Chinese)
curl -X POST http://127.0.0.1:8000/api/v1/loinc/query \
  -H "Content-Type: application/json" \
  -d '{"text": "糖化血色素", "k": 5, "classtype": "1", "rerank": true}'
```

*(If `HTTP_PROXY` is set in your shell, pass `--noproxy 127.0.0.1` to `curl` or `httpx.Client(trust_env=False)` in Python.)*

### Knowledge Graph & Cross-Mapping Endpoints

- `GET /api/v1/snomed/concepts/{sctid}` — full concept details, descriptions, ancestors/descendants, defining attributes, ICD-10/simple maps, and historical replacement links
- `GET /api/v1/snomed/concepts/{sctid}/hierarchy?direction=both&max_depth=3&limit=50`
- `GET /api/v1/snomed/maps/icd10/{icd10_code}` — reverse lookup SNOMED CT concepts mapped to an ICD-10 target
- `GET /api/v1/loinc/codes/{loinc_num}` — full LOINC term, 6 axes, `zh_tw` axes, parts, SNOMED CT mappings, hierarchy, panels, groups, answer lists, and `MapTo`
- `GET /api/v1/loinc/panels/{loinc_num}` — panel membership expansion
- `GET /api/v1/loinc/maps/snomed/{sctid}` — reverse lookup LOINC terms mapped to a SNOMED CT concept
- `GET /health` & `GET /api/v1/stats`

### CLI & Python Client Usage

```bash
.venv/bin/python scripts/query.py snomed "急性心肌梗塞" -k 5
.venv/bin/python scripts/query.py loinc "血清肌酸酐" -k 5
```

```python
from knowledge_db.client import KnowledgeDBClient

client = KnowledgeDBClient()
snomed_hits = client.query_snomed("高血壓", k=5)
loinc_hits = client.query_loinc("空腹血糖 血清", k=5)
```

---

## Testing & Benchmarking

```bash
# Run unit and FastAPI integration tests
.venv/bin/pytest -v

# Evaluate bilingual benchmark (tests/benchmark_queries.json)
.venv/bin/python scripts/evaluate.py
.venv/bin/python scripts/evaluate.py --no-rerank
```
