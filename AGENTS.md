# AGENTS.md

Guidance for coding agents working in `/storage/knowledge-db`.

## Project Overview

This repository provides embedded, zero-Docker bilingual (**English + Traditional Chinese `zh-TW`**) knowledge databases and a FastAPI query service for **SNOMED CT International Edition (2026-12-01)**, **LOINC (2.83)**, **ICD-10-CM (FY 2027)**, **ICD-10-PCS (FY 2027)**, and **RxNorm (2026-12-07)**.

Each terminology has its own SQLite database (relational/graph tables + FTS5 lexical index) and USearch `float16` dense vector store:
- **Embeddings**: `Alibaba-NLP/gte-multilingual-base` (default, 768-d, `CLS` pooling, PyTorch `float16` on GPU for index building and `onnx-community/gte-multilingual-base` `onnx/model.onnx` FP32 via ONNX Runtime on CPU). `NeuML/pubmedbert-base-embeddings` (`PubMedBertEmbedder`), `Qwen/Qwen3-Embedding-0.6B`, and `intfloat/multilingual-e5-small` are also supported via `KNOWLEDGE_DB_EMBED_MODEL` / `--embed-model` with model-specific vector DBs (`<prefix>.<model_slug>.{usearch,vectors.f16.npy,meta.json}`).
- **Reranker**: `Qwen/Qwen3-Reranker-0.6B` (`Qwen3Reranker`, `float16`, default `rerank=false` for fast CPU serving; opt-in via `rerank=true`, computing `last_hidden_state[:, -1, :]` + `lm_head` to avoid full-sequence logit memory spikes), plus `CrossEncoderReranker` (dual-backend ONNX Runtime CPU / PyTorch GPU-or-CPU for `Alibaba-NLP/gte-multilingual-reranker-base`, `jinaai/jina-reranker-v2-base-multilingual`, `BAAI/bge-reranker-v2-m3`, `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`, or custom HF/ONNX IDs via `KNOWLEDGE_DB_RERANK_MODEL` / `--rerank-model`).
- **Hybrid Retrieval**: USearch HNSW (`exact=False`, `expansion_search=384` restored on load; exact subset fallback for selective filters) + two-phase (`AND` priority, `OR` backfill) SQLite FTS5 BM25 + LOINC single-character CJK chemical analyte variants & `common_bonus` lexical boosting + weighted RRF (`prior_weight=0.075`) + domain priors (`Is-A` child-count graph centrality for SNOMED-CT; `COMMON_TEST_RANK` / `COMMON_ORDER_RANK` / `universal_lab_orders` for LOINC; pure RRF with exact dotless/7th-char code matching for ICD-10-CM; pure RRF with exact 3-char table/7-char code matching and 7-axis filtering for ICD-10-PCS; `prescribable` / `TTY` / `NDC` / `SPL` priors with exact `RXCUI`/`NDC`/`ATC`/`DrugBank`/`UNII` matching for RxNorm).

---

## Repository Layout

- `src/knowledge_db/`
  - `config.py`: Dataset/DB/model paths, `EMBED_DIM = 768`, `DEFAULT_RERANK = False`, `MAX_TOP_K = 100`, rerank instructions.
  - `text_utils.py`: OpenCC (`s2twp` / `tw2s`), CJK bigram + English FTS5 tokenizer, Cross-Strait medical phrasing expansion, and CJK lab analyte unigram splitting (`expand_query_variants`).
  - `embeddings.py`: Thread-safe `GteMultilingualEmbedder`, `MultilingualE5Embedder`, `PubMedBertEmbedder`, `Qwen3Embedder`, `Qwen3Reranker`, `CrossEncoderReranker`, `create_embedder`, and `create_reranker` with token-budget batching (`max_tokens_per_batch=8192` for GTE on GPU, ONNX Runtime on CPU).
  - `hybrid.py`: `VectorStore` (USearch + `.vectors.f16.npy` mmap), `run_fts_search`, `fuse_rrf`, `run_hybrid_retrieval`, `encode_corpus_to_memmap`.
  - `snomed/` (`builder.py`, `service.py`): SNOMED-CT RF2 SQLite/vector builder, hybrid search, BFS `Is-A` ancestor/descendant traversal, defining attributes, inactivation/replacement lookup, ICD-10 reverse lookup.
  - `loinc/` (`builder.py`, `service.py`): LOINC CSV + `zhCN5` SQLite/vector builder, hybrid search, 6-axis/parts/hierarchy/panel/answer-list inspection, SNOMED CT cross-mapping.
  - `icd10cm/` (`builder.py`, `service.py`): ICD-10-CM FY 2027 XML/XLSX SQLite/vector builder, hybrid search, dotless/7th-char resolution, hierarchy traversal, Drug/Neoplasm/Conversion table lookups, SNOMED CT cross-mapping.
  - `icd10pcs/` (`builder.py`, `service.py`): ICD-10-PCS FY 2027 fixed-width Order File & Addenda SQLite/vector builder, hybrid search, 7-axis/table/section/range/addenda lookups.
  - `rxnorm/` (`builder.py`, `service.py`): RxNorm 2026-12-07 RRF SQLite/vector builder (`SRL=0` public sources + `SNOMEDCT_US` links), hybrid search, retired/merged CUI history, drug-graph relations, normalized 11-digit NDC, and SNOMED/ATC cross-mappings.
  - `client.py`: `KnowledgeDBClient` Python API (supports per-query `embed_model` switching).
  - `api.py`: FastAPI REST app (`create_app`, `app`).
