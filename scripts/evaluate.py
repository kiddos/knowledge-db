#!/usr/bin/env python3
"""Evaluate bilingual (English + Traditional Chinese) top-k retrieval on SNOMED-CT and LOINC."""

from __future__ import annotations

import argparse
import json
import pathlib
import time
from typing import Any

from knowledge_db.client import KnowledgeDBClient
from knowledge_db.config import DEFAULT_RERANK

ROOT = pathlib.Path(__file__).resolve().parent.parent


def evaluate_suite(
    client: KnowledgeDBClient,
    cases: dict[str, list[dict[str, Any]]],
    k: int = 10,
    rerank: bool = DEFAULT_RERANK,
    targets: tuple[str, ...] = ("snomed", "loinc", "icd10cm", "icd10pcs", "rxnorm", "hpo", "hl7"),
) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    if "snomed" in targets:
        client.snomed._ensure_loaded()
    if "loinc" in targets:
        client.loinc._ensure_loaded()
    if "icd10cm" in targets:
        client.icd10cm._ensure_loaded()
    if "icd10pcs" in targets:
        client.icd10pcs._ensure_loaded()
    if "rxnorm" in targets:
        client.rxnorm._ensure_loaded()
    if "hpo" in targets:
        client.hpo._ensure_loaded()
    if "hl7" in targets:
        client.hl7._ensure_loaded()
    if hasattr(client.embedder, "load"):
        client.embedder.load()
    if rerank and hasattr(client.reranker, "load"):
        client.reranker.load()

    for domain in targets:
        domain_cases = cases.get(domain, [])
        hits_at_1 = 0
        hits_at_5 = 0
        hits_at_k = 0
        rr_sum = 0.0
        latencies_ms: list[float] = []
        details: list[dict[str, Any]] = []

        for case in domain_cases:
            t0 = time.monotonic()
            if domain == "snomed":
                res = client.query_snomed(case["query"], k=k, rerank=rerank)
            elif domain == "loinc":
                res = client.query_loinc(case["query"], k=k, rerank=rerank)
            elif domain == "icd10cm":
                res = client.query_icd10cm(case["query"], k=k, rerank=rerank)
            elif domain == "icd10pcs":
                res = client.query_icd10pcs(case["query"], k=k, rerank=rerank)
            elif domain == "hpo":
                res = client.query_hpo(case["query"], k=k, rerank=rerank)
            elif domain == "hl7":
                res = client.query_hl7(case["query"], k=k, rerank=rerank)
            else:
                res = client.query_rxnorm(case["query"], k=k, rerank=rerank)
            dt_ms = (time.monotonic() - t0) * 1000.0
            latencies_ms.append(dt_ms)

            codes = [r["code"] for r in res]
            expected = set(case["expected_any"])
            rank = next((idx + 1 for idx, code in enumerate(codes) if code in expected), None)
            if rank == 1:
                hits_at_1 += 1
            if rank is not None and rank <= 5:
                hits_at_5 += 1
            if rank is not None and rank <= k:
                hits_at_k += 1
                rr_sum += 1.0 / rank

            top_label = ""
            if res:
                top_label = (res[0].get("preferred_term") or res[0].get("long_common_name") or
                             res[0].get("desc") or res[0].get("long_desc") or res[0].get("title") or
                             res[0].get("name", ""))
            details.append({
                "id": case["id"],
                "lang": case["lang"],
                "query": case["query"],
                "rank": rank,
                "top1": codes[0] if codes else None,
                "top1_label": top_label,
                "top5": codes[:5],
                "latency_ms": round(dt_ms, 1),
            })

        n = len(domain_cases)
        summary[domain] = {
            "count": n,
            "recall@1": round(hits_at_1 / n, 4) if n else 0.0,
            "recall@5": round(hits_at_5 / n, 4) if n else 0.0,
            f"recall@{k}": round(hits_at_k / n, 4) if n else 0.0,
            "mrr": round(rr_sum / n, 4) if n else 0.0,
            "avg_latency_ms": round(sum(latencies_ms) / n, 1) if n else 0.0,
            "details": details,
        }
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Evaluate SNOMED-CT, LOINC, and ICD-10-CM retrieval.")
    parser.add_argument(
        "--suite",
        type=pathlib.Path,
        default=ROOT / "tests" / "benchmark_queries.json",
    )
    parser.add_argument(
        "--target",
        choices=("all", "snomed", "loinc", "icd10cm", "icd10pcs", "rxnorm", "hpo", "hl7"),
        default="all",
    )
    parser.add_argument("-k", type=int, default=10)
    rerank_group = parser.add_mutually_exclusive_group()
    rerank_group.add_argument("--rerank", dest="rerank", action="store_true")
    rerank_group.add_argument("--no-rerank", dest="rerank", action="store_false")
    parser.set_defaults(rerank=DEFAULT_RERANK)
    parser.add_argument("--out", type=pathlib.Path, default=None)
    parser.add_argument("--embed-model", default=None, help="Embedding model ID / vector DB")
    parser.add_argument("--rerank-model", default=None, help="Reranker model ID to use")
    args = parser.parse_args()

    targets = (("snomed", "loinc", "icd10cm", "icd10pcs", "rxnorm", "hpo",
                "hl7") if args.target == "all" else (args.target,))
    cases = json.loads(args.suite.read_text(encoding="utf-8"))
    client = KnowledgeDBClient(embed_model=args.embed_model, rerank_model=args.rerank_model)
    report = evaluate_suite(client, cases, k=args.k, rerank=args.rerank, targets=targets)

    for domain, stats in report.items():
        print(f"=== {domain.upper()} (rerank={args.rerank}) === "
              f"R@1={stats['recall@1']:.2%} R@5={stats['recall@5']:.2%} "
              f"R@{args.k}={stats[f'recall@{args.k}']:.2%} MRR={stats['mrr']:.3f} "
              f"avg={stats['avg_latency_ms']}ms")
        for d in stats["details"]:
            status = f"rank={d['rank']}" if d["rank"] else "MISS"
            print(f"  [{d['lang']:5s}] {d['id']:24s} -> {status:8s} "
                  f"top1={d['top1']} ({d['top1_label'][:45]}) [{d['latency_ms']}ms]")

    if args.out:
        args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
