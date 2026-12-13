#!/usr/bin/env python3
"""Inspect and resolve URIs and BrowserLinks in ICD11/data/SimpleTabulation-ICD-11-MMS-en.txt.

Demonstrates how local columns map to WHO ICD-API v2 endpoints:
  1. Foundation URI    -> https://id.who.int/icd/entity/<id>
  2. Linearization URI -> https://id.who.int/icd/release/11/<releaseId>/mms/<id>[/other|/unspecified]
  3. BrowserLink       -> Extracted URL from Excel =hyperlink("...","browser") formula
"""

from __future__ import annotations

import argparse
import csv
import json
import pathlib
from typing import Any

import httpx

from icd11_client import (
    DEFAULT_LANGUAGE,
    DEFAULT_LINEARIZATION,
    DEFAULT_RELEASE_ID,
    ICD11Client,
    extract_browser_url,
    extract_entity_tail,
    to_https_api_url,
)

ICD11_DIR = pathlib.Path(__file__).resolve().parent.parent
TABULATION_TXT = ICD11_DIR / "data" / "SimpleTabulation-ICD-11-MMS-en.txt"


def map_row_links(
    row: dict[str, str],
    *,
    release_id: str = DEFAULT_RELEASE_ID,
    linearization: str = DEFAULT_LINEARIZATION,
) -> dict[str, str | None]:
    """Convert raw SimpleTabulation link columns into API v2 HTTPS endpoints."""
    foundation_uri = row["Foundation URI"].strip()
    lin_uri = row["Linearization URI"].strip()
    tail = extract_entity_tail(lin_uri, kind=linearization)
    return {
        "code": row["Code"],
        "classKind": row["ClassKind"],
        "isResidual": row["IsResidual"],
        "title": row["Title"].lstrip("- "),
        "foundationApiUrl": to_https_api_url(foundation_uri) if foundation_uri else None,
        "linearizationVersionlessUrl": to_https_api_url(lin_uri),
        "linearizationReleaseUrl":
            (f"https://id.who.int/icd/release/11/{release_id}/{linearization}/{tail}"),
        "browserUrl": extract_browser_url(row["BrowserLink"]),
    }


def select_rows(
    txt_path: pathlib.Path,
    *,
    codes: list[str] | None = None,
    sample: bool = False,
) -> list[dict[str, str]]:
    """Select target rows by code or pick a representative cross-section."""
    with txt_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh, delimiter="\t", quotechar='"', doublequote=True)
        header = next(reader)[:18]
        rows = [dict(zip(header, r)) for r in reader]

    if codes:
        wanted = {c.strip().upper() for c in codes}
        return [r for r in rows if r["Code"].upper() in wanted]

    if sample:
        picks: list[dict[str, str]] = []
        predicates = [
            ("chapter", lambda r: r["ClassKind"] == "chapter"),
            ("block", lambda r: r["ClassKind"] == "block" and bool(r["BlockId"])),
            ("stem_category", lambda r: r["Code"] == "1A00"),
            ("residual_other", lambda r: r["Code"] == "1A03.Y"),
            ("extension_code", lambda r: r["Code"] == "XA7D89"),
            ("nocode_assigned", lambda r: r["Code"] == "_NOCODEASSIGNED"),
        ]
        for _, pred in predicates:
            for r in rows:
                if pred(r):
                    picks.append(r)
                    break
        return picks

    return rows[:10]


def verify_live(
    client: ICD11Client,
    mapped: dict[str, str | None],
    *,
    release_id: str,
    linearization: str,
) -> dict[str, Any]:
    """Query the live API v2 for a mapped row and summarize the result."""
    out: dict[str, Any] = dict(mapped)
    lin_url = mapped["linearizationReleaseUrl"]
    if lin_url:
        try:
            ent = client.get_linearization_entity(
                lin_url,
                release_id=release_id,
                linearization=linearization,
            )
            title = ent.get("title", {})
            out["liveLinearizationStatus"] = 200
            out["liveTitle"] = title.get("@value") if isinstance(title, dict) else title
            out["liveCode"] = ent.get("code")
        except httpx.HTTPStatusError as exc:
            out["liveLinearizationStatus"] = exc.response.status_code

    f_url = mapped["foundationApiUrl"]
    if f_url:
        try:
            f_ent = client.get_foundation_entity(f_url)
            f_title = f_ent.get("title", {})
            out["liveFoundationStatus"] = 200
            out["liveFoundationTitle"] = (f_title.get("@value")
                                          if isinstance(f_title, dict) else f_title)
        except httpx.HTTPStatusError as exc:
            out["liveFoundationStatus"] = exc.response.status_code
    return out


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Resolve SimpleTabulation URIs and BrowserLinks to WHO ICD-API v2 URLs.")
    parser.add_argument("--code", nargs="+", help="One or more ICD-11 codes to resolve")
    parser.add_argument("--sample",
                        action="store_true",
                        help="Resolve a representative sample of row types")
    parser.add_argument("--release",
                        default=DEFAULT_RELEASE_ID,
                        help="Target API release ID (default: 2026-01)")
    parser.add_argument("--linearization",
                        default=DEFAULT_LINEARIZATION,
                        help="Linearization (default: mms)")
    parser.add_argument("--lang",
                        default=DEFAULT_LANGUAGE,
                        help="Accept-Language for live verification")
    parser.add_argument("--verify",
                        action="store_true",
                        help="Call live WHO ICD-API v2 to verify resolved URLs")
    args = parser.parse_args()

    rows = select_rows(TABULATION_TXT, codes=args.code, sample=args.sample or not args.code)
    mapped_list = [
        map_row_links(r, release_id=args.release, linearization=args.linearization) for r in rows
    ]

    if args.verify:
        with ICD11Client(language=args.lang) as client:
            output = [
                verify_live(
                    client,
                    m,
                    release_id=args.release,
                    linearization=args.linearization,
                ) for m in mapped_list
            ]
    else:
        output = mapped_list

    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
