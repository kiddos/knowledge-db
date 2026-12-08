# SNOMED CT International Edition (2023-01-31 & 2026-12-01) Data Exploration Notes

- **Dataset root**: `SNOMED-CT/data/` (**7.9 GiB** total across both releases and archives)
  - **Latest release**: **SNOMED CT International Edition RF2 PRODUCTION `20261201`** (`previousPublishedPackage`: `20261101`; archive `SnomedCT_InternationalRF2_PRODUCTION_20261201T120000Z.zip`, **563.3 MiB**; **48** extracted files / **46 RF2 `.txt` tables**: 23 `Snapshot` + 23 `Full`, **3.6 GiB** extracted / **4.2 GiB** with zip; **12,629,498** `Snapshot` data rows, **19,901,472** `Full` data rows)
  - **Baseline release (currently built in `SNOMED-CT/db/`)**: **SNOMED CT International Edition RF2 PRODUCTION `20230131`** (`previousPublishedPackage`: `20221231`; archive `SnomedCT_InternationalRF2_PRODUCTION_20230131T120000Z.zip`, **504.8 MiB**; **44** extracted files / **42 RF2 `.txt` tables**: 21 `Snapshot` + 21 `Full`, **3.3 GiB** extracted / **3.7 GiB** with zip; **11,535,191** `Snapshot` data rows, **17,900,635** `Full` data rows)
- **License**: Governed by the SNOMED CT Affiliate License (`release_package_information.json` in `20261201` retains literal `{readmeEndDate}` template placeholders in `licenceStatement`, whereas `Readme_en_20261201.txt` renders `2002-2026`).
- **Python environment**: `.venv/` (Python 3.12.12, standard library only; helper scripts live in `SNOMED-CT/scripts/`).

---

## 1. Directory Layout & File Catalog (`20261201` vs. `20230131`)

Both `SnomedCT_InternationalRF2_PRODUCTION_20261201T120000Z/` and `SnomedCT_InternationalRF2_PRODUCTION_20230131T120000Z/` ship two RF2 release views (`Snapshot/` and `Full/`), a `Readme_en_<DATE>.txt`, and `release_package_information.json` (no `Delta/` directory).

`20261201` adds **two new Metadata RF2 refsets** (`ComponentAnnotationStringValue` and `MemberAnnotationStringValue`, 4 files across `Snapshot/` and `Full/`), removes none, and reorders the header columns of `sct2_Identifier`:

