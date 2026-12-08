# RxNorm (2026-12-07) Data Exploration Notes

- **Dataset root**: `RxNORM/data/` (**1.969 GiB** / **2,113,900,371 bytes** total on disk across **45 files**: `RxNorm_full_12072026.zip` [**262,228,053 bytes** / **250.08 MiB**] + **44** extracted files totaling **1,851,672,318 bytes** / **1.724 GiB**)
- **Release version**: **RxNorm 12/07/2026 Full Update Release** (`VSAB`: `RXNORM_20AA_261207F`; distributed in UMLS Metathesaurus `2020AA` RRF layout)
- **Inventory scale**:
  - **Full release (`rrf/`)**: **9** Rich Release Format (`.RRF`) tables, **1,336,054,680 bytes** (**1.244 GiB**), **17,417,108** total rows
  - **Current Prescribable Content subset (`prescribe/rrf/`)**: **3** `.RRF` tables (`RXNCONSO`, `RXNREL`, `RXNSAT`), **515,573,623 bytes** (**491.69 MiB**), **6,240,432** total rows
  - **RDBMS loader scripts (`scripts/` & `prescribe/scripts/`)**: Oracle (`RxNormDDL.sql`, `rxn_index.sql`, `.ctl`, `.bat`) and MySQL (`Table_scripts_mysql_rxn.sql`, `Indexes_mysql_rxn.sql`, `Load_scripts_mysql_rxn_{unix,win}.sql`, `.sh`, `.bat`)
- **Zip verification**: All **44** extracted files on disk match the entries in `RxNorm_full_12072026.zip` with `0` missing files and `0` byte-size mismatches.

---

## 1. Directory Layout & File Catalog

| Component | Path (under `RxNORM/data/`) | Purpose | Size / Rows |
| --- | --- | --- | ---: |
| Source Archive | `RxNorm_full_12072026.zip` | Official NLM Full Update ZIP archive | 250.08 MiB (44 files) |
| Release Notes | `Readme_Full_12072026.txt` | Full release manifest and source dates | 5,491 B (140 lines) |
| Concepts & Atoms | `rrf/RXNCONSO.RRF` | Concept/atom names across 13 source vocabularies (18 cols) | 126.94 MiB / 1,216,010 |
| Relationships | `rrf/RXNREL.RRF` | Concept/atom-level semantic & drug-model relations (16 cols) | 510.22 MiB / 7,519,620 |
| Attributes | `rrf/RXNSAT.RRF` | NDCs, strengths, SPL metadata, UNII, VA classes, etc. (13 cols) | 537.78 MiB / 7,780,832 |
| Semantic Types | `rrf/RXNSTY.RRF` | UMLS Semantic Types (`TUI` / `STY`) per `RXCUI` (6 cols) | 19.59 MiB / 493,109 |
| Atom Archive | `rrf/RXNATOMARCHIVE.RRF` | Historical/retired RxNorm atoms & `MERGED_TO_RXCUI` (16 cols) | 77.74 MiB / 373,622 |
| CUI History | `rrf/RXNCUI.RRF` | Retired-to-current `RXCUI` lineage (`cui1 -> cui2`) (5 cols) | 1.66 MiB / 30,272 |
| CUI Changes | `rrf/RXNCUICHANGES.RRF` | Recent atom-level `OLD_RXCUI -> NEW_RXCUI` moves (7 cols) | 15.6 KiB / 185 |
| Source Metadata | `rrf/RXNSAB.RRF` | Vocabulary versions, contacts, SRL, TTY/ATN lists (25 cols) | 10.0 KiB / 13 |
| Documentation | `rrf/RXNDOC.RRF` | Valid `TTY`, `REL`, `RELA`, `ATN`, `SUPPRESS` codes & inverses (4 cols) | 214.2 KiB / 3,445 |
| Prescribe Notes | `prescribe/Readme_Full_Prescribe_12072026.txt` | Prescribable subset manifest | 3,075 B (85 lines) |
| Prescribe Concepts | `prescribe/rrf/RXNCONSO.RRF` | Active prescribable drugs/ingredients (`CVF='4096'`) | 29.39 MiB / 248,232 |
| Prescribe Relations | `prescribe/rrf/RXNREL.RRF` | Relationships within prescribable subset (`CVF='4096'`) | 190.51 MiB / 2,600,682 |
| Prescribe Attributes | `prescribe/rrf/RXNSAT.RRF` | Attributes within prescribable subset (`CVF='4096'`) | 271.78 MiB / 3,391,518 |
| RDBMS Scripts | `scripts/{mysql,oracle}/`, `prescribe/scripts/{mysql,oracle}/` | DDL, SQL\*Loader / `LOAD DATA`, and index scripts | 30 files |