- `scripts/`: `build_all.py`, `serve.py`, `query.py`, `evaluate.py`, `benchmark_cpu.py`, `download_hf.py`, `upload_hf.py`.
- `tests/`: `test_text_utils.py`, `test_api_and_services.py` (uses synthetic fixtures + `DeterministicFakeEmbedder`), `benchmark_queries.json`.
- `SNOMED-CT/`: Raw data (`data/`), exploration notes (`notes.md`), standalone exploration scripts (`scripts/`), built DBs (`db/snomed_20261201.sqlite`, `db/snomed_20261201.<model_slug>.{usearch,vectors.f16.npy,meta.json}`).
- `LOINC/`: Raw data (`data/`), exploration notes (`notes.md`), standalone exploration scripts (`scripts/`), built DBs (`db/loinc_2.83.sqlite`, `db/loinc_2.83.<model_slug>.{usearch,vectors.f16.npy,meta.json}`).
- `ICD10-CM/`: Raw data (`data/icd10cm-table-and-index-2027.zip`, `data/ICD-10-CM-CONVERSION-TABLE-FY2027.xlsx`), exploration notes (`notes.md`), built DBs (`db/icd10cm_2027.sqlite`, `db/icd10cm_2027.<model_slug>.{usearch,vectors.f16.npy,meta.json}`).
- `ICD10-PCS/`: Raw data (`data/icd10pcs_order_2027.txt`, `data/order_addenda_2027.txt`), exploration notes (`notes.md`), built DBs (`db/icd10pcs_2027.sqlite`, `db/icd10pcs_2027.<model_slug>.{usearch,vectors.f16.npy,meta.json}`).
- `RxNORM/`: Raw data (`data/rrf/`, `data/prescribe/rrf/`), exploration notes (`notes.md`), built DBs (`db/rxnorm_20261207.sqlite`, `db/rxnorm_20261207.<model_slug>.{usearch,vectors.f16.npy,meta.json}`).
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

Read `SNOMED-CT/notes.md`, `LOINC/notes.md`, `ICD10-CM/notes.md`, `ICD10-PCS/notes.md`, and `RxNORM/notes.md` before modifying builders or schemas:

1. **SNOMED RF2 Parsing**: RF2 `.txt` files are raw tab-delimited, **not** RFC-4180 CSV (`"` appears literally inside terms and OWL expressions). Always parse with `line.rstrip("\r\n").split("\t")` or `csv.QUOTE_NONE`.
2. **SNOMED Active Filtering & `20261201` Changes**: Retired concepts (`concept.active = 0`) still retain `description.active = 1` (`379,316` rows in `20261201`). Always filter or join on `concept.active = 1` (or `concept_summary`) for active search; keep `concept`, `attribute_value_refset`, and `association_refset` intact for retired-code inspection. Note that in `20261201`, SNOMED International inactivated all `Concept non-current` description indicator rows in `AttributeValueSnapshot`.
3. **ICD-10-CM Structure & Conversion Quirks**:
   - The tabular XML inside `icd10cm-table-and-index-2027.zip` is named `icd10cm-tabular_-2027.xml` (with an underscore).
   - `245` intermediate `<diag>` nodes carry `placeholder="true"` (`T36.0X`, `H21.1X`) and must be excluded from vector indexing while remaining in `diag` for tree traversal; `12,948` leaf `<diag>` nodes expand via `508` `<sevenChrDef>` blocks (`X`-padded) into `51,454` 7th-character billable codes (`74,955` total billable codes).
   - `ICD-10-CM-CONVERSION-TABLE-FY2027.xlsx` contains a stale `_FilterDatabase` range (`$A$2:$C$6027` vs `6,082` data rows), Excel serial dates for off-cycle updates (`43922`, `44197`, `44652`, `45017`), `8` duplicate `O44.*` rows, `81` trailing-whitespace codes, and dotless typos (`W453XXA`/`D`/`S`). `icd10cm/builder.py` normalizes these during SQLite import.
4. **ICD-10-PCS Structure & Order File Quirks**:
   - Built from the CMS FY 2027 fixed-width Order File (`icd10pcs_order_2027.txt`, `80,271` rows: `920` 3-char table headers with `valid_flag='0'` and `79,351` 7-char valid billable codes with `valid_flag='1'`) plus `order_addenda_2027.txt` (`95` `Add:` entries).
   - Uses a 34-character code alphabet (letters `I` and `O` omitted). Section `0` (`Medical and Surgical`) omits its section name in raw header text, so `icd10pcs/builder.py` enriches `search_doc` with section, body system, root operation, and approach labels.