| Component | Path (under `Snapshot/`, mirrored in `Full/`) | 20261201 Size / Snapshot Rows | 20230131 Snapshot Rows | Snapshot Delta | 20261201 Full Rows |
| --- | --- | ---: | ---: | ---: | ---: |
| Concepts | `Terminology/sct2_Concept_Snapshot_INT_<DATE>.txt` | 31.1 MiB / 541,388 | 500,356 | +41,032 (+8.2%) | 729,530 |
| Descriptions | `Terminology/sct2_Description_Snapshot-en_INT_<DATE>.txt` | 223.2 MiB / 1,743,519 | 1,586,355 | +157,164 (+9.9%) | 2,971,634 |
| Text Definitions | `Terminology/sct2_TextDefinition_Snapshot-en_INT_<DATE>.txt` | 8.1 MiB / 19,421 | 10,160 | +9,261 (+91.2%) | 25,636 |
| Inferred Relationships | `Terminology/sct2_Relationship_Snapshot_INT_<DATE>.txt` | 387.3 MiB / 3,631,740 | 3,284,409 | +347,331 (+10.6%) | 6,807,694 |
| Stated Relationships | `Terminology/sct2_StatedRelationship_Snapshot_INT_<DATE>.txt` | 109.1 MiB / 1,024,719 | 1,024,719 | 0 (frozen) | 2,063,781 |
| Concrete Values | `Terminology/sct2_RelationshipConcreteValues_Snapshot_INT_<DATE>.txt` | 3.9 MiB / 37,853 | 34,696 | +3,157 (+9.1%) | 39,048 |
| OWL Expressions | `Terminology/sct2_sRefset_OWLExpressionSnapshot_INT_<DATE>.txt` | 100.8 MiB / 423,763 | 382,001 | +41,762 (+10.9%) | 618,462 |
| Identifiers | `Terminology/sct2_Identifier_Snapshot_INT_<DATE>.txt` | 92 B / 0 | 0 | 0 (reordered cols) | 0 |
| Language Refset | `Refset/Language/der2_cRefset_LanguageSnapshot-en_INT_<DATE>.txt` | 379.3 MiB / 3,413,013 | 3,098,436 | +314,577 (+10.2%) | 4,089,174 |
| Simple Refset | `Refset/Content/der2_Refset_SimpleSnapshot_INT_<DATE>.txt` | 1.9 MiB / 22,612 | 21,111 | +1,501 (+7.1%) | 24,201 |
| AttributeValue Refset | `Refset/Content/der2_cRefset_AttributeValueSnapshot_INT_<DATE>.txt` | 81.6 MiB / 746,602 | 675,348 | +71,254 (+10.6%) | 1,362,934 |
| Association Refset | `Refset/Content/der2_cRefset_AssociationSnapshot_INT_<DATE>.txt` | 23.1 MiB / 228,637 | 196,374 | +32,263 (+16.4%) | 282,416 |
| Simple Map | `Refset/Map/der2_sRefset_SimpleMapSnapshot_INT_<DATE>.txt` | 55.7 MiB / 568,648 | 527,406 | +41,242 (+7.8%) | 572,384 |
| Extended Map | `Refset/Map/der2_iisssccRefset_ExtendedMapSnapshot_INT_<DATE>.txt` | 35.0 MiB / 220,443 | 193,275 | +27,168 (+14.1%) | 305,805 |
| Refset Descriptor | `Refset/Metadata/der2_cciRefset_RefsetDescriptorSnapshot_INT_<DATE>.txt` | 28.6 KiB / 219 | 198 | +21 (+10.6%) | 234 |
| MRCM Domain | `Refset/Metadata/der2_sssssssRefset_MRCMDomainSnapshot_INT_<DATE>.txt` | 109.2 KiB / 23 | 21 | +2 (+9.5%) | 143 |
| MRCM Attribute Domain | `Refset/Metadata/der2_cissccRefset_MRCMAttributeDomainSnapshot_INT_<DATE>.txt` | 23.0 KiB / 180 | 168 | +12 (+7.1%) | 251 |
| MRCM Attribute Range | `Refset/Metadata/der2_ssccRefset_MRCMAttributeRangeSnapshot_INT_<DATE>.txt` | 58.4 KiB / 158 | 149 | +9 (+6.0%) | 292 |
| MRCM Module Scope | `Refset/Metadata/der2_cRefset_MRCMModuleScopeSnapshot_INT_<DATE>.txt` | 403 B / 3 | 3 | 0 (unchanged) | 3 |
| Description Type | `Refset/Metadata/der2_ciRefset_DescriptionTypeSnapshot_INT_<DATE>.txt` | 491 B / 3 | 3 | 0 (length cap raised) | 6 |
| Module Dependency | `Refset/Metadata/der2_ssRefset_ModuleDependencySnapshot_INT_<DATE>.txt` | 459 B / 3 | 3 | 0 (dates bumped) | 263 |
| **Component Annotation (NEW)** | `Refset/Metadata/der2_scsRefset_ComponentAnnotationStringValueSnapshot_INT_20261201.txt` | **921.1 KiB / 6,551** | — | **New table** | **7,581** |
| **Member Annotation (NEW)** | `Refset/Metadata/der2_sscsRefset_MemberAnnotationStringValueSnapshot_INT_20261201.txt` | **117 B / 0** | — | **New table (empty)** | **0** |

### Exact Duplicate Files Detected (SHA-256)

Within `20261201`, three trivial metadata/empty tables are byte-identical between `Full/` and `Snapshot/`:

