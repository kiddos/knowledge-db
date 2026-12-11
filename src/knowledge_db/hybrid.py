"""Shared USearch HNSW + mmap exact-filter vector store and RRF fusion helpers."""

from __future__ import annotations

import json
import pathlib
import sqlite3
import time
from dataclasses import dataclass
from typing import AbstractSet, Callable, Iterable, Sequence

import numpy as np
from usearch.index import Index

from knowledge_db.config import (
    EMBED_DIM,
    EMBED_MODEL_ID,
    RRF_K,
    SQLITE_BUILD_PAGE_SIZE,
    SQLITE_CACHE_KB,
    SQLITE_IMMUTABLE,
    SQLITE_MMAP_MB,
    resolve_vector_paths,
    vector_meta_path,
)
from knowledge_db.text_utils import (
    expand_query_variants,
    extract_query_fts_tokens,
    format_fts_match,
)


def open_readonly_sqlite(
    sqlite_path: pathlib.Path,
    *,
    immutable: bool = SQLITE_IMMUTABLE,
    mmap_mb: int = SQLITE_MMAP_MB,
    cache_kb: int = SQLITE_CACHE_KB,
    not_found_label: str = "SQLite database",
) -> sqlite3.Connection:
    """Open a static SQLite database in read-only mode tuned for slow disk IO."""
    if not sqlite_path.exists():
        raise FileNotFoundError(f"{not_found_label} not found: {sqlite_path}")
    uri = f"{sqlite_path.resolve().as_uri()}?mode=ro"
    if immutable:
        uri += "&immutable=1"
    conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    conn.execute("PRAGMA temp_store = MEMORY")
    if cache_kb > 0:
        conn.execute(f"PRAGMA cache_size = -{int(cache_kb)}")
    if mmap_mb > 0:
        conn.execute(f"PRAGMA mmap_size = {int(mmap_mb) * 1024 * 1024}")
    conn.execute("PRAGMA threads = 4")
    return conn


def warm_sqlite_tables(
    conn: sqlite3.Connection,
    summary_table: str,
    fts_table: str | None = None,
) -> None:
    """Sequentially warm hot summary and FTS5 index pages into the OS page cache."""
    conn.execute(f'SELECT SUM(LENGTH(search_doc)) FROM "{summary_table}"').fetchone()
    if fts_table is not None:
        conn.execute(f'SELECT SUM(LENGTH(block)) FROM "{fts_table}_data"').fetchone()


def prepare_sqlite_build_conn(
    tmp_path: pathlib.Path,
    page_size: int = SQLITE_BUILD_PAGE_SIZE,
) -> sqlite3.Connection:
    """Open a temporary SQLite database connection tuned for fast sequential building."""
    conn = sqlite3.connect(str(tmp_path))
    if page_size > 0:
        conn.execute(f"PRAGMA page_size = {int(page_size)}")
    conn.execute("PRAGMA journal_mode = OFF")
    conn.execute("PRAGMA synchronous = OFF")
    conn.execute("PRAGMA temp_store = MEMORY")
    conn.execute("PRAGMA cache_size = -131072")
    return conn


def finalize_sqlite_build(
        conn: sqlite3.Connection,
        fts_tables: Sequence[str] = (),
) -> None:
    """Optimize FTS5 segments, gather query planner stats, and compact pages contiguously."""
    conn.commit()
    for fts_table in fts_tables:
        conn.execute(f'INSERT INTO "{fts_table}"("{fts_table}") VALUES(\'optimize\')')
    conn.execute("ANALYZE")
    conn.commit()
    conn.execute("VACUUM")
    conn.execute("PRAGMA journal_mode = DELETE")


@dataclass(slots=True)
class CandidateHit:
    vec_idx: int
    code: str
    rrf_score: float
    dense_score: float | None = None
    dense_rank: int | None = None
    lexical_score: float | None = None
    lexical_rank: int | None = None
    rerank_score: float | None = None
    final_score: float = 0.0
    exact_match: bool = False