### RRF File Format & Dialect

- **Delimiter & line endings**: Every `.RRF` file uses **pipe-delimited (`|`) UTF-8** with a **trailing `|` on every line** (`0` lines missing a trailing pipe) and **100% Unix `LF` line endings** (`0` `CRLF` lines). Parse each line as `line.rstrip("\n").split("|")[:-1]`; `0` column-count mismatches occur across all **17,417,108** full rows.
- **Character encoding**: Predominantly ASCII (`RXNREL`, `RXNSTY`, `RXNSAB`, `RXNDOC`, `RXNCUI`, `RXNCUICHANGES` are 100% ASCII). Non-ASCII UTF-8 characters appear in **1,568** `RXNCONSO` rows (**7** in `SAB='RXNORM'`, e.g., `Cinazière`), **290** `RXNSAT` rows, and **5** `RXNATOMARCHIVE` rows.
- **Null UMLS metadata columns in `RXNCONSO`**: Columns `TS`, `LUI`, `STT`, `SUI`, `ISPREF`, `SDUI`, and `SRL` are **100% empty** across all `1,216,010` rows (`LAT` is `ENG` on 100% of rows; `SAUI` is empty on `850,453` rows; `SCUI` is empty on `716,600` rows).

---

## 2. Relational Data Model

```
RXNCONSO.RRF (RXCUI, RXAUI [PK], SAB, TTY, CODE, SCUI, STR, SUPPRESS, CVF)
  ├──< RXNSAT.RRF (RXCUI, RXAUI -> RXAUI; ATN [NDC, RXN_STRENGTH, ...], ATV, SAB, SUPPRESS, CVF)
  ├──< RXNREL.RRF (RXCUI1/RXAUI1 <-> RXCUI2/RXAUI2; STYPE1/2, REL, RELA, SAB, CVF)
  ├──< RXNSTY.RRF (RXCUI -> RXCUI; TUI, STY, STN, ATUI, CVF)
  ├──< RXNCUI.RRF (cui1 -> cui2, ver_start, ver_end, cardinality)
  ├──< RXNCUICHANGES.RRF (OLD_RXCUI -> NEW_RXCUI, RXAUI, SAB, TTY, STR)
  ├──< RXNATOMARCHIVE.RRF (RXAUI, AUI, RXCUI -> MERGED_TO_RXCUI, ARCHIVE_TIMESTAMP)
  └──  RXNSAB.RRF (RSAB / VSAB source catalog) & RXNDOC.RRF (DOCKEY / VALUE metadata)
```

---

## 3. Core Terminology & Source Findings (`rrf/`)

### Source Vocabularies (`RXNSAB.RRF` & `RXNCONSO.RRF`)

`RXNSAB.RRF` registers **13** active source vocabularies (`CURVER='Y'`, `SABIN='Y'`, `LAT='ENG'`). Across `RXNCONSO.RRF`, there are **1,216,010** atoms (`RXAUI`), **416,249** unique `RXCUI`s, and **230,946** `RXCUI`s with an authoritative `SAB='RXNORM'` atom (**185,303** `RXCUI`s contain only external source atoms, e.g., `MTHSPL` excipients/devices or unmapped source drug records):