- `Full/Refset/Metadata/der2_cRefset_MRCMModuleScopeFull_INT_20261201.txt` == `Snapshot/Refset/Metadata/der2_cRefset_MRCMModuleScopeSnapshot_INT_20261201.txt` (403 B, 3 rows)
- `Full/Refset/Metadata/der2_sscsRefset_MemberAnnotationStringValueFull_INT_20261201.txt` == `Snapshot/Refset/Metadata/der2_sscsRefset_MemberAnnotationStringValueSnapshot_INT_20261201.txt` (117 B, 0 data rows)
- `Full/Terminology/sct2_Identifier_Full_INT_20261201.txt` == `Snapshot/Terminology/sct2_Identifier_Snapshot_INT_20261201.txt` (92 B, 0 data rows)

Across the two releases (`20230131` == `20261201`), four files are byte-identical:
- Both `Snapshot` and `Full` `sct2_StatedRelationship` tables (`109.1 MiB` / `219.7 MiB`, completely frozen since stated relationships were superseded by OWL).
- Both `Snapshot` and `Full` `der2_cRefset_MRCMModuleScope` tables (`403 B`).

---

## 2. Release Comparison Summary (`2023-01-31` → `2026-12-01`)

Nearly 4 years (46 monthly/transitional releases) separate `20230131` and `20261201`, introducing several structural, editorial, and modeling shifts:

1. **Release Cadence Shift (56 → 102 release dates)**:
   - `20230131` spanned **56** distinct `effectiveTime` release dates (`20020131`–`20230131`, biannual through `20210731`, then end-of-month monthly through `20230131`).
   - `20261201` spans **102** distinct `effectiveTime` dates (`20020131`–`20261201`): end-of-month releases continued through `20230731`, skipped August 2023, and switched to **1st-of-month monthly releases** starting `20230901` through `20261201`.
2. **Component Lifecycle & Modeling Maturation (`20230131` → `20261201`)**:
   - **+41,032 new concepts** minted (`40,868` active and `164` already inactive by `20261201`); **0** concepts removed (RF2 permanence).
   - Among the `500,356` existing concepts from `20230131`: `11,048` active concepts were retired (`1 -> 0`), `159` inactive concepts were reactivated (`0 -> 1`), `348,062` stayed active (`1 -> 1`), `141,087` stayed inactive (`0 -> 0`), and `18,758` had at least one column updated.
   - **Substantial OWL modeling progress**: `Sufficiently defined` active concepts rose from **132,588 (36.92%)** to **159,977 (41.12%)** (+20.66%), with `7,099` continuing active concepts upgraded from `Primitive` to `Sufficiently defined` (and `314` reverted).
3. **Mass Inactivation of `Concept non-current` Description Indicators**:
   - In `20230131`, descriptions on retired concepts were flagged by **375,038** active `Concept non-current` (`900000000000495008`) rows in `Description inactivation indicator` (`900000000000490003`).
   - In `20261201`, SNOMED International has **inactivated all `Concept non-current` rows** (`0` active vs `451,562` inactive, with `30,730` inactivated on `20250101` and `378,517` on `20260101`). As a result, active rows in `AttributeValueSnapshot` dropped from `605,658` to `274,302` while inactive rows surged from `69,690` to `472,300`. Descriptions on inactive concepts (`379,316` rows) **still** retain `description.active = 1`.
4. **New String Annotation Refsets & OWL Annotation Axioms**:
   - Added `ComponentAnnotationStringValue` (`1292992004`, 9 columns, **6,513** active rows, 100% `Attribution` `1295448001` in `en` citing Orphanet, AJCC, HGNC, ERS/ATS, etc.) and `MemberAnnotationStringValue` (`1292995002`, 10 columns, empty `0` rows).
   - Added **2** `SubAnnotationPropertyOf` axioms in `OWLExpressionSnapshot` linking `1295448001` (`Attribution`) and `1295449009` (`Additional relationship attribute`) under `1295447006` (`Annotation attribute`).
   - `RefsetDescriptor` expanded to describe **7** additional refsets (`1292992004`, `1292995002`, `609430003`, `733613001`, `733614007`, `900000000000513000`, `900000000000529008`).
