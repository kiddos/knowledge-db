"""Reusable WHO ICD-11 REST API (v2) client using OAuth 2.0 client credentials.

Reads ``ICD11_CLIENT_ID`` and ``ICD11_CLIENT_SECRET`` from environment variables
or a ``.env`` file via ``python-dotenv``. Never logs or exposes credentials or
bearer tokens.
"""

from __future__ import annotations

import os
import pathlib
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any

import httpx
from dotenv import find_dotenv, load_dotenv

TOKEN_URL = "https://icdaccessmanagement.who.int/connect/token"
API_BASE_URL = "https://id.who.int"
DEFAULT_API_VERSION = "v2"
DEFAULT_SCOPE = "icdapi_access"
DEFAULT_LANGUAGE = "en"
DEFAULT_RELEASE_ID = "2026-01"
DEFAULT_LINEARIZATION = "mms"

_HYPERLINK_RE = re.compile(r'^=hyperlink\("([^"]+)","([^"]*)"\)$')


def load_icd11_credentials(dotenv_path: str | pathlib.Path | None = None,) -> tuple[str, str]:
    """Load ICD-11 API client credentials from environment or ``.env``."""
    if dotenv_path is not None:
        load_dotenv(dotenv_path=dotenv_path, override=False)
    else:
        found = find_dotenv(usecwd=True)
        if found:
            load_dotenv(dotenv_path=found, override=False)
        else:
            repo_env = pathlib.Path(__file__).resolve().parents[2] / ".env"
            if repo_env.exists():
                load_dotenv(dotenv_path=repo_env, override=False)

    client_id = os.environ.get("ICD11_CLIENT_ID", "").strip()
    client_secret = os.environ.get("ICD11_CLIENT_SECRET", "").strip()
    if not client_id or not client_secret:
        raise RuntimeError("Missing ICD11_CLIENT_ID or ICD11_CLIENT_SECRET in environment / .env")
    return client_id, client_secret


def to_https_api_url(uri_or_path: str) -> str:
    """Convert an ``http://id.who.int/...`` URI or relative path to ``https://id.who.int/...``.

    WHO ICD-11 data files store entity and linearization URIs with ``http://``.
    Calling ``https://`` directly avoids an extra HTTP-to-HTTPS redirect.
    """
    value = uri_or_path.strip()
    if value.startswith("http://id.who.int/"):
        return "https://" + value[len("http://"):]
    if value.startswith("https://id.who.int/"):
        return value
    if value.startswith("/"):
        return f"{API_BASE_URL}{value}"
    return f"{API_BASE_URL}/{value}"


def extract_browser_url(browser_link_cell: str) -> str:
    """Extract the target URL from an Excel ``=hyperlink("...", "browser")`` cell."""
    match = _HYPERLINK_RE.match(browser_link_cell.strip())
    return match.group(1) if match else browser_link_cell.strip()


def extract_entity_tail(uri_or_id: str, kind: str = "mms") -> str:
    """Extract the entity tail (e.g. ``257068234`` or ``344162786/other``) from a URI or ID."""
    value = uri_or_id.strip()
    if kind == "entity":
        marker = "/icd/entity/"
        if marker in value:
            return value.split(marker, 1)[1].lstrip("/")
        return value.lstrip("/")

    # Handle both versionless (.../11/mms/<id>) and versioned (.../11/<release>/mms/<id>) URIs.
    match = re.search(rf"/icd/release/11/(?:[^/]+/)?{re.escape(kind)}/(.+)$", value)
    if match:
        return match.group(1).lstrip("/")
    if "/icd/entity/" in value:
        return value.split("/icd/entity/", 1)[1].lstrip("/")
    return value.lstrip("/")


