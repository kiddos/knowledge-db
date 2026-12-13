#!/usr/bin/env python3
"""Fetch and cache WHO ICD-API v2 (2026-01 MMS, en + zh) metadata for SimpleTabulation rows.

Stores raw JSON payloads in ``ICD11/data/api_cache_2026-01.sqlite`` with full
resumability: already-fetched ``(tail, status_en, status_zh)`` rows are skipped
on subsequent runs, and OAuth 2.0 tokens are refreshed automatically.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import datetime
import json
import pathlib
import sqlite3
import sys
import time
from typing import Any

import httpx

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from icd11_client import (  # noqa: E402
    DEFAULT_RELEASE_ID, DEFAULT_SCOPE, TOKEN_URL, extract_entity_tail, load_icd11_credentials,
)

ICD11_DIR = SCRIPT_DIR.parent
DEFAULT_TXT_PATH = ICD11_DIR / "data" / "SimpleTabulation-ICD-11-MMS-en.txt"
DEFAULT_CACHE_PATH = ICD11_DIR / "data" / "api_cache_2026-01.sqlite"


def _init_cache_db(cache_path: pathlib.Path) -> sqlite3.Connection:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(cache_path))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS metadata (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
        """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS mms_entities (
            tail TEXT PRIMARY KEY,
            linearization_uri TEXT NOT NULL,
            foundation_uri TEXT NOT NULL,
            local_code TEXT NOT NULL,
            status_en INTEGER NOT NULL,
            json_en TEXT NOT NULL,
            status_zh INTEGER NOT NULL,
            json_zh TEXT NOT NULL,
            fetched_at TEXT NOT NULL
        )
        """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_mms_entities_code ON mms_entities(local_code)")
    conn.commit()
    return conn


def _load_tabulation_targets(txt_path: pathlib.Path,) -> list[tuple[str, str, str, str]]:
    """Return unique ``(tail, linearization_uri, foundation_uri, code)`` targets."""
    targets: list[tuple[str, str, str, str]] = []
    seen: set[str] = set()
    with txt_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh, delimiter="\t", quotechar='"', doublequote=True)
        header = next(reader)[:18]
        for row in reader:
            rec = dict(zip(header, row))
            lin_uri = rec["Linearization URI"].strip()
            tail = extract_entity_tail(lin_uri, kind="mms")
            if tail in seen:
                continue
            seen.add(tail)
            targets.append((tail, lin_uri, rec["Foundation URI"].strip(), rec["Code"].strip()))
    return targets


class _AsyncTokenManager:
    """Thread/task-safe OAuth 2.0 token holder for async requests."""

    def __init__(self, client_id: str, client_secret: str) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._token: str | None = None
        self._expires_at: float = 0.0
        self._lock = asyncio.Lock()

    async def get_token(
        self,
        http: httpx.AsyncClient,
        *,
        force_refresh: bool = False,
    ) -> str:
        now = time.monotonic()
        if not force_refresh and self._token and now < (self._expires_at - 120.0):
            return self._token
        async with self._lock:
            now = time.monotonic()
            if not force_refresh and self._token and now < (self._expires_at - 120.0):
                return self._token
            resp = await http.post(
                TOKEN_URL,
                auth=(self._client_id, self._client_secret),
                data={
                    "grant_type": "client_credentials",
                    "scope": DEFAULT_SCOPE
                },
            )
            resp.raise_for_status()
            payload = resp.json()
            token = payload.get("access_token")
            if not token:
                raise RuntimeError("Token endpoint response missing access_token")
            expires_in = float(payload.get("expires_in", 3600))
            self._token = token
            self._expires_at = time.monotonic() + expires_in
            return token


async def _fetch_one_lang(
    http: httpx.AsyncClient,
    token_mgr: _AsyncTokenManager,
    url: str,
    lang: str,
    *,
    max_retries: int = 5,
) -> tuple[int, str]:
    backoff = 0.5
    for attempt in range(max_retries):
        token = await token_mgr.get_token(http)
        try:
            resp = await http.get(
                url,
                headers={
                    "Authorization": f"Bearer {token}",
                    "API-Version": "v2",
                    "Accept-Language": lang,
                    "Accept": "application/json",
                },
            )
        except (httpx.TimeoutException, httpx.TransportError):
            if attempt == max_retries - 1:
                return 0, ""
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2.0, 16.0)
            continue

        if resp.status_code == 401:
            await token_mgr.get_token(http, force_refresh=True)
            await asyncio.sleep(0.2)
            continue
        if resp.status_code in (429, 500, 502, 503, 504):
            if attempt == max_retries - 1:
                return resp.status_code, ""
            retry_after = resp.headers.get("Retry-After")
            delay = float(retry_after) if retry_after and retry_after.isdigit() else backoff
            await asyncio.sleep(delay)
            backoff = min(backoff * 2.0, 20.0)
            continue
        if resp.status_code == 200:
            # Compact JSON to keep SQLite cache compact.
            try:
                compact = json.dumps(resp.json(), ensure_ascii=False, separators=(",", ":"))
            except ValueError:
                compact = resp.text
            return 200, compact
        return resp.status_code, ""
    return 0, ""


async def fetch_all(
    txt_path: pathlib.Path,
    cache_path: pathlib.Path,
    *,
    release_id: str = DEFAULT_RELEASE_ID,
    concurrency: int = 32,
    limit: int | None = None,
    retry_errors: bool = False,
) -> None:
    client_id, client_secret = load_icd11_credentials()
    conn = _init_cache_db(cache_path)
    conn.executemany(
        "INSERT OR REPLACE INTO metadata (key, value) VALUES (?, ?)",
        [
            ("release_id", release_id),
            ("source_txt", str(txt_path.name)),
        ],
    )
    conn.commit()

    all_targets = _load_tabulation_targets(txt_path)
    if retry_errors:
        done = {
            r[0] for r in conn.execute(
                "SELECT tail FROM mms_entities WHERE status_en IN (200, 404) AND status_zh IN (200, 404)"
            )
        }
    else:
        done = {r[0] for r in conn.execute("SELECT tail FROM mms_entities")}

    pending = [t for t in all_targets if t[0] not in done]
    if limit is not None:
        pending = pending[:limit]

    print(
        f"ICD-11 API cache ({release_id}): total={len(all_targets):,}, "
        f"cached={len(done):,}, pending={len(pending):,}, concurrency={concurrency}",
        flush=True,
    )
    if not pending:
        conn.close()
        return

    token_mgr = _AsyncTokenManager(client_id, client_secret)
    limits = httpx.Limits(
        max_connections=concurrency * 2 + 8,
        max_keepalive_connections=concurrency * 2,
    )
    sem = asyncio.Semaphore(concurrency)
    t0 = time.monotonic()
    completed = 0
    ok_count = 0
    not_found_count = 0
    err_count = 0
    pending_rows: list[tuple[Any, ...]] = []

    async with httpx.AsyncClient(limits=limits, timeout=30.0, follow_redirects=True) as http:
        await token_mgr.get_token(http)

        async def worker(
            target: tuple[str, str, str, str],) -> tuple[str, str, str, str, int, str, int, str]:
            tail, lin_uri, f_uri, code = target
            url = f"https://id.who.int/icd/release/11/{release_id}/mms/{tail}"
            async with sem:
                (st_en, js_en), (st_zh, js_zh) = await asyncio.gather(
                    _fetch_one_lang(http, token_mgr, url, "en"),
                    _fetch_one_lang(http, token_mgr, url, "zh"),
                )
            return tail, lin_uri, f_uri, code, st_en, js_en, st_zh, js_zh

        tasks = [asyncio.create_task(worker(t)) for t in pending]
        for coro in asyncio.as_completed(tasks):
            tail, lin_uri, f_uri, code, st_en, js_en, st_zh, js_zh = await coro
            completed += 1
            if st_en == 200 and st_zh == 200:
                ok_count += 1
            elif st_en == 404 or st_zh == 404:
                not_found_count += 1
            else:
                err_count += 1

            now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
            pending_rows.append((tail, lin_uri, f_uri, code, st_en, js_en, st_zh, js_zh, now_iso))
            if len(pending_rows) >= 200:
                conn.executemany(
                    """
                    INSERT OR REPLACE INTO mms_entities (
                        tail, linearization_uri, foundation_uri, local_code,
                        status_en, json_en, status_zh, json_zh, fetched_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    pending_rows,
                )
                conn.commit()
                pending_rows.clear()

            if completed % 1000 == 0 or completed == len(pending):
                elapsed = max(time.monotonic() - t0, 1e-6)
                rate = completed / elapsed
                eta_min = ((len(pending) - completed) / rate) / 60.0 if rate > 0 else 0.0
                print(
                    f"  [{completed:,}/{len(pending):,}] ok={ok_count:,} 404={not_found_count:,} "
                    f"err={err_count:,} ({rate:.1f} entities/s, ETA {eta_min:.1f} min)",
                    flush=True,
                )

    if pending_rows:
        conn.executemany(
            """
            INSERT OR REPLACE INTO mms_entities (
                tail, linearization_uri, foundation_uri, local_code,
                status_en, json_en, status_zh, json_zh, fetched_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            pending_rows,
        )
        conn.commit()
    conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Fetch and cache WHO ICD-11 MMS (en + zh) entities for SimpleTabulation rows.")
    parser.add_argument("--txt", type=pathlib.Path, default=DEFAULT_TXT_PATH)
    parser.add_argument("--cache", type=pathlib.Path, default=DEFAULT_CACHE_PATH)
    parser.add_argument("--release", default=DEFAULT_RELEASE_ID)
    parser.add_argument("--concurrency", type=int, default=32)
    parser.add_argument("--limit", type=int, default=None, help="Optional cap for smoke testing")
    parser.add_argument(
        "--retry-errors",
        action="store_true",
        help="Re-fetch rows whose previous status was not 200 or 404",
    )
    args = parser.parse_args()

    asyncio.run(
        fetch_all(
            args.txt,
            args.cache,
            release_id=args.release,
            concurrency=args.concurrency,
            limit=args.limit,
            retry_errors=args.retry_errors,
        ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
