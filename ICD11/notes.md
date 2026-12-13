# ICD-11 MMS (2026-12-12) Data Exploration Notes

- **Dataset root**: `ICD11/data/` (**18.07 MiB** / **18,951,585 bytes** total on disk across **4 files**)
- **Release / snapshot**: **WHO ICD-11 for Mortality and Morbidity Statistics (MMS) — Simple Tabulation (English)** (`Version:2026 Dec 12 - 18:58 UTC` in TSV/XLSX header; archive member timestamps `2026-12-13 05:54`)
- **Inventory scale**: **37,113** linearization rows (**28** chapters, **1,366** blocks, **35,719** categories across **31,730** `Foundation URI`s and **35,674** assigned ICD-11 codes)
- **Archive verification**: All **3** extracted files on disk (`SimpleTabulation-ICD-11-MMS-en.txt`, `SimpleTabulation-ICD-11-MMS-en.xlsx`, `readme.txt`) match the entries inside `SimpleTabulation-ICD-11-MMS-en.zip` byte-for-byte (verified via SHA-256; `0` mismatches).

---

## 1. Directory Layout & File Catalog

| Component | Path (under `ICD11/data/`) | Purpose | Size / Scale | SHA-256 Prefix |
| --- | --- | --- | ---: | --- |
| Source Archive | `SimpleTabulation-ICD-11-MMS-en.zip` | Official WHO ICD-11 MMS Simple Tabulation bundle | 3.75 MiB (3 files) | `e595ca9bb1d208f3` |
| Tabulation (TSV) | `SimpleTabulation-ICD-11-MMS-en.txt` | Tab-delimited UTF-8 (with BOM) Simple Tabulation | 10.66 MiB / 37,114 lines | `7e9dd71bf9b94677` |
| Tabulation (XLSX) | `SimpleTabulation-ICD-11-MMS-en.xlsx` | Excel workbook (`SimpleTabulation-ICD-11-MMS-en` sheet) | 3.67 MiB / 37,114 rows | `69457970ea637c5e` |
| Column Notes | `readme.txt` | Field-level documentation (dated `2025-01-31` in zip) | 1.20 KiB / 16 lines | `c48e8318fca91bcc` |

### TXT vs. XLSX Equivalence & Dialect

- **TSV format (`SimpleTabulation-ICD-11-MMS-en.txt`)**: UTF-8 **with BOM** (`\xef\xbb\xbf`), **100% `CRLF`** line endings (`37,114` lines), tab-separated with CSV double-quoting (`"..."` and `""` escaping) applied exclusively to `Title` and `BrowserLink` across all `37,113` data rows.
- **XLSX format (`SimpleTabulation-ICD-11-MMS-en.xlsx`)**: Single worksheet `SimpleTabulation-ICD-11-MMS-en` (`142,502` shared strings, `37,113` `=hyperlink(...)` formula cells in `BrowserLink`). All `37,113 × 18` data cell values (`Foundation URI` through `Grouping5`) are **100% identical** between `.txt` and `.xlsx` (`0` value differences); the `.xlsx` header row has a 20th empty column (`T1`) and blank column `S` cells on data rows.

---

## 2. Structural Data Model & Schema

```
ICD-11 MMS Simple Tabulation (37,113 rows; Linearization URI is 100% unique)
  ├──< chapter (28 rows: 01–25 core, 26 Traditional Medicine, V Functioning, X Extension Codes)
  │     └──< block (1,366 rows: 790 with BlockId in 01–26; 576 without BlockId in V & X)
  │           └──< category (35,719 rows: DepthInKind 1–8; tree dash depth 1–10)
  │                 ├── Non-residual (30,336: carry Foundation URI)
  │                 └── Residual (5,383: empty Foundation URI; /other [2,537] & /unspecified [2,846])
```

### Column Inventory (`SimpleTabulation-ICD-11-MMS-en.txt`)

