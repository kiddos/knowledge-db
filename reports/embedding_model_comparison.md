# Embedding Model Comparison Report: `Alibaba-NLP/gte-multilingual-base` vs. `google/embeddinggemma-2`

**Date:** 2026-12-12 (Report compiled 2026-12-17)  
**Workspace:** `/storage/knowledge-db`  
**Evaluation Suite:** [`tests/benchmark_queries.json`](file:///storage/knowledge-db/tests/benchmark_queries.json) (`159` queries across 5 terminologies: `60` EN, `82` `zh-TW`, `6` mixed, `11` code)

---

## Executive Summary

> [!TIP]
> **Primary Recommendation:** Switch the default embedding model to **`google/embeddinggemma-2`** if **retrieval accuracy** (especially cross-lingual `zh-TW` medical search, LOINC, ICD-10-CM, and `rerank=True` ceiling) and **lower CPU RAM / faster cold startup** are the top priorities. Keep **`Alibaba-NLP/gte-multilingual-base`** only if **strict sub-25 ms CPU p50 query latency** or **4.4× faster GPU corpus indexing** (`float16`) is required.

| Dimension | `Alibaba-NLP/gte-multilingual-base` | `google/embeddinggemma-2` (text-only) | Advantage |
|---|---:|---:|---|
| **Pure Dense R@10 / MRR** (`n=159`) | `49.69%` / `0.292` | **`64.78%` / `0.364`** | **Gemma 2** (`+15.09 pp` R@10) |
| **Pure Dense `zh-TW` R@10 / MRR** (`n=82`) | `35.37%` / `0.201` | **`57.32%` / `0.317`** | **Gemma 2** (`+21.95 pp` R@10) |
| **Hybrid (`rerank=False`) R@1 / R@10 / MRR** | **72.33%** / 87.42% / 0.772 | **72.33%** / **90.57%** / **0.779** | **Gemma 2** (`+3.15 pp` R@10) |
| **Hybrid + Qwen3-Reranker (`rerank=True`) R@1 / R@5 / MRR** | 76.10% / 85.53% / 0.804 | **77.99% / 91.19% / 0.837** | **Gemma 2** (`+5.66 pp` R@5) |
| **CPU ONNX Warm `encode_query` p50** | **`17.8 ms`** | `26.2 ms` | **GTE** (`~1.47×` faster) |
| **CPU ONNX Cold Load Time** | `22.3 s` (`5.9 s` warm FS) | **`11.4 s`** (`2.7 s` warm FS) | **Gemma 2** (`~2×` faster) |
| **CPU Process RSS (Loaded -> Done)** | `2,991 MiB` -> `4,323 MiB` | **`2,122 MiB` -> `3,487 MiB`** | **Gemma 2** (`~835–870 MiB` less) |
| **GPU Indexing Throughput (RTX 2080 SUPER)** | **`4,429.7 docs/s`** (`float16`, `633 MiB`) | `1,008.2 docs/s` (`float32`, `1,223 MiB`) | **GTE** (`~4.4×` faster) |

---

## 1. Experimental Setup & Hardware

- **CPU Environment:** `x86_64` (8 cores), `torch=2.14.1+cu126`, `threads=8`, ONNX Runtime FP32 (`CUDA_VISIBLE_DEVICES=""` for CPU benchmarks via [`scripts/benchmark_cpu.py`](file:///storage/knowledge-db/scripts/benchmark_cpu.py)).
- **GPU Environment:** NVIDIA RTX 2080 SUPER (`8 GB` VRAM, Turing `sm_75`, CUDA 12.6), used for PyTorch indexing throughput tests and `Qwen/Qwen3-Reranker-0.6B` (`rerank=True`) evaluation via [`scripts/evaluate.py`](file:///storage/knowledge-db/scripts/evaluate.py).
- **Query Suite Breakdown (`159` total):**
  - `SNOMED-CT`: `55` (`17` EN, `38` non-EN)
  - `LOINC`: `55` (`26` EN, `29` non-EN)
  - `ICD-10-CM`: `21` (`7` EN, `14` non-EN)
  - `ICD-10-PCS`: `14` (`6` EN, `8` non-EN)
  - `RxNorm`: `14` (`4` EN, `10` non-EN)

---

## 2. Model Architecture & Footprint

| Property | `Alibaba-NLP/gte-multilingual-base` | `google/embeddinggemma-2` |
|---|---|---|
| **Implementation** | [`GteMultilingualEmbedder`](file:///storage/knowledge-db/src/knowledge_db/embeddings.py#L377-L418) | [`EmbeddingGemma2Embedder`](file:///storage/knowledge-db/src/knowledge_db/embeddings.py#L637-L745) |
| **Architecture** | 12-layer encoder (`hidden_size=768`, `intermediate=3072`, RoPE) | 24-layer Gemma-4 text tower (`hidden_size=512`, `intermediate=2048`, 5:1 sliding/full attention, `vision_config=None`, `audio_config=None`) |
| **Active Parameters** | `305.4M` | `271.0M` (text-only; vision/audio towers stripped) |
| **Vector Dim & Pooling** | `768-d`, `CLS` pooling | `768-d`, `mean` pooling |
| **Max Context Length** | `8,192` (`512` cap in wrapper) | `262,144` max pos (`512` cap in wrapper) |
| **Query / Doc Prefixes** | None | `task: search result \| query: ` / `title: none \| text: ` |
| **ONNX Runtime Inputs** | `['attention_mask', 'input_ids']` | `['attention_mask', 'audio_features', 'image_features', 'input_ids', 'video_features']` |
| **Cached Model Files** | `610.8 MB` safetensors · `1.26 GB` ONNX FP32 (`340.3 MB` int8) | `1.49 GB` safetensors · `1.08 GB` ONNX FP32 (`model.onnx` + `model.onnx_data`) |
| **PyTorch GPU Dtype** | `torch.float16` | `torch.float32` (required to avoid `float16` activation overflow) |
| **License** | Apache-2.0 | Apache-2.0 |

---

## 3. Retrieval Quality Results

### 3.1 Pure Dense Ablation (USearch Cosine Only, No FTS5 / No Priors)

Isolating raw dense vector retrieval demonstrates a substantial cross-lingual advantage for `google/embeddinggemma-2` across all terminologies except `ICD-10-PCS`:

| Domain / Slice (`n`) | `gte-multilingual-base` (R@1 / R@5 / R@10 / MRR) | `embeddinggemma-2` (R@1 / R@5 / R@10 / MRR) |
|---|---|---|
| `snomed` (`55`) | `21.82%` / `47.27%` / `50.91%` / `0.305` | **`27.27%` / `52.73%` / `65.45%` / `0.368`** |
| `loinc` (`55`) | `7.27%` / `36.36%` / `47.27%` / `0.194` | **`18.18%` / `52.73%` / `74.55%` / `0.318`** |
| `icd10cm` (`21`) | `47.62%` / `61.90%` / `71.43%` / `0.537` | **`52.38%` / `71.43%` / `76.19%` / `0.597`** |
| `icd10pcs` (`14`) | **`35.71%` / `57.14%` / `57.14%` / `0.446`** | `28.57%` / `50.00%` / `50.00%` / `0.375` |
| `rxnorm` (`14`) | `7.14%` / `14.29%` / `14.29%` / `0.107` | **`14.29%` / `21.43%` / `21.43%` / `0.167`** |
| **ALL (`159`)** | `20.13%` / `43.40%` / `49.69%` / `0.292` | **`26.42%` / `52.20%` / `64.78%` / `0.364`** |
| **EN (`60`)** | `31.67%` / `70.00%` / `75.00%` / `0.467` | **`35.00%` / `73.33%` / `85.00%` / `0.489`** |
| **`zh-TW` (`82`)** | `14.63%` / `29.27%` / `35.37%` / `0.201` | **`23.17%` / `42.68%` / `57.32%` / `0.317`** |

### 3.2 Production Hybrid Retrieval (`rerank=False`)

| Domain / Slice (`n`) | `gte-multilingual-base` (R@1 / R@5 / R@10 / MRR) | `embeddinggemma-2` (R@1 / R@5 / R@10 / MRR) |
|---|---|---|
| `snomed` (`55`) | **`69.09%` / `89.09%`** / `89.09%` / **`0.761`** | `63.64%` / `87.27%` / **`94.55%`** / `0.734` |
| `loinc` (`55`) | `87.27%` / `94.55%` / `94.55%` / `0.904` | **`92.73%` / `98.18%` / `98.18%` / `0.952`** |
| `icd10cm` (`21`) | `66.67%` / `76.19%` / `85.71%` / `0.704` | `66.67%` / **`80.95%` / `90.48%` / `0.729`** |
| `icd10pcs` (`14`) | **`57.14%` / `71.43%`** / `71.43%` / **`0.631`** | `50.00%` / `64.29%` / `71.43%` / `0.548` |
| `rxnorm` (`14`) | `50.00%` / `64.29%` / **`71.43%`** / `0.537` | **`57.14%`** / `64.29%` / `64.29%` / **`0.589`** |
| **ALL (`159`)** | `72.33%` / `85.53%` / `87.42%` / `0.772` | `72.33%` / **`86.16%` / `90.57%` / `0.779`** |
| **EN (`60`)** | `88.33%` / **`98.33%`** / `98.33%` / **`0.926`** | **`90.00%`** / `95.00%` / `98.33%` / `0.925` |
| **`zh-TW` (`82`)** | **`57.32%`** / `73.17%` / `76.83%` / `0.627` | `56.10%` / **`78.05%` / `82.93%` / `0.644`** |

### 3.3 Production Hybrid + `Qwen/Qwen3-Reranker-0.6B` (`rerank=True`)

Because `google/embeddinggemma-2` retrieves more relevant cross-lingual candidates into the top-40 pool, second-stage reranking amplifies its lead across nearly every metric:

| Domain / Slice (`n`) | `gte-multilingual-base` (R@1 / R@5 / R@10 / MRR) | `embeddinggemma-2` (R@1 / R@5 / R@10 / MRR) |
|---|---|---|
| `snomed` (`55`) | `74.55%` / `87.27%` / `89.09%` / `0.805` | `74.55%` / **`92.73%` / `94.55%` / `0.827`** |
| `loinc` (`55`) | `89.09%` / `94.55%` / `94.55%` / `0.915` | **`94.55%` / `100.00%` / `100.00%` / `0.967`** |
| `icd10cm` (`21`) | `80.95%` / `90.48%` / `90.48%` / `0.845` | `80.95%` / **`95.24%` / `100.00%` / `0.867`** |
| `icd10pcs` (`14`) | **`50.00%`** / `71.43%` / `78.57%` / **`0.603`** | `42.86%` / **`78.57%`** / `78.57%` / `0.586` |
| `rxnorm` (`14`) | `50.00%` / `50.00%` / `57.14%` / `0.508` | **`57.14%` / `57.14%`** / `57.14%` / **`0.571`** |
| **ALL (`159`)** | `76.10%` / `85.53%` / `87.42%` / `0.804` | **`77.99%` / `91.19%` / `92.45%` / `0.837`** |
| **EN (`60`)** | `91.67%` / `98.33%` / `98.33%` / `0.947` | **`93.33%` / `100.00%` / `100.00%` / `0.962`** |
| **`zh-TW` (`82`)** | `62.20%` / `73.17%` / `76.83%` / `0.672` | **`64.63%` / `82.93%` / `85.37%` / `0.724`** |

### 3.4 Qualitative Query-Level Patterns (`rerank=False`)

- **`google/embeddinggemma-2` resolves key `zh-TW` misses on GTE:**
  - SNOMED: `闌尾切除術` (`MISS -> rank 1`), `心房顫動` (`MISS -> rank 9`), `貧血` (`MISS -> rank 1`), `敗血症` (`MISS -> rank 1`), `腹瀉` (`MISS -> rank 1`).
  - LOINC: `空腹血糖 血清` (`MISS -> rank 1`), `血清肌酸酐` (`MISS -> rank 1`).
  - ICD-10-CM: `肺炎` (`MISS -> rank 9`), `氣喘` (`MISS -> rank 2`), `胸痛` (`rank 6 -> 1`), `憂鬱症` (`rank 9 -> 1`).
  - RxNorm: `二甲雙胍` (`MISS -> rank 1`), `立普妥` (`MISS -> rank 4`).
- **`Alibaba-NLP/gte-multilingual-base` retains an edge on:**
  - Specific `zh-TW` drug transliterations in RxNorm (`安莫西林` `5 vs MISS`, `阿斯匹靈` `9 vs MISS`, `甘精胰島素` `5 vs MISS`).
  - A few SNOMED R@1 rankings (`急性心肌梗塞` `1 vs 10`, `胃食道逆流` `1 vs 4`, `類風濕性關節炎` `1 vs MISS`, `剖腹產` `3 vs MISS`) and `ICD-10-PCS` procedural wording.

---

## 4. Latency, Memory & Indexing Throughput

### 4.1 Warm CPU Query Latency (`encode_query`, ONNX Runtime FP32, 40 runs)

| Model | Load (warm FS) | Mean | p50 | p95 |
|---|---:|---:|---:|---:|
| `Alibaba-NLP/gte-multilingual-base` | `5,894 ms` | **`17.8 ms`** | **`17.8 ms`** | **`20.1 ms`** |
| `google/embeddinggemma-2` | **`2,671 ms`** | `26.6 ms` | `26.2 ms` | `31.7 ms` |

### 4.2 Full 5-DB CPU Benchmark (`benchmark_cpu.py --target all --mode no-rerank --repeat 3`)

- **Process RSS Memory:**
  - `gte-multilingual-base`: `515.0 MiB` (init) -> `2,991.4 MiB` (loaded) -> `4,322.7 MiB` (done); cold embedder load `22,323.6 ms`.
  - `embeddinggemma-2`: `514.6 MiB` (init) -> **`2,121.7 MiB`** (loaded) -> **`3,487.2 MiB`** (done); cold embedder load **`11,425.7 ms`**.

| Terminology (`runs`) | `gte-multilingual-base` (embed p50 / total p50 / QPS) | `embeddinggemma-2` (embed p50 / total p50 / QPS) |
|---|---|---|
| `snomed` (`165`) | `17.3 ms` / `20.8 ms` / `4.474` | `26.5 ms` / `29.6 ms` / `3.962` |
| `loinc` (`165`) | `18.1 ms` / `29.3 ms` / `10.997` | `27.5 ms` / `35.8 ms` / `16.511` |
| `icd10cm` (`63`) | `17.6 ms` / `29.4 ms` / `20.596` | `26.2 ms` / `37.8 ms` / `19.342` |
| `icd10pcs` (`42`) | `18.0 ms` / `44.7 ms` / `10.507` | `27.6 ms` / `53.4 ms` / `10.268` |
| `rxnorm` (`42`) | `17.2 ms` / `21.6 ms` / `7.570` | `26.4 ms` / `29.6 ms` / `7.151` |

### 4.3 GPU Corpus Indexing Throughput (RTX 2080 SUPER, 512 docs)

| Model | Dtype | Model Load | Throughput | Peak VRAM |
|---|---|---:|---:|---:|
| `Alibaba-NLP/gte-multilingual-base` | `torch.float16` | `2.36 s` | **`4,429.7 docs/s`** | **`633 MiB`** |
| `google/embeddinggemma-2` | `torch.float32` | `13.77 s` | `1,008.2 docs/s` | `1,223 MiB` |

---

## 5. Operational Notes for Switching the Default

1. **Missing `UCUM` Index:** Prebuilt `google/embeddinggemma-2` USearch/vector files already exist for `SNOMED-CT`, `LOINC`, `ICD10-CM`, `ICD10-PCS`, and `RxNORM`, but **`UCUM` only has `Alibaba-NLP/gte-multilingual-base` built**. Switching the default requires running:
   ```bash
   .venv/bin/python scripts/build_all.py --target ucum --vectors-only --embed-model google/embeddinggemma-2
   ```
2. **Configuration Update:** Update `DEFAULT_EMBED_MODEL_ID` and `ONNX_EMBED_MODEL_ID` in [`src/knowledge_db/config.py`](file:///storage/knowledge-db/src/knowledge_db/config.py#L53-L56) (and sync `API.md`, `README.md`, and Hugging Face artifacts if publishing).
3. **Rebuild Trade-off:** Future full-corpus rebuilds with `google/embeddinggemma-2` on Turing GPUs (`sm_75`) take `~4.4×` longer due to the `float32` requirement.
