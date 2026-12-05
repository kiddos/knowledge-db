# LOINC 2.83 Data Exploration Notes

- **Dataset root**: `LOINC/data/` (archive: `Loinc_2.83.zip`, 88.5 MiB)
- **Release version**: **LOINC 2.83** (governed by `LoincLicense_5.8.txt`, Regenstrief Institute, Inc.)
- **Inventory scale**: **77 files** (**54 CSVs**), **1.1 GiB** total on disk (including zip), **4,763,853** total CSV data rows
- **Python environment**: `.venv/` (Python 3.12.12, standard library only; helper scripts live in `LOINC/scripts/`)

---

## 1. Directory Layout & File Catalog

`LOINC/data/` contains the core LOINC tables, FHIR CodeSystem metadata (`loinc.xml`), release documentation, and 15 `AccessoryFiles/` subdirectories:

| Component | Path | Purpose | Key Size / Rows |
| --- | --- | --- | --- |
| Core Table (Full) | `LoincTable/Loinc.csv` | All 112,405 LOINC terms (40 columns) | 80.3 MiB / 112,405 rows |
| Core Table (Stable) | `LoincTableCore/LoincTableCore.csv` | Stable 15-column subset for long-term DB schemas | 25.4 MiB / 112,405 rows |
| Deprecation Maps | `LoincTable/MapTo.csv` | Replacement suggestions (`LOINC -> MAP_TO`) | 120.0 KiB / 4,667 rows |
| Third-Party Copyrights | `LoincTable/SourceOrganization.csv` | External copyright holders & terms of use | 35.9 KiB / 150 rows |
| FHIR CodeSystem | `loinc.xml` | Canonical HL7 FHIR `CodeSystem` (`http://loinc.org`) | 33.5 KiB |
| Part Definitions | `AccessoryFiles/PartFile/Part.csv` | `LP*` Part concepts across 38 PartTypes | 7.7 MiB / 74,937 rows |
| Primary Part Links | `AccessoryFiles/PartFile/LoincPartLink_Primary.csv` | Primary, DocumentOntology, Radiology part links | 113.2 MiB / 685,901 rows |
| Supplementary Links | `AccessoryFiles/PartFile/LoincPartLink_Supplementary.csv` | DetailedModel, Metadata, Search, Syntax/Semantic links | 235.2 MiB / 1,379,572 rows |
| External Part Mappings | `AccessoryFiles/PartFile/PartRelatedCodeMapping.csv` | `LP*` mappings to SNOMED CT, ChEBI, RadLex, NCBI, etc. | 9.3 MiB / 15,407 rows |
| Answer Lists | `AccessoryFiles/AnswerFile/AnswerList.csv` | `LL*` lists & `LA*` answer strings (with scores/maps) | 7.9 MiB / 34,249 rows |
| Term-Answer Links | `AccessoryFiles/AnswerFile/LoincAnswerListLink.csv` | `LOINC_NUM <-> LL*` (`NORMATIVE`/`EXAMPLE`/`PREFERRED`) | 3.8 MiB / 30,063 rows |
| Panels & Forms | `AccessoryFiles/PanelsAndForms/PanelsAndForms.csv` | Nested panel/form trees, cardinality, skip logic | 33.2 MiB / 98,519 rows |
| Component Hierarchy | `AccessoryFiles/ComponentHierarchyBySystem/ComponentHierarchyBySystem.csv` | Multi-axial `LP*` hierarchy tree down to LOINC leaves | 22.9 MiB / 187,744 rows |
| LOINC Groups (Beta) | `AccessoryFiles/GroupFile/*.csv` | `LG*` rollup value sets (`ParentGroup`, `Group`, `GroupLoincTerms`) | 62 parent / 8,466 groups / 45,833 links |
| Consumer Names (Alpha) | `AccessoryFiles/ConsumerName/ConsumerName.csv` | Consumer-friendly labels (lab + subset of clinical) | 3.2 MiB / 69,960 rows |
| Document Ontology | `AccessoryFiles/DocumentOntology/DocumentOntology.csv` (+ `.owl`) | 5-axis clinical document coding (`DOC.ONTOLOGY`) | 868.9 KiB / 13,880 rows |
| Radiology Playbook | `AccessoryFiles/LoincRsnaRadiologyPlaybook/LoincRsnaRadiologyPlaybook.csv` | LOINC/RSNA unified radiology model + RadLex `RID`/`RPID` | 7.2 MiB / 49,621 rows |
| Imaging Document Codes | `AccessoryFiles/ImagingDocuments/ImagingDocumentCodes.csv` | Active `SCALE_TYP='Doc'` imaging study codes | 363.5 KiB / 7,049 rows |
| IEEE Device Mapping | `AccessoryFiles/LoincIeeeMedicalDeviceCodeMappingTable/...csv` | LOINC to IEEE 11073-10101 (`IEEE_CF_CODE10`, `IEEE_REFID`) | 66.1 KiB / 647 rows |
| Universal Lab Orders | `AccessoryFiles/LoincUniversalLabOrdersValueSet/...csv` | Common ambulatory/public-health lab order value set | 109.5 KiB / 1,519 rows |
| Release Updates | `AccessoryFiles/Updates/Updates.csv` & `UpdatesAdditionalFields.csv` | `ADD` / `BEFORE` / `CHANGED` records for 2.83 | 4,048 / 11,604 rows |
| Change Snapshot | `AccessoryFiles/ChangeSnapshot/LoincChangeSnapshot.csv` & `Part...` | Property-level diffs effective in 2.83 | 11,894 / 250 rows |
| Name History | `AccessoryFiles/LoincNamesEffectiveDateHistory/...csv` | Effective version ranges for 5 name types since 2.68 | 54.5 MiB / 557,431 rows |
| Difference Report | `AccessoryFiles/Loinc_2.83_DifferenceReport.pdf` | Human-readable release diff summary | 289.6 KiB |
| Linguistic Variants | `AccessoryFiles/LinguisticVariants/*.csv` | Index (`LinguisticVariants.csv`) + 21 locale translations | ~276 MiB across 21 files |

