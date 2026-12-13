"""Build the ICD-11 MMS SQLite (hierarchy + bilingual API enrichment + FTS5) and USearch vector DBs."""

from __future__ import annotations

import csv
import io
import json
import pathlib
import re
import sqlite3
import time
import zipfile
from typing import Any, Callable

from knowledge_db.config import (
    ICD11_DATA_DIR,
    ICD11_SQLITE_PATH,
)
from knowledge_db.hybrid import (
    build_corpus_vectors,
    finalize_sqlite_build,
    prepare_sqlite_build_conn,
)
from knowledge_db.text_utils import (
    normalize_whitespace,
    to_traditional_tw,
    tokenize_for_fts_index,
)

_HYPERLINK_RE = re.compile(r'^=hyperlink\("([^"]+)","([^"]*)"\)$')
_DASH_PREFIX_RE = re.compile(r"^((?:- )+)")
_DEFAULT_API_CACHE_NAME = "api_cache_2026-01.sqlite"


def _clean_text(text: str) -> str:
    return normalize_whitespace(text.replace("\xa0", " ").replace("\u200b", ""))


def _extract_title_and_depth(raw_title: str) -> tuple[int, str]:
    m = _DASH_PREFIX_RE.match(raw_title)
    depth = len(m.group(1)) // 2 if m else 0
    clean = _clean_text(raw_title[m.end():] if m else raw_title)
    return depth, clean


def _extract_entity_tail(uri: str) -> str:
    m = re.search(r"/icd/release/11/(?:[^/]+/)?mms/(.+)$", uri.strip())
    return m.group(1).lstrip("/") if m else uri.strip().lstrip("/")


def _extract_browser_url(cell: str) -> str:
    m = _HYPERLINK_RE.match(cell.strip())
    return m.group(1) if m else cell.strip()


def _lang_val(obj: Any) -> str:
    if isinstance(obj, dict):
        return _clean_text(str(obj.get("@value", "")))
    if obj is None:
        return ""
    return _clean_text(str(obj))