| `RSAB` | `VSAB` (Version) | `SRL` | `RXNCONSO` Rows | Unique `RXCUI` | Active `RXNORM` Overlap (`SUPPRESS='N'`) |
| --- | --- | ---: | ---: | ---: | ---: |
| `RXNORM` | `RXNORM_20AA_261207F` | 0 | 365,557 | 230,946 | 125,553 (100% of active RxNorm) |
| `MTHSPL` | `MTHSPL_2026_11_27` | 0 | 219,283 | 62,042 | 31,366 |
| `NDDF` | `NDDF_2026_10_30` | 3 | 132,769 | 51,120 | 19,576 |
| `SNOMEDCT_US` | `SNOMEDCT_US_2026_07_31` | 9 | 119,004 | 43,280 | 15,339 |
| `MMSL` | `MMSL_2026_11_01` | 1 | 103,879 | 83,139 | 28,049 |
| `MMX` | `MMX_2026_10_30` | 3 | 78,830 | 55,684 | 19,504 |
| `VANDF` | `VANDF_2026_10_30` | 0 | 76,795 | 40,915 | 16,630 |
| `GS` | `GS_2026_11_03` | 3 | 63,484 | 41,996 | 20,717 |
| `DRUGBANK` | `DRUGBANK5.0_2026_10_30` | 0 | 40,860 | 14,329 | 5,828 |
| `ATC` | `ATC_2026` | 0 | 7,660 | 6,199 | 3,123 |
| `USP` | `USP_2026_08_27` | 0 | 6,841 | 6,770 | 5,614 |
| `CVX` | `CVX_2026_09_22` | 0 | 1,037 | 730 | 208 |
| `MTHCMSFRF` | `MTHCMSFRF_2020` | 0 | 11 | 11 | 0 |

- **SNOMED CT linkage**: All **47,280** unique `SNOMEDCT_US` `CODE` values in `RXNCONSO.RRF` match concepts in `SNOMED-CT/db/snomed_20261201.sqlite` (`46,991` active, `289` inactive, `0` missing).

### `SAB='RXNORM'` Term Types (`TTY`), Suppressibility & Prescribable Scope

Every `RXNORM` atom sets `CODE == RXCUI` (`365,557 / 365,557`). Across the **230,946** `RXNORM` `RXCUI`s, each concept has **at most one** primary defining `TTY` (`0` concepts have multiple primary `TTY`s; **8** legacy dose-form concepts carry only `ET` entry terms) plus optional synonym atoms (`SY`, `TMSY`, `PSN`, `ET`). All **82,013** `RXNORM` `RXCUI`s with `CVF='4096'` are a strict subset of `SUPPRESS='N'` (**125,553** active; **101,329** obsolete `O`; **4,064** editor-suppressed `E`), and `(TTY, STR)` is 100% unique among `SUPPRESS='N'` `RXNORM` atoms (`0` duplicates):

| `TTY` | Meaning (`RXNDOC`) | Total | `N` (`CVF=4096` / blank) | `O` (Obsolete) | `E` (Editor) |
| --- | --- | ---: | ---: | ---: | ---: |
| `SY` | Designated synonym | 67,747 | 36,456 (28,511 / 7,945) | 29,201 | 2,090 |
| `SCD` | Semantic Clinical Drug | 40,330 | 17,669 (12,140 / 5,529) | 20,443 | 2,218 |
| `PSN` | Prescribable Names | 39,558 | 27,629 (21,506 / 6,123) | 11,442 | 487 |
| `SCDC` | Semantic Drug Component | 28,511 | 14,459 (10,217 / 4,242) | 14,052 | 0 |
| `TMSY` | Tall Man synonym | 27,303 | 14,116 (9,757 / 4,359) | 12,506 | 681 |
| `SBD` | Semantic branded drug | 24,301 | 9,710 (8,125 / 1,585) | 12,745 | 1,846 |
| `SBDG` | Semantic branded drug group | 20,400 | 8,280 (6,714 / 1,566) | 12,120 | 0 |
| `SBDC` | Semantic Branded Drug Component | 19,676 | 8,556 (7,051 / 1,505) | 11,120 | 0 |
| `SCDG` | Semantic clinical drug group | 16,524 | 9,033 (6,315 / 2,718) | 7,491 | 0 |
| `SCDF` | Semantic clinical drug and form | 15,247 | 7,978 (5,585 / 2,393) | 7,269 | 0 |
| `IN` | Name for an ingredient | 14,732 | 14,732 (5,904 / 8,828) | 0 | 0 |
| `SBDF` | Semantic branded drug and form | 14,722 | 6,125 (4,990 / 1,135) | 8,597 | 0 |
| `BN` | Fully-specified drug brand name | 11,985 | 5,124 (4,152 / 972) | 6,861 | 0 |
| `SBDFP` | Branded drug & form (precise ingr. BoSS) | 5,225 | 5,225 (1,771 / 3,454) | 0 | 0 |
| `SCDGP` | Clinical drug group (precise ingr. BoSS) | 4,856 | 4,856 (2,518 / 2,338) | 0 | 0 |
| `SCDFP` | Clinical drug & form (precise ingr. BoSS) | 4,597 | 4,597 (2,036 / 2,561) | 0 | 0 |
| `MIN` | Name for a multi-ingredient | 3,849 | 3,849 (962 / 2,887) | 0 | 0 |
| `PIN` | Name from a precise ingredient | 3,698 | 3,698 (1,967 / 1,731) | 0 | 0 |
| `BPCK` | Branded Drug Delivery Device / Pack | 1,064 | 783 (748 / 35) | 281 | 0 |
| `GPCK` | Generic Drug Delivery Device / Pack | 983 | 701 (655 / 46) | 282 | 0 |
| `DF` | Dose Form | 191 | 126 (120 / 6) | 65 | 0 |
| `DFG` | Dose Form Group | 47 | 44 (43 / 1) | 3 | 0 |
| `ET` | Entry term | 11 | 11 (0 / 11) | 0 | 0 |

