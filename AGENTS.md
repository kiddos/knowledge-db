# AGENTS.md

Guidance for coding agents working in `/storage/knowledge-db`.

## Project Overview

This repository provides embedded, zero-Docker bilingual (**English + Traditional Chinese `zh-TW`**) knowledge databases and a FastAPI query service for **SNOMED CT International Edition (2023-01-31)**, **LOINC (2.83)**, and **ICD-10-CM (FY 2027)**.

Each terminology has its own SQLite database (relational/graph tables + FTS5 lexical index) and USearch `float16` dense vector store:
- **Embeddings**: `Alibaba-NLP/gte-multilingual-base` (768-d, `CLS` pooling, PyTorch `float16` on GPU for index building and `onnx-community/gte-multilingual-base` `onnx/model.onnx` FP32 via ONNX Runtime on CPU). Legacy `Qwen/Qwen3-Embedding-0.6B` and `intfloat/multilingual-e5-small` remain selectable via `KNOWLEDGE_DB_EMBED_MODEL`.
- **Reranker**: `Qwen/Qwen3-Reranker-0.6B` (`float16`, default `rerank=false` for fast CPU serving; opt-in via `rerank=true`, computing `last_hidden_state[:, -1, :]` + `lm_head` to avoid full-sequence logit memory spikes).
- **Hybrid Retrieval**: USearch HNSW (`exact=False`, `expansion_search=384` restored on load; exact subset fallback for selective filters) + two-phase (`AND` priority, `OR` backfill) SQLite FTS5 BM25 + LOINC single-character CJK chemical analyte variants & `common_bonus` lexical boosting + weighted RRF (`prior_weight=0.075`) + domain priors (`Is-A` child-count graph centrality for SNOMED-CT; `COMMON_TEST_RANK` / `COMMON_ORDER_RANK` / `universal_lab_orders` for LOINC; pure RRF with exact dotless/7th-char code matching for ICD-10-CM).

---

## Repository Layout

- `src/knowledge_db/`
  - `config.py`: Dataset/DB/model paths, `EMBED_DIM = 768`, `DEFAULT_RERANK = False`, `MAX_TOP_K = 100`, rerank instructions.
  - `text_utils.py`: OpenCC (`s2twp` / `tw2s`), CJK bigram + English FTS5 tokenizer, Cross-Strait medical phrasing expansion, and CJK lab analyte unigram splitting (`expand_query_variants`).
  - `embeddings.py`: Thread-safe `GteMultilingualEmbedder`, `MultilingualE5Embedder`, `Qwen3Embedder`, `Qwen3Reranker`, and `create_embedder` with token-budget batching (`max_tokens_per_batch=8192` for GTE on GPU, ONNX Runtime FP32 on CPU).
  - `hybrid.py`: `VectorStore` (USearch + `.vectors.f16.npy` mmap), `run_fts_search`, `fuse_rrf`, `run_hybrid_retrieval`, `encode_corpus_to_memmap`.
  - `snomed/` (`builder.py`, `service.py`): SNOMED-CT RF2 SQLite/vector builder, hybrid search, BFS `Is-A` ancestor/descendant traversal, defining attributes, inactivation/replacement lookup, ICD-10 reverse lookup.
  - `loinc/` (`builder.py`, `service.py`): LOINC CSV + `zhCN5` SQLite/vector builder, hybrid search, 6-axis/parts/hierarchy/panel/answer-list inspection, SNOMED CT cross-mapping.
  - `icd10cm/` (`builder.py`, `service.py`): ICD-10-CM FY 2027 XML/XLSX SQLite/vector builder, hybrid search, dotless/7th-char resolution, hierarchy traversal, Drug/Neoplasm/Conversion table lookups, SNOMED CT cross-mapping.
  - `client.py`: `KnowledgeDBClient` Python API.
  - `api.py`: FastAPI REST app (`create_app`, `app`).
- `scripts/`: `build_all.py`, `serve.py`, `query.py`, `evaluate.py`, `benchmark_cpu.py`.
- `tests/`: `test_text_utils.py`, `test_api_and_services.py` (uses synthetic fixtures + `DeterministicFakeEmbedder`), `benchmark_queries.json`.
- `SNOMED-CT/`: Raw data (`data/`), exploration notes (`notes.md`), standalone exploration scripts (`scripts/`), built DBs (`db/snomed_20230131.{sqlite,usearch,vectors.f16.npy}`).
- `LOINC/`: Raw data (`data/`), exploration notes (`notes.md`), standalone exploration scripts (`scripts/`), built DBs (`db/loinc_2.83.{sqlite,usearch,vectors.f16.npy}`).
- `ICD10-CM/`: Raw data (`data/icd10cm-table-and-index-2027.zip`, `data/ICD-10-CM-CONVERSION-TABLE-FY2027.xlsx`), exploration notes (`notes.md`), built DBs (`db/icd10cm_2027.sqlite`, `db/icd10cm_2027.<model_slug>.{usearch,vectors.f16.npy,meta.json}`).
- `models/`: Local Hugging Face model cache for offline loading.

---

## Environment & Hardware Constraints

- **Python**: Always use `.venv/bin/python` and `.venv/bin/pytest` (Python 3.12.12).
- **GPU (RTX 2080 SUPER, 8 GB VRAM, CUDA 12.6)**:
  - Turing architecture (`sm_75`): use `torch.float16`, **not** `bfloat16` or `flash_attention_2`.
  - Keep `torch` on the `cu126` index (`2.14.1+cu126`) matching driver `560.28.03`; do not upgrade `torch` to `cu130` wheels.
  - Bulk encoding must keep `use_cache=False` and token-budget batching (`max_tokens_per_batch=16384`) to avoid OOM on long documents.
