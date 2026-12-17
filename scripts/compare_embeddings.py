#!/usr/bin/env python3
"""Generate a Markdown comparison report for two or more embedding models."""

from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
import pathlib
import subprocess
import sys
import time
from typing import Any

from knowledge_db.config import (
    DEFAULT_RERANK_MODEL_ID,
    ICD10CM_SQLITE_PATH,
    ICD10PCS_SQLITE_PATH,
    LOINC_SQLITE_PATH,
    RXNORM_SQLITE_PATH,
    SNOMED_SQLITE_PATH,
    embed_model_slug,
    resolve_vector_paths,
)
from knowledge_db.embeddings import create_embedder
from knowledge_db.hybrid import VectorStore, open_readonly_sqlite

ROOT = pathlib.Path(__file__).resolve().parent.parent
ALL_TARGETS = ("snomed", "loinc", "icd10cm", "icd10pcs", "rxnorm")

_DENSE_DB_CFG: dict[str, tuple[pathlib.Path, str]] = {
    "snomed": (SNOMED_SQLITE_PATH, "SELECT vec_idx, concept_id FROM concept_summary"),
    "loinc": (LOINC_SQLITE_PATH, "SELECT vec_idx, loinc_num FROM loinc_summary"),
    "icd10cm": (ICD10CM_SQLITE_PATH, "SELECT vec_idx, code FROM icd10cm_summary"),
    "icd10pcs": (ICD10PCS_SQLITE_PATH, "SELECT vec_idx, code FROM icd10pcs_summary"),
    "rxnorm": (RXNORM_SQLITE_PATH, "SELECT vec_idx, rxcui FROM rxnorm_summary"),
}


def _compute_metrics(items: list[dict[str, Any]]) -> dict[str, float | int]:
    """Compute R@1, R@5, R@10, and MRR from per-query result dicts."""
    n = len(items)
    if n == 0:
        return {"n": 0, "r1": 0.0, "r5": 0.0, "r10": 0.0, "mrr": 0.0}
    r1 = sum(1 for x in items if x.get("rank") == 1) / n
    r5 = sum(1 for x in items if x.get("rank") and x["rank"] <= 5) / n
    r10 = sum(1 for x in items if x.get("rank") and x["rank"] <= 10) / n
    mrr = sum(1.0 / x["rank"] for x in items if x.get("rank")) / n
    return {"n": n, "r1": r1, "r5": r5, "r10": r10, "mrr": mrr}


def _fmt_metrics(m: dict[str, float | int]) -> str:
    return f"{m['r1']:.2%} / {m['r5']:.2%} / {m['r10']:.2%} / {m['mrr']:.3f}"


def _run_subprocess(cmd: list[str], *, cpu_only: bool = False) -> None:
    env = dict(os.environ)
    if cpu_only:
        env["CUDA_VISIBLE_DEVICES"] = ""
    subprocess.run(cmd, cwd=str(ROOT), env=env, check=True)


def run_pure_dense_ablation(
    model_ids: list[str],
    cases: dict[str, list[dict[str, Any]]],
    targets: tuple[str, ...],
) -> dict[str, dict[str, Any]]:
    """Measure raw USearch cosine retrieval without FTS5 lexical search or priors."""
    maps: dict[str, dict[int, str]] = {}
    for dom in targets:
        sq_path, sql = _DENSE_DB_CFG[dom]
        conn = open_readonly_sqlite(sq_path)
        try:
            maps[dom] = {int(vi): str(code) for vi, code in conn.execute(sql).fetchall()}
        finally:
            conn.close()

    results: dict[str, dict[str, Any]] = {}
    for mid in model_ids:
        emb = create_embedder(model_id=mid, device="cpu")
        emb.load()
        per_domain: dict[str, list[dict[str, Any]]] = {}
        for dom in targets:
            upath, vpath = resolve_vector_paths(dom, model_id=mid)
            vs = VectorStore(upath, vpath)
            vs.load()
            idx_map = maps[dom]
            items: list[dict[str, Any]] = []
            for case in cases.get(dom, []):
                qv = emb.encode_query(case["query"], "")
                hits = vs.search(qv, 10)
                codes = [idx_map.get(int(vi)) for vi, _ in hits]
                expected = set(case["expected_any"])
                rank = next((i + 1 for i, code in enumerate(codes) if code in expected), None)
                items.append({
                    "id": case["id"],
                    "lang": case["lang"],
                    "query": case["query"],
                    "rank": rank,
                })
            per_domain[dom] = items
        results[mid] = per_domain
    return results