class VectorStore:
    """Memory-mapped USearch HNSW + float16 vector matrix for unfiltered & filtered ANN."""

    def __init__(
        self,
        index_path: pathlib.Path,
        vectors_path: pathlib.Path,
        ndim: int = EMBED_DIM,
    ) -> None:
        self.index_path = index_path
        self.vectors_path = vectors_path
        self.ndim = ndim
        self._index: Index | None = None
        self._vectors: np.ndarray | None = None

    def load(self) -> None:
        if self._index is not None and self._vectors is not None:
            return
        if not self.index_path.exists():
            raise FileNotFoundError(f"USearch index not found: {self.index_path}")
        if not self.vectors_path.exists():
            raise FileNotFoundError(f"Vectors file not found: {self.vectors_path}")
        self._index = Index.restore(str(self.index_path), view=True)
        # USearch restore() resets expansion_search to default (64); keep HNSW recall high.
        self._index.expansion_search = 384
        self._vectors = np.load(str(self.vectors_path), mmap_mode="r")
        if self._vectors.ndim == 2:
            self.ndim = int(self._vectors.shape[1])

    @property
    def size(self) -> int:
        self.load()
        assert self._vectors is not None
        return int(self._vectors.shape[0])

    def score_indices(self, query_vec: np.ndarray, vec_indices: Sequence[int]) -> dict[int, float]:
        """Compute exact cosine similarity for specific vector row indices."""
        if not vec_indices:
            return {}
        self.load()
        assert self._vectors is not None
        q = np.asarray(query_vec, dtype=np.float32).reshape(-1)
        norm = float(np.linalg.norm(q))
        if norm > 0.0:
            q = q / norm
        idx_arr = np.asarray(list(vec_indices), dtype=np.int64)
        sims = self._vectors[idx_arr].astype(np.float32, copy=False) @ q
        return {int(i): float(s) for i, s in zip(vec_indices, sims.tolist())}

    def search(
        self,
        query_vec: np.ndarray,
        top_n: int,
        allowed_indices: np.ndarray | None = None,
        allowed_set: AbstractSet[int] | None = None,
        exact_filter_threshold: int = 40000,
        exact: bool = False,
    ) -> list[tuple[int, float]]:
        """Return [(vec_idx, cosine_similarity)] sorted descending."""
        self.load()
        assert self._index is not None and self._vectors is not None

        q = np.asarray(query_vec, dtype=np.float32).reshape(-1)
        norm = float(np.linalg.norm(q))
        if norm > 0.0:
            q = q / norm

        if allowed_indices is None and allowed_set is None:
            matches = self._index.search(q.astype(np.float16), top_n, exact=exact)
            return [
                (int(key), float(1.0 - dist)) for key, dist in zip(matches.keys, matches.distances)
            ]

        n_allowed = (int(allowed_indices.shape[0])
                     if allowed_indices is not None else len(allowed_set or ()))
        if n_allowed == 0:
            return []

        if allowed_indices is not None and n_allowed <= exact_filter_threshold:
            return self._exact_subset_search(q, allowed_indices, top_n)

        oversample = min(self.size, max(top_n * 3, 200))
        matches = self._index.search(q.astype(np.float16), oversample, exact=exact)
        valid_set = (
            allowed_set if allowed_set is not None else set(
                int(x) for x in allowed_indices.tolist())  # type: ignore[union-attr]
        )
        filtered: list[tuple[int, float]] = []
        for key, dist in zip(matches.keys, matches.distances):
            idx = int(key)
            if idx in valid_set:
                filtered.append((idx, float(1.0 - dist)))
                if len(filtered) >= top_n:
                    return filtered

        if len(filtered) < min(top_n, n_allowed) and allowed_indices is not None:
            return self._exact_subset_search(q, allowed_indices, top_n)
        return filtered

    def _exact_subset_search(self, query_f32: np.ndarray, allowed_indices: np.ndarray,
                             top_n: int) -> list[tuple[int, float]]:
        assert self._vectors is not None
        chunk_size = 50000
        k = min(top_n, int(allowed_indices.shape[0]))
        best_scores: list[tuple[int, float]] = []

        for start in range(0, int(allowed_indices.shape[0]), chunk_size):
            idx_chunk = allowed_indices[start:start + chunk_size]
            sub_vecs = self._vectors[idx_chunk].astype(np.float32, copy=False)
            sims = sub_vecs @ query_f32
            if sims.shape[0] > k:
                top_local = np.argpartition(sims, -k)[-k:]
                for pos in top_local:
                    best_scores.append((int(idx_chunk[pos]), float(sims[pos])))
            else:
                for pos in range(sims.shape[0]):
                    best_scores.append((int(idx_chunk[pos]), float(sims[pos])))

        best_scores.sort(key=lambda item: item[1], reverse=True)
        return best_scores[:k]