5. **RxNorm RRF Structure & Source Caveats**:
   - NLM `.RRF` files are pipe-delimited (`|`) UTF-8 with a trailing `|` on every line (`line.rstrip("\r\n").split("|")[:-1]`); `"` is literal text.
   - `rxnorm/builder.py` indexes the **125,553** active `SAB='RXNORM'` (`SUPPRESS='N'`) concepts while retaining all **230,946** `RXNORM` concepts and `RXNCUI`/`RXNCUICHANGES`/`RXNATOMARCHIVE` history in SQLite, stores only `SRL=0` public sources (`RXNORM`, `MTHSPL`, `VANDF`, `DRUGBANK`, `ATC`, `CVX`, `USP`, `MTHCMSFRF`) plus `SNOMEDCT_US` code cross-links (omitting proprietary `SRL 1–3` vendor DBs `MMSL`, `MMX`, `NDDF`, `GS`), and normalizes `RXNORM`/`MTHSPL`/`VANDF`/`CVX` NDCs to 11-digit HIPAA format (`527,638` unique `(ndc11, rxcui)` links).
6. **Language Coverage**:
   - SNOMED-CT RF2 (`20261201`), ICD-10-CM (`FY 2027`), ICD-10-PCS (`FY 2027`), and RxNorm (`2026-12-07`) are **100% English**; Traditional Chinese queries rely on cross-lingual embeddings/reranking. In ICD-10-CM, keeping dense `search_doc` to the standalone `<desc>` (while indexing inclusion terms and index/drug/neoplasm synonyms in `icd10cm_fts` and passing them to the reranker) prevents boilerplate dilution of cross-lingual similarity.
   - LOINC `2.83` ships Simplified Chinese (`zhCN5LinguisticVariant.csv`, `96,518` rows, 6 axes + `CLASS` + `RELATEDNAMES2` only). `loinc/builder.py` converts `zhCN5` via OpenCC `s2twp` and keeps noisy `RELATEDNAMES2` boilerplate out of dense `search_doc` while indexing it in `loinc_fts`.
7. **Score Monotonicity**: `final_score` in `hybrid.py` is the exact composite value used for sorting; keep raw component scores inside `scores` (`dense`, `lexical`, `rrf`, `rerank`, `exact_match`).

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

# Query CLI (supports --embed-model and --rerank-model)
.venv/bin/python scripts/query.py snomed "第二型糖尿病" -k 5
.venv/bin/python scripts/query.py loinc "糖化血色素" -k 5
.venv/bin/python scripts/query.py icd10cm "急性心肌梗塞" -k 5
.venv/bin/python scripts/query.py icd10pcs "冠狀動脈繞道手術" -k 5
.venv/bin/python scripts/query.py rxnorm "acetaminophen" -k 5

# Start FastAPI server (Swagger UI at /docs)
.venv/bin/python scripts/serve.py --host 127.0.0.1 --port 8000 --warmup

# Rebuild SQLite and/or vector indexes (vector embedding checkpoints per 4,096 docs)
.venv/bin/python scripts/build_all.py --target all
.venv/bin/python scripts/build_all.py --target loinc --sqlite-only
.venv/bin/python scripts/build_all.py --target snomed --vectors-only
.venv/bin/python scripts/build_all.py --target icd10cm
.venv/bin/python scripts/build_all.py --target icd10pcs
.venv/bin/python scripts/build_all.py --target rxnorm

# Sync prebuilt DBs with Hugging Face Hub (.env: HF_TOKEN, HF_REPO_ID)
.venv/bin/python scripts/download_hf.py --target all
.venv/bin/python scripts/upload_hf.py --target all --all-models
```

---

## Agent Working Conventions

- **Keep shared retrieval logic in `hybrid.py` and `text_utils.py`** rather than duplicating search/rerank/tokenization logic across `snomed/`, `loinc/`, `icd10cm/`, `icd10pcs/`, and `rxnorm/`.
- **Do not overwrite or delete** `LOINC/data/`, `SNOMED-CT/data/`, `ICD10-CM/data/`, `ICD10-PCS/data/`, `RxNORM/data/`, or the prebuilt `db/` files unless explicitly rebuilding them.
- **Verify changes** with `.venv/bin/pytest -v` and `.venv/bin/yapf --diff -r src tests scripts SNOMED-CT/scripts LOINC/scripts` after any code edit, and run `scripts/evaluate.py` when modifying retrieval, tokenization, or scoring logic.
- **Keep `API.md` in sync**: Update `API.md` (and `README.md` if applicable) whenever a new REST endpoint, request/response field, or terminology API is added or changed.
- **Keep `VECTOR_TEMPLATES.md` in sync**: Update `VECTOR_TEMPLATES.md` whenever a new terminology is added or an existing `search_doc` vector template (or embedder passage prefix) is modified.
- **Keep Hugging Face sync scripts in sync**: Update `scripts/upload_hf.py` and `scripts/download_hf.py` (and ask the user whether to sync prebuilt DBs) whenever a new terminology database/API is added.