5. **Description Length Cap Raised (`255` → `4,096`)**:
   - Effective `20260701`, `DescriptionTypeSnapshot` raised `descriptionLength` for both `FSN` (`900000000000003001`) and `Synonym` (`900000000000013009`) from **255** to **4,096** characters (matching `TextDefinition`). In `20261201`, **3** active descriptions already exceed 255 characters (max length **264** vs **255** in `20230131`).
6. **Schema & Content Highlights**:
   - `sct2_Identifier` header reordered from `identifierSchemeId, alternateIdentifier, effectiveTime, active, moduleId, referencedComponentId` (`20230131`) to `alternateIdentifier, effectiveTime, active, moduleId, identifierSchemeId, referencedComponentId` (`20261201`); still 0 rows.
   - `TextDefinition` almost doubled (`10,160` → `19,421` Snapshot rows; `9,657` → `13,268` active rows across `7,920` → `8,845` concepts).
   - `Special concept` (`370115009`) subtree shrank from **637** to **2** active concepts after retiring **635** `navigational concept` (`363743006` descendants); `Social context` shrank from **4,418** to **4,179** after retiring **239** `ethnic group` concepts (`240` → `1`); `life style` (`21` → `0`) was retired; `calculation` (`0` → `12`) was introduced; and `cell structure` surged **517** → **2,895** (mostly HGNC gene concepts).
   - Relationship types grew from **100** to **107** active `typeId`s: `Surgical approach` (`424876005`, 1,038 rows in 2023) was superseded by `Procedure approach` (`116688005`, 2,719 rows), and 7 other attributes gained active inferred triples (`Has deficiency of`, `Has associated gene`, `Has additive`, `Is receptacle for`, `Has dose form after transformation`, `Towards`, `Regional part of`). In `ConcreteValues`, `Count of base and modification pair` (`1142141006`, 21 rows in 2023) was inactivated (`0` active), leaving **6** active concrete value attributes.

---

## 3. Relational Data Model

```
sct2_Concept_Snapshot (id [SCTID], active, moduleId, definitionStatusId)
  ├──< sct2_Description_Snapshot-en (conceptId -> id; id [DescID], typeId [FSN|Synonym], term)
  │       ├──< der2_cRefset_LanguageSnapshot-en (referencedComponentId -> DescID; refsetId [en-US|en-GB], acceptabilityId)
  │       └──< der2_cRefset_AttributeValueSnapshot (referencedComponentId -> DescID; valueId [inactivation reason])
  ├──< sct2_TextDefinition_Snapshot-en (conceptId -> id; id [TextDefID], term)
  │       └──< der2_cRefset_LanguageSnapshot-en (referencedComponentId -> TextDefID)
  ├──< sct2_Relationship_Snapshot (sourceId -> id, destinationId -> id, typeId -> id, relationshipGroup)
  ├──< sct2_RelationshipConcreteValues_Snapshot (sourceId -> id, typeId -> id, value [#numeric], relationshipGroup)
  ├──< sct2_sRefset_OWLExpressionSnapshot (referencedComponentId -> id; owlExpression)
  ├──< der2_Refset_SimpleSnapshot (referencedComponentId -> id; refsetId)
  ├──< der2_cRefset_AttributeValueSnapshot (referencedComponentId -> id; valueId [Concept inactivation reason])
  ├──< der2_cRefset_AssociationSnapshot (referencedComponentId -> id, targetComponentId -> id; refsetId)
  ├──< der2_sRefset_SimpleMapSnapshot (referencedComponentId -> id; mapTarget [CTV3 / ICD-O])
  ├──< der2_iisssccRefset_ExtendedMapSnapshot (referencedComponentId -> id; mapGroup, mapPriority, mapRule, mapTarget [ICD-10])
  ├──< der2_scsRefset_ComponentAnnotationStringValueSnapshot (referencedComponentId -> component ID; typeId, value)
  └──< der2_sscsRefset_MemberAnnotationStringValueSnapshot (referencedComponentId -> component ID, referencedMemberId -> refset member UUID; typeId, value)
```