def build_usearch_index(
    vectors_path: pathlib.Path,
    out_index_path: pathlib.Path,
    ndim: int | None = None,
    connectivity: int = 32,
    expansion_add: int = 256,
    expansion_search: int = 192,
    batch_size: int = 50000,
) -> int:
    """Build and save a float16 cosine/inner-product USearch HNSW index."""
    vectors = np.load(str(vectors_path), mmap_mode="r")
    total = int(vectors.shape[0])
    eff_ndim = int(vectors.shape[1]) if ndim is None else ndim
    index = Index(
        ndim=eff_ndim,
        metric="ip",
        dtype="f16",
        connectivity=connectivity,
        expansion_add=expansion_add,
        expansion_search=expansion_search,
    )
    for start in range(0, total, batch_size):
        end = min(start + batch_size, total)
        keys = np.arange(start, end, dtype=np.uint64)
        index.add(keys, vectors[start:end])

    out_index_path.parent.mkdir(parents=True, exist_ok=True)
    index.save(str(out_index_path))
    return total


def encode_corpus_to_memmap(
    docs: Sequence[str],
    vectors_path: pathlib.Path,
    embedder: object,
    ndim: int | None = None,
    chunk_size: int = 4096,
    batch_size: int = 64,
    label: str = "corpus",
) -> None:
    """Encode docs in resumable chunks directly into a float16 .npy memmap."""
    total = len(docs)
    vectors_path.parent.mkdir(parents=True, exist_ok=True)
    ckpt_path = vectors_path.with_suffix(".ckpt.json")
    model_id = getattr(embedder, "model_id", "unknown")
    eff_ndim = int(getattr(embedder, "dim", EMBED_DIM)) if ndim is None else ndim

    start_idx = 0
    if vectors_path.exists() and ckpt_path.exists():
        ckpt = json.loads(ckpt_path.read_text(encoding="utf-8"))
        if (ckpt.get("total") == total and ckpt.get("ndim") == eff_ndim and
                ckpt.get("model_id") == model_id):
            start_idx = int(ckpt.get("completed", 0))
            print(f"[{label}] Resuming embedding from {start_idx:,}/{total:,}")

    mode = "r+" if start_idx > 0 and vectors_path.exists() else "w+"
    if mode == "w+":
        start_idx = 0
    mmap = np.lib.format.open_memmap(str(vectors_path),
                                     mode=mode,
                                     dtype=np.float16,
                                     shape=(total, eff_ndim))

    t0 = time.monotonic()
    encode_fn = getattr(embedder, "encode_passages", None) or embedder.encode
    for chunk_start in range(start_idx, total, chunk_size):
        chunk_end = min(chunk_start + chunk_size, total)
        vecs = encode_fn(
            docs[chunk_start:chunk_end],
            batch_size=batch_size,
            sort_by_length=True,
            return_dtype=np.float16,
        )
        mmap[chunk_start:chunk_end] = vecs
        mmap.flush()
        ckpt_path.write_text(
            json.dumps({
                "total": total,
                "ndim": eff_ndim,
                "model_id": model_id,
                "completed": chunk_end,
            }),
            encoding="utf-8",
        )
        elapsed = time.monotonic() - t0
        done_now = chunk_end - start_idx
        rate = done_now / elapsed if elapsed > 0 else 0.0
        eta = (total - chunk_end) / rate if rate > 0 else 0.0
        print(
            f"[{label}] Embedded {chunk_end:,}/{total:,} "
            f"({100.0 * chunk_end / total:.1f}%, {rate:.1f} docs/s, ETA {eta/60:.1f}m)",
            flush=True,
        )

    del mmap
    if ckpt_path.exists():
        ckpt_path.unlink()