| # | Header | Non-Empty | Unique (Non-Empty) | Notes |
| --- | --- | ---: | ---: | --- |
| 1 | `Foundation URI` | 31,730 (85.50%) | 31,730 | `http://id.who.int/icd/entity/<id>`; empty on all `5,383` residuals |
| 2 | `Linearization URI` | 37,113 (100.00%) | 37,113 | `http://id.who.int/icd/release/11/mms/<id>[/other\|/unspecified]` |
| 3 | `Code` | 35,718 (96.24%) | 35,675 | Empty on chapters/blocks (`1,394`) + `1` category; `44` `_NOCODEASSIGNED` |
| 4 | `BlockId` | 790 (2.13%) | 787 | `BlockL1-...`–`BlockL6-...` in Ch `01`–`26` only (`BlockL{1,2}-_NO` duplicated) |
| 5 | `Title` | 37,113 (100.00%) | 37,089 | Indented with `0`–`10` `"- "` prefixes encoding exact tree depth |
| 6 | `ClassKind` | 37,113 (100.00%) | 3 | `chapter` (`28`), `block` (`1,366`), `category` (`35,719`) |
| 7 | `DepthInKind` | 37,113 (100.00%) | 8 | `1` (`chapter`), `1`–`6` (`block`), `1`–`8` (`category`) |
| 8 | `IsResidual` | 37,113 (100.00%) | 2 | `'True'` (`5,383`, all `category`), `'False'` (`31,730`) |
| 9 | `ChapterNo` | 37,113 (100.00%) | 28 | `'01'`–`'26'`, `'V'`, `'X'` |
| 10 | `BrowserLink` | 37,113 (100.00%) | 37,113 | `=hyperlink("https://icd.who.int/dev11/l-m/en#/...","browser")` |
| 11 | `isLeaf` | 37,113 (100.00%) | 2 | `'True'` (`31,242`: `31,226` categories + `16` Ch `X` blocks), `'False'` (`5,871`) |
| 12 | `noOfNonResidualChildren` | 37,113 (100.00%) | 72 | Direct non-residual children count (exceeds in-tree count on `71` rows) |
| 13 | `Primary tabulation` | 35,719 (96.24%) | 2 | `'True'` (`16,604`), `'False'` (`19,115`), empty on `chapter`/`block` (`1,394`) |
| 14–18 | `Grouping1`–`Grouping5` | 18,816 → 106 | 241 → 15 | Ancestor `BlockId`s in Ch `01`–`26` (always empty in `V` and `X`) |
| 19 | `Version:2026 Dec 12 - 18:58 UTC` | — | — | **Header-only** timestamp column; absent on all `37,113` data rows |

---

## 3. Chapter, Code & Hierarchy Findings

### Breakdown Across All 28 Chapters

| Ch | Title | Total | Blocks | Categories | Residuals | Leaves | `Primary=True` | `Primary=False` |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `01` | Certain infectious or parasitic diseases | 1,074 | 44 | 1,029 | 328 | 880 | 982 | 47 |
| `02` | Neoplasms | 1,295 | 42 | 1,252 | 419 | 1,047 | 1,252 | 0 |
| `03` | Diseases of the blood or blood-forming organs | 277 | 13 | 263 | 88 | 221 | 257 | 6 |
| `04` | Diseases of the immune system | 260 | 6 | 253 | 81 | 211 | 253 | 0 |
| `05` | Endocrine, nutritional or metabolic diseases | 668 | 26 | 641 | 213 | 542 | 622 | 19 |
| `06` | Mental, behavioural or neurodevelopmental disorders | 884 | 25 | 858 | 200 | 720 | 791 | 67 |
| `07` | Sleep-wake disorders | 86 | 6 | 79 | 21 | 73 | 78 | 1 |
| `08` | Diseases of the nervous system | 869 | 28 | 840 | 280 | 715 | 708 | 132 |
| `09` | Diseases of the visual system | 729 | 25 | 703 | 218 | 608 | 679 | 24 |
| `10` | Diseases of the ear or mastoid process | 164 | 13 | 150 | 47 | 135 | 145 | 5 |
| `11` | Diseases of the circulatory system | 610 | 24 | 585 | 185 | 491 | 501 | 84 |
| `12` | Diseases of the respiratory system | 348 | 8 | 339 | 95 | 284 | 301 | 38 |
| `13` | Diseases of the digestive system | 991 | 26 | 964 | 304 | 807 | 922 | 42 |
| `14` | Diseases of the skin | 863 | 77 | 785 | 248 | 657 | 778 | 7 |
| `15` | Diseases of the musculoskeletal system or connective tissue | 440 | 15 | 424 | 123 | 359 | 375 | 49 |
| `16` | Diseases of the genitourinary system | 567 | 19 | 547 | 155 | 463 | 520 | 27 |
| `17` | Conditions related to sexual health | 72 | 3 | 68 | 21 | 57 | 68 | 0 |
| `18` | Pregnancy, childbirth or the puerperium | 532 | 9 | 522 | 123 | 451 | 513 | 9 |
| `19` | Certain conditions originating in the perinatal period | 643 | 17 | 625 | 177 | 536 | 605 | 20 |
| `20` | Developmental anomalies | 1,355 | 30 | 1,324 | 433 | 1,130 | 1,324 | 0 |
| `21` | Symptoms, signs or clinical findings, not elsewhere classified | 1,292 | 47 | 1,244 | 303 | 1,089 | 1,149 | 95 |
| `22` | Injury, poisoning or certain other consequences of external causes | 2,013 | 30 | 1,982 | 587 | 1,677 | 1,982 | 0 |
| `23` | External causes of morbidity or mortality | 996 | 85 | 910 | 220 | 853 | 910 | 0 |
| `24` | Factors influencing health status or contact with health services | 916 | 45 | 870 | 230 | 791 | 869 | 1 |
| `25` | Codes for special purposes | 23 | 2 | 20 | 0 | 18 | 20 | 0 |
| `26` | Supplementary Chapter Traditional Medicine Conditions | 1,246 | 125 | 1,120 | 244 | 1,119 | 0 | 1,120 |
| `V` | Supplementary section for functioning assessment | 159 | 28 | 130 | 40 | 128 | 0 | 130 |
| `X` | Extension Codes | 17,741 | 548 | 17,192 | 0 | 15,180 | 0 | 17,192 |
| **Total** | **28 chapters** | **37,113** | **1,366** | **35,719** | **5,383** | **31,242** | **16,604** | **19,115** |