### Relationships (`RXNREL.RRF`)

- **Total rows**: **7,519,620** (**5,829,610** `AUI <-> AUI` rows with `RXCUI1`/`RXCUI2` blank; **1,690,010** `CUI <-> CUI` rows with `RXAUI1`/`RXAUI2` blank; `SUPPRESS` is 100% blank; `CVF='4096'` on **2,600,682** rows).
- **Top `SAB`s**: `MTHSPL` (**4,484,608**), `RXNORM` (**2,279,220**), `MMSL` (**297,968**), `VANDF` (**271,340**), `SNOMEDCT_US` (**87,720**), `NDDF` (**80,750**), `ATC` (**13,964**), `USP` (**3,136**), `CVX` (**914**).
- **Core `RXNORM` graph edges** (stored bidirectionally in symmetric pairs):
  - `SY` / `''` (576,644); `RB`/`RN` `inverse_isa` / `isa` (241,449 pairs); `RO` `has_ingredient` / `ingredient_of` (159,937 pairs); `RB`/`RN` `has_tradename` / `tradename_of` (119,526 pairs); `RO` `constitutes` / `consists_of` (117,759 pairs); `RO` `has_dose_form` / `dose_form_of` (96,647 pairs); `RO` `has_doseformgroup` / `doseformgroup_of` (36,924 pairs); `RB`/`RN` `has_form` / `form_of` (18,379 pairs); `RO` `has_ingredients` / `ingredients_of` (12,027 pairs); `RO` `has_part` / `part_of` (10,568 pairs); `RO` `has_boss` / `boss_of` (8,857 pairs); `has_precise_ingredient` (7,244 `RN/RB` + 5,190 `RO` pairs); `has_quantified_form` (6,965 pairs); `includes` (6,283 pairs); `contains` (3,480 pairs); `reformulated_to` (53 pairs).

### Attributes (`RXNSAT.RRF`)