def build_corpus_vectors(
    terminology: str,
    sqlite_path: pathlib.Path,
    summary_table: str,
    label: str,
    vectors_path: pathlib.Path | None = None,
    usearch_path: pathlib.Path | None = None,
    embedder: object | None = None,
    embed_model: str | None = None,
    batch_size: int = 64,
    chunk_size: int = 4096,
) -> int:
    """Encode summary_table search_doc rows into model-specific float16 memmap + USearch HNSW."""
    from knowledge_db.embeddings import create_embedder

    conn = open_readonly_sqlite(sqlite_path)
    try:
        rows = conn.execute(f"SELECT search_doc FROM {summary_table} ORDER BY vec_idx").fetchall()
    finally:
        conn.close()

    docs = [r[0] for r in rows]
    model = embedder if embedder is not None else create_embedder(
        model_id=embed_model or EMBED_MODEL_ID)
    model_id = str(getattr(model, "model_id", embed_model or EMBED_MODEL_ID))
    ndim = int(getattr(model, "dim", EMBED_DIM))

    resolved_usearch, resolved_vectors = resolve_vector_paths(
        terminology,
        model_id=model_id,
        db_dir=sqlite_path.parent,
        for_build=True,
    )
    eff_vectors_path = vectors_path if vectors_path is not None else resolved_vectors
    eff_usearch_path = usearch_path if usearch_path is not None else resolved_usearch

    encode_corpus_to_memmap(
        docs=docs,
        vectors_path=eff_vectors_path,
        embedder=model,
        ndim=ndim,
        chunk_size=chunk_size,
        batch_size=batch_size,
        label=label,
    )
    print(f"[{label}] Building USearch HNSW index...", flush=True)
    total = build_usearch_index(eff_vectors_path, eff_usearch_path, ndim=ndim)
    vector_meta_path(eff_usearch_path).write_text(
        json.dumps({
            "model_id": model_id,
            "ndim": ndim,
            "count": total
        }, indent=2),
        encoding="utf-8",
    )
    print(f"[{label}] Saved USearch index with {total:,} vectors to {eff_usearch_path}")
    return total