### Exact Duplicate Files Detected (SHA-256)

Several accessory bundles re-ship identical copies of core files for standalone distribution:

- `AccessoryFiles/PanelsAndForms/Loinc.csv` == `LoincTable/Loinc.csv` (80.3 MiB)
- `AccessoryFiles/AnswerFile/AnswerList.csv` == `AccessoryFiles/PanelsAndForms/AnswerList.csv` (7.9 MiB)
- `AccessoryFiles/AnswerFile/LoincAnswerListLink.csv` == `AccessoryFiles/PanelsAndForms/LoincAnswerListLink.csv` (3.8 MiB)
- `LoincTable/MapTo.csv` == `LoincTableCore/MapTo.csv` (120.0 KiB)

---

## 2. Relational Data Model

```
Loinc.csv (LOINC_NUM)
  ├──< MapTo.csv (LOINC -> MAP_TO)
  ├──< ConsumerName.csv (LoincNumber)
  ├──< PanelsAndForms.csv (ParentLoinc -> Loinc; ParentId/ID are release-local)
  ├──< GroupLoincTerms.csv (LoincNumber -> GroupId [LG*]) ──> Group.csv ──> ParentGroup.csv
  ├──< ComponentHierarchyBySystem.csv (CODE = LOINC_NUM leaf or LP* branch, IMMEDIATE_PARENT, PATH_TO_ROOT)
  ├──< LoincAnswerListLink.csv (LoincNumber -> AnswerListId [LL*], ApplicableContext)
  │       └──> AnswerList.csv (LL*, AnswerStringId [LA*], ExtCodeId/ExtCodeSystem, Score)
  ├──< LoincPartLink_Primary.csv (LoincNumber -> PartNumber [LP*]; Primary / Radiology / DocumentOntology)
  ├──< LoincPartLink_Supplementary.csv (LoincNumber -> PartNumber [LP*]; DetailedModel / Metadata / Search / ...)
  │       └──> Part.csv (PartNumber [LP*], PartTypeName, PartName, PartDisplayName, Status)
  │               └──> PartRelatedCodeMapping.csv (PartNumber -> ExtCodeId, ExtCodeSystem, Equivalence)
  ├──< DocumentOntology.csv (LoincNumber -> LP* + PartSequenceOrder)
  └──< LoincRsnaRadiologyPlaybook.csv (LoincNumber -> LP* + PartSequenceOrder + RadLex RID/RPID)
```

---

## 3. Core LOINC Table (`LoincTable/Loinc.csv`) Findings

- **Total terms**: **112,405** (40 columns; `LoincTableCore.csv` keeps 15 core columns for the same 112,405 terms).
- **Status breakdown**:
  - `ACTIVE`: **99,737** (88.73%)
  - `TRIAL`: **5,436** (4.84%)
  - `DEPRECATED`: **5,008** (4.46%)
  - `DISCOURAGED`: **2,224** (1.98%)
