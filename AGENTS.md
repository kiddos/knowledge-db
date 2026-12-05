# AGENTS.md

Guidance for coding agents working in `/storage/knowledge-db`.

## Project Overview

This repository provides embedded, zero-Docker bilingual (**English + Traditional Chinese `zh-TW`**) knowledge databases and a FastAPI query service for **SNOMED CT International Edition (2023-01-31)** and **LOINC (2.83)**.

Each terminology has its own SQLite database (relational/graph tables + FTS5 lexical index) and USearch `float16` dense vector store:
- **Embeddings**: `Qwen/Qwen3-Embedding-0.6B` (1024-d, `float16`, instruction-aware, last-token pooling with `padding_side="left"`).
- **Reranker**: `Qwen/Qwen3-Reranker-0.6B` (`float16`, toggleable via `rerank=true|false`, computing `last_hidden_state[:, -1, :]` + `lm_head` to avoid full-sequence logit memory spikes).
- **Hybrid Retrieval**: Exact USearch/NumPy cosine search (`exact=True`) + two-phase (`AND` priority, `OR` backfill) SQLite FTS5 BM25 + weighted RRF + domain priors (`Is-A` child-count graph centrality for SNOMED-CT; `COMMON_TEST_RANK` / `COMMON_ORDER_RANK` / `universal_lab_orders` for LOINC).

---

## Repository Layout

- `src/knowledge_db/`
  - `config.py`: Dataset/DB/model paths, `EMBED_DIM = 1024`, `MAX_TOP_K = 100`, query/rerank instructions.
  - `text_utils.py`: OpenCC (`s2twp` / `tw2s`), CJK bigram + English FTS5 tokenizer, and Cross-Strait medical phrasing expansion (`expand_query_variants`).
  - `embeddings.py`: Thread-safe `Qwen3Embedder` and `Qwen3Reranker` wrappers with token-budget batching (`max_tokens_per_batch=16384`, `use_cache=False`).
  - `hybrid.py`: `VectorStore` (USearch + `.vectors.f16.npy` mmap), `run_fts_search`, `fuse_rrf`, `run_hybrid_retrieval`, `encode_corpus_to_memmap`.
  - `snomed/` (`builder.py`, `service.py`): SNOMED-CT RF2 SQLite/vector builder, hybrid search, BFS `Is-A` ancestor/descendant traversal, defining attributes, inactivation/replacement lookup, ICD-10 reverse lookup.
  - `loinc/` (`builder.py`, `service.py`): LOINC CSV + `zhCN5` SQLite/vector builder, hybrid search, 6-axis/parts/hierarchy/panel/answer-list inspection, SNOMED CT cross-mapping.
  - `client.py`: `KnowledgeDBClient` Python API.
  - `api.py`: FastAPI REST app (`create_app`, `app`).
- `scripts/`: `build_all.py`, `serve.py`, `query.py`, `evaluate.py`.
- `tests/`: `test_text_utils.py`, `test_api_and_services.py` (uses synthetic fixtures + `DeterministicFakeEmbedder`), `benchmark_queries.json`.
- `SNOMED-CT/`: Raw data (`data/`), exploration notes (`notes.md`), standalone exploration scripts (`scripts/`), built DBs (`db/snomed_20230131.{sqlite,usearch,vectors.f16.npy}`).
- `LOINC/`: Raw data (`data/`), exploration notes (`notes.md`), standalone exploration scripts (`scripts/`), built DBs (`db/loinc_2.83.{sqlite,usearch,vectors.f16.npy}`).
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

Read `SNOMED-CT/notes.md` and `LOINC/notes.md` before modifying builders or schemas:

1. **SNOMED RF2 Parsing**: RF2 `.txt` files are raw tab-delimited, **not** RFC-4180 CSV (`"` appears literally inside terms and OWL expressions). Always parse with `line.rstrip("\r\n").split("\t")` or `csv.QUOTE_NONE`.
2. **SNOMED Active Filtering**: Retired concepts (`concept.active = 0`) often retain `description.active = 1`. Always filter or join on `concept.active = 1` (or `concept_summary`) for active search; keep `concept`, `attribute_value_refset`, and `association_refset` intact for retired-code inspection.
3. **Language Coverage**:
   - SNOMED-CT RF2 (`20230131`) is **100% English**; Traditional Chinese queries rely on cross-lingual embeddings/reranking and `Is-A` graph priors.
   - LOINC `2.83` ships Simplified Chinese (`zhCN5LinguisticVariant.csv`, `96,518` rows, 6 axes + `CLASS` + `RELATEDNAMES2` only). `loinc/builder.py` converts `zhCN5` via OpenCC `s2twp` and keeps noisy `RELATEDNAMES2` boilerplate out of dense `search_doc` while indexing it in `loinc_fts`.
4. **Score Monotonicity**: `final_score` in `hybrid.py` is the exact composite value used for sorting; keep raw component scores inside `scores` (`dense`, `lexical`, `rrf`, `rerank`, `exact_match`).

---

## Common Commands

```bash
# Run unit and FastAPI fixture tests (fast, CPU-only)
.venv/bin/pytest -v

# Evaluate bilingual EN + zh-TW benchmark on built DBs
.venv/bin/python scripts/evaluate.py
.venv/bin/python scripts/evaluate.py --no-rerank

# Query CLI
.venv/bin/python scripts/query.py snomed "第二型糖尿病" -k 5
.venv/bin/python scripts/query.py loinc "糖化血色素" -k 5

# Start FastAPI server (Swagger UI at /docs)
.venv/bin/python scripts/serve.py --host 127.0.0.1 --port 8000 --warmup

# Rebuild SQLite and/or vector indexes (vector embedding checkpoints per 4,096 docs)
.venv/bin/python scripts/build_all.py --target all
.venv/bin/python scripts/build_all.py --target loinc --sqlite-only
.venv/bin/python scripts/build_all.py --target snomed --vectors-only
```

---

## Agent Working Conventions

- **Keep shared retrieval logic in `hybrid.py` and `text_utils.py`** rather than duplicating search/rerank/tokenization logic between `snomed/` and `loinc/`.
- **Do not overwrite or delete** `LOINC/data/`, `SNOMED-CT/data/`, or the prebuilt `db/` files unless explicitly rebuilding them.
- **Verify changes** with `.venv/bin/pytest -v` after any code edit, and run `scripts/evaluate.py` when modifying retrieval, tokenization, or scoring logic.