- **Snapshot vs. Full**: `Full/` is append-only across **102** release dates in `20261201` (`20020131` through `20261201`, vs. **56** in `20230131`); `Snapshot/` retains only the single most recent `effectiveTime` state per component `id`. Note that `Snapshot/` still contains **inactive** (`active = 0`) rows representing retired components in their final state.

---

## 4. Core Terminology Findings (`20261201` `Snapshot/`, with `20230131` deltas)

### Concepts (`sct2_Concept_Snapshot`)

- **Total concepts**: **541,388** (`+41,032` vs. 500,356)
  - **Active** (`active = 1`): **389,089** (71.87%; `+29,979` vs. 359,110)
  - **Inactive** (`active = 0`): **152,299** (28.13%; `+11,053` vs. 141,246)
- **Definition status (active concepts)**:
  - `Primitive` (`900000000000074008`): **229,112** (58.88% of active, vs. 226,522 / 63.08% in `20230131`; **381,411** including all 152,299 inactive concepts)
  - `Sufficiently defined` (`900000000000073002`): **159,977** (41.12% of active, vs. 132,588 / 36.92% in `20230131`)
- **Active concept modules**:
  - `900000000000207008` (`SNOMED CT core module`): **387,164** (99.51%)
  - `900000000000012004` (`SNOMED CT model component module`): **1,925** (0.49%)
  - *(Module `449080006` `SNOMED CT to ICD-10 rule-based mapping module` owns rows in `ExtendedMap` and `ModuleDependency`, not concepts in `sct2_Concept`.)*
- **Effective dates**: **102** distinct `effectiveTime` values from `20020131` (193,311 rows in Snapshot; 326,016 rows in Full) to `20261201`.

### Descriptions, Text Definitions & Language Refsets

- **Descriptions (`sct2_Description_Snapshot-en`)**: **1,743,519** rows (**1,431,501** active, **312,018** inactive; vs. 1,586,355 / 1,300,452 / 285,903 in `20230131`), 100% `languageCode = "en"`.
  - Active types: **541,388** `FSN` (`900000000000003001`) and **890,113** `Synonym` (`900000000000013009`).
  - **100% of active concepts** (389,089 / 389,089) have at least one active FSN and active Synonym.
  - **Case significance (active)**: `ci` (`900000000000448009`, **1,018,929** / 71.18%), `CS` (`900000000000017005`, **213,040** / 14.88%), `cI` (`900000000000020002`, **199,532** / 13.94%).
- **Text Definitions (`sct2_TextDefinition_Snapshot-en`)**: **19,421** rows (**13,268** active across **8,845** distinct concepts; **6,153** inactive — up from 10,160 / 9,657 / 7,920 in `20230131`).
- **Language Refset (`der2_cRefset_LanguageSnapshot-en`)**: **3,413,013** rows (**2,780,405** active, **632,608** inactive; vs. 3,098,436 / 2,525,411 / 573,025 in `20230131`).
  - `en-US` (`900000000000509007`): **1,091,621** Preferred + **297,879** Acceptable.
  - `en-GB` (`900000000000508004`): **1,091,616** Preferred + **299,289** Acceptable.
  - **100% of active concepts** (389,089) have both an `en-US` and `en-GB` Preferred Synonym and Preferred FSN.
- **Top Semantic Tags** (58 unique tags in both releases, extracted from active FSNs of active concepts; `calculation` [12] added, `life style` [21] removed):
  - `disorder` (93,000; +10,241), `procedure` (59,940; +3,966), `finding` (36,964; +1,424), `body structure` (36,909; +2,168), `organism` (35,041; +2,209), `substance` (29,368; +2,228), `physical object` (14,164; +404), `qualifier value` (11,385; +1,665), `observable entity` (11,224; +959), `medicinal product` (8,999; +586), `clinical drug` (8,389; +540), `medicinal product form` (7,781; +723), `morphologic abnormality` (5,274; +354), `situation` (5,199; +312), `occupation` (3,498; +16), `event` (3,316; +94), `regime/therapy` (3,109; +17), `cell structure` (2,895; +2,378).