- **Total rows**: **7,780,832** (`STYPE='AUI'`: **7,767,826**, `STYPE='SCUI'`: **13,006**; `SUPPRESS`: `N` **6,742,333**, `O` **835,534**, `Y` **202,965**; `CVF='4096'`: **3,391,518**). `LUI`, `SUI`, and `SATUI` are 100% blank; `ATUI` is blank on **7,560,402** rows.
- **Top `SAB`s**: `MTHSPL` (**4,162,292**), `MMX` (**974,065**), `RXNORM` (**825,460**), `VANDF` (**731,819**), `MMSL` (**585,339**), `NDDF` (**284,367**), `GS` (**181,407**), `DRUGBANK` (**13,006**), `USP` (**10,975**), `ATC` (**8,314**), `CVX` (**3,788**).
- **`NDC` coverage**: **2,043,249** `NDC` attribute rows covering **104,868** unique `RXCUI`s across `8` sources (`MTHSPL` 407,774; `MMX` 340,123; `VANDF` 338,138; `NDDF` 284,367; `RXNORM` 253,151; `MMSL` 237,239; `GS` 181,407; `CVX` 1,050).
- **Key `RXNORM` attributes**: `NDC` (253,151), `RXN_OBSOLETED` (93,437; years `2005`–`2026`, led by `2020` with 56,203), `RXN_AI` / `RXN_AM` / `RXN_BOSS_FROM` (71,490 each), `RXN_AVAILABLE_STRENGTH` (52,739), `RXTERM_FORM` (49,539), `RXN_STRENGTH` (28,511), `RXN_HUMAN_DRUG` (24,060, all `'US'`), `RXN_BOSS_STRENGTH_{NUM,DENOM}_{VALUE,UNIT}` (16,675 each), `RXN_BN_CARDINALITY` (11,976), `AMBIGUITY_FLAG` (8,781), `RXN_ACTIVATED` (7,760; `2005`–`2026`), `RXN_QUANTITY` (7,197), `RXN_IN_EXPRESSED_FLAG` (4,586), `RXN_VET_DRUG` (1,904, all `'US'`), `RXN_QUALITATIVE_DISTINCTION` (379).
- **External IDs in `RXNSAT`**: `SPL_SET_ID` (1,937,056), `DM_SPL_ID` (201,087), `FDA_UNII_CODE` (**10,206** unique `RXCUI`s), `ATC_LEVEL` (`1`: 14, `2`: 94, `3`: 271, `4`: 939, `5`: 5,678), `DRUGBANK` `SID` (2,649), and `VANDF` `VAC`/`VA_CLASS_NAME`/`VA_GENERIC_NAME` (~35,382–35,960).

### Semantic Types & History Tables

- **`RXNSTY.RRF`**: **493,109** rows covering all **416,249** `RXCUI`s in `RXNCONSO` (`CVF='4096'` on **95,207** rows). Top semantic types: `T200 Clinical Drug` (**251,663**), `T121 Pharmacologic Substance` (**75,893**), `T109 Organic Chemical` (**50,948**), `T074 Medical Device` (**30,432**), `T116 Amino Acid, Peptide, or Protein` (**17,516**), `T167 Substance` (**16,373**), `T129 Immunologic Factor` (**12,048**).
- **`RXNATOMARCHIVE.RRF`**: **373,622** archived `RXNORM` atoms (**372,727** unique `RXAUI`, **237,903** unique `RXCUI`, years `2005`–`2026`; `100%` have `MERGED_TO_RXCUI` populated, `308,462` self-same `RXCUI`, `IS_BRAND` 100% empty).
- **`RXNCUI.RRF`**: **30,272** concept lineage rows (`ver_start` `RXNORM_04AC_041117C`–`RXNORM_20AA_241211W`; `ver_end` `RXNORM_08AB_090302F`–`RXNORM_20AA_261102F`; `cardinality='1'` on **28,954** rows; `cui1 == cui2` on **7,940** rows).
- **`RXNCUICHANGES.RRF`**: **185** recent concept-merge rows across 10 `SAB`s (`DRUGBANK`: 52, `GS`: 31, `NDDF`: 28, `MTHSPL`: 23, `MMX`: 22, `VANDF`: 10, `MMSL`: 8, `SNOMEDCT_US`: 8, `RXNORM`: 2, `ATC`: 1).

---

## 4. `prescribe/` Subset vs. Full `rrf/` (`CVF='4096'`)

The `prescribe/rrf/` bundle restricts the data to `RXNORM`, `MTHSPL`, and `MTHCMSFRF` rows carrying `CVF='4096'` (**83,087** unique `RXCUI`s overall; **82,013** `RXNORM` `RXCUI`s; `0` proprietary-licensed `SRL > 0` sources):