- **Offline / Proxy Behavior**:
  - `embeddings.py` attempts `local_files_only=True` from `models/` first before hitting Hugging Face Hub.
  - If `HTTP_PROXY` / `HTTPS_PROXY` is set in the shell, use `httpx.Client(trust_env=False)` when testing `127.0.0.1` loopback endpoints.

---

## Data & Domain Caveats

Read `SNOMED-CT/notes.md`, `LOINC/notes.md`, and `ICD10-CM/notes.md` before modifying builders or schemas:

1. **SNOMED RF2 Parsing**: RF2 `.txt` files are raw tab-delimited, **not** RFC-4180 CSV (`"` appears literally inside terms and OWL expressions). Always parse with `line.rstrip("\r\n").split("\t")` or `csv.QUOTE_NONE`.
2. **SNOMED Active Filtering**: Retired concepts (`concept.active = 0`) often retain `description.active = 1`. Always filter or join on `concept.active = 1` (or `concept_summary`) for active search; keep `concept`, `attribute_value_refset`, and `association_refset` intact for retired-code inspection.
3. **ICD-10-CM Structure & Conversion Quirks**:
   - The tabular XML inside `icd10cm-table-and-index-2027.zip` is named `icd10cm-tabular_-2027.xml` (with an underscore).
   - `245` intermediate `<diag>` nodes carry `placeholder="true"` (`T36.0X`, `H21.1X`) and must be excluded from vector indexing while remaining in `diag` for tree traversal; `12,948` leaf `<diag>` nodes expand via `508` `<sevenChrDef>` blocks (`X`-padded) into `51,454` 7th-character billable codes (`74,955` total billable codes).
   - `ICD-10-CM-CONVERSION-TABLE-FY2027.xlsx` contains a stale `_FilterDatabase` range (`$A$2:$C$6027` vs `6,082` data rows), Excel serial dates for off-cycle updates (`43922`, `44197`, `44652`, `45017`), `8` duplicate `O44.*` rows, `81` trailing-whitespace codes, and dotless typos (`W453XXA`/`D`/`S`). `icd10cm/builder.py` normalizes these during SQLite import.
4. **Language Coverage**:
   - SNOMED-CT RF2 (`20230131`) and ICD-10-CM (`FY 2027`) are **100% English**; Traditional Chinese queries rely on cross-lingual embeddings/reranking. In ICD-10-CM, keeping dense `search_doc` to the standalone `<desc>` (while indexing inclusion terms and index/drug/neoplasm synonyms in `icd10cm_fts` and passing them to the reranker) prevents boilerplate dilution of cross-lingual similarity.
   - LOINC `2.83` ships Simplified Chinese (`zhCN5LinguisticVariant.csv`, `96,518` rows, 6 axes + `CLASS` + `RELATEDNAMES2` only). `loinc/builder.py` converts `zhCN5` via OpenCC `s2twp` and keeps noisy `RELATEDNAMES2` boilerplate out of dense `search_doc` while indexing it in `loinc_fts`.
5. **Score Monotonicity**: `final_score` in `hybrid.py` is the exact composite value used for sorting; keep raw component scores inside `scores` (`dense`, `lexical`, `rrf`, `rerank`, `exact_match`).

---

## Common Commands

```bash
# Run unit and FastAPI fixture tests (fast, CPU-only)
.venv/bin/pytest -v

# Format and check Python code style (Google style, 100-col limit via pyproject.toml)
.venv/bin/yapf -i -r src tests scripts SNOMED-CT/scripts LOINC/scripts
.venv/bin/yapf --diff -r src tests scripts SNOMED-CT/scripts LOINC/scripts

# Evaluate bilingual EN + zh-TW benchmark on built DBs
.venv/bin/python scripts/evaluate.py            # fast default (rerank=False)
.venv/bin/python scripts/evaluate.py --rerank   # opt-in Qwen3-Reranker-0.6B

# Benchmark CPU-only latency and recall (sets CUDA_VISIBLE_DEVICES="")
.venv/bin/python scripts/benchmark_cpu.py --target all --mode no-rerank --repeat 3

# Query CLI
.venv/bin/python scripts/query.py snomed "第二型糖尿病" -k 5
.venv/bin/python scripts/query.py loinc "糖化血色素" -k 5
.venv/bin/python scripts/query.py icd10cm "急性心肌梗塞" -k 5

# Start FastAPI server (Swagger UI at /docs)
.venv/bin/python scripts/serve.py --host 127.0.0.1 --port 8000 --warmup

# Rebuild SQLite and/or vector indexes (vector embedding checkpoints per 4,096 docs)
.venv/bin/python scripts/build_all.py --target all
.venv/bin/python scripts/build_all.py --target loinc --sqlite-only
.venv/bin/python scripts/build_all.py --target snomed --vectors-only
.venv/bin/python scripts/build_all.py --target icd10cm
```

---

## Agent Working Conventions

- **Keep shared retrieval logic in `hybrid.py` and `text_utils.py`** rather than duplicating search/rerank/tokenization logic across `snomed/`, `loinc/`, and `icd10cm/`.
- **Do not overwrite or delete** `LOINC/data/`, `SNOMED-CT/data/`, `ICD10-CM/data/`, or the prebuilt `db/` files unless explicitly rebuilding them.
- **Verify changes** with `.venv/bin/pytest -v` and `.venv/bin/yapf --diff -r src tests scripts SNOMED-CT/scripts LOINC/scripts` after any code edit, and run `scripts/evaluate.py` when modifying retrieval, tokenization, or scoring logic.