- **ClassType breakdown** (per `loinc.xml`):
  - `1` (Laboratory): **69,651** (61.96%)
  - `2` (Clinical): **28,786** (25.61%)
  - `4` (Surveys): **12,807** (11.39%)
  - `3` (Claims attachments): **1,161** (1.03%)
- **Top `CLASS` values** (440 unique classes total):
  - `MICRO` (16,109), `CHEM` (10,872), `DRUG/TOX` (10,194), `RAD` (7,446), `ALLERGY` (6,169), `CHAL` (3,964), `DOC.ONTOLOGY` (3,829), `PHENX` (3,683), `SERO` (3,171), `LABORDERS.ONTOLOGY` (2,546), `HEM/BC` (2,465), `SURVEY.PROMIS` (2,465).
- **The 6 Defining Axes**:
  - `COMPONENT` (100% populated), `PROPERTY` (100%, 231 unique; top: `Find` 26,904, `PrThr` 18,810, `MCnc` 11,007, `ACnc` 7,230), `TIME_ASPCT` (100%; `Pt` accounts for 100,115 / 89.1%), `SYSTEM` (100%), `SCALE_TYP` (100%; `Qn` 44,574, `Ord` 30,606, `Doc` 12,569, `Nom` 8,941, `-` 7,537, `SemiQn` 4,277, `Nar` 1,952, `OrdQn` 1,521, `Set` 404, `Multi` 23, `*` 1), `METHOD_TYP` (54.73% populated; 61,519 terms).
- **Intended usage & panels**:
  - `ORDER_OBS`: `Both` (56,304), `Observation` (34,517), `<EMPTY>` (15,240), `Order` (5,466), `Subset` (878).
  - `PanelType`: `Panel` (3,905), `Organizer` (1,001), `Convenience group` (341); 107,158 non-panel terms.
- **Important column observations**:
  - `CONSUMER_NAME` in `Loinc.csv` is **0.0% populated (0/112,405)** — consumer names are distributed separately in `AccessoryFiles/ConsumerName/ConsumerName.csv` (**69,960** rows).
  - `DisplayName` is populated for **69,725** terms (62.03%); `SHORTNAME` for **98,768** (87.87%); `EXAMPLE_UCUM_UNITS` for **44,521** (39.61%); `EXTERNAL_COPYRIGHT_NOTICE` / `EXTERNAL_COPYRIGHT_LINK` for **7,355** terms (6.54%, referencing `SourceOrganization.csv` with 150 organizations).
  - **2.83 release activity**: **3,080** terms have `VersionFirstReleased == "2.83"` and **7,175** have `VersionLastChanged == "2.83"`.
- **Deprecation mappings (`MapTo.csv`)**:
  - 4,667 mapping rows total. Of the **5,008** `DEPRECATED` terms, **3,560** have at least one `MapTo` target; **693** non-deprecated terms (e.g., `DISCOURAGED`) also carry `MapTo` entries.

---

## 4. Parts, Mappings, Hierarchy, Panels & Answers

### Parts & External Terminology Mappings (`AccessoryFiles/PartFile/`)

- `Part.csv`: **74,937** `LP*` parts (**73,927** `ACTIVE`, **1,010** `DEPRECATED`) across **38** `PartTypeName` categories (led by `COMPONENT` 64,004, `SYSTEM` 2,990, `METHOD` 2,613, `CHALLENGE` 1,616, `GENE` 610, `DIVISORS` 502, `CLASS` 476).
- `LoincPartLink_Primary.csv`: **685,901** rows covering all **112,405** terms (`Primary` 623,544; `Radiology` 48,477; `DocumentOntology` 13,880).
- `LoincPartLink_Supplementary.csv`: **1,379,572** rows across all **112,405** terms (`DetailedModel` 564,412; `Metadata` 347,269; `Search` 319,784; `SyntaxEnhancement` 146,329; `SemanticEnhancement` 1,778).
- `PartRelatedCodeMapping.csv`: **15,407** mappings covering **10,812** unique `LP*` parts across 11 external code systems:
  - **SNOMED CT** (`http://snomed.info/sct`): **6,662** mappings (`ContentOrigin`: 4,945 `Both`, 1,713 `LN`) — directly joinable with `SNOMED-CT/data/`!
  - **ChEBI**: 2,339 | **RadLex**: 1,115 | **NCBI Gene**: 1,074 | **HGNC**: 1,074 | **RxNorm**: 992 | **NCBI Taxonomy**: 923 | **FDA SRS**: 728 | **PubChem**: 411 | **ClinVar**: 87 | **LOINC**: 2.
  - Equivalence distribution: `equivalent` (14,366), `narrower` (810), `relatedto` (200), `wider` (31).

