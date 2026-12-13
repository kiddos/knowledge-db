#!/usr/bin/env python3
"""CLI tool to query ICD-11 locally (SimpleTabulation TSV) and via WHO ICD-API v2."""

from __future__ import annotations

import argparse
import csv
import json
import pathlib
import re
import sys
from typing import Any

from icd11_client import (
    DEFAULT_LANGUAGE,
    DEFAULT_LINEARIZATION,
    DEFAULT_RELEASE_ID,
    ICD11Client,
    extract_browser_url,
    to_https_api_url,
)

ICD11_DIR = pathlib.Path(__file__).resolve().parent.parent
TABULATION_TXT = ICD11_DIR / "data" / "SimpleTabulation-ICD-11-MMS-en.txt"


def load_local_rows(txt_path: pathlib.Path = TABULATION_TXT) -> list[dict[str, str]]:
    """Load all 37,113 rows from SimpleTabulation-ICD-11-MMS-en.txt."""
    with txt_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh, delimiter="\t", quotechar='"', doublequote=True)
        header = next(reader)[:18]
        return [dict(zip(header, row)) for row in reader]


def clean_title(title: str) -> str:
    """Strip leading ``'- '`` hierarchy markers from a SimpleTabulation Title."""
    return re.sub(r"^(?:- )+", "", title)


def find_local_matches(
    rows: list[dict[str, str]],
    *,
    code: str | None = None,
    uri: str | None = None,
    query: str | None = None,
    limit: int = 10,
) -> list[dict[str, str]]:
    """Search local SimpleTabulation rows by exact code, URI, or substring query."""
    if code:
        target = code.strip().upper()
        return [r for r in rows if r["Code"].upper() == target]
    if uri:
        norm = uri.strip().replace("https://", "http://")
        return [r for r in rows if r["Foundation URI"] == norm or r["Linearization URI"] == norm]
    if query:
        needle = query.strip().lower()
        hits = []
        for r in rows:
            title_clean = clean_title(r["Title"]).lower()
            if needle in title_clean or needle == r["Code"].lower():
                hits.append(r)
                if len(hits) >= limit:
                    break
        return hits
    return []


def _text_val(obj: Any) -> str:
    if isinstance(obj, dict):
        return str(obj.get("@value", ""))
    return str(obj) if obj is not None else ""


def format_api_entity(data: dict[str, Any]) -> dict[str, Any]:
    """Extract a concise summary dictionary from a Foundation or Linearization entity."""
    summary: dict[str, Any] = {
        "id": data.get("@id"),
        "classKind": data.get("classKind"),
        "code": data.get("code"),
        "source": data.get("source"),
        "title": _text_val(data.get("title")),
        "definition": _text_val(data.get("definition")),
        "fullySpecifiedName": _text_val(data.get("fullySpecifiedName")),
        "browserUrl": data.get("browserUrl"),
        "parent": data.get("parent", []),
        "childCount": len(data.get("child", [])),
    }
    for key in ("synonym", "inclusion", "exclusion", "indexTerm", "narrowerTerm"):
        items = data.get(key)
        if items:
            summary[key] = [_text_val(x.get("label")) for x in items[:15]]
    if data.get("postcoordinationScale"):
        summary["postcoordinationAxes"] = [{
            "axisName": sc.get("axisName"),
            "required": sc.get("requiredPostcoordination"),
            "allowMultiple": sc.get("allowMultipleValues"),
        } for sc in data["postcoordinationScale"]]
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Look up or search ICD-11 locally and via WHO ICD-API v2.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--code",
                       help="ICD-11 code or postcoordination string (e.g. 1A00, 1A00&XN62R)")
    group.add_argument("--uri", help="Foundation or Linearization URI (http:// or https://)")
    group.add_argument("--search", help="Search query text")
    group.add_argument("--autocode", help="Diagnostic text for autocode endpoint")

    parser.add_argument("--release",
                        default=DEFAULT_RELEASE_ID,
                        help="Release ID (default: 2026-01)")
    parser.add_argument("--linearization",
                        default=DEFAULT_LINEARIZATION,
                        help="Linearization (default: mms)")
    parser.add_argument("--lang",
                        default=DEFAULT_LANGUAGE,
                        help="Accept-Language ISO 639-1 code (e.g. en, zh)")
    parser.add_argument("--foundation",
                        action="store_true",
                        help="Query Foundation instead of linearization")
    parser.add_argument("--include", help="Optional include query param (e.g. ancestor,descendant)")
    parser.add_argument("--limit",
                        type=int,
                        default=10,
                        help="Max results for search (default: 10)")
    parser.add_argument("--local-only",
                        action="store_true",
                        help="Only query local SimpleTabulation TSV")
    parser.add_argument("--api-only",
                        action="store_true",
                        help="Skip local SimpleTabulation TSV lookup")
    parser.add_argument("--json", action="store_true", help="Print raw JSON output")
    args = parser.parse_args()

    result: dict[str, Any] = {}

    if not args.api_only and TABULATION_TXT.exists():
        rows = load_local_rows()
        local_hits = find_local_matches(
            rows,
            code=args.code,
            uri=args.uri,
            query=args.search or args.autocode,
            limit=args.limit,
        )
        result["local"] = [{
            "code": r["Code"],
            "classKind": r["ClassKind"],
            "chapter": r["ChapterNo"],
            "title": clean_title(r["Title"]),
            "isResidual": r["IsResidual"] == "True",
            "isLeaf": r["isLeaf"] == "True",
            "primaryTabulation": r["Primary tabulation"],
            "foundationUri": r["Foundation URI"],
            "linearizationUri": r["Linearization URI"],
            "browserUrl": extract_browser_url(r["BrowserLink"]),
        } for r in local_hits]

    if not args.local_only:
        with ICD11Client(language=args.lang) as client:
            if args.code:
                payload = client.describe(
                    code=args.code,
                    release_id=args.release,
                    linearization=args.linearization,
                )
                result["api"] = payload if args.json else payload
            elif args.uri:
                uri = args.uri.strip()
                if args.foundation or "/icd/entity/" in uri:
                    payload = client.get_foundation_entity(
                        uri,
                        release_id=args.release if args.foundation else None,
                        include=args.include,
                    )
                else:
                    payload = client.get_linearization_entity(
                        uri,
                        release_id=args.release,
                        linearization=args.linearization,
                        include=args.include,
                    )
                result["api"] = payload if args.json else format_api_entity(payload)
            elif args.search:
                if args.foundation:
                    payload = client.search_foundation(
                        args.search,
                        release_id=args.release,
                        flat_results=True,
                        highlighting_enabled=False,
                    )
                else:
                    payload = client.search_linearization(
                        args.search,
                        release_id=args.release,
                        linearization=args.linearization,
                        flat_results=True,
                        highlighting_enabled=False,
                    )
                if args.json:
                    result["api"] = payload
                else:
                    hits = payload.get("destinationEntities", [])[:args.limit]
                    result["api"] = [{
                        "code": h.get("theCode"),
                        "title": h.get("title"),
                        "id": to_https_api_url(h["id"]) if h.get("id") else None,
                        "score": h.get("score"),
                        "chapter": h.get("chapter"),
                    } for h in hits]
            elif args.autocode:
                if args.foundation:
                    payload = client.autocode_foundation(args.autocode, release_id=args.release)
                else:
                    payload = client.autocode_linearization(
                        args.autocode,
                        release_id=args.release,
                        linearization=args.linearization,
                    )
                result["api"] = payload

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
