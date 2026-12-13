"""Build the HPO SQLite (relational/graph + FTS5) and USearch vector databases."""

from __future__ import annotations

import collections
import json
import pathlib
import re
import sqlite3
from dataclasses import dataclass, field

from knowledge_db.config import HPO_DATA_DIR, HPO_SQLITE_PATH
from knowledge_db.hybrid import (
    build_corpus_vectors,
    finalize_sqlite_build,
    prepare_sqlite_build_conn,
)
from knowledge_db.text_utils import tokenize_for_fts_index

HPO_ROOT_ID = "HP:0000001"
PHENOTYPIC_ABNORMALITY_ID = "HP:0000118"

_OBO_QUOTED_RE = re.compile(r'^"((?:[^"\\]|\\.)*)"\s*(.*)$')
_OBO_SYNONYM_RE = re.compile(r'^"((?:[^"\\]|\\.)*)"\s+(EXACT|BROAD|NARROW|RELATED)\s*(.*)$')


def _unescape_obo(text: str) -> str:
    return text.replace('\\"', '"').replace("\\n", "\n").replace("\\\\", "\\")


def _strip_obo_comment(val: str) -> str:
    """Strip trailing ' ! comment' outside quotes in OBO tag values."""
    in_quotes = False
    escaped = False
    for idx, ch in enumerate(val):
        if escaped:
            escaped = False
            continue
        if ch == "\\":
            escaped = True
            continue
        if ch == '"':
            in_quotes = not in_quotes
        elif not in_quotes and ch == "!" and idx > 0 and val[idx - 1] == " ":
            return val[:idx].rstrip()
    return val.strip()


def _parse_def(val: str) -> str:
    match = _OBO_QUOTED_RE.match(val)
    if not match:
        return val
    return _unescape_obo(match.group(1))


def _parse_synonym(val: str) -> tuple[str, str, str | None]:
    match = _OBO_SYNONYM_RE.match(val)
    if not match:
        return (val, "UNKNOWN", None)
    text = _unescape_obo(match.group(1))
    scope = match.group(2)
    rest = match.group(3).strip()
    syn_type: str | None = None
    if rest and not rest.startswith("["):
        syn_type = rest.split("[", 1)[0].strip() or None
    return (text, scope, syn_type)


@dataclass
class _OboTerm:
    id: str = ""
    name: str = ""
    definition: str | None = None
    comment: str | None = None
    is_obsolete: bool = False
    alt_ids: list[str] = field(default_factory=list)
    is_a: list[str] = field(default_factory=list)
    synonyms: list[tuple[str, str, str | None]] = field(default_factory=list)
    xrefs: list[str] = field(default_factory=list)
    subsets: list[str] = field(default_factory=list)
    replaced_by: list[str] = field(default_factory=list)
    consider: list[str] = field(default_factory=list)