### Code Syntax & Chapter-Prefix Mapping

- **34-character code alphabet**: `.0123456789ABCDEFGHJKLMNPQRSTUVWXYZ` (letters `I` and `O` are omitted by ICD-11 design, matching ICD-10-PCS).
- **Chapter-to-first-character mapping**: Chapters `01`–`09` use `1`–`9`; `10`–`17` use `A`–`H`; `18`–`22` use `J`–`N`; `23`–`26` use `P`–`S`; `V` uses `V`; `X` uses `X`.
- **Code shapes across the `35,674` valid assigned codes** (excluding `44` `_NOCODEASSIGNED` and `1` empty category):
  - **Chapters `01`–`25`** (`17,244` valid codes): `4`-char stems (**4,343**), `XXXX.Y` (**8,680**), and `XXXX.YZ` (**4,221**).
  - **Chapter `26`** (`1,120` valid codes): `SXXX` (**1,116**) and `SXXX.Y` (**4**).
  - **Chapter `V`** (`130` valid codes): `VXXX` (**120**; WHODAS 2.0, BMDS, generic functioning) and `VXXX.Y` (**10**).
  - **Chapter `X`** (`17,180` valid codes, `0` dots, `0` residuals):
    - `4`-char (`336`): `XB` (17), `XC` (22), `XK` (41), `XS` (121), `XT` (109), `XY` (26).
    - `5`-char (`3,627`): `XE` (2,373), `XJ` (67), `XN` (1,187).
    - `6`-char (`13,217`): `XA` (3,515), `XD` (151), `XH` (1,713), `XM` (7,831), `XX` (7).
  - **Largest Chapter `X` top-level blocks** (by total descendants): `Substances` (`7,996`), `Anatomy and topography` (`3,546`), `Dimensions of external causes` (`2,443`), `Histopathology` (`1,897`), `Aetiology` (`1,215`), `Health Devices, Equipment and Supplies` (`173`), `Severity Scale Value` (`150`), `Temporality` (`118`), `Dimensions of injury` (`75`), `Topology Scale Value` (`45`), `Diagnosis code descriptors` (`33`), `Consciousness` (`26`), `Capacity or context` (`9`), and `Extension codes of particular relevance to neoplasm coding` (`0`, leaf block).

### Tree Structure & `DepthInKind`

- **Leading `"- "` prefix depth**: Stripping `"- "` prefixes from `Title` reconstructs a strict, contiguous hierarchy (`0` level jumps `> +1`) spanning levels `0` (`28` chapters), `1` (`308`), `2` (`2,174`), `3` (`7,019`), `4` (`10,605`), `5` (`8,580`), `6` (`4,656`), `7` (`2,474`), `8` (`812`), `9` (`336`), and `10` (`121`, e.g., `XA1FW5` `- - - - - - - - - - Inferior gastric lymph node`).
- **`isLeaf` consistency**: `isLeaf` agrees with tree child counts on **37,113 / 37,113** rows (`0` mismatches).
- **Cleaned title lengths**: Minimum **3** chars (`1E75` `Orf`, `XN51Y` `XBB`, `XN8ZQ` `Loa`, `XA7D89` `Eye`, `XA01U5` `Ear`); maximum **212** chars (`NC92.71` trimalleolar ankle fracture).

---

## 4. Caveats & Gotchas