---

## 5. Hierarchy, Relationships, OWL & Refsets (`20261201`)

### Inferred Hierarchy (`sct2_Relationship_Snapshot`)

- **Total rows**: **3,631,740** (**1,385,998** active, **2,245,742** inactive; vs. 3,284,409 / 1,219,567 / 2,064,842 in `20230131`).
- **Characteristics**: 100% of active rows have `characteristicTypeId = 900000000000011006` (Inferred) and `modifierId = 900000000000451002` (Existential / Some).
- **Grouping**: **715,883** ungrouped (`relationshipGroup = 0`) and **670,115** grouped (`relationshipGroup > 0`, max group = **23**).
- **Unique active `typeId`s**: **107** (up from 100: +8 added, −1 removed `424876005` `Surgical approach`)
  - `116680003` `Is a` (**650,782**), `363698007` `Finding site` (**111,162**), `116676008` `Associated morphology` (**83,066**), `260686004` `Method` (**75,466**), `405813007` `Procedure site - Direct` (**45,003**), `363714003` `Interprets` (**41,711**), `370135005` `Pathological process` (**29,444**), `272741003` `Laterality` (**26,050**), `246454002` `Occurrence` (**24,271**), `127489000` `Has active ingredient` (**22,531**).
- **Top-Level Hierarchy**: Rooted at `138875005` (`SNOMED CT Concept (SNOMED RT+CTV3)`) with **19** top-level branches and **0** orphan active concepts (`20230131` counts in parentheses):
  - `Clinical finding` (129,964 vs. 118,299), `Procedure` (63,049 vs. 59,066), `Body structure` (46,145 vs. 40,887), `Organism` (35,041 vs. 32,832), `Substance` (29,368 vs. 27,140), `Pharmaceutical / biologic product` (26,757 vs. 25,087), `Physical object` (14,180 vs. 13,775), `Qualifier value` (12,634 vs. 10,866), `Observable entity` (11,224 vs. 10,265), `Situation with explicit context` (5,199 vs. 4,887), `Social context` (4,179 vs. 4,418), `Event` (3,316 vs. 3,222), `SNOMED CT Model Component` (1,925 vs. 1,866), `Environment or geographical location` (1,877 vs. 1,858), `Specimen` (1,855 vs. 1,769), `Staging and scales` (1,694 vs. 1,568), `Record artifact` (523 vs. 511), `Physical force` (173 vs. 172), `Special concept` (2 vs. 637).

### Stated OWL Axioms & Concrete Values

- **Stated Relationships (`sct2_StatedRelationship_Snapshot`)**: **1,024,719** rows, **0 active** (100% inactivated; byte-identical to `20230131`). Stated definitions live in OWL.
- **OWL Expressions (`sct2_sRefset_OWLExpressionSnapshot`)**: **423,763** rows (**389,792** active across **389,088** distinct components; **33,971** inactive; vs. 382,001 / 360,650 / 359,109 in `20230131`):
  - `733073007` `OWL axiom reference set`: **389,785** active (`SubClassOf` **229,652**, `EquivalentClasses` **159,977**, `SubObjectPropertyOf` **138**, `SubDataPropertyOf` **10**, `TransitiveObjectProperty` **4**, `ReflexiveObjectProperty` **2**, `SubAnnotationPropertyOf` **2** [new]).
  - `762103008` `OWL ontology reference set`: **7** active (`Prefix` **6**, `Ontology` **1**).
- **Concrete Values (`sct2_RelationshipConcreteValues_Snapshot`)**: **37,853** rows (**36,658** active, **1,195** inactive; vs. 34,696 / 33,944 / 752 in `20230131`), 100% numeric (`#`-prefixed) across **6** active attributes (max group = **5** vs. **4** in `20230131`; `Count of base and modification pair` `1142141006` had all 21 rows inactivated):
  - `Count of base of active ingredient` (16,733), `Has presentation strength numerator/denominator value` (6,741 each), `Has concentration strength numerator/denominator value` (3,183 each), `Count of active ingredient` (77).