def _extract_term_labels(items: Any, *, skip_deprecated: bool = True) -> list[str]:
    if not isinstance(items, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        if skip_deprecated and item.get("deprecated"):
            continue
        label = _lang_val(item.get("label"))
        if label and label not in seen:
            seen.add(label)
            out.append(label)
    return out


def _extract_exclusions(items: Any) -> list[dict[str, str]]:
    if not isinstance(items, list):
        return []
    out: list[dict[str, str]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        label = _lang_val(item.get("label"))
        if not label:
            continue
        out.append({
            "label": label,
            "foundation_reference": str(item.get("foundationReference") or ""),
            "linearization_reference": str(item.get("linearizationReference") or ""),
        })
    return out


def _load_tabulation_rows(data_dir: pathlib.Path) -> tuple[str, list[dict[str, str]]]:
    txt_path = data_dir / "SimpleTabulation-ICD-11-MMS-en.txt"
    if txt_path.exists():
        raw_text = txt_path.read_text(encoding="utf-8-sig")
    else:
        zip_path = data_dir / "SimpleTabulation-ICD-11-MMS-en.zip"
        if not zip_path.exists():
            raise FileNotFoundError(f"Neither {txt_path} nor {zip_path} found in {data_dir}")
        with zipfile.ZipFile(zip_path, "r") as zf:
            raw_text = zf.read("SimpleTabulation-ICD-11-MMS-en.txt").decode("utf-8-sig")

    reader = csv.reader(io.StringIO(raw_text), delimiter="\t", quotechar='"', doublequote=True)
    header = next(reader)
    version_col = next((h for h in header[18:] if h.startswith("Version:")), "")
    release_label = version_col.split(":", 1)[1].strip() if ":" in version_col else "2026-12-12"
    cols = header[:18]
    rows = [dict(zip(cols, r)) for r in reader]
    return release_label, rows


def _open_api_cache(
    data_dir: pathlib.Path,
    api_cache_path: pathlib.Path | None,
) -> sqlite3.Connection | None:
    target = api_cache_path if api_cache_path is not None else (data_dir / _DEFAULT_API_CACHE_NAME)
    if not target.exists():
        return None
    conn = sqlite3.connect(f"file:{target}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _load_cached_api_map(
    cache_conn: sqlite3.Connection | None,
) -> tuple[str, dict[str, tuple[int, dict[str, Any], int, dict[str, Any]]]]:
    if cache_conn is None:
        return "", {}
    rel_row = cache_conn.execute("SELECT value FROM metadata WHERE key = 'release_id'").fetchone()
    api_release = str(rel_row[0]) if rel_row else "2026-01"
    out: dict[str, tuple[int, dict[str, Any], int, dict[str, Any]]] = {}
    for row in cache_conn.execute(
            "SELECT tail, status_en, json_en, status_zh, json_zh FROM mms_entities"):
        st_en = int(row["status_en"])
        st_zh = int(row["status_zh"])
        en_obj = json.loads(row["json_en"]) if st_en == 200 and row["json_en"] else {}
        zh_obj = json.loads(row["json_zh"]) if st_zh == 200 and row["json_zh"] else {}
        out[str(row["tail"])] = (st_en, en_obj, st_zh, zh_obj)
    return api_release, out


def _compose_search_doc(
    *,
    title_en: str,
    title_zh_tw: str,
    fsn_en: str,
    fsn_zh_tw: str,
    is_residual: bool,
    parent_title_en: str,
    parent_title_zh_tw: str,
) -> str:
    """Build concise bilingual dense embedding document (excluding exclusions/boilerplate)."""
    parts = [title_en]
    if title_zh_tw and title_zh_tw.lower() != title_en.lower():
        parts.append(title_zh_tw)
    base = " | ".join(parts)

    extras: list[str] = []
    if fsn_en and fsn_en.lower() != title_en.lower():
        extras.append(fsn_en)
    if fsn_zh_tw and fsn_zh_tw != title_zh_tw:
        extras.append(fsn_zh_tw)
    if not extras and is_residual and parent_title_en:
        extras.append(parent_title_en)
        if parent_title_zh_tw and parent_title_zh_tw != parent_title_en:
            extras.append(parent_title_zh_tw)

    if extras:
        return f"{base}; {'; '.join(extras)}"
    return base


def build_icd11_sqlite(
    data_dir: pathlib.Path = ICD11_DATA_DIR,
    sqlite_path: pathlib.Path = ICD11_SQLITE_PATH,
    api_cache_path: pathlib.Path | None = None,
) -> dict[str, Any]:
    """Build the ICD-11 MMS SQLite + FTS5 database from SimpleTabulation + optional WHO API cache."""
    t0 = time.monotonic()
    release_label, raw_rows = _load_tabulation_rows(data_dir)
    cache_conn = _open_api_cache(data_dir, api_cache_path)
    try:
        api_release, api_map = _load_cached_api_map(cache_conn)
    finally:
        if cache_conn is not None:
            cache_conn.close()

    # Pass 1: parse tree structure & enrich each row from API cache if present.
    parsed_nodes: list[dict[str, Any]] = []
    stack: list[tuple[int, int]] = []  # (tree_depth, row_id)
    chapter_info: dict[str, dict[str, Any]] = {}
    chapter_counts: dict[str, dict[str, int]] = {}

    for idx, rec in enumerate(raw_rows):
        row_id = idx + 1
        tree_depth, title_en = _extract_title_and_depth(rec["Title"])
        while stack and stack[-1][0] >= tree_depth:
            stack.pop()
        parent_row_id = stack[-1][1] if stack else None
        stack.append((tree_depth, row_id))

        lin_uri = rec["Linearization URI"].strip()
        f_uri = rec["Foundation URI"].strip()
        tail = _extract_entity_tail(lin_uri)
        code = _clean_text(rec["Code"])
        block_id = _clean_text(rec["BlockId"])
        class_kind = _clean_text(rec["ClassKind"])
        depth_in_kind = int(rec["DepthInKind"] or "1")
        is_residual = 1 if rec["IsResidual"].strip() == "True" else 0
        is_leaf = 1 if rec["isLeaf"].strip() == "True" else 0
        chapter_no = _clean_text(rec["ChapterNo"])
        is_extension = 1 if chapter_no == "X" else 0
        prim_raw = rec["Primary tabulation"].strip()
        primary_tab = (1 if prim_raw == "True" else (0 if prim_raw == "False" else None))
        no_nonres_children = int(rec["noOfNonResidualChildren"] or "0")
        browser_url = _extract_browser_url(rec["BrowserLink"])

        st_en, en_obj, st_zh, zh_obj = api_map.get(tail, (0, {}, 0, {}))
        title_zh_tw = to_traditional_tw(_lang_val(zh_obj.get("title"))) if st_zh == 200 else ""
        fsn_en = _lang_val(en_obj.get("fullySpecifiedName")) if st_en == 200 else ""
        fsn_zh_tw = (to_traditional_tw(_lang_val(zh_obj.get("fullySpecifiedName")))
                     if st_zh == 200 else "")
        def_en = _lang_val(en_obj.get("definition")) if st_en == 200 else ""
        def_zh_tw = to_traditional_tw(_lang_val(zh_obj.get("definition"))) if st_zh == 200 else ""
        ldef_en = _lang_val(en_obj.get("longDefinition")) if st_en == 200 else ""
        ldef_zh_tw = (to_traditional_tw(_lang_val(zh_obj.get("longDefinition")))
                      if st_zh == 200 else "")
        note_en = _lang_val(en_obj.get("codingNote")) if st_en == 200 else ""
        note_zh_tw = (to_traditional_tw(_lang_val(zh_obj.get("codingNote")))
                      if st_zh == 200 else "")

        inc_en = _extract_term_labels(en_obj.get("inclusion"), skip_deprecated=False)
        inc_zh = [
            to_traditional_tw(x)
            for x in _extract_term_labels(zh_obj.get("inclusion"), skip_deprecated=False)
        ]
        exc_en = _extract_exclusions(en_obj.get("exclusion"))
        exc_zh = [{
            **e, "label": to_traditional_tw(e["label"])
        } for e in _extract_exclusions(zh_obj.get("exclusion"))]
        idx_en = _extract_term_labels(en_obj.get("indexTerm"))
        idx_zh = [to_traditional_tw(x) for x in _extract_term_labels(zh_obj.get("indexTerm"))]
        postcoord = en_obj.get("postcoordinationScale") or []
        fce = en_obj.get("foundationChildElsewhere") or []

        node = {
            "row_id": row_id,
            "foundation_uri": f_uri,
            "linearization_uri": lin_uri,
            "entity_tail": tail,
            "code": code,
            "block_id": block_id,
            "class_kind": class_kind,
            "depth_in_kind": depth_in_kind,
            "tree_depth": tree_depth,
            "parent_row_id": parent_row_id,
            "chapter_no": chapter_no,
            "is_residual": is_residual,
            "is_leaf": is_leaf,
            "is_extension": is_extension,
            "primary_tabulation": primary_tab,
            "no_of_non_residual_children": no_nonres_children,
            "grouping1": _clean_text(rec["Grouping1"]),
            "grouping2": _clean_text(rec["Grouping2"]),
            "grouping3": _clean_text(rec["Grouping3"]),
            "grouping4": _clean_text(rec["Grouping4"]),
            "grouping5": _clean_text(rec["Grouping5"]),
            "title_en": title_en,
            "title_zh_tw": title_zh_tw,
            "fsn_en": fsn_en,
            "fsn_zh_tw": fsn_zh_tw,
            "definition_en": def_en,
            "definition_zh_tw": def_zh_tw,
            "long_definition_en": ldef_en,
            "long_definition_zh_tw": ldef_zh_tw,
            "coding_note_en": note_en,
            "coding_note_zh_tw": note_zh_tw,
            "inclusions_en": inc_en,
            "inclusions_zh_tw": inc_zh,
            "exclusions_en": exc_en,
            "exclusions_zh_tw": exc_zh,
            "index_terms_en": idx_en,
            "index_terms_zh_tw": idx_zh,
            "postcoordination": postcoord,
            "foundation_child_elsewhere": fce,
            "browser_url": browser_url,
            "api_status_en": st_en,
            "api_status_zh": st_zh,
        }
        parsed_nodes.append(node)

        cnt = chapter_counts.setdefault(
            chapter_no,
            {
                "total": 0,
                "block": 0,
                "category": 0,
                "residual": 0
            },
        )
        cnt["total"] += 1
        if class_kind == "block":
            cnt["block"] += 1
        elif class_kind == "category":
            cnt["category"] += 1
        if is_residual:
            cnt["residual"] += 1
        if class_kind == "chapter":
            chapter_info[chapter_no] = node

    # Pass 2: compute ancestor breadcrumbs and prepare SQLite rows.
    node_rows: list[tuple[Any, ...]] = []
    summary_rows: list[tuple[Any, ...]] = []
    fts_rows: list[tuple[Any, ...]] = []
    next_vec_idx = 0
    enriched_count = 0

    for node in parsed_nodes:
        ancestors: list[dict[str, str]] = []
        cur_pid = node["parent_row_id"]
        while cur_pid is not None:
            pnode = parsed_nodes[cur_pid - 1]
            ancestors.append({
                "row_id": pnode["row_id"],
                "code": pnode["code"],
                "block_id": pnode["block_id"],
                "class_kind": pnode["class_kind"],
                "title_en": pnode["title_en"],
                "title_zh_tw": pnode["title_zh_tw"],
                "linearization_uri": pnode["linearization_uri"],
            })
            cur_pid = pnode["parent_row_id"]
        ancestors.reverse()

        inclusions_obj = {"en": node["inclusions_en"], "zh_tw": node["inclusions_zh_tw"]}
        exclusions_obj = {"en": node["exclusions_en"], "zh_tw": node["exclusions_zh_tw"]}
        index_terms_obj = {"en": node["index_terms_en"], "zh_tw": node["index_terms_zh_tw"]}

        inclusions_json = json.dumps(inclusions_obj, ensure_ascii=False)
        exclusions_json = json.dumps(exclusions_obj, ensure_ascii=False)
        index_terms_json = json.dumps(index_terms_obj, ensure_ascii=False)
        postcoord_json = json.dumps(node["postcoordination"], ensure_ascii=False)
        fce_json = json.dumps(node["foundation_child_elsewhere"], ensure_ascii=False)
        ancestors_json = json.dumps(ancestors, ensure_ascii=False)

        if node["api_status_en"] == 200 or node["api_status_zh"] == 200:
            enriched_count += 1

        node_rows.append((
            node["row_id"],
            node["foundation_uri"],
            node["linearization_uri"],
            node["entity_tail"],
            node["code"],
            node["block_id"],
            node["class_kind"],
            node["depth_in_kind"],
            node["tree_depth"],
            node["parent_row_id"],
            node["chapter_no"],
            node["is_residual"],
            node["is_leaf"],
            node["is_extension"],
            node["primary_tabulation"],
            node["no_of_non_residual_children"],
            node["grouping1"],
            node["grouping2"],
            node["grouping3"],
            node["grouping4"],
            node["grouping5"],
            node["title_en"],
            node["title_zh_tw"],
            node["fsn_en"],
            node["fsn_zh_tw"],
            node["definition_en"],
            node["definition_zh_tw"],
            node["long_definition_en"],
            node["long_definition_zh_tw"],
            node["coding_note_en"],
            node["coding_note_zh_tw"],
            inclusions_json,
            exclusions_json,
            index_terms_json,
            postcoord_json,
            fce_json,
            ancestors_json,
            node["browser_url"],
            node["api_status_en"],
            node["api_status_zh"],
        ))

        # Vector + FTS index covers all valid coded categories (excludes chapters, blocks,
        # empty codes, and _NOCODEASSIGNED sentinels).
        code = node["code"]
        if node["class_kind"] == "category" and code and code != "_NOCODEASSIGNED":
            vec_idx = next_vec_idx
            next_vec_idx += 1

            ch_node = chapter_info.get(node["chapter_no"], {})
            parent_node = (parsed_nodes[node["parent_row_id"] -
                                        1] if node["parent_row_id"] is not None else {})
            search_doc = _compose_search_doc(
                title_en=node["title_en"],
                title_zh_tw=node["title_zh_tw"],
                fsn_en=node["fsn_en"],
                fsn_zh_tw=node["fsn_zh_tw"],
                is_residual=bool(node["is_residual"]),
                parent_title_en=str(parent_node.get("title_en", "")),
                parent_title_zh_tw=str(parent_node.get("title_zh_tw", "")),
            )

            prim_val = 1 if node["primary_tabulation"] == 1 else 0
            summary_rows.append((
                vec_idx,
                node["row_id"],
                code,
                node["linearization_uri"],
                node["foundation_uri"],
                node["entity_tail"],
                node["chapter_no"],
                str(ch_node.get("title_en", "")),
                str(ch_node.get("title_zh_tw", "")),
                node["is_residual"],
                node["is_leaf"],
                node["is_extension"],
                prim_val,
                node["title_en"],
                node["title_zh_tw"],
                node["fsn_en"],
                node["fsn_zh_tw"],
                node["definition_en"],
                node["definition_zh_tw"],
                inclusions_json,
                exclusions_json,
                index_terms_json,
                postcoord_json,
                ancestors_json,
                node["browser_url"],
                search_doc,
            ))

            # Build FTS document across bilingual labels, definitions, inclusions, index terms,
            # and non-chapter ancestor titles (explicitly omitting exclusions).
            anc_texts = [
                f"{a['title_en']} {a['title_zh_tw']}".strip()
                for a in ancestors
                if a["class_kind"] != "chapter"
            ]
            fts_raw_parts = [
                code,
                code.replace(".", "") if "." in code else "",
                node["title_en"],
                node["title_zh_tw"],
                node["fsn_en"],
                node["fsn_zh_tw"],
                node["definition_en"],
                node["definition_zh_tw"],
                *node["inclusions_en"],
                *node["inclusions_zh_tw"],
                *node["index_terms_en"],
                *node["index_terms_zh_tw"],
                *anc_texts,
            ]
            fts_tokens = tokenize_for_fts_index(" ".join(p for p in fts_raw_parts if p))
            fts_rows.append((
                vec_idx,
                code,
                node["chapter_no"],
                node["is_residual"],
                node["is_leaf"],
                node["is_extension"],
                prim_val,
                node["title_en"],
                fts_tokens,
            ))

    chapter_rows = []
    for ch_no, ch_node in chapter_info.items():
        cnt = chapter_counts[ch_no]
        chapter_rows.append((
            ch_no,
            ch_node["foundation_uri"],
            ch_node["linearization_uri"],
            ch_node["title_en"],
            ch_node["title_zh_tw"],
            ch_node["definition_en"],
            ch_node["definition_zh_tw"],
            cnt["total"],
            cnt["block"],
            cnt["category"],
            cnt["residual"],
        ))

    sqlite_path.parent.mkdir(parents=True, exist_ok=True)
    if sqlite_path.exists():
        sqlite_path.unlink()

    conn = prepare_sqlite_build_conn(sqlite_path)
    try:
        conn.executescript("""
            CREATE TABLE metadata (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE chapters (
                chapter_no TEXT PRIMARY KEY,
                foundation_uri TEXT NOT NULL,
                linearization_uri TEXT NOT NULL,
                title_en TEXT NOT NULL,
                title_zh_tw TEXT NOT NULL,
                definition_en TEXT NOT NULL,
                definition_zh_tw TEXT NOT NULL,
                total_rows INTEGER NOT NULL,
                block_count INTEGER NOT NULL,
                category_count INTEGER NOT NULL,
                residual_count INTEGER NOT NULL
            );
            CREATE TABLE icd11_nodes (
                row_id INTEGER PRIMARY KEY,
                foundation_uri TEXT NOT NULL,
                linearization_uri TEXT UNIQUE NOT NULL,
                entity_tail TEXT UNIQUE NOT NULL,
                code TEXT NOT NULL,
                block_id TEXT NOT NULL,
                class_kind TEXT NOT NULL,
                depth_in_kind INTEGER NOT NULL,
                tree_depth INTEGER NOT NULL,
                parent_row_id INTEGER,
                chapter_no TEXT NOT NULL,
                is_residual INTEGER NOT NULL,
                is_leaf INTEGER NOT NULL,
                is_extension INTEGER NOT NULL,
                primary_tabulation INTEGER,
                no_of_non_residual_children INTEGER NOT NULL,
                grouping1 TEXT NOT NULL,
                grouping2 TEXT NOT NULL,
                grouping3 TEXT NOT NULL,
                grouping4 TEXT NOT NULL,
                grouping5 TEXT NOT NULL,
                title_en TEXT NOT NULL,
                title_zh_tw TEXT NOT NULL,
                fsn_en TEXT NOT NULL,
                fsn_zh_tw TEXT NOT NULL,
                definition_en TEXT NOT NULL,
                definition_zh_tw TEXT NOT NULL,
                long_definition_en TEXT NOT NULL,
                long_definition_zh_tw TEXT NOT NULL,
                coding_note_en TEXT NOT NULL,
                coding_note_zh_tw TEXT NOT NULL,
                inclusions_json TEXT NOT NULL,
                exclusions_json TEXT NOT NULL,
                index_terms_json TEXT NOT NULL,
                postcoordination_json TEXT NOT NULL,
                foundation_child_elsewhere_json TEXT NOT NULL,
                ancestors_json TEXT NOT NULL,
                browser_url TEXT NOT NULL,
                api_status_en INTEGER NOT NULL,
                api_status_zh INTEGER NOT NULL
            );
            CREATE TABLE icd11_summary (
                vec_idx INTEGER PRIMARY KEY,
                row_id INTEGER UNIQUE NOT NULL,
                code TEXT UNIQUE NOT NULL,
                linearization_uri TEXT UNIQUE NOT NULL,
                foundation_uri TEXT NOT NULL,
                entity_tail TEXT UNIQUE NOT NULL,
                chapter_no TEXT NOT NULL,
                chapter_desc_en TEXT NOT NULL,
                chapter_desc_zh_tw TEXT NOT NULL,
                is_residual INTEGER NOT NULL,
                is_leaf INTEGER NOT NULL,
                is_extension INTEGER NOT NULL,
                primary_tabulation INTEGER NOT NULL,
                title_en TEXT NOT NULL,
                title_zh_tw TEXT NOT NULL,
                fsn_en TEXT NOT NULL,
                fsn_zh_tw TEXT NOT NULL,
                definition_en TEXT NOT NULL,
                definition_zh_tw TEXT NOT NULL,
                inclusions_json TEXT NOT NULL,
                exclusions_json TEXT NOT NULL,
                index_terms_json TEXT NOT NULL,
                postcoordination_json TEXT NOT NULL,
                ancestors_json TEXT NOT NULL,
                browser_url TEXT NOT NULL,
                search_doc TEXT NOT NULL
            );
            CREATE VIRTUAL TABLE icd11_fts USING fts5(
                vec_idx UNINDEXED,
                code UNINDEXED,
                chapter_no UNINDEXED,
                is_residual UNINDEXED,
                is_leaf UNINDEXED,
                is_extension UNINDEXED,
                primary_tabulation UNINDEXED,
                term UNINDEXED,
                fts_tokens
            );
            """)

        conn.executemany(
            "INSERT INTO metadata VALUES (?, ?)",
            [
                ("release_label", release_label),
                ("api_release_id", api_release),
                ("total_nodes", str(len(node_rows))),
                ("indexed_nodes", str(len(summary_rows))),
                ("enriched_nodes", str(enriched_count)),
            ],
        )
        conn.executemany(
            "INSERT INTO chapters VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            chapter_rows,
        )
        conn.executemany(
            """
            INSERT INTO icd11_nodes VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
            )
            """,
            node_rows,
        )
        conn.executemany(
            """
            INSERT INTO icd11_summary VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
            )
            """,
            summary_rows,
        )
        conn.executemany(
            "INSERT INTO icd11_fts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            fts_rows,
        )
        conn.executescript("""
            CREATE INDEX idx_icd11_nodes_code ON icd11_nodes(code);
            CREATE INDEX idx_icd11_nodes_furi ON icd11_nodes(foundation_uri);
            CREATE INDEX idx_icd11_nodes_parent ON icd11_nodes(parent_row_id);
            CREATE INDEX idx_icd11_nodes_ch_kind ON icd11_nodes(chapter_no, class_kind);
            CREATE INDEX idx_icd11_summary_ch ON icd11_summary(chapter_no);
            CREATE INDEX idx_icd11_summary_furi ON icd11_summary(foundation_uri);
            """)
        finalize_sqlite_build(conn, fts_tables=("icd11_fts",))
    finally:
        conn.close()

    stats = {
        "release_label": release_label,
        "api_release_id": api_release,
        "chapters": len(chapter_rows),
        "total_nodes": len(node_rows),
        "indexed_nodes": len(summary_rows),
        "enriched_nodes": enriched_count,
        "elapsed_s": round(time.monotonic() - t0, 2),
    }
    print(f"Built ICD-11 SQLite at {sqlite_path}: {stats}")
    return stats


def build_icd11_vectors(
    sqlite_path: pathlib.Path = ICD11_SQLITE_PATH,
    vectors_path: pathlib.Path | None = None,
    usearch_path: pathlib.Path | None = None,
    embedder: object | None = None,
    embed_model: str | None = None,
    batch_size: int = 64,
    chunk_size: int = 4096,
) -> int:
    """Encode icd11_summary.search_doc into float16 memmap + USearch HNSW index."""
    return build_corpus_vectors(
        terminology="icd11",
        sqlite_path=sqlite_path,
        summary_table="icd11_summary",
        label="ICD-11",
        vectors_path=vectors_path,
        usearch_path=usearch_path,
        embedder=embedder,
        embed_model=embed_model,
        batch_size=batch_size,
        chunk_size=chunk_size,
    )