1. **Header column count mismatch & CSV-quoted TSV dialect (`SimpleTabulation-ICD-11-MMS-en.txt`)**:
   - The header line has **19** tab-separated fields (column 19 is the metadata stamp `Version:2026 Dec 12 - 18:58 UTC`), whereas **every** data row (`37,113 / 37,113`) has **18** fields. Naive `DictReader` / `zip(header, row)` code must slice `header[:18]` or drop the version column.
   - The file begins with a UTF-8 BOM (`\ufeff`), uses `CRLF` line endings, and CSV-quotes `Title` and `BrowserLink` (escaping inner quotes inside `=hyperlink("...","browser")` as `""`). Parse with `encoding="utf-8-sig"` and `csv.reader(..., delimiter="\t")`, **not** naive `.split("\t")` (which leaves surrounding `"` and doubled `""` intact).
2. **`_NOCODEASSIGNED` sentinel & one codeless category**:
   - **44** `category` rows carry the literal string `Code == '_NOCODEASSIGNED'` (`33` in Chapters `01`–`24` including `12` residuals, plus `11` in Chapter `X` such as `Shamonda virus` and CPR outcome descriptors). Do not index `Code` as `UNIQUE` without filtering or normalizing `_NOCODEASSIGNED` and empty codes.
   - **1** non-leaf `category` row (`http://id.who.int/icd/entity/277691729`, `- - - - - Benzodiazepines` in Ch `X`, parent of `49` drug extension codes) has `Code == ''`.
3. **Duplicate `BlockId` sentinels (`_NO`) & missing `BlockId`s in `V`/`X`**:
   - **`BlockL1-_NO`** appears **twice** (Ch `12` `- Certain lower respiratory tract diseases` and Ch `24` `- Reasons for contact with the health services`) and **`BlockL2-_NO`** appears **three times** (all in Ch `24`); `BlockL3-_NO` also appears once in Ch `24`. Do **not** use `BlockId` as a primary key — use `Linearization URI`.
   - All **576** blocks in Chapters `V` (`28`) and `X` (`548`) leave `BlockId` and `Grouping1`–`Grouping5` completely empty; reconstruct ancestry in `V`/`X` (and under `BlockL6-SB8` in Ch `26`, which has no `Grouping6` column) from `Title` dash indentation (`"- "`).
4. **Residuals lack `Foundation URI` & 16 Ch `X` blocks are leaf nodes**:
   - All **5,383** `IsResidual == 'True'` rows (`2,537` `/other` and `2,846` `/unspecified`) have an **empty** `Foundation URI`.
   - **16** `block` rows in Chapter `X` have `isLeaf == 'True'` (`0` children in this export, e.g., empty device-type blocks and the final row `- Extension codes of particular relevance to neoplasm coding`).
5. **Do not detect residuals by `Code` suffix alone**:
   - Outside `X`, every code ending in `Y` or `Z` is a residual (`0` exceptions). Inside Chapter `X`, **233** non-residual extension codes end in `Y` or `Z` as part of base-34 code assignment (e.g., `XS8Z` `Phase 5`, `XS1Y` `Stage I...`). Always check `IsResidual == 'True'`.
6. **`noOfNonResidualChildren` exceeds in-tree children on `71` rows**:
   - On `71` chapter/block/category nodes (e.g., `4B40` `Diseases of thymus` reports `4` vs. `3` children in-file; `- Endocrine diseases` reports `12` vs. `10`), `noOfNonResidualChildren` includes MMS secondary-parented children whose primary placement is elsewhere in the tabulation (Simple Tabulation emits each `Foundation URI` only once, so `71` rows report `1`–`7` more children than appear directly beneath them).
7. **Text hygiene & cross-chapter title collisions**:
   - **63** titles contain non-breaking spaces (`\xa0`), and **2** Ch `X` histopathology titles contain zero-width spaces (`\u200b` in `XH2P15` and `XH9J01`). Normalize Unicode whitespace when building lexical/FTS indexes.
   - **59** cleaned titles (and **24** raw titles) appear twice across chapters — primarily ICD-O / histopathology terms duplicated between Ch `02` (`2A*` Neoplasms) and Ch `X` (`XH*` Histopathology, e.g., `Polycythaemia vera` as both `2A20.4` and `XH0453`).
8. **`readme.txt` & URI drift**:
   - `readme.txt` lists `Linearization (release) URI`, `IsLeaf`, `Primary Tabulation:` (with a blank description), and `GroupingX`, whereas the actual headers are `Linearization URI`, `isLeaf`, `Primary tabulation`, `Grouping1`–`Grouping5`, and omits `noOfNonResidualChildren` and column 19 (`Version:...`).
   - Contrary to `readme.txt`'s mention of a minor version in `Linearization URI` (e.g., `2018`), these URIs omit the release version (`/icd/release/11/mms/...`), and `BrowserLink` points to `https://icd.who.int/dev11/l-m/en#/...`.
9. **Language coverage**: All titles are **100% English** (same as `SNOMED-CT/`, `ICD10-CM/`, `ICD10-PCS/`, and `RxNORM/` in this workspace).