- **`prescribe/rrf/RXNREL.RRF` (`2,600,682` rows: `MTHSPL` 1,985,038 + `RXNORM` 615,644)** is **100% line-identical** to the `CVF='4096'` rows of `rrf/RXNREL.RRF`.
- **`prescribe/rrf/RXNCONSO.RRF` (`248,232` rows: `RXNORM` 141,787 + `MTHSPL` 106,434 + `MTHCMSFRF` 11)** contains the exact same `248,232` `RXAUI` keys as `CVF='4096'` in `rrf/RXNCONSO.RRF`, **except** all **106,434** `MTHSPL` rows and **11** `MTHCMSFRF` rows populate `SAUI` (`= RXAUI`) and `SCUI` (`= RXCUI`) in `prescribe/`, whereas full `rrf/RXNCONSO.RRF` leaves `SAUI` and `SCUI` blank on those rows.
- **`prescribe/rrf/RXNSAT.RRF` (`3,391,518` rows: `MTHSPL` 2,919,358 + `RXNORM` 472,160)** matches `CVF='4096'` in `rrf/RXNSAT.RRF` except on **1,798** `AMBIGUITY_FLAG` rows for `MTHSPL` atoms, which have `SAB='RXNORM'` in full `rrf/` and `SAB='MTHSPL'` in `prescribe/rrf/`.

---

## 5. Caveats & Gotchas

1. **Non-RFC-4180 RRF parsing & trailing pipe**: RRF files are `|`-delimited with a trailing `|` on every line (producing an extra empty element if you split without `[:-1]`), and quotes (`"`) are literal text, not CSV delimiters. Always parse with `line.rstrip("\n").split("|")[:-1]`.
2. **NDC format heterogeneity across sources**: `NDC` values in `RXNSAT.RRF` are **not** normalized to a single format:
   - `RXNORM`, `NDDF`, `MMSL`, and most `VANDF` use **11-digit unhyphenated** NDCs (`59050026800`), except `VANDF` also emits **12-digit unhyphenated** strings (`000395021301`).
   - `MTHSPL` uses **12-char** hyphenated FDA labeler-product-package codes (`59050-268-00`), whereas `MMX`, `GS`, and `CVX` use **13-char** hyphenated 5-4-2 codes (`38779-0625-01`). Normalize to 11-digit HIPAA format before joining NDCs across `SAB`s.
3. **`RXNREL.RRF` sparse key columns & `ATUI` blanks in `RXNSAT.RRF`**:
   - In `RXNREL.RRF`, **5,829,610** `AUI`-level rows leave `RXCUI1`/`RXCUI2` blank, and **1,690,010** `CUI`-level rows leave `RXAUI1`/`RXAUI2` blank; joins must inspect `STYPE1`/`STYPE2` (`AUI` vs `CUI`).
   - In `RXNSAT.RRF`, `ATUI` is blank on **7,560,402 / 7,780,832** rows (97.2%), so `ATUI` cannot be used as a primary key. Also `scripts/oracle/RxNormDDL.sql` / `scripts/mysql/Table_scripts_mysql_rxn.sql` declare `RXNSAT.RXAUI` as `varchar(9)` while `prescribe/` declares `varchar(8)` (actual max length in `2026-12-07` data is `8`).
4. **Source licensing & `README` discrepancies**:
   - `MMSL` (`SRL=1`) and `MMX`, `NDDF`, `GS` (`SRL=3`), plus `SNOMEDCT_US` (`SRL=9`) carry UMLS source restriction levels (`SRL > 0`), whereas `RXNORM`, `MTHSPL`, `VANDF`, `DRUGBANK`, `ATC`, `CVX`, `USP`, `MTHCMSFRF`, and the entire `prescribe/` subset are `SRL=0`.
   - `Readme_Full_12072026.txt` omits `SNOMEDCT_US` and `MTHCMSFRF` from its top source-update summary (and retains `#NDFRT` commented out), and `Readme_Full_Prescribe_12072026.txt` lists its own size as `1037 bytes` in its internal manifest when its actual size is `3,075 bytes`.
5. **Language coverage**: All `1,216,010` rows in `RXNCONSO.RRF` have `LAT='ENG'` (**100% English**, matching SNOMED CT RF2, ICD-10-CM, and ICD-10-PCS in this workspace).