def measure_runtime_profile(
    model_ids: list[str],
    *,
    skip_gpu: bool = False,
) -> dict[str, dict[str, Any]]:
    """Measure warm CPU ONNX query latency and optional GPU indexing throughput."""
    import torch

    queries = [
        "type 2 diabetes mellitus",
        "第二型糖尿病",
        "acute myocardial infarction",
        "急性心肌梗塞",
        "serum creatinine",
        "血清肌酸酐",
        "acetaminophen 500 mg tablet",
        "冠狀動脈繞道手術",
    ] * 5
    docs = [
        "Type 2 diabetes mellitus without complications (disorder)",
        "Acute myocardial infarction of anterior wall, initial encounter",
        "Glucose [Mass/volume] in Serum or Plasma",
        "Acetaminophen 500 MG Oral Tablet",
    ] * 128

    profiles: dict[str, dict[str, Any]] = {}
    for mid in model_ids:
        t0 = time.perf_counter()
        emb = create_embedder(model_id=mid, device="cpu")
        emb.load()
        cpu_load_ms = (time.perf_counter() - t0) * 1000.0
        for q in queries[:4]:
            emb.encode_query(q, "")
        lats: list[float] = []
        for q in queries:
            t1 = time.perf_counter()
            emb.encode_query(q, "")
            lats.append((time.perf_counter() - t1) * 1000.0)
        lats.sort()
        prof: dict[str, Any] = {
            "cpu_load_ms": round(cpu_load_ms, 1),
            "cpu_mean_ms": round(sum(lats) / len(lats), 1),
            "cpu_p50_ms": round(lats[len(lats) // 2], 1),
            "cpu_p95_ms": round(lats[int(len(lats) * 0.95)], 1),
        }
        del emb

        if not skip_gpu and torch.cuda.is_available():
            torch.cuda.empty_cache()
            torch.cuda.reset_peak_memory_stats()
            t0 = time.perf_counter()
            gpu_emb = create_embedder(model_id=mid, device="cuda")
            gpu_emb.load()
            gpu_load_s = time.perf_counter() - t0
            gpu_emb.encode(docs[:16], batch_size=16)
            torch.cuda.synchronize()
            t1 = time.perf_counter()
            if hasattr(gpu_emb, "encode_passages"):
                gpu_emb.encode_passages(docs, batch_size=64)
            else:
                gpu_emb.encode(docs, batch_size=64)
            torch.cuda.synchronize()
            dt = time.perf_counter() - t1
            prof["gpu_dtype"] = str(getattr(gpu_emb, "dtype", "unknown"))
            prof["gpu_load_s"] = round(gpu_load_s, 2)
            prof["gpu_docs_per_s"] = round(len(docs) / dt, 1)
            prof["gpu_peak_vram_mib"] = round(torch.cuda.max_memory_allocated() / (1024**2))
            del gpu_emb
            torch.cuda.empty_cache()

        profiles[mid] = prof
    return profiles


def _collect_all_items(
    by_domain: dict[str, list[dict[str, Any]]],
    targets: tuple[str, ...],
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for dom in targets:
        items.extend(by_domain.get(dom, []))
    return items


def render_markdown_report(
    model_ids: list[str],
    targets: tuple[str, ...],
    bench_reports: dict[str, dict[str, Any]],
    rerank_reports: dict[str, dict[str, Any]] | None,
    dense_reports: dict[str, dict[str, list[dict[str, Any]]]] | None,
    runtime_profiles: dict[str, dict[str, Any]] | None,
    rerank_model: str,
) -> str:
    """Render a structured Markdown comparison report from collected metrics."""
    lines: list[str] = [
        f"# Embedding Model Comparison Report: {' vs. '.join(f'`{m}`' for m in model_ids)}",
        "",
        f"**Generated:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}  ",
        f"**Targets:** {', '.join(targets)}  ",
        f"**Reranker:** `{rerank_model}`",
        "",
    ]

    def _append_quality_table(
        title: str,
        per_model_domains: dict[str, dict[str, list[dict[str, Any]]]],
    ) -> None:
        lines.extend([
            f"## {title}",
            "",
            "| Domain / Slice (`n`) | " +
            " | ".join(f"`{m}` (R@1 / R@5 / R@10 / MRR)" for m in model_ids) + " |",
            "|---|" + "|".join("---" for _ in model_ids) + "|",
        ])
        for dom in targets:
            n_dom = len(per_model_domains[model_ids[0]].get(dom, []))
            row = [f"`{dom}` (`{n_dom}`)"]
            for mid in model_ids:
                row.append(_fmt_metrics(_compute_metrics(per_model_domains[mid].get(dom, []))))
            lines.append("| " + " | ".join(row) + " |")

        all_by_model = {
            mid: _collect_all_items(per_model_domains[mid], targets) for mid in model_ids
        }
        slices: list[tuple[str, Any]] = [
            ("ALL", lambda _: True),
            ("EN", lambda x: x.get("lang") == "en"),
            ("zh-TW", lambda x: x.get("lang") == "zh-TW"),
        ]
        for label, pred in slices:
            first_sub = [x for x in all_by_model[model_ids[0]] if pred(x)]
            if not first_sub:
                continue
            row = [f"**{label} (`{len(first_sub)}`)**"]
            for mid in model_ids:
                sub = [x for x in all_by_model[mid] if pred(x)]
                row.append(f"**{_fmt_metrics(_compute_metrics(sub))}**")
            lines.append("| " + " | ".join(row) + " |")
        lines.append("")

    if dense_reports:
        _append_quality_table("Pure Dense Retrieval (USearch Cosine Only)", dense_reports)

    hybrid_domains = {
        mid: {
            dom: bench_reports[mid]["results"]["no_rerank"][dom]["details"] for dom in targets
        } for mid in model_ids
    }
    _append_quality_table("Production Hybrid Retrieval (`rerank=False`)", hybrid_domains)

    if rerank_reports:
        rerank_domains = {
            mid: {
                dom: rerank_reports[mid][dom]["details"] for dom in targets
            } for mid in model_ids
        }
        _append_quality_table(f"Production Hybrid + Rerank (`rerank=True`, `{rerank_model}`)",
                              rerank_domains)

    lines.extend([
        "## CPU Benchmark Latency & Memory (`benchmark_cpu.py`)",
        "",
        "| Model | RSS Init -> Loaded -> Done (MiB) | Cold Embedder Load (ms) |",
        "|---|---:|---:|",
    ])
    for mid in model_ids:
        mem = bench_reports[mid]["memory_mb"]
        load_ms = bench_reports[mid]["load_times_ms"].get("embedder", 0.0)
        lines.append(
            f"| `{mid}` | `{mem['rss_before_load']} -> {mem['rss_after_load']} -> {mem['rss_after_benchmark']}` "
            f"| `{load_ms:.1f}` |")
    lines.extend([
        "",
        "| Domain (`runs`) | " +
        " | ".join(f"`{m}` (embed p50 / total p50 / QPS)" for m in model_ids) + " |",
        "|---|" + "|".join("---:" for _ in model_ids) + "|",
    ])
    for dom in targets:
        runs = bench_reports[model_ids[0]]["results"]["no_rerank"][dom]["measured_runs"]
        row = [f"`{dom}` (`{runs}`)"]
        for mid in model_ids:
            d = bench_reports[mid]["results"]["no_rerank"][dom]
            row.append(f"`{d['latency_ms']['embed']['p50']} ms` / "
                       f"`{d['latency_ms']['total']['p50']} ms` / `{d['qps']}`")
        lines.append("| " + " | ".join(row) + " |")
    lines.append("")

    if runtime_profiles:
        lines.extend([
            "## Warm CPU Query Latency & GPU Indexing Throughput",
            "",
            "| Model | CPU Load (ms) | CPU Warm `encode_query` (mean / p50 / p95) | GPU Indexing (dtype / docs/s / peak VRAM) |",
            "|---|---:|---:|---:|",
        ])
        for mid in model_ids:
            p = runtime_profiles[mid]
            gpu_col = (
                f"`{p['gpu_dtype']}` / `{p['gpu_docs_per_s']} docs/s` / `{p['gpu_peak_vram_mib']} MiB`"
                if "gpu_docs_per_s" in p else "N/A")
            lines.append(
                f"| `{mid}` | `{p['cpu_load_ms']}` | "
                f"`{p['cpu_mean_ms']} / {p['cpu_p50_ms']} / {p['cpu_p95_ms']} ms` | {gpu_col} |")
        lines.append("")

    if len(model_ids) == 2:
        m_a, m_b = model_ids
        lines.extend([
            f"## Query-Level Rank Differences (`rerank=False`: `{m_a}` vs. `{m_b}`)",
            "",
            f"| Domain | Lang | Query ID | Query | `{m_a}` | `{m_b}` | Better |",
            "|---|---|---|---|---:|---:|---|",
        ])
        for dom in targets:
            da = hybrid_domains[m_a][dom]
            db = hybrid_domains[m_b][dom]
            for a, b in zip(da, db):
                if a.get("rank") == b.get("rank"):
                    continue
                ra = str(a["rank"]) if a.get("rank") else "MISS"
                rb = str(b["rank"]) if b.get("rank") else "MISS"
                better = (m_a if (a.get("rank") or 999) < (b.get("rank") or 999) else m_b)
                lines.append(
                    f"| `{dom}` | `{a['lang']}` | `{a['id']}` | {a['query']} | {ra} | {rb} | `{better}` |"
                )
        lines.append("")

    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run and generate a Markdown comparison report for embedding models.")
    parser.add_argument(
        "--models",
        nargs="+",
        default=["Alibaba-NLP/gte-multilingual-base", "google/embeddinggemma-2"],
        help="Two or more embedding model IDs to compare.",
    )
    parser.add_argument(
        "--target",
        choices=("all", *ALL_TARGETS),
        default="all",
    )
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--rerank-model", default=DEFAULT_RERANK_MODEL_ID)
    parser.add_argument("--skip-rerank", action="store_true")
    parser.add_argument("--skip-dense", action="store_true")
    parser.add_argument("--skip-gpu", action="store_true")
    parser.add_argument(
        "--suite",
        type=pathlib.Path,
        default=ROOT / "tests" / "benchmark_queries.json",
    )
    parser.add_argument(
        "--work-dir",
        type=pathlib.Path,
        default=ROOT / "reports" / ".cache",
        help="Directory for intermediate JSON benchmark artifacts.",
    )
    parser.add_argument(
        "--reuse-json",
        action="store_true",
        help="Reuse existing bench_*.json / eval_*_rerank.json in --work-dir when present.",
    )
    parser.add_argument(
        "--out",
        type=pathlib.Path,
        default=ROOT / "reports" / "embedding_model_comparison.md",
    )
    args = parser.parse_args()

    targets = ALL_TARGETS if args.target == "all" else (args.target,)
    args.work_dir.mkdir(parents=True, exist_ok=True)
    cases = json.loads(args.suite.read_text(encoding="utf-8"))

    bench_reports: dict[str, dict[str, Any]] = {}
    rerank_reports: dict[str, dict[str, Any]] | None = None if args.skip_rerank else {}

    for mid in args.models:
        slug = embed_model_slug(mid)
        bench_json = args.work_dir / f"bench_{slug}.json"
        if not (args.reuse_json and bench_json.exists()):
            _run_subprocess(
                [
                    sys.executable,
                    str(ROOT / "scripts" / "benchmark_cpu.py"),
                    "--target",
                    args.target,
                    "--mode",
                    "no-rerank",
                    "--repeat",
                    str(args.repeat),
                    "--embed-model",
                    mid,
                    "--suite",
                    str(args.suite),
                    "--out",
                    str(bench_json),
                    "--quiet",
                ],
                cpu_only=True,
            )
        bench_reports[mid] = json.loads(bench_json.read_text(encoding="utf-8"))

        if rerank_reports is not None:
            rerank_json = args.work_dir / f"eval_{slug}_rerank.json"
            if not (args.reuse_json and rerank_json.exists()):
                _run_subprocess([
                    sys.executable,
                    str(ROOT / "scripts" / "evaluate.py"),
                    "--target",
                    args.target,
                    "--rerank",
                    "--embed-model",
                    mid,
                    "--rerank-model",
                    args.rerank_model,
                    "--suite",
                    str(args.suite),
                    "--out",
                    str(rerank_json),
                ])
            rerank_reports[mid] = json.loads(rerank_json.read_text(encoding="utf-8"))

    dense_reports = None if args.skip_dense else run_pure_dense_ablation(
        args.models, cases, targets)
    runtime_profiles = measure_runtime_profile(args.models, skip_gpu=args.skip_gpu)

    md = render_markdown_report(
        model_ids=args.models,
        targets=targets,
        bench_reports=bench_reports,
        rerank_reports=rerank_reports,
        dense_reports=dense_reports,
        runtime_profiles=runtime_profiles,
        rerank_model=args.rerank_model,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(md, encoding="utf-8")
    print(f"Wrote comparison report to {args.out}")


if __name__ == "__main__":
    main()