def _parse_obo_terms(obo_path: pathlib.Path) -> dict[str, _OboTerm]:
    """Parse [Term] stanzas from an OBO file."""
    terms: dict[str, _OboTerm] = {}
    current: _OboTerm | None = None
    in_term = False

    def _flush() -> None:
        nonlocal current
        if in_term and current is not None and current.id:
            terms[current.id] = current
        current = None

    with obo_path.open("r", encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.rstrip("\r\n")
            if not line:
                continue
            if line.startswith("[") and line.endswith("]"):
                _flush()
                in_term = line == "[Term]"
                current = _OboTerm() if in_term else None
                continue
            if not in_term or current is None or ":" not in line:
                continue
            tag, raw_val = line.split(":", 1)
            tag = tag.strip()
            val = _strip_obo_comment(raw_val.lstrip())
            if tag == "id":
                current.id = val
            elif tag == "name":
                current.name = val
            elif tag == "def":
                current.definition = _parse_def(val)
            elif tag == "comment":
                current.comment = val
            elif tag == "is_obsolete":
                current.is_obsolete = val.lower() == "true"
            elif tag == "alt_id":
                current.alt_ids.append(val)
            elif tag == "is_a":
                current.is_a.append(val.split()[0])
            elif tag == "synonym":
                current.synonyms.append(_parse_synonym(val))
            elif tag == "xref":
                current.xrefs.append(val.split()[0])
            elif tag == "subset":
                current.subsets.append(val)
            elif tag == "replaced_by":
                current.replaced_by.append(val)
            elif tag == "consider":
                current.consider.append(val)

    _flush()
    return terms


def _create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE term (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            definition TEXT,
            comment TEXT,
            is_obsolete INTEGER NOT NULL,
            is_leaf INTEGER NOT NULL,
            top_branch_id TEXT,
            top_branch_name TEXT,
            child_count INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE term_is_a (
            child_id TEXT NOT NULL,
            parent_id TEXT NOT NULL,
            PRIMARY KEY (child_id, parent_id)
        );
        CREATE INDEX idx_term_is_a_parent ON term_is_a(parent_id);

        CREATE TABLE term_synonym (
            term_id TEXT NOT NULL,
            synonym TEXT NOT NULL,
            scope TEXT NOT NULL,
            synonym_type TEXT
        );
        CREATE INDEX idx_term_synonym_term ON term_synonym(term_id);

        CREATE TABLE term_xref (
            term_id TEXT NOT NULL,
            xref TEXT NOT NULL,
            prefix TEXT NOT NULL,
            code TEXT NOT NULL
        );
        CREATE INDEX idx_term_xref_term ON term_xref(term_id);
        CREATE INDEX idx_term_xref_xref ON term_xref(xref);
        CREATE INDEX idx_term_xref_code ON term_xref(code);

        CREATE TABLE term_alt_id (
            alt_id TEXT PRIMARY KEY,
            term_id TEXT NOT NULL
        );
        CREATE INDEX idx_term_alt_id_term ON term_alt_id(term_id);

        CREATE TABLE term_replace (
            obsolete_id TEXT NOT NULL,
            target_id TEXT NOT NULL,
            relation TEXT NOT NULL
        );
        CREATE INDEX idx_term_replace_obs ON term_replace(obsolete_id);

        CREATE TABLE term_subset (
            term_id TEXT NOT NULL,
            subset TEXT NOT NULL
        );
        CREATE INDEX idx_term_subset_term ON term_subset(term_id);

        CREATE TABLE term_branch (
            term_id TEXT NOT NULL,
            branch_id TEXT NOT NULL,
            branch_name TEXT NOT NULL,
            branch_kind TEXT NOT NULL
        );
        CREATE INDEX idx_term_branch_term ON term_branch(term_id);
        CREATE INDEX idx_term_branch_id ON term_branch(branch_id);
        CREATE INDEX idx_term_branch_name ON term_branch(branch_name);

        CREATE TABLE term_summary (
            vec_idx INTEGER PRIMARY KEY,
            id TEXT UNIQUE NOT NULL,
            name TEXT NOT NULL,
            definition TEXT,
            comment TEXT,
            top_branch_id TEXT,
            top_branch_name TEXT,
            is_leaf INTEGER NOT NULL,
            child_count INTEGER NOT NULL,
            has_xref INTEGER NOT NULL,
            synonyms_json TEXT NOT NULL,
            xrefs_json TEXT NOT NULL,
            alt_ids_json TEXT NOT NULL,
            branches_json TEXT NOT NULL,
            search_doc TEXT NOT NULL,
            rerank_doc TEXT NOT NULL
        );

        CREATE VIRTUAL TABLE hpo_fts USING fts5(
            vec_idx UNINDEXED,
            id UNINDEXED,
            fts_tokens,
            tokenize='unicode61'
        );
        """)


def _compute_branch_memberships(
    active_ids: set[str],
    children_map: dict[str, list[str]],
    branch_roots: list[str],
) -> dict[str, list[str]]:
    """Return mapping term_id -> sorted list of ancestor branch_ids reachable from branch_roots."""
    membership: dict[str, list[str]] = collections.defaultdict(list)
    for root_id in branch_roots:
        if root_id not in active_ids:
            continue
        visited: set[str] = {root_id}
        queue: collections.deque[str] = collections.deque([root_id])
        while queue:
            cur = queue.popleft()
            membership[cur].append(root_id)
            for child in children_map.get(cur, ()):
                if child not in visited:
                    visited.add(child)
                    queue.append(child)
    return membership


def _build_search_doc(term: _OboTerm) -> str:
    """Build dense search_doc: term name + EXACT and layperson synonyms."""
    seen: set[str] = set()
    parts: list[str] = []

    def _add(text: str) -> None:
        cleaned = text.strip()
        if not cleaned:
            return
        key = cleaned.lower()
        if key not in seen:
            seen.add(key)
            parts.append(cleaned)

    _add(term.name)
    for syn, scope, syn_type in term.synonyms:
        if scope == "EXACT" or syn_type == "layperson":
            _add(syn)
    return "; ".join(parts)


def _build_rerank_doc(term: _OboTerm) -> str:
    """Build detailed rerank_doc: name + all synonyms + definition + comment."""
    lines = [f"{term.id} | {term.name}"]
    if term.synonyms:
        syns = list(dict.fromkeys(s for s, _, _ in term.synonyms if s.strip()))
        if syns:
            lines.append("Synonyms: " + "; ".join(syns[:15]))
    if term.definition:
        lines.append(f"Definition: {term.definition}")
    if term.comment:
        lines.append(f"Comment: {term.comment}")
    return "\n".join(lines)


def build_hpo_sqlite(
    data_dir: pathlib.Path = HPO_DATA_DIR,
    sqlite_path: pathlib.Path = HPO_SQLITE_PATH,
) -> int:
    """Build the HPO SQLite + FTS5 database from hp.obo."""
    obo_path = data_dir / "hp.obo"
    if not obo_path.exists():
        raise FileNotFoundError(f"HPO OBO file not found: {obo_path}")

    terms = _parse_obo_terms(obo_path)
    active_ids = {tid for tid, t in terms.items() if not t.is_obsolete}

    children_map: dict[str, list[str]] = collections.defaultdict(list)
    for tid in active_ids:
        for parent in terms[tid].is_a:
            if parent in active_ids:
                children_map[parent].append(tid)

    top_roots = sorted(children_map.get(HPO_ROOT_ID, []))
    organ_roots = sorted(children_map.get(PHENOTYPIC_ABNORMALITY_ID, []))
    top_membership = _compute_branch_memberships(active_ids, children_map, top_roots)
    organ_membership = _compute_branch_memberships(active_ids, children_map, organ_roots)

    sqlite_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = sqlite_path.with_suffix(".sqlite.tmp")
    if tmp_path.exists():
        tmp_path.unlink()

    conn = prepare_sqlite_build_conn(tmp_path)
    try:
        _create_schema(conn)

        term_rows = []
        is_a_rows = []
        syn_rows = []
        xref_rows = []
        alt_rows = []
        replace_rows = []
        subset_rows = []
        branch_rows = []
        summary_rows = []
        fts_rows = []

        vec_idx = 0
        for tid in sorted(terms.keys()):
            t = terms[tid]
            child_cnt = len(children_map.get(tid, ()))
            is_leaf = 1 if (not t.is_obsolete and child_cnt == 0) else 0

            top_ids = top_membership.get(tid, [])
            if tid == HPO_ROOT_ID:
                primary_branch_id = HPO_ROOT_ID
                primary_branch_name = t.name
            elif PHENOTYPIC_ABNORMALITY_ID in top_ids:
                primary_branch_id = PHENOTYPIC_ABNORMALITY_ID
                primary_branch_name = terms[PHENOTYPIC_ABNORMALITY_ID].name
            elif top_ids:
                primary_branch_id = top_ids[0]
                primary_branch_name = terms[primary_branch_id].name
            else:
                primary_branch_id = None
                primary_branch_name = None

            term_rows.append((
                tid,
                t.name,
                t.definition,
                t.comment,
                1 if t.is_obsolete else 0,
                is_leaf,
                primary_branch_id,
                primary_branch_name,
                child_cnt,
            ))

            if not t.is_obsolete:
                for p in dict.fromkeys(t.is_a):
                    if p in active_ids:
                        is_a_rows.append((tid, p))

            for syn, scope, syn_type in t.synonyms:
                syn_rows.append((tid, syn, scope, syn_type))

            for xr in dict.fromkeys(t.xrefs):
                if ":" in xr:
                    prefix, code = xr.split(":", 1)
                else:
                    prefix, code = "", xr
                xref_rows.append((tid, xr, prefix, code))

            for aid in dict.fromkeys(t.alt_ids):
                alt_rows.append((aid, tid))

            for target in dict.fromkeys(t.replaced_by):
                replace_rows.append((tid, target, "replaced_by"))
            for target in dict.fromkeys(t.consider):
                replace_rows.append((tid, target, "consider"))

            for sub in dict.fromkeys(t.subsets):
                subset_rows.append((tid, sub))

            for bid in top_ids:
                branch_rows.append((tid, bid, terms[bid].name, "top"))
            for bid in organ_membership.get(tid, []):
                branch_rows.append((tid, bid, terms[bid].name, "organ_system"))

            if not t.is_obsolete:
                syn_texts = list(dict.fromkeys(s for s, _, _ in t.synonyms if s.strip()))
                xref_list = list(dict.fromkeys(t.xrefs))
                alt_list = list(dict.fromkeys(t.alt_ids))
                organ_names = [terms[bid].name for bid in organ_membership.get(tid, [])]
                branches_payload = {
                    "top": [terms[bid].name for bid in top_ids],
                    "organ_system": organ_names,
                }
                search_doc = _build_search_doc(t)
                rerank_doc = _build_rerank_doc(t)

                summary_rows.append((
                    vec_idx,
                    tid,
                    t.name,
                    t.definition,
                    t.comment,
                    primary_branch_id,
                    primary_branch_name,
                    is_leaf,
                    child_cnt,
                    1 if xref_list else 0,
                    json.dumps(syn_texts, ensure_ascii=False),
                    json.dumps(xref_list, ensure_ascii=False),
                    json.dumps(alt_list, ensure_ascii=False),
                    json.dumps(branches_payload, ensure_ascii=False),
                    search_doc,
                    rerank_doc,
                ))

                fts_text = " ".join(p for p in [
                    tid,
                    t.name,
                    *syn_texts,
                    t.definition or "",
                    t.comment or "",
                    *alt_list,
                    *xref_list,
                ] if p)
                fts_rows.append((vec_idx, tid, tokenize_for_fts_index(fts_text)))
                vec_idx += 1

        conn.executemany("INSERT INTO term VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", term_rows)
        conn.executemany("INSERT INTO term_is_a VALUES (?, ?)", is_a_rows)
        conn.executemany("INSERT INTO term_synonym VALUES (?, ?, ?, ?)", syn_rows)
        conn.executemany("INSERT INTO term_xref VALUES (?, ?, ?, ?)", xref_rows)
        conn.executemany("INSERT OR IGNORE INTO term_alt_id VALUES (?, ?)", alt_rows)
        conn.executemany("INSERT INTO term_replace VALUES (?, ?, ?)", replace_rows)
        conn.executemany("INSERT INTO term_subset VALUES (?, ?)", subset_rows)
        conn.executemany("INSERT INTO term_branch VALUES (?, ?, ?, ?)", branch_rows)
        conn.executemany(
            "INSERT INTO term_summary VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            summary_rows,
        )
        conn.executemany(
            "INSERT INTO hpo_fts (vec_idx, id, fts_tokens) VALUES (?, ?, ?)",
            fts_rows,
        )

        finalize_sqlite_build(conn, fts_tables=("hpo_fts",))
    finally:
        conn.close()

    tmp_path.replace(sqlite_path)
    print(f"[HPO] Built SQLite DB at {sqlite_path} ({len(summary_rows):,d} active terms)")
    return len(summary_rows)


def build_hpo_vectors(
    sqlite_path: pathlib.Path = HPO_SQLITE_PATH,
    vectors_path: pathlib.Path | None = None,
    usearch_path: pathlib.Path | None = None,
    embedder: object | None = None,
    embed_model: str | None = None,
    batch_size: int = 64,
    chunk_size: int = 4096,
) -> int:
    """Encode term_summary search_doc rows into float16 memmap + USearch HNSW."""
    return build_corpus_vectors(
        terminology="hpo",
        sqlite_path=sqlite_path,
        summary_table="term_summary",
        label="HPO",
        vectors_path=vectors_path,
        usearch_path=usearch_path,
        embedder=embedder,
        embed_model=embed_model,
        batch_size=batch_size,
        chunk_size=chunk_size,
    )