### Content, Map & Annotation Refsets

- **Simple Refset**: **21,441** active rows (vs. 20,595) — `723264001` `Lateralizable body structure reference set`.
- **AttributeValue Refset** (**274,302** active, **472,300** inactive; vs. 605,658 active / 69,690 inactive in `20230131`): `Concept inactivation indicator` (**146,342** active) and `Description inactivation indicator` (**127,960** active). Top active `valueId`s: `Nonconformance to editorial policy` (122,426), `Duplicate` (39,054), `Ambiguous` (31,196), `Component moved elsewhere` (20,590), `Outdated` (19,222), `Erroneous` (12,987), `Limited` (12,642), `Classification derived component` (10,125), `Not semantically equivalent` (3,706), `Grammatical description error` (1,666), `Meaning of component unknown` (494), `Inappropriate` (194). `Concept non-current` (`900000000000495008`) now has **0 active** and **451,562 inactive** rows.
- **Association Refset** (**179,255** active across 11 refsets; vs. 168,830): `POSSIBLY EQUIVALENT TO` (48,813), `SAME AS` (39,036), `REPLACED BY` (28,855; doubled from 14,197), `MOVED TO` (20,557), `Anatomy structure and entire` (15,839), `WAS A` (12,725), `REFERS TO concept` (4,503), `PARTIALLY EQUIVALENT TO` (4,230; up from 836), `ALTERNATIVE` (3,621; up from 1,340), `POSSIBLY REPLACED BY` (722), `Anatomy structure and part` (354).
- **Simple Map** (**565,094** active; vs. 524,721): `CTV3 simple map` (`900000000000497000`, **541,387**) and `SNOMED CT to ICD-O simple map` (`446608001`, **23,707**, down from 24,366).
- **Extended Map** (**155,934** active covering **138,476** distinct active concepts; vs. 142,764 / 126,405): `SNOMED CT to ICD-10 extended map` (`447562003`), with `mapGroup` up to **5**, `mapPriority` up to **3**, **136** conditional `mapRule` rows, and **25,161** empty `mapTarget` rows (predominantly `447638001` `Map source concept cannot be classified with available data`, 25,139; plus new category `447641005` `Source SNOMED concept is incompletely modeled`, 2 rows).
- **Component Annotation String Value (`der2_scsRefset_ComponentAnnotationStringValueSnapshot`, NEW)**: **6,551** rows (**6,513** active, **38** inactive), 100% `1292992004` `Component annotation with string value reference set`, `typeId = 1295448001` (`Attribution`), `languageDialectCode = "en"`, `moduleId = 900000000000207008`.
- **Member Annotation String Value (`der2_sscsRefset_MemberAnnotationStringValueSnapshot`, NEW)**: **0** data rows (header-only).

---

## 6. Caveats & Gotchas