def run_fts_search(
    conn: sqlite3.Connection,
    fts_table: str,
    query: str,
    limit: int,
    extra_where: Sequence[str] = (),
    extra_params: Sequence[object] = (),
    bonus_expr: str = "0.0",
    dedup: bool = False,
) -> list[tuple[int, float]]:
    """Run two-phase (AND priority, OR backfill) SQLite FTS5 BM25 search."""
    variants = expand_query_variants(query)
    variant_tokens = [extract_query_fts_tokens(v) for v in variants]
    variant_tokens = [toks for toks in variant_tokens if toks]
    if not variant_tokens:
        return []

    where_tail = "".join(f" AND ({cond})" for cond in extra_where)
    base_params = list(extra_params)

    def _exec(match_expr: str, fetch_limit: int) -> list[tuple[int, float]]:
        if not match_expr:
            return []
        if dedup:
            sql = f"""
                WITH raw_hits AS (
                    SELECT vec_idx, (-bm25({fts_table}) + ({bonus_expr})) AS lex_score
                    FROM {fts_table}
                    WHERE fts_tokens MATCH ? {where_tail}
                    ORDER BY bm25({fts_table})
                    LIMIT ?
                )
                SELECT vec_idx, MAX(lex_score) AS best_score
                FROM raw_hits
                GROUP BY vec_idx
                ORDER BY best_score DESC
                LIMIT ?
            """
            rows = conn.execute(sql,
                                [match_expr, *base_params,
                                 min(fetch_limit * 2, 120), fetch_limit]).fetchall()
        else:
            sql = f"""
                SELECT vec_idx, (-bm25({fts_table}) + ({bonus_expr})) AS lex_score
                FROM {fts_table}
                WHERE fts_tokens MATCH ? {where_tail}
                ORDER BY bm25({fts_table})
                LIMIT ?
            """
            rows = conn.execute(sql, [match_expr, *base_params, fetch_limit]).fetchall()
        return [(int(r[0]), float(r[1])) for r in rows]

    merged: dict[int, float] = {}
    for toks in variant_tokens:
        if 2 <= len(toks) <= 8:
            for vec_idx, score in _exec(format_fts_match(toks, "AND"), limit):
                if vec_idx not in merged or score > merged[vec_idx]:
                    merged[vec_idx] = score

    or_threshold = min(limit, 15)
    if len(merged) < or_threshold:
        or_tokens = list(dict.fromkeys(t for toks in variant_tokens for t in toks))[:16]
        for vec_idx, score in _exec(format_fts_match(or_tokens, "OR"), limit):
            if vec_idx not in merged:
                merged[vec_idx] = score
            if len(merged) >= limit:
                break

    ranked = sorted(merged.items(), key=lambda x: x[1], reverse=True)
    return ranked[:limit]


def run_hybrid_retrieval(
    query: str,
    k: int,
    rerank: bool,
    rerank_candidates: int,
    query_instruction: str,
    rerank_instruction: str,
    embedder: object,
    reranker: object | None,
    vector_store: VectorStore,
    idx_to_code: dict[int, str],
    allowed_indices: np.ndarray | None,
    lexical_search_fn: Callable[[int], list[tuple[int, float]]],
    exact_match_fn: Callable[[], set[int]],
    fetch_docs_fn: Callable[[Sequence[int]], dict[int, str]],
    prior_by_idx: dict[int, float] | None = None,
    allowed_set: AbstractSet[int] | None = None,
    exact_vector_search: bool = False,
) -> list[CandidateHit]:
    """Execute dense + FTS5 + RRF + optional cross-encoder reranking."""
    if rerank:
        candidate_pool = min(max(k * 6, rerank_candidates * 3, 150 if prior_by_idx else 60), 200)
    else:
        candidate_pool = min(max(k * 10, 200 if prior_by_idx else 80), 250)

    q_vec = embedder.encode_query(query, query_instruction)
    dense_hits = vector_store.search(
        q_vec,
        top_n=candidate_pool,
        allowed_indices=allowed_indices,
        allowed_set=allowed_set,
        exact=exact_vector_search,
    )
    lex_limit = min(candidate_pool, 80 if not rerank else candidate_pool)
    lexical_hits = lexical_search_fn(lex_limit)
    exact_indices = exact_match_fn()

    fused = fuse_rrf(
        dense_hits=dense_hits,
        lexical_hits=lexical_hits,
        idx_to_code=idx_to_code,
        exact_indices=exact_indices,
        prior_by_idx=prior_by_idx,
    )
    if not fused:
        return []

    if not rerank or reranker is None:
        for h in fused:
            h.final_score = (2.0 + h.rrf_score) if h.exact_match else h.rrf_score
        return fused[:k]

    pool_size = max(k, rerank_candidates)
    pool_for_rerank = list(fused[:pool_size])
    in_pool = {h.vec_idx for h in pool_for_rerank}
    by_idx = {h.vec_idx: h for h in fused}
    # Ensure strong lexical-only or dense-only hits aren't starved out before reranking.
    for source_hits in (lexical_hits[:15], dense_hits[:15]):
        for vec_idx, _ in source_hits:
            if vec_idx not in in_pool and vec_idx in by_idx:
                pool_for_rerank.append(by_idx[vec_idx])
                in_pool.add(vec_idx)

    pinned = [h for h in pool_for_rerank if h.exact_match]
    for h in pinned:
        h.final_score = 2.0 + h.rrf_score
    to_score = [h for h in pool_for_rerank if not h.exact_match]
    priors = prior_by_idx or {}

    if to_score:
        missing_dense = [h.vec_idx for h in to_score if h.dense_score is None]
        if missing_dense:
            filled = vector_store.score_indices(q_vec, missing_dense)
            for h in to_score:
                if h.dense_score is None and h.vec_idx in filled:
                    h.dense_score = filled[h.vec_idx]
        docs_map = fetch_docs_fn([h.vec_idx for h in to_score])
        docs = [docs_map.get(h.vec_idx, "") for h in to_score]
        scores = reranker.score(query, docs, rerank_instruction)
        for hit, r_score in zip(to_score, scores):
            hit.rerank_score = r_score
            hit.final_score = (r_score + 0.15 *
                               (hit.dense_score if hit.dense_score is not None else 0.0) +
                               0.25 * hit.rrf_score + 0.16 * priors.get(hit.vec_idx, 0.0))
        to_score.sort(key=lambda h: h.final_score, reverse=True)

    final_hits = pinned + to_score
    return final_hits[:k]


