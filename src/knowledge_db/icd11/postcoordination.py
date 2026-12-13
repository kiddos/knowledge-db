"""Offline ICD-11 postcoordination expression parser and SQLite resolver."""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

from knowledge_db.text_utils import normalize_whitespace

_DOTLESS_ICD11_RE = re.compile(r"^([0-9A-HJ-NP-TV-Z][0-9A-HJ-NP-Z]{3})([0-9A-HJ-NP-Z]{1,2})$")


def code_candidates(raw: str) -> list[str]:
    """Return normalized ICD-11 code lookup candidates (exact uppercased and dotted form)."""
    clean = normalize_whitespace(raw).upper()
    if not clean:
        return []
    out = [clean]
    if "." not in clean:
        m = _DOTLESS_ICD11_RE.match(clean)
        if m:
            dotted = f"{m.group(1)}.{m.group(2)}"
            if dotted not in out:
                out.append(dotted)
    else:
        dotless = clean.replace(".", "")
        if dotless not in out:
            out.append(dotless)
    return out


def _lookup_node(conn: sqlite3.Connection, raw_code: str) -> dict[str, Any] | None:
    for cand in code_candidates(raw_code):
        row = conn.execute(
            """
            SELECT row_id, code, chapter_no, class_kind, is_residual, is_extension,
                   primary_tabulation, title_en, title_zh_tw, linearization_uri,
                   foundation_uri, postcoordination_json
            FROM icd11_nodes
            WHERE code = ?
            LIMIT 1
            """,
            (cand,),
        ).fetchone()
        if row is not None:
            return {
                "code": str(row["code"]),
                "chapter_no": str(row["chapter_no"]),
                "class_kind": str(row["class_kind"]),
                "is_residual": bool(row["is_residual"]),
                "is_extension": bool(row["is_extension"]),
                "primary_tabulation": bool(row["primary_tabulation"]),
                "title_en": str(row["title_en"]),
                "title_zh_tw": str(row["title_zh_tw"]),
                "linearization_uri": str(row["linearization_uri"]),
                "foundation_uri": str(row["foundation_uri"]),
                "postcoordination_scales": json.loads(row["postcoordination_json"] or "[]"),
            }
    return None


def _axis_short_name(axis_uri: str) -> str:
    if "/" in axis_uri:
        return axis_uri.rsplit("/", 1)[-1]
    return axis_uri


def parse_postcoordination_expression(
    conn: sqlite3.Connection,
    expr: str,
) -> dict[str, Any]:
    """Parse and resolve an ICD-11 code or postcoordination expression offline.

    Supports cluster expressions separated by ``/`` (e.g. ``BD54/5A11``) and
    extension codes attached via ``&`` (e.g. ``1A00&XN62R`` or
    ``NC92.71&XK9K&XS7G``).
    """
    cleaned = normalize_whitespace(expr).upper()
    if not cleaned:
        raise ValueError("ICD-11 expression must not be empty")

    raw_clusters = [c.strip() for c in cleaned.split("/")]
    if any(not c for c in raw_clusters):
        raise ValueError(f"Empty cluster segment in ICD-11 expression: {expr!r}")

    clusters: list[dict[str, Any]] = []
    all_valid = True
    missing_codes: list[str] = []
    normalized_clusters: list[str] = []

    for cluster_idx, cluster_raw in enumerate(raw_clusters):
        parts = [p.strip() for p in cluster_raw.split("&")]
        if any(not p for p in parts):
            raise ValueError(f"Empty extension segment in ICD-11 cluster: {cluster_raw!r}")

        stem_raw = parts[0]
        ext_raws = parts[1:]

        stem_info = _lookup_node(conn, stem_raw)
        if stem_info is None:
            all_valid = False
            missing_codes.append(stem_raw)

        extensions: list[dict[str, Any]] = []
        norm_ext_codes: list[str] = []
        for ext_raw in ext_raws:
            ext_info = _lookup_node(conn, ext_raw)
            if ext_info is None:
                all_valid = False
                missing_codes.append(ext_raw)
                extensions.append({
                    "input_code": ext_raw,
                    "found": False,
                    "is_extension": ext_raw.startswith("X"),
                })
                norm_ext_codes.append(ext_raw)
            else:
                extensions.append({
                    "input_code": ext_raw,
                    "found": True,
                    "code": ext_info["code"],
                    "chapter_no": ext_info["chapter_no"],
                    "is_extension": ext_info["is_extension"],
                    "title_en": ext_info["title_en"],
                    "title_zh_tw": ext_info["title_zh_tw"],
                    "linearization_uri": ext_info["linearization_uri"],
                    "foundation_uri": ext_info["foundation_uri"],
                })
                norm_ext_codes.append(ext_info["code"])

        norm_stem = stem_info["code"] if stem_info is not None else stem_raw
        normalized_clusters.append("&".join([norm_stem, *norm_ext_codes]))

        allowed_axes: list[dict[str, Any]] = []
        if stem_info is not None:
            for sc in stem_info["postcoordination_scales"]:
                axis_uri = str(sc.get("axisName", ""))
                allowed_axes.append({
                    "axis": _axis_short_name(axis_uri),
                    "axis_uri": axis_uri,
                    "required": str(sc.get("requiredPostcoordination", "")).lower() == "true",
                    "allow_multiple": str(sc.get("allowMultipleValues", "")),
                    "scale_entities": list(sc.get("scaleEntity", [])),
                })

        clusters.append({
            "cluster_index": cluster_idx,
            "raw": cluster_raw,
            "stem": ({
                "input_code": stem_raw,
                "found": True,
                "code": stem_info["code"],
                "chapter_no": stem_info["chapter_no"],
                "is_residual": stem_info["is_residual"],
                "is_extension": stem_info["is_extension"],
                "title_en": stem_info["title_en"],
                "title_zh_tw": stem_info["title_zh_tw"],
                "linearization_uri": stem_info["linearization_uri"],
                "foundation_uri": stem_info["foundation_uri"],
            } if stem_info is not None else {
                "input_code": stem_raw,
                "found": False,
            }),
            "extensions": extensions,
            "allowed_postcoordination_axes": allowed_axes,
        })

    return {
        "input": expr,
        "normalized_expression": "/".join(normalized_clusters),
        "is_postcoordinated": len(clusters) > 1 or any(bool(c["extensions"]) for c in clusters),
        "valid": all_valid,
        "missing_codes": missing_codes,
        "cluster_count": len(clusters),
        "clusters": clusters,
    }