### Answer Lists & Panels

- `AnswerList.csv`: **34,249** rows covering **5,009** unique `LL*` lists and **22,361** unique `LA*` answer strings (**2,762** rows include survey `Score` values; **68** rows point to externally defined lists; **2,428** answer strings map to SNOMED CT).
- `LoincAnswerListLink.csv`: **30,063** links across **24,662** LOINC terms (`NORMATIVE` 16,758; `EXAMPLE` 12,383; `PREFERRED` 922), including **5,746** panel-context-specific (`ApplicableContext`) overrides.
- `PanelsAndForms.csv`: **98,519** rows representing **2,791** root panels (`ParentId == ID`), **5,213** unique parent LOINC codes, and **37,783** unique child LOINC codes.

### Component Hierarchy (`ComponentHierarchyBySystem.csv`)

- **187,744** rows total: **74,742** `LP*` branch nodes + **113,002** leaf LOINC nodes, rooted at `LP432695-7 ({component})`, max depth **14**.
- Covers **100% of all 112,405 LOINC terms** (0 missing); **574** terms appear in multiple hierarchy branches.

### LOINC Groups, Document Ontology, Radiology & Name History

- **Groups (`GroupFile/`)**: **62** `ParentGroup` entries (all `ACTIVE`), **8,466** `Group` entries (7,900 `Active`, 555 `Inactive`, 11 `Deprecated`; 1,781 with an `Archetype` LOINC), and **45,833** `GroupLoincTerms` links covering **33,130** unique LOINC terms across 17 categories (top: `Radiology` 10,698, `Document groups` 10,632, `Flowsheet - laboratory` 10,326, `Reportable microbiology` 5,217).
- **Document Ontology**: **13,880** rows across **3,730** unique `DOC.ONTOLOGY` terms (5 axes: `Document.Setting`, `Document.Kind`, `Document.SubjectMatterDomain`, `Document.TypeOfService`, `Document.Role`), plus `DocumentOntology.owl`.
- **RSNA Radiology Playbook**: **49,621** rows across **7,016** unique radiology terms, referencing **1,050** RadLex `RID`s and **1,004** RadLex Playbook `RPID`s.
- **Change Snapshot & Updates (2.83)**: `Updates.csv` has **3,080** `ADD` + **484** `BEFORE`/`CHANGED` pairs; `UpdatesAdditionalFields.csv` has **3,080** `ADD` + **4,262** `BEFORE`/`CHANGED` pairs; `LoincChangeSnapshot.csv` logs **11,894** property edits (6,388 `LONG_COMMON_NAME`, 3,611 `SHORTNAME`, 661 `STATUS`, etc.); `PartChangeSnapshot.csv` logs **250** `STATUS` changes.
- **Names History (`LoincNamesEffectiveDateHistory.csv`)**: **557,431** rows from 2.68 forward (`LONG_COMMON_NAME` 129,228; `FullySpecifiedName` 123,550; `CONSUMER_NAME` 114,857; `SHORTNAME` 111,716; `DisplayName` 78,080).

### Linguistic Variants (`AccessoryFiles/LinguisticVariants/`)

**21** language/country variants (not all columns are populated in every variant — many only translate the 6 axes + `CLASS` + `RELATEDNAMES2`):