@dataclass
class ICD11Client:
    """Client for WHO ICD-API Version 2."""

    client_id: str | None = field(default=None, repr=False)
    client_secret: str | None = field(default=None, repr=False)
    language: str = DEFAULT_LANGUAGE
    api_version: str = DEFAULT_API_VERSION
    timeout: float = 30.0
    dotenv_path: str | pathlib.Path | None = None
    _token: str | None = field(default=None, init=False, repr=False)
    _token_expires_at: float = field(default=0.0, init=False, repr=False)
    _http: httpx.Client = field(init=False, repr=False)

    def __post_init__(self) -> None:
        if not self.client_id or not self.client_secret:
            cid, csec = load_icd11_credentials(self.dotenv_path)
            self.client_id = cid
            self.client_secret = csec
        self._http = httpx.Client(follow_redirects=True, timeout=self.timeout)

    def close(self) -> None:
        """Close the underlying HTTP client."""
        self._http.close()

    def __enter__(self) -> ICD11Client:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _ensure_token(self, force_refresh: bool = False) -> str:
        now = time.monotonic()
        if not force_refresh and self._token and now < (self._token_expires_at - 60.0):
            return self._token

        resp = self._http.post(
            TOKEN_URL,
            auth=(self.client_id or "", self.client_secret or ""),
            data={
                "grant_type": "client_credentials",
                "scope": DEFAULT_SCOPE
            },
        )
        resp.raise_for_status()
        payload = resp.json()
        token = payload.get("access_token")
        if not token:
            raise RuntimeError("Token endpoint response did not include access_token")
        expires_in = float(payload.get("expires_in", 3600))
        self._token = token
        self._token_expires_at = now + expires_in
        return token

    def _headers(self, language: str | None = None) -> dict[str, str]:
        token = self._ensure_token()
        return {
            "Authorization": f"Bearer {token}",
            "API-Version": self.api_version,
            "Accept-Language": language or self.language,
            "Accept": "application/json",
        }

    def request_json(
        self,
        method: str,
        url_or_path: str,
        *,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        language: str | None = None,
    ) -> Any:
        """Execute an authenticated API v2 request and return parsed JSON."""
        url = to_https_api_url(url_or_path)
        clean_params = {k: v for k, v in (params or {}).items() if v is not None}
        clean_data = {k: v for k, v in (data or {}).items() if v is not None} or None

        resp = self._http.request(
            method.upper(),
            url,
            headers=self._headers(language),
            params=clean_params or None,
            data=clean_data,
        )
        if resp.status_code == 401:
            self._ensure_token(force_refresh=True)
            resp = self._http.request(
                method.upper(),
                url,
                headers=self._headers(language),
                params=clean_params or None,
                data=clean_data,
            )
        resp.raise_for_status()
        return resp.json()

    # ------------------------------------------------------------------
    # Foundation endpoints
    # ------------------------------------------------------------------
    def get_foundation_top(
        self,
        *,
        release_id: str | None = None,
        language: str | None = None,
    ) -> dict[str, Any]:
        """Fetch top-level Foundation metadata and available releases."""
        return self.request_json(
            "GET",
            "/icd/entity",
            params={"releaseId": release_id},
            language=language,
        )

    def get_foundation_entity(
        self,
        entity_id_or_uri: str,
        *,
        release_id: str | None = None,
        include: str | None = None,
        language: str | None = None,
    ) -> dict[str, Any]:
        """Fetch a Foundation entity by numeric ID or full URI."""
        tail = extract_entity_tail(entity_id_or_uri, kind="entity")
        return self.request_json(
            "GET",
            f"/icd/entity/{tail}",
            params={
                "releaseId": release_id,
                "include": include
            },
            language=language,
        )

    def search_foundation(
        self,
        q: str,
        *,
        release_id: str | None = None,
        subtrees_filter: str | None = None,
        chapter_filter: str | None = None,
        use_flexisearch: bool | None = None,
        flat_results: bool | None = None,
        properties_to_be_searched: str | None = None,
        highlighting_enabled: bool | None = None,
        language: str | None = None,
    ) -> dict[str, Any]:
        """Search the ICD-11 Foundation component."""
        payload = {
            "q": q,
            "releaseId": release_id,
            "subtreesFilter": subtrees_filter,
            "chapterFilter": chapter_filter,
            "useFlexisearch": use_flexisearch,
            "flatResults": flat_results,
            "propertiesToBeSearched": properties_to_be_searched,
            "highlightingEnabled": highlighting_enabled,
        }
        if len(q) > 1000:
            return self.request_json("POST", "/icd/entity/search", data=payload, language=language)
        return self.request_json("GET", "/icd/entity/search", params=payload, language=language)

    def autocode_foundation(
        self,
        search_text: str,
        *,
        release_id: str | None = None,
        subtrees_filter: str | None = None,
        match_threshold: float | None = None,
        language: str | None = None,
    ) -> dict[str, Any]:
        """Find the best matching Foundation entity for diagnostic text."""
        return self.request_json(
            "GET",
            "/icd/entity/autocode",
            params={
                "searchText": search_text,
                "releaseId": release_id,
                "subtreesFilter": subtrees_filter,
                "matchThreshold": match_threshold,
            },
            language=language,
        )

    # ------------------------------------------------------------------
    # Linearization endpoints (e.g. MMS)
    # ------------------------------------------------------------------
    def get_linearization_releases(
        self,
        *,
        linearization: str = DEFAULT_LINEARIZATION,
        language: str | None = None,
    ) -> dict[str, Any]:
        """List available releases for a linearization (e.g. ``mms``)."""
        return self.request_json(
            "GET",
            f"/icd/release/11/{linearization}",
            language=language,
        )

    def get_linearization_top(
        self,
        *,
        release_id: str = DEFAULT_RELEASE_ID,
        linearization: str = DEFAULT_LINEARIZATION,
        language: str | None = None,
    ) -> dict[str, Any]:
        """Fetch release-level linearization metadata and chapter URIs."""
        return self.request_json(
            "GET",
            f"/icd/release/11/{release_id}/{linearization}",
            language=language,
        )

    def get_linearization_entity_versions(
        self,
        entity_id_or_uri: str,
        *,
        linearization: str = DEFAULT_LINEARIZATION,
        language: str | None = None,
    ) -> dict[str, Any]:
        """List release-specific URIs for a versionless linearization URI or entity ID."""
        tail = extract_entity_tail(entity_id_or_uri, kind=linearization)
        return self.request_json(
            "GET",
            f"/icd/release/11/{linearization}/{tail}",
            language=language,
        )

    def get_linearization_entity(
        self,
        entity_id_or_uri: str,
        *,
        release_id: str = DEFAULT_RELEASE_ID,
        linearization: str = DEFAULT_LINEARIZATION,
        include: str | None = None,
        language: str | None = None,
    ) -> dict[str, Any]:
        """Fetch a linearization entity (supports numeric IDs, residuals, and full URIs)."""
        tail = extract_entity_tail(entity_id_or_uri, kind=linearization)
        return self.request_json(
            "GET",
            f"/icd/release/11/{release_id}/{linearization}/{tail}",
            params={"include": include},
            language=language,
        )

    def lookup_foundation_in_linearization(
        self,
        foundation_uri: str,
        *,
        release_id: str = DEFAULT_RELEASE_ID,
        linearization: str = DEFAULT_LINEARIZATION,
        language: str | None = None,
    ) -> dict[str, Any]:
        """Map a Foundation URI to where it is coded in the target linearization."""
        return self.request_json(
            "GET",
            f"/icd/release/11/{release_id}/{linearization}/lookup",
            params={"foundationUri": foundation_uri},
            language=language,
        )

    def get_codeinfo(
        self,
        code: str,
        *,
        release_id: str = DEFAULT_RELEASE_ID,
        linearization: str = DEFAULT_LINEARIZATION,
        flexible_mode: bool | None = None,
        convert_to_terminal_codes: bool | None = None,
        language: str | None = None,
    ) -> dict[str, Any]:
        """Resolve an ICD-11 code or postcoordination combination string."""
        encoded = urllib.parse.quote(code, safe="")
        return self.request_json(
            "GET",
            f"/icd/release/11/{release_id}/{linearization}/codeinfo/{encoded}",
            params={
                "flexiblemode": flexible_mode,
                "convertToTerminalCodes": convert_to_terminal_codes,
            },
            language=language,
        )

    def describe(
        self,
        *,
        code: str | None = None,
        uri: str | None = None,
        release_id: str = DEFAULT_RELEASE_ID,
        linearization: str = DEFAULT_LINEARIZATION,
        simplify: bool | None = None,
        flexible_mode: bool | None = None,
        convert_to_terminal_codes: bool | None = None,
        language: str | None = None,
    ) -> dict[str, Any]:
        """Describe a code, postcoordination combination, or Foundation/Linearization URI."""
        if not code and not uri:
            raise ValueError("Provide at least one of 'code' or 'uri'")
        return self.request_json(
            "GET",
            f"/icd/release/11/{release_id}/{linearization}/describe",
            params={
                "code": code,
                "uri": uri,
                "simplify": simplify,
                "flexiblemode": flexible_mode,
                "convertToTerminalCodes": convert_to_terminal_codes,
            },
            language=language,
        )

    def search_linearization(
        self,
        q: str,
        *,
        release_id: str = DEFAULT_RELEASE_ID,
        linearization: str = DEFAULT_LINEARIZATION,
        subtrees_filter: str | None = None,
        subtree_filter_uses_foundation_descendants: bool | None = None,
        include_keyword_result: bool | None = None,
        chapter_filter: str | None = None,
        use_flexisearch: bool | None = None,
        flat_results: bool | None = None,
        highlighting_enabled: bool | None = None,
        medical_coding_mode: bool | None = None,
        properties_to_be_searched: str | None = None,
        language: str | None = None,
    ) -> dict[str, Any]:
        """Search a linearization (e.g. MMS) using GET or POST for long queries."""
        payload = {
            "q": q,
            "subtreesFilter": subtrees_filter,
            "subtreeFilterUsesFoundationDescendants": subtree_filter_uses_foundation_descendants,
            "includeKeywordResult": include_keyword_result,
            "chapterFilter": chapter_filter,
            "useFlexisearch": use_flexisearch,
            "flatResults": flat_results,
            "highlightingEnabled": highlighting_enabled,
            "medicalCodingMode": medical_coding_mode,
            "propertiesToBeSearched": properties_to_be_searched,
        }
        path = f"/icd/release/11/{release_id}/{linearization}/search"
        if len(q) > 1000:
            return self.request_json("POST", path, data=payload, language=language)
        return self.request_json("GET", path, params=payload, language=language)

    def autocode_linearization(
        self,
        search_text: str,
        *,
        release_id: str = DEFAULT_RELEASE_ID,
        linearization: str = DEFAULT_LINEARIZATION,
        subtrees_filter: str | None = None,
        match_threshold: float | None = None,
        language: str | None = None,
    ) -> dict[str, Any]:
        """Find the best matching linearization entity/code for diagnostic text."""
        return self.request_json(
            "GET",
            f"/icd/release/11/{release_id}/{linearization}/autocode",
            params={
                "searchText": search_text,
                "subtreesFilter": subtrees_filter,
                "matchThreshold": match_threshold,
            },
            language=language,
        )
