# WHO ICD-API Version 2 Exploration Notes

- **Official documentation**: <https://icd.who.int/docs/icd-api/APIDoc-Version2/>
- **OpenAPI / Swagger UI**: <https://id.who.int/swagger/index.html> (`v2.6.0` spec at <https://id.who.int/swagger/v2/swagger.json>, **21** paths, **25** schemas)
- **Cloud base URL**: `https://id.who.int/` (HTTP `http://id.who.int/...` URIs redirect to `https://`; always rewrite to `https://` client-side to avoid redirect overhead)
- **Credentials & helper scripts**: Stored as `ICD11_CLIENT_ID` and `ICD11_CLIENT_SECRET` in `.env` (loaded via `python-dotenv`); helper scripts live in [ICD11/scripts/](file:///storage/knowledge-db/ICD11/scripts).

---

## 1. Authentication & Request Headers

### OAuth 2.0 Client Credentials

- **Token endpoint**: `https://icdaccessmanagement.who.int/connect/token` (POST, HTTPS only)
- **Auth method**: HTTP Basic Authentication (`client_id` as username, `client_secret` as password)
- **Form body**: `grant_type=client_credentials&scope=icdapi_access`
- **Token lifetime**: ~1 hour (`expires_in` seconds; refresh proactively before expiry or on HTTP `401`)

### Required Headers (API v2)

| Header | Value | Notes |
| --- | --- | --- |
| `Authorization` | `Bearer <access_token>` | Obtained from `icdaccessmanagement.who.int/connect/token` |
| `API-Version` | `v2` | **Mandatory** major version selector (`v2`, not `v2.6.0`) |
| `Accept-Language` | ISO 639-1 code (e.g. `en`, `zh`) | Controls localized `title`, `definition`, `synonym`, `indexTerm`, etc. |
| `Accept` | `application/json` (or `application/ld+json`) | Entity endpoints return JSON-LD; search endpoints return plain JSON; RDF/XML is deprecated (since v2.3) |

---

## 2. Supported Releases & Languages

Verified live against `/icd/entity` and `/icd/release/11/mms`:

- **ICD-11 Releases (`releaseId`)**: `2026-01` (released `2026-01-17`, latest), `2025-01`, `2024-01`, `2023-01`, `2022-02`, `2021-05`, `2020-09`, `2019-04`, `2018`.
- **Linearizations**: `mms` (Mortality and Morbidity Statistics — **28** chapters, primary coded statistical classification) and `icf` (International Classification of Functioning, Disability and Health).
- **Available Languages in `2026-01`**:
  - **ICD-11 MMS (`15` codes)**: `ar`, `cs`, `de` *(prerelease)*, `en`, `es`, `fr`, `kk`, `la` *(titles only)*, `pt`, `ru`, `sk`, `sv`, `tr`, `uz`, `zh` *(Simplified Chinese)*.
  - **Foundation (`21` codes, union incl. ICF)**: adds `et`, `fi`, `hy`, `it`, `mn`, `uk`.
- **ICD-10 Legacy Releases**: `2019`, `2016`, `2010` (`en`), `2008` (`en`, `fr`) — limited (no search endpoint).

---

## 3. Core API v2 Endpoints (`swagger/v2/swagger.json`)

### Foundation Component (`/icd/entity...`)

Multidimensional WHO-FIC concept graph allowing **multiple parents**, synonyms, and narrower terms, **without codes or residual categories**.

| Method & Path | Key Query Params | Purpose |
| --- | --- | --- |
| `GET /icd/entity` | `releaseId` | Foundation release metadata (`allReleases`, `availableLanguages`, `child` top-level branches) |
| `GET /icd/entity/{id}` | `releaseId`, `include` (`ancestor`, `descendant`, `diagnosticCriteria`) | Fetch Foundation entity JSON-LD (`FoundationEntity`) |
| `GET/POST /icd/entity/search` | `q`, `subtreesFilter`, `chapterFilter`, `useFlexisearch`, `flatResults`, `propertiesToBeSearched`, `releaseId`, `highlightingEnabled` | Search Foundation (`POST` recommended when query > 2 KiB) |
| `GET /icd/entity/autocode` | `searchText`, `subtreesFilter`, `matchThreshold`, `releaseId` | Best single Foundation match (`AutoCodingSearchResult`) |

### Linearization / ICD-11 MMS (`/icd/release/11/...`)

Single-parent, mutually exclusive tabular classification **with codes and residual categories** (use `linearizationname=mms`).

| Method & Path | Key Query Params | Purpose |
| --- | --- | --- |
| `GET /icd/release/11/{linearizationname}` | — | List all available releases (`latestRelease`, `release[]`) |
| `GET /icd/release/11/{linearizationname}/{id}` | — | Versionless lookup returning `MultiVersion` release URIs for an entity |
| `GET /icd/release/11/{linearizationname}/{id}/{residual}` | — | Versionless lookup returning `MultiVersion` release URIs for `/other` or `/unspecified` |
| `GET /icd/release/11/{releaseId}/{linearizationname}` | — | Release-level metadata, languages, and `28` chapter URIs |
| `GET /icd/release/11/{releaseId}/{linearizationname}/{id}` | `include` | Full `LinearizationEntity` JSON-LD (code, `source`, `definition`, `inclusion`, `exclusion`, `indexTerm`, `postcoordinationScale`, `foundationChildElsewhere`) |
| `GET /icd/release/11/{releaseId}/{linearizationname}/{id}/{residual}` | `include` | Full `LinearizationEntity` for a residual (`.Y` `/other` or `.Z` `/unspecified`) |
| `GET /icd/release/11/{releaseId}/{linearizationname}/lookup` | `foundationUri` | Map a Foundation URI to its coded node in the target linearization |
| `GET /icd/release/11/{releaseId}/{linearizationname}/codeinfo/{code}` | `flexiblemode`, `convertToTerminalCodes` | Parse a single code or postcoordinated expression (e.g., `1A00&XN62R`) into `CodeInfo` axes |
| `GET /icd/release/11/{releaseId}/{linearizationname}/describe` | `code`, `uri`, `simplify`, `flexiblemode`, `convertToTerminalCodes` | Describe a code, postcoordination expression, or Foundation/Linearization URI (`PostcoordinationSet`), simplifying precoordinated equivalents when requested |
| `GET/POST /icd/release/11/{releaseId}/{linearizationname}/search` | `q`, `subtreesFilter`, `subtreeFilterUsesFoundationDescendants`, `includeKeywordResult`, `chapterFilter`, `useFlexisearch`, `flatResults`, `highlightingEnabled`, `medicalCodingMode`, `propertiesToBeSearched` | Coding-tool-grade search (`ISearchResult`; returns `destinationEntities` with `theCode`, `score`, `matchingPVs`, postcoordination availability) |
| `GET /icd/release/11/{releaseId}/{linearizationname}/autocode` | `searchText`, `subtreesFilter`, `matchThreshold` | Best single coded MMS match (`AutoCodingSearchResult`) |

### Mortality, Legacy ICD-10 & Pre-Release FHIR

- **DORIS & CODEDIT**: `GET/POST /icd/release/11/{releaseId}/doris` (underlying cause-of-death selection) and `/codedit` (death certificate completeness/consistency checks).
- **ICD-10**: `GET /icd/release/10`, `/icd/release/10/{code}`, `/icd/release/10/{releaseId}`, `/icd/release/10/{releaseId}/{code}`.
- **FHIR R5 (pre-release)**: Under `https://id.who.int/fhir` (`CodeSystem` `$validate-code`, `$lookup` with `displayLanguage` or `Accept-Language`).

---

## 4. Mapping `ICD11/data/` Links to API v2

Verified empirically against the live API using [resolve_tabulation_links.py](file:///storage/knowledge-db/ICD11/scripts/resolve_tabulation_links.py):

1. **`Foundation URI`** (`http://id.who.int/icd/entity/257068234`):
   - Rewrite `http://` → `https://` and `GET` directly (optionally pass `?releaseId=2026-01`).
   - Empty on all **5,383** residual rows (`IsResidual=True`).
2. **`Linearization URI`** (`http://id.who.int/icd/release/11/mms/257068234` or `.../344162786/other`):
   - Stored **versionless** in `SimpleTabulation-ICD-11-MMS-en.txt`. Calling it directly returns a `MultiVersion` list of release URIs rather than the entity payload.
   - Insert `/{releaseId}/` before `mms/` (e.g., `https://id.who.int/icd/release/11/2026-01/mms/257068234` or `.../344162786/other`) to fetch the full `LinearizationEntity` JSON-LD (including `definition`, `inclusion`, `exclusion`, `indexTerm`, and `postcoordinationScale`).
3. **`BrowserLink`** (`=hyperlink("https://icd.who.int/dev11/l-m/en#/http%3A%2F%2Fid.who.int%2Ficd%2Fentity%2F...","browser")`):
   - Excel formula wrapper for the interactive `dev11` web browser UI (not a REST API endpoint). Residual rows append `%2Fmms%2Fother` or `%2Fmms%2Funspecified` inside the fragment URI.
4. **Snapshot version skew (`dev11` `2026-12-12` vs. API `2026-01`)**:
   - The local `SimpleTabulation-ICD-11-MMS-en.txt` (`Version:2026 Dec 12 - 18:58 UTC`) comes from the `dev11` branch, which is newer than the latest released API snapshot (`2026-01`).
   - Consequently, post-`2026-01` additions marked `_NOCODEASSIGNED` in the local export (e.g. `1561949126/other`, `967735414`) return **HTTP 404** on `/icd/release/11/2026-01/mms/...`, and entities refactored between `2026-01` and `2026-12-12` (e.g. `277691729` `Benzodiazepines`) can differ in `classKind` (`block` in `2026-01` vs. `category` in local export).

---

## 5. Schema & Response Gotchas

- **JSON-LD language objects**: Text fields (`title`, `definition`, `longDefinition`, `fullySpecifiedName`, and `label` inside `synonym`/`inclusion`/`exclusion`/`indexTerm`) are dicts `{"@language": "en", "@value": "..."}`, not plain strings.
- **Search HTML highlighting**: `/search` wraps matched tokens in `<em class='found'>...</em>` by default; pass `highlightingEnabled=false` for clean text.
- **Residual `source` field**: Residual MMS entities (`.../other`, `.../unspecified`) have `source: null` (since residuals do not exist in the Foundation).
- **Live field vs. OpenAPI doc nuance**: `/icd/entity` returns `includedLinearizations` in live responses, whereas the OpenAPI `TopLevelFoundation` schema documents `supportedLinearizations`.
- **`zh` translations**: Setting `Accept-Language: zh` returns **Simplified Chinese** (`zhCN`) titles, definitions, inclusions, exclusions, and index terms directly from WHO—convert via OpenCC `s2twp` if Traditional Chinese (`zh-TW`) is needed downstream.

---

## 6. Helper Scripts (`ICD11/scripts/`)

- [icd11_client.py](file:///storage/knowledge-db/ICD11/scripts/icd11_client.py): `ICD11Client` wrapper using `python-dotenv` (`ICD11_CLIENT_ID`, `ICD11_CLIENT_SECRET`), automatic OAuth 2.0 token caching/refresh, `http://` → `https://` normalization, and methods for Foundation, MMS linearization, `lookup`, `codeinfo`, `describe`, `search`, and `autocode`.
- [lookup_icd11.py](file:///storage/knowledge-db/ICD11/scripts/lookup_icd11.py): CLI for querying both the local `SimpleTabulation` TSV and live API v2 (`--code`, `--uri`, `--search`, `--autocode`, `--lang`, `--release`, `--local-only`, `--api-only`).
- [resolve_tabulation_links.py](file:///storage/knowledge-db/ICD11/scripts/resolve_tabulation_links.py): Resolves `Foundation URI`, `Linearization URI`, and `BrowserLink` from `SimpleTabulation-ICD-11-MMS-en.txt` to API v2 endpoints and optionally verifies live responses (`--sample --verify --lang zh`).

### Quick Examples

```bash
# Resolve sample SimpleTabulation links to API v2 URLs and verify live in Chinese
.venv/bin/python ICD11/scripts/resolve_tabulation_links.py --sample --verify --lang zh

# Look up a code (both local SimpleTabulation + live API v2)
.venv/bin/python ICD11/scripts/lookup_icd11.py --code 1A00 --lang zh

# Inspect full LinearizationEntity (definition, inclusions, index terms, postcoordination)
.venv/bin/python ICD11/scripts/lookup_icd11.py --uri http://id.who.int/icd/release/11/mms/257068234 --lang en

# Search MMS via live Coding Tool search
.venv/bin/python ICD11/scripts/lookup_icd11.py --search "type 2 diabetes" --limit 5 --api-only
```
