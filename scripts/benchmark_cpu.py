#!/usr/bin/env python3
"""CPU-only retrieval & latency benchmark for SNOMED-CT and LOINC search."""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import platform
import resource
import sys
import time
from typing import Any, Sequence

# Force CPU-only visibility before torch is imported.
os.environ.setdefault("CUDA_VISIBLE_DEVICES", "")

import numpy as np
import torch

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from knowledge_db.client import KnowledgeDBClient
from knowledge_db.config import DEFAULT_RERANK_CANDIDATES, DEFAULT_TOP_K, RERANK_MODEL_ID
from knowledge_db.embeddings import create_embedder, create_reranker


class _TimedEmbedder:
    """Proxy around an embedder that records encode_query wall time."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.last_ms: float = 0.0

    def load(self) -> None:
        if hasattr(self._inner, "load"):
            self._inner.load()

    def encode_query(self, query: str, instruction: str) -> np.ndarray:
        t0 = time.perf_counter()
        out = self._inner.encode_query(query, instruction)
        self.last_ms += (time.perf_counter() - t0) * 1000.0
        return out

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


class _TimedReranker:
    """Proxy around a reranker that records score_pairs wall time."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.last_ms: float = 0.0

    def load(self) -> None:
        if hasattr(self._inner, "load"):
            self._inner.load()

    def score(
        self,
        query: str,
        documents: Sequence[str],
        instruction: str,
        batch_size: int = 16,
    ) -> list[float]:
        t0 = time.perf_counter()
        out = self._inner.score(query, documents, instruction)
        self.last_ms += (time.perf_counter() - t0) * 1000.0
        return out

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def _current_rss_mb() -> float:
    """Read current resident set size (VmRSS) in MiB on Linux, or 0.0 if unavailable."""
    status_path = pathlib.Path("/proc/self/status")
    if status_path.exists():
        for line in status_path.read_text(encoding="utf-8").splitlines():
            if line.startswith("VmRSS:"):
                parts = line.split()
                if len(parts) >= 2 and parts[1].isdigit():
                    return round(int(parts[1]) / 1024.0, 1)
    ru = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(ru / 1024.0, 1)


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = (len(sorted_vals) - 1) * (pct / 100.0)
    lo = int(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def _summarize_latencies(values: list[float]) -> dict[str, float]:
    if not values:
        return {"min": 0.0, "mean": 0.0, "p50": 0.0, "p95": 0.0, "max": 0.0}
    ordered = sorted(values)
    return {
        "min": round(ordered[0], 1),
        "mean": round(sum(ordered) / len(ordered), 1),
        "p50": round(_percentile(ordered, 50.0), 1),
        "p95": round(_percentile(ordered, 95.0), 1),
        "max": round(ordered[-1], 1),
    }


def _collect_system_info(client: KnowledgeDBClient) -> dict[str, Any]:
    embedder_device = str(getattr(client.embedder, "device", "cpu"))
    embedder_dtype = str(getattr(client.embedder, "dtype", "unknown"))
    reranker_device = str(getattr(client.reranker, "device", "cpu"))
    reranker_model = str(getattr(client, "rerank_model_id", ""))
    reranker_dtype = str(getattr(client.reranker, "dtype", "unknown"))
    return {
        "platform": platform.platform(),
        "processor": platform.processor() or platform.machine(),
        "cpu_count": os.cpu_count() or 1,
        "torch_version": torch.__version__,
        "torch_num_threads": torch.get_num_threads(),
        "cuda_available_in_process": torch.cuda.is_available(),
        "embedder_device": embedder_device,
        "embedder_dtype": embedder_dtype,
        "reranker_model": reranker_model,
        "reranker_device": reranker_device,
        "reranker_dtype": reranker_dtype,
    }


def run_cpu_benchmark(
    client: KnowledgeDBClient,
    cases: dict[str, list[dict[str, Any]]],
    *,
    targets: tuple[str, ...] = ("snomed", "loinc"),
    modes: tuple[bool, ...] = (False,),
    k: int = DEFAULT_TOP_K,
    rerank_candidates: int = DEFAULT_RERANK_CANDIDATES,
    warmup_queries: int = 1,
    repeat: int = 1,
    max_queries: int | None = None,
    verbose: bool = True,
) -> dict[str, Any]:
    """Run CPU-only retrieval benchmark and return structured timing + quality metrics."""
    rss_before_mb = _current_rss_mb()
    load_times_ms: dict[str, float] = {}

    if "snomed" in targets:
        t0 = time.perf_counter()
        client.snomed._ensure_loaded()
        load_times_ms["snomed_db"] = round((time.perf_counter() - t0) * 1000.0, 1)

    if "loinc" in targets:
        t0 = time.perf_counter()
        client.loinc._ensure_loaded()
        load_times_ms["loinc_db"] = round((time.perf_counter() - t0) * 1000.0, 1)

    if "icd10cm" in targets:
        t0 = time.perf_counter()
        client.icd10cm._ensure_loaded()
        load_times_ms["icd10cm_db"] = round((time.perf_counter() - t0) * 1000.0, 1)

    if "icd10pcs" in targets:
        t0 = time.perf_counter()
        client.icd10pcs._ensure_loaded()
        load_times_ms["icd10pcs_db"] = round((time.perf_counter() - t0) * 1000.0, 1)

    if "rxnorm" in targets:
        t0 = time.perf_counter()
        client.rxnorm._ensure_loaded()
        load_times_ms["rxnorm_db"] = round((time.perf_counter() - t0) * 1000.0, 1)

    if hasattr(client.embedder, "load"):
        t0 = time.perf_counter()
        client.embedder.load()
        load_times_ms["embedder"] = round((time.perf_counter() - t0) * 1000.0, 1)

    if any(modes) and hasattr(client.reranker, "load"):
        t0 = time.perf_counter()
        client.reranker.load()
        load_times_ms["reranker"] = round((time.perf_counter() - t0) * 1000.0, 1)

    timed_embedder = _TimedEmbedder(client.embedder)
    timed_reranker = _TimedReranker(client.reranker)
    client.snomed._embedder = timed_embedder
    client.snomed._reranker = timed_reranker
    client.loinc._embedder = timed_embedder
    client.loinc._reranker = timed_reranker
    client.icd10cm._embedder = timed_embedder
    client.icd10cm._reranker = timed_reranker
    client.icd10pcs._embedder = timed_embedder
    client.icd10pcs._reranker = timed_reranker
    client.rxnorm._embedder = timed_embedder
    client.rxnorm._reranker = timed_reranker

    rss_after_load_mb = _current_rss_mb()
    results_by_mode: dict[str, Any] = {}

    for rerank in modes:
        mode_key = "rerank" if rerank else "no_rerank"
        domain_reports: dict[str, Any] = {}

        for domain in targets:
            domain_cases = list(cases.get(domain, []))
            if max_queries is not None and max_queries > 0:
                domain_cases = domain_cases[:max_queries]

            if domain == "snomed":
                query_fn = client.query_snomed
            elif domain == "loinc":
                query_fn = client.query_loinc
            elif domain == "icd10cm":
                query_fn = client.query_icd10cm
            elif domain == "icd10pcs":
                query_fn = client.query_icd10pcs
            else:
                query_fn = client.query_rxnorm

            # Warmup queries (excluded from steady-state latency stats)
            warmup_latencies_ms: list[float] = []
            if domain_cases and warmup_queries > 0:
                for w_idx in range(warmup_queries):
                    w_case = domain_cases[w_idx % len(domain_cases)]
                    t0 = time.perf_counter()
                    query_fn(
                        w_case["query"],
                        k=k,
                        rerank=rerank,
                        rerank_candidates=rerank_candidates,
                    )
                    warmup_latencies_ms.append(round((time.perf_counter() - t0) * 1000.0, 1))

            total_ms_list: list[float] = []
            embed_ms_list: list[float] = []
            retrieval_ms_list: list[float] = []
            rerank_ms_list: list[float] = []
            hits_at_1 = 0
            hits_at_5 = 0
            hits_at_k = 0
            rr_sum = 0.0
            details: list[dict[str, Any]] = []

            for rep in range(repeat):
                for case in domain_cases:
                    timed_embedder.last_ms = 0.0
                    timed_reranker.last_ms = 0.0

                    t0 = time.perf_counter()
                    res = query_fn(
                        case["query"],
                        k=k,
                        rerank=rerank,
                        rerank_candidates=rerank_candidates,
                    )
                    total_ms = (time.perf_counter() - t0) * 1000.0
                    embed_ms = timed_embedder.last_ms
                    rerank_ms = timed_reranker.last_ms
                    retrieval_ms = max(0.0, total_ms - embed_ms - rerank_ms)

                    total_ms_list.append(total_ms)
                    embed_ms_list.append(embed_ms)
                    retrieval_ms_list.append(retrieval_ms)
                    rerank_ms_list.append(rerank_ms)

                    codes = [r["code"] for r in res]
                    expected = set(case["expected_any"])
                    rank = next(
                        (idx + 1 for idx, code in enumerate(codes) if code in expected),
                        None,
                    )
                    if rep == 0:
                        if rank == 1:
                            hits_at_1 += 1
                        if rank is not None and rank <= 5:
                            hits_at_5 += 1
                        if rank is not None and rank <= k:
                            hits_at_k += 1
                            rr_sum += 1.0 / rank

                        top_label = ""
                        if res:
                            top_label = (res[0].get("preferred_term") or
                                         res[0].get("long_common_name") or res[0].get("desc") or
                                         res[0].get("long_desc") or res[0].get("name", ""))
                        details.append({
                            "id": case["id"],
                            "lang": case["lang"],
                            "query": case["query"],
                            "rank": rank,
                            "top1": codes[0] if codes else None,
                            "top1_label": top_label,
                            "total_ms": round(total_ms, 1),
                            "embed_ms": round(embed_ms, 1),
                            "retrieval_ms": round(retrieval_ms, 1),
                            "rerank_ms": round(rerank_ms, 1),
                        })
                        if verbose:
                            status = f"rank={rank}" if rank else "MISS"
                            print(
                                f"  [{mode_key}] [{domain}] [{case['lang']:5s}] "
                                f"{case['id']:24s} -> {status:7s} "
                                f"total={total_ms:7.1f}ms "
                                f"(embed={embed_ms:6.1f}, db={retrieval_ms:5.1f}, "
                                f"rerank={rerank_ms:6.1f})",
                                flush=True,
                            )

            n_unique = len(domain_cases)
            total_wall_s = sum(total_ms_list) / 1000.0
            qps = round(len(total_ms_list) / total_wall_s, 3) if total_wall_s > 0 else 0.0
            domain_reports[domain] = {
                "unique_queries": n_unique,
                "measured_runs": len(total_ms_list),
                "warmup_latencies_ms": warmup_latencies_ms,
                "recall@1": round(hits_at_1 / n_unique, 4) if n_unique else 0.0,
                "recall@5": round(hits_at_5 / n_unique, 4) if n_unique else 0.0,
                f"recall@{k}": round(hits_at_k / n_unique, 4) if n_unique else 0.0,
                "mrr": round(rr_sum / n_unique, 4) if n_unique else 0.0,
                "qps": qps,
                "latency_ms": {
                    "total": _summarize_latencies(total_ms_list),
                    "embed": _summarize_latencies(embed_ms_list),
                    "retrieval": _summarize_latencies(retrieval_ms_list),
                    "rerank": _summarize_latencies(rerank_ms_list),
                },
                "details": details,
            }

        results_by_mode[mode_key] = domain_reports

    rss_after_bench_mb = _current_rss_mb()
    return {
        "system": _collect_system_info(client),
        "memory_mb": {
            "rss_before_load": rss_before_mb,
            "rss_after_load": rss_after_load_mb,
            "rss_after_benchmark": rss_after_bench_mb,
        },
        "load_times_ms": load_times_ms,
        "config": {
            "targets": list(targets),
            "modes": ["rerank" if m else "no_rerank" for m in modes],
            "k": k,
            "rerank_candidates": rerank_candidates,
            "warmup_queries": warmup_queries,
            "repeat": repeat,
            "max_queries": max_queries,
        },
        "results": results_by_mode,
    }


def _print_summary(report: dict[str, Any], k: int) -> None:
    sys_info = report["system"]
    mem = report["memory_mb"]
    print("\n=== CPU BENCHMARK ENVIRONMENT ===", flush=True)
    print(
        f"CPU: {sys_info['processor']} ({sys_info['cpu_count']} cores) | "
        f"torch={sys_info['torch_version']} threads={sys_info['torch_num_threads']} | "
        f"device={sys_info['embedder_device']} ({sys_info['embedder_dtype']}) | "
        f"cuda_available={sys_info['cuda_available_in_process']}",
        flush=True,
    )
    print(
        f"RSS Memory (MiB): before={mem['rss_before_load']} -> "
        f"loaded={mem['rss_after_load']} -> done={mem['rss_after_benchmark']}",
        flush=True,
    )
    print(f"Load times (ms): {report['load_times_ms']}", flush=True)

    for mode_key, domains in report["results"].items():
        for domain, stats in domains.items():
            lat = stats["latency_ms"]
            print(
                f"\n=== {domain.upper()} [{mode_key}] "
                f"(n={stats['unique_queries']}, runs={stats['measured_runs']}) ===",
                flush=True,
            )
            print(
                f"Quality : R@1={stats['recall@1']:.2%} "
                f"R@5={stats['recall@5']:.2%} "
                f"R@{k}={stats[f'recall@{k}']:.2%} "
                f"MRR={stats['mrr']:.3f} | QPS={stats['qps']}",
                flush=True,
            )
            for stage in ("total", "embed", "retrieval", "rerank"):
                s = lat[stage]
                print(
                    f"  {stage:9s}: mean={s['mean']:7.1f}ms  p50={s['p50']:7.1f}ms  "
                    f"p95={s['p95']:7.1f}ms  min={s['min']:7.1f}ms  max={s['max']:7.1f}ms",
                    flush=True,
                )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run CPU-only search benchmark on SNOMED-CT and LOINC.")
    parser.add_argument(
        "--suite",
        type=pathlib.Path,
        default=ROOT / "tests" / "benchmark_queries.json",
        help="Path to benchmark query JSON suite.",
    )
    parser.add_argument(
        "--target",
        choices=("all", "snomed", "loinc", "icd10cm", "icd10pcs", "rxnorm"),
        default="all",
        help="Which knowledge DB(s) to benchmark.",
    )
    parser.add_argument(
        "--mode",
        choices=("no-rerank", "rerank", "both"),
        default="no-rerank",
        help="Whether to run without reranker, with reranker, or both.",
    )
    parser.add_argument("-k", type=int, default=DEFAULT_TOP_K, help="Top-k results.")
    parser.add_argument(
        "--rerank-candidates",
        type=int,
        default=DEFAULT_RERANK_CANDIDATES,
        help="Number of candidates passed to Qwen3-Reranker when rerank is enabled.",
    )
    parser.add_argument(
        "--warmup-queries",
        type=int,
        default=1,
        help="Warmup queries per domain/mode before timing.",
    )
    parser.add_argument(
        "--repeat",
        type=int,
        default=1,
        help="Number of passes over the query suite.",
    )
    parser.add_argument(
        "--max-queries",
        type=int,
        default=None,
        help="Optional limit on queries per domain (useful for quick CPU sweeps).",
    )
    parser.add_argument(
        "--threads",
        type=int,
        default=None,
        help="Optional torch.set_num_threads() override.",
    )
    parser.add_argument(
        "--out",
        type=pathlib.Path,
        default=None,
        help="Optional path to write JSON benchmark report.",
    )
    parser.add_argument(
        "--embed-model",
        default=None,
        help="Embedding model ID / vector DB to benchmark (defaults to configured model).",
    )
    parser.add_argument(
        "--rerank-model",
        default=None,
        help="Reranker model ID to benchmark (defaults to configured RERANK_MODEL_ID).",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress per-query progress lines.",
    )
    args = parser.parse_args()

    if args.threads is not None and args.threads > 0:
        torch.set_num_threads(args.threads)

    targets = (("snomed", "loinc", "icd10cm", "icd10pcs", "rxnorm") if args.target == "all" else
               (args.target,))
    if args.mode == "no-rerank":
        modes: tuple[bool, ...] = (False,)
    elif args.mode == "rerank":
        modes = (True,)
    else:
        modes = (False, True)

    cases = json.loads(args.suite.read_text(encoding="utf-8"))
    embedder = (create_embedder(model_id=args.embed_model, device="cpu", num_threads=args.threads)
                if args.embed_model else create_embedder(device="cpu", num_threads=args.threads))
    reranker_model_id = args.rerank_model or RERANK_MODEL_ID
    reranker = create_reranker(
        model_id=reranker_model_id,
        device="cpu",
        num_threads=args.threads,
    )
    client = KnowledgeDBClient(
        embed_model=args.embed_model,
        embedder=embedder,
        rerank_model=reranker_model_id,
        reranker=reranker,
    )
    report = run_cpu_benchmark(
        client,
        cases,
        targets=targets,
        modes=modes,
        k=args.k,
        rerank_candidates=args.rerank_candidates,
        warmup_queries=args.warmup_queries,
        repeat=args.repeat,
        max_queries=args.max_queries,
        verbose=not args.quiet,
    )
    _print_summary(report, k=args.k)

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"\nSaved JSON report to {args.out}", flush=True)


if __name__ == "__main__":
    main()