def fuse_rrf(
    dense_hits: Iterable[tuple[int, float]],
    lexical_hits: Iterable[tuple[int, float]],
    idx_to_code: dict[int, str],
    exact_indices: set[int] | None = None,
    prior_by_idx: dict[int, float] | None = None,
    rrf_k: int = RRF_K,
    dense_weight: float = 1.1,
    lexical_weight: float = 1.0,
    prior_weight: float = 0.075,
) -> list[CandidateHit]:
    """Fuse dense and lexical ranked lists using Weighted Reciprocal Rank Fusion."""
    by_idx: dict[int, CandidateHit] = {}
    exact_set = exact_indices or set()
    priors = prior_by_idx or {}

    for rank, (vec_idx, score) in enumerate(dense_hits, start=1):
        code = idx_to_code.get(vec_idx)
        if code is None:
            continue
        hit = by_idx.get(vec_idx)
        if hit is None:
            hit = CandidateHit(
                vec_idx=vec_idx,
                code=code,
                rrf_score=0.0,
                exact_match=(vec_idx in exact_set),
            )
            by_idx[vec_idx] = hit
        hit.dense_score = score
        hit.dense_rank = rank
        hit.rrf_score += dense_weight / (rrf_k + rank)

    for rank, (vec_idx, score) in enumerate(lexical_hits, start=1):
        code = idx_to_code.get(vec_idx)
        if code is None:
            continue
        hit = by_idx.get(vec_idx)
        if hit is None:
            hit = CandidateHit(
                vec_idx=vec_idx,
                code=code,
                rrf_score=0.0,
                exact_match=(vec_idx in exact_set),
            )
            by_idx[vec_idx] = hit
        hit.lexical_score = score
        hit.lexical_rank = rank
        hit.rrf_score += lexical_weight / (rrf_k + rank)

    for vec_idx in exact_set:
        code = idx_to_code.get(vec_idx)
        if code is None:
            continue
        hit = by_idx.get(vec_idx)
        if hit is None:
            hit = CandidateHit(
                vec_idx=vec_idx,
                code=code,
                rrf_score=1.0,
                exact_match=True,
            )
            by_idx[vec_idx] = hit
        else:
            hit.exact_match = True
            hit.rrf_score += 1.0

    if priors:
        for vec_idx, hit in by_idx.items():
            prior = priors.get(vec_idx, 0.0)
            if prior != 0.0:
                hit.rrf_score += prior_weight * prior

    results = list(by_idx.values())
    results.sort(key=lambda h: (h.exact_match, h.rrf_score), reverse=True)
    return results