| Variant Code | Language | Rows | `LONG_COMMON_NAME` | `LinguisticVariantDisplayName` | `ConsumerName` |
| --- | --- | ---: | ---: | ---: | ---: |
| `itIT16` | Italian (ITALY) | 97,239 | 0 | 0 | 0 |
| `zhCN5` | Chinese (CHINA) | 96,518 | 0 | 0 | 0 |
| `elGR17` | Greek (GREECE) | 92,704 | 0 | 0 | 0 |
| `esMX28` | Spanish (MEXICO) | 83,231 | 83,231 | 0 | 0 |
| `esES12` | Spanish (SPAIN) | 67,120 | 0 | 0 | 0 |
| `frFR18` | French (FRANCE) | 66,000 | 58,354 | 0 | 0 |
| `nlNL22` | Dutch (NETHERLANDS) | 63,757 | 62,725 | 11,434 | 11,434 |
| `csCZ33` | Czech (CZECHIA) | 63,003 | 63,003 | 11 | 0 |
| `ptBR11` | Portuguese (BRAZIL) | 58,468 | 0 | 0 | 0 |
| `ruRU20` | Russian (RUSSIAN FEDERATION) | 57,725 | 0 | 0 | 0 |
| `frCA8` | French (CANADA) | 51,084 | 0 | 0 | 0 |
| `trTR19` | Turkish (TURKEY) | 50,848 | 0 | 0 | 0 |
| `plPL29` | Polish (POLAND) | 45,522 | 0 | 0 | 0 |
| `frBE23` | French (BELGIUM) | 43,821 | 0 | 0 | 0 |
| `esAR7` | Spanish (ARGENTINA) | 38,293 | 0 | 0 | 0 |
| `etEE10` | Estonian (ESTONIA) | 29,886 | 0 | 0 | 0 |
| `koKR13` | Korean (KOREA, REPUBLIC OF) | 26,893 | 0 | 0 | 0 |
| `deDE15` | German (GERMANY) | 18,716 | 18,716 | 0 | 0 |
| `deAT24` | German (AUSTRIA) | 7,301 | 0 | 7,026 | 0 |
| `ukUA30` | Ukrainian (UKRAINE) | 3,159 | 3,159 | 3,140 | 0 |
| `arJO32` | Arabic (JORDAN) | 1,274 | 941 | 1,273 | 0 |

---

## 5. Caveats & Gotchas

1. **`PartChangeSnapshot.csv` header casing mismatch**: `ChangeSnapshotReadMe.txt` documents column `Property`, and `LoincChangeSnapshot.csv` uses `Property`, but `PartChangeSnapshot.csv` actually uses uppercase `PROPERTY`.
2. **Temporary IDs in `PanelsAndForms.csv`**: `ParentId` and `ID` are internal database IDs that change between releases; always join across releases using `ParentLoinc` / `Loinc` (`LOINC_NUM`), and note that a `ParentLoinc` panel can appear in multiple form instances.
3. **`UpdatesAdditionalFields.csv` known issue**: Per `UpdatesReadMe.txt`, terms with updates only in `RELATEDNAMES2` are included in `UpdatesAdditionalFields.csv` without updating `VersionLastChanged` or `CHNG_TYPE`.
4. **Spreadsheet row limit**: `LoincPartLink_Supplementary.csv` (1,379,572 rows, 235.2 MiB) exceeds Excel's 1,048,576-row limit — process via Python/SQLite rather than spreadsheets.
5. **Maturity labels**: `GroupFile` is marked **Beta** (must be clinically validated before care/research use); `ConsumerName` and translated `ConsumerName` columns, plus `DocumentOntology.owl`, are marked **Alpha**.
6. **External copyright filtering**: 7,355 LOINC terms carry third-party copyright notices (`EXTERNAL_COPYRIGHT_NOTICE` / `SourceOrganization.csv`); `loinc.xml` defines a `copyright` filter (`LOINC` vs `3rdParty`) for downstream distribution.

---

## 6. Helper Scripts (`LOINC/scripts/`)

All scripts use Python 3.12 standard library only and run directly with `.venv/bin/python`:

- [`inspect_catalog.py`](file:///storage/knowledge-db/LOINC/scripts/inspect_catalog.py): File inventory, sizes, CSV column/row counts, and SHA-256 duplicate detection (`--format markdown|json`, `--no-hash`).
- [`profile_loinc.py`](file:///storage/knowledge-db/LOINC/scripts/profile_loinc.py): Full statistical profiler across core, parts, mappings, answers, panels, groups, hierarchy, updates, and linguistic variants (`--out path.json`).
- [`lookup_loinc.py`](file:///storage/knowledge-db/LOINC/scripts/lookup_loinc.py): Search and inspect individual LOINC codes across all tables + translations:
  ```bash
  .venv/bin/python LOINC/scripts/lookup_loinc.py --search "hemoglobin a1c" --status ACTIVE --limit 10
  .venv/bin/python LOINC/scripts/lookup_loinc.py --code 8480-6 --lang zhCN5
  ```
- [`build_sqlite.py`](file:///storage/knowledge-db/LOINC/scripts/build_sqlite.py): Loads and indexes 18 core/accessory tables into SQLite for fast SQL joins (optional `--include-supplementary` and `--lang zhCN5`):
  ```bash
  .venv/bin/python LOINC/scripts/build_sqlite.py --out LOINC/loinc_2.83.sqlite --lang zhCN5
  ```