1. **RF2 files are raw tab-delimited, NOT RFC-4180 CSV**: Quotes (`"`) are literal characters inside terms and OWL strings (in `20261201`: `sct2_Description_Snapshot-en` has **335** lines with `"` [332 in `20230131`], `sct2_sRefset_OWLExpressionSnapshot` has **17,108** [15,860], `sct2_TextDefinition_Snapshot-en` has **53** [29], `ExtendedMapSnapshot` has **1** [1], `ComponentAnnotationStringValueSnapshot` has **0**). Always parse with `csv.QUOTE_NONE` or `line.rstrip("\r\n").split("\t")`.
2. **Stated relationships are 100% inactive (`0 / 1,024,719`)**: Unchanged across both releases. Do not query `sct2_StatedRelationship` for active stated definitions; use `sct2_sRefset_OWLExpressionSnapshot` for stated OWL 2 axioms and `sct2_Relationship_Snapshot` (`active = 1`) for the inferred form.
3. **Active descriptions on inactive concepts (`379,316` rows in `20261201`; `351,588` in `20230131`) — `Concept non-current` retired**: When a concept is retired (`concept.active = 0`), its FSN and synonyms still retain `description.active = 1`. Moreover, in `20261201`, the `Concept non-current` (`900000000000495008`) rows in `AttributeValueSnapshot` were themselves inactivated (`0` active, `451,562` inactive), so **you cannot rely on `AttributeValueSnapshot` (`active = 1`) to filter out descriptions of retired concepts** — always join or filter on `concept.active = 1`.
4. **Empty `Identifier` & `MemberAnnotationStringValue` tables (and column-order change)**: Both `sct2_Identifier_{Snapshot,Full}` and `der2_sscsRefset_MemberAnnotationStringValue{Snapshot,Full}` contain only the header row (`0` data rows). Note that `20261201` moved `identifierSchemeId` from column 1 to column 5 (`alternateIdentifier` is now column 1).
5. **Description max length raised (`255` → `4,096`)**: Fixed-width 255-char schemas for FSN/Synonym terms will truncate `20261201`+ data (3 active descriptions already reach up to 264 chars).
6. **Release auto-discovery while both releases coexist in `SNOMED-CT/data/`**:
   - `SNOMED-CT/scripts/snomed_common.py` still sets `DEFAULT_RELEASE_NAME = "SnomedCT_InternationalRF2_PRODUCTION_20230131T120000Z"` (and `get_release_tables()` does not yet map the two new `*AnnotationStringValue*` tables).
   - `src/knowledge_db/snomed/builder.py`'s `find_snapshot_tables()` picks `sorted(candidates)[0]`, which resolves to `20230131` while both directories exist; `src/knowledge_db/config.py` and `SNOMED-CT/db/` currently target `snomed_20230131.*`.
7. **Cross-terminology join with `LOINC/`**: `LOINC/data/AccessoryFiles/PartFile/PartRelatedCodeMapping.csv` (`6,662` SNOMED CT part mappings) and `AnswerList.csv` (`2,428` SNOMED CT answer mappings) reference `http://snomed.info/sct` SCTIDs that join directly to `sct2_Concept_Snapshot.id`.

---

## 7. Helper Scripts (`SNOMED-CT/scripts/`)

All scripts use Python 3.12 standard library only and run directly with `.venv/bin/python` (note: by default `snomed_common.py` targets `20230131` unless `DEFAULT_RELEASE_NAME` or the data path is adjusted):

- [`inspect_catalog.py`](file:///storage/knowledge-db/SNOMED-CT/scripts/inspect_catalog.py): File inventory, sizes, RF2 row/column counts, and SHA-256 duplicate detection (`--format markdown|json`, `--no-hash`, `--snapshot-only`).
- [`profile_snomed.py`](file:///storage/knowledge-db/SNOMED-CT/scripts/profile_snomed.py): Full statistical profiler across concepts, descriptions, semantic tags, language refsets, inferred/stated/concrete relationships, OWL expressions, content/map/metadata refsets, top-level hierarchy, and optional `--include-full` history (`--out path.json`).
- [`lookup_snomed.py`](file:///storage/knowledge-db/SNOMED-CT/scripts/lookup_snomed.py): Search concepts, reverse-lookup ICD-10/CTV3 map targets, and inspect full concept profiles (from RF2 files or an indexed SQLite DB via `--db`):
  ```bash
  .venv/bin/python SNOMED-CT/scripts/lookup_snomed.py --search "diabetes mellitus" --semantic-tag disorder --active-only --limit 10
  .venv/bin/python SNOMED-CT/scripts/lookup_snomed.py --concept 73211009
  .venv/bin/python SNOMED-CT/scripts/lookup_snomed.py --map-target E11.9 --limit 10
  ```
- [`build_sqlite.py`](file:///storage/knowledge-db/SNOMED-CT/scripts/build_sqlite.py): Loads and indexes all Snapshot RF2 tables (plus optional FTS5 `description_fts` full-text index) into SQLite for fast SQL queries and `--db` lookups:
  ```bash
  .venv/bin/python SNOMED-CT/scripts/build_sqlite.py --out SNOMED-CT/snomed_20230131.sqlite
  ```
