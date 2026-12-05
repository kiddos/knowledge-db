# SNOMED CT International Edition (2023-01-31) Data Exploration Notes

- **Dataset root**: `SNOMED-CT/data/` (archive: `SnomedCT_InternationalRF2_PRODUCTION_20230131T120000Z.zip`, 504.8 MiB)
- **Release version**: **SNOMED CT International Edition RF2 PRODUCTION `20230131`** (`previousPublishedPackage`: `20221231`, governed by the SNOMED CT Affiliate License)
- **Inventory scale**: **45 files** (**42 RF2 `.txt` tables**: 21 `Snapshot` + 21 `Full`), **3.7 GiB** total on disk (including zip), **11,535,191** `Snapshot` data rows, **17,900,635** `Full` data rows
- **Python environment**: `.venv/` (Python 3.12.12, standard library only; helper scripts live in `SNOMED-CT/scripts/`)

---

## 1. Directory Layout & File Catalog

`SNOMED-CT/data/SnomedCT_InternationalRF2_PRODUCTION_20230131T120000Z/` ships two RF2 release views (`Snapshot/` and `Full/`), `Readme_en_20230131.txt`, and `release_package_information.json` (no `Delta/` directory is included):

| Component | Path (under `Snapshot/`, mirrored in `Full/`) | Purpose | Snapshot Size / Rows | Full Rows |
| --- | --- | --- | ---: | ---: |
| Concepts | `Terminology/sct2_Concept_Snapshot_INT_20230131.txt` | Concept IDs, active status, module, definition status | 28.6 MiB / 500,356 | 669,100 |
| Descriptions | `Terminology/sct2_Description_Snapshot-en_INT_20230131.txt` | English FSNs and Synonyms | 201.3 MiB / 1,586,355 | 2,776,842 |
| Text Definitions | `Terminology/sct2_TextDefinition_Snapshot-en_INT_20230131.txt` | Narrative clinical definitions for select concepts | 3.9 MiB / 10,160 | 10,718 |
| Inferred Relationships | `Terminology/sct2_Relationship_Snapshot_INT_20230131.txt` | Classifier-inferred `IS-A` and attribute triples | 349.1 MiB / 3,284,409 | 6,252,593 |
| Stated Relationships | `Terminology/sct2_StatedRelationship_Snapshot_INT_20230131.txt` | Legacy stated triples (all inactive; superseded by OWL) | 109.1 MiB / 1,024,719 | 2,063,781 |
| Concrete Values | `Terminology/sct2_RelationshipConcreteValues_Snapshot_INT_20230131.txt` | Numeric drug strength and ingredient count triples | 3.6 MiB / 34,696 | 35,448 |
| OWL Expressions | `Terminology/sct2_sRefset_OWLExpressionSnapshot_INT_20230131.txt` | Functional-syntax OWL 2 EL stated axioms & ontology headers | 85.8 MiB / 382,001 | 500,062 |
| Identifiers | `Terminology/sct2_Identifier_Snapshot_INT_20230131.txt` | Alternate identifier scheme table (header-only, empty) | 92 B / 0 | 0 |
| Language Refset | `Refset/Language/der2_cRefset_LanguageSnapshot-en_INT_20230131.txt` | `en-US` and `en-GB` Preferred / Acceptable designations | 344.0 MiB / 3,098,436 | 3,694,340 |
| Simple Refset | `Refset/Content/der2_Refset_SimpleSnapshot_INT_20230131.txt` | Simple concept sets (`Lateralizable body structure`) | 1.8 MiB / 21,111 | 21,951 |
| AttributeValue Refset | `Refset/Content/der2_cRefset_AttributeValueSnapshot_INT_20230131.txt` | Concept & description inactivation reason codes | 74.1 MiB / 675,348 | 858,926 |
| Association Refset | `Refset/Content/der2_cRefset_AssociationSnapshot_INT_20230131.txt` | Historical replacement & anatomy part/entire links | 19.8 MiB / 196,374 | 226,031 |
| Simple Map | `Refset/Map/der2_sRefset_SimpleMapSnapshot_INT_20230131.txt` | 1:1 maps to CTV3 (Read) and ICD-O | 51.6 MiB / 527,406 | 530,265 |
| Extended Map | `Refset/Map/der2_iisssccRefset_ExtendedMapSnapshot_INT_20230131.txt` | Rule-based SNOMED CT -> ICD-10 maps (`mapGroup`/`mapRule`) | 30.8 MiB / 193,275 | 259,667 |
| Refset Descriptor | `Refset/Metadata/der2_cciRefset_RefsetDescriptorSnapshot_INT_20230131.txt` | Column metadata for refset schemas | 25.9 KiB / 198 | 207 |
| MRCM Domain | `Refset/Metadata/der2_sssssssRefset_MRCMDomainSnapshot_INT_20230131.txt` | Machine-Readable Concept Model domain templates | 89.1 KiB / 21 | 94 |
| MRCM Attribute Domain | `Refset/Metadata/der2_cissccRefset_MRCMAttributeDomainSnapshot_INT_20230131.txt` | Allowed attributes, grouping & cardinality per domain | 21.5 KiB / 168 | 223 |
| MRCM Attribute Range | `Refset/Metadata/der2_ssccRefset_MRCMAttributeRangeSnapshot_INT_20230131.txt` | ECL range constraints & attribute rules | 56.1 KiB / 149 | 255 |
| MRCM Module Scope | `Refset/Metadata/der2_cRefset_MRCMModuleScopeSnapshot_INT_20230131.txt` | Links core module to active MRCM rule refsets | 403 B / 3 | 3 |
| Description Type | `Refset/Metadata/der2_ciRefset_DescriptionTypeSnapshot_INT_20230131.txt` | Format & max length rules for FSN/Synonym/Definition | 489 B / 3 | 4 |
| Module Dependency | `Refset/Metadata/der2_ssRefset_ModuleDependencySnapshot_INT_20230131.txt` | Inter-module `sourceEffectiveTime` / `targetEffectiveTime` | 459 B / 3 | 125 |

### Exact Duplicate Files Detected (SHA-256)

Only two trivial metadata/empty tables are byte-identical between `Full/` and `Snapshot/`:

- `Full/Refset/Metadata/der2_cRefset_MRCMModuleScopeFull_INT_20230131.txt` == `Snapshot/Refset/Metadata/der2_cRefset_MRCMModuleScopeSnapshot_INT_20230131.txt` (403 B, 3 rows)
- `Full/Terminology/sct2_Identifier_Full_INT_20230131.txt` == `Snapshot/Terminology/sct2_Identifier_Snapshot_INT_20230131.txt` (92 B, 0 data rows)

---

## 2. Relational Data Model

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
  └──< der2_iisssccRefset_ExtendedMapSnapshot (referencedComponentId -> id; mapGroup, mapPriority, mapRule, mapTarget [ICD-10])
```

- **Snapshot vs. Full**: `Full/` is append-only across **56** release dates (`20020131` through `20230131`); `Snapshot/` retains only the single most recent `effectiveTime` state per component `id`. Note that `Snapshot/` still contains **inactive** (`active = 0`) rows representing retired components in their final state.

---

## 3. Core Terminology Findings (`Snapshot/`)

### Concepts (`sct2_Concept_Snapshot`)

- **Total concepts**: **500,356**
  - **Active** (`active = 1`): **359,110** (71.77%)
  - **Inactive** (`active = 0`): **141,246** (28.23%)
- **Definition status (active concepts)**:
  - `Primitive` (`900000000000074008`): **226,522** (63.08% of active; 367,768 including all 141,246 inactive concepts)
  - `Sufficiently defined` (`900000000000073002`): **132,588** (36.92% of active)
- **Active concept modules**:
  - `900000000000207008` (`SNOMED CT core module`): **357,244** (99.48%)
  - `900000000000012004` (`SNOMED CT model component module`): **1,866** (0.52%)
  - *(Module `449080006` `SNOMED CT to ICD-10 rule-based mapping module` owns rows in `ExtendedMap` and `ModuleDependency`, not concepts in `sct2_Concept`.)*
- **Effective dates**: 56 distinct `effectiveTime` values from `20020131` (203,594 rows in Snapshot; 326,016 rows in Full) to `20230131`.

### Descriptions, Text Definitions & Language Refsets

- **Descriptions (`sct2_Description_Snapshot-en`)**: **1,586,355** rows (**1,300,452** active, **285,903** inactive), 100% `languageCode = "en"`.
  - Active types: **500,356** `FSN` (`900000000000003001`) and **800,096** `Synonym` (`900000000000013009`).
  - **100% of active concepts** (359,110 / 359,110) have at least one active FSN and active Synonym.
  - **Case significance (active)**: `ci` (`900000000000448009`, **937,351** / 72.08%), `CS` (`900000000000017005`, **187,260** / 14.40%), `cI` (`900000000000020002`, **175,841** / 13.52%).
- **Text Definitions (`sct2_TextDefinition_Snapshot-en`)**: **10,160** rows (**9,657** active across **7,920** distinct concepts; **503** inactive).
- **Language Refset (`der2_cRefset_LanguageSnapshot-en`)**: **3,098,436** rows (**2,525,411** active, **573,025** inactive).
  - `en-US` (`900000000000509007`): **1,008,632** Preferred + **253,582** Acceptable.
  - `en-GB` (`900000000000508004`): **1,008,627** Preferred + **254,570** Acceptable.
  - **100% of active concepts** (359,110) have both an `en-US` and `en-GB` Preferred Synonym and Preferred FSN.
- **Top Semantic Tags** (58 unique tags extracted from active FSNs of active concepts):
  - `disorder` (82,759), `procedure` (55,974), `finding` (35,540), `body structure` (34,741), `organism` (32,832), `substance` (27,140), `physical object` (13,760), `observable entity` (10,265), `qualifier value` (9,720), `medicinal product` (8,413), `clinical drug` (7,849), `medicinal product form` (7,058), `morphologic abnormality` (4,920), `situation` (4,887), `occupation` (3,482), `event` (3,222), `regime/therapy` (3,092).

---

## 4. Hierarchy, Relationships, OWL & Refsets

### Inferred Hierarchy (`sct2_Relationship_Snapshot`)

- **Total rows**: **3,284,409** (**1,219,567** active, **2,064,842** inactive).
- **Characteristics**: 100% of active rows have `characteristicTypeId = 900000000000011006` (Inferred) and `modifierId = 900000000000451002` (Existential / Some).
- **Grouping**: **643,612** ungrouped (`relationshipGroup = 0`) and **575,955** grouped (`relationshipGroup > 0`, max group = **23**).
- **Unique active `typeId`s**: **100**
  - `116680003` `Is a` (**578,947**), `363698007` `Finding site` (**95,704**), `116676008` `Associated morphology` (**70,844**), `260686004` `Method` (**65,277**), `363714003` `Interprets` (**38,723**), `405813007` `Procedure site - Direct` (**36,508**), `370135005` `Pathological process` (**26,075**), `127489000` `Has active ingredient` (**20,652**), `246454002` `Occurrence` (**20,533**), `272741003` `Laterality` (**19,800**).
- **Top-Level Hierarchy**: Rooted at `138875005` (`SNOMED CT Concept (SNOMED RT+CTV3)`) with **19** top-level branches and **0** orphan active concepts:
  - `Clinical finding` (118,299 active concepts), `Procedure` (59,066), `Body structure` (40,887), `Organism` (32,832), `Substance` (27,140), `Pharmaceutical / biologic product` (25,087), `Physical object` (13,775), `Qualifier value` (10,866), `Observable entity` (10,265), `Situation with explicit context` (4,887), `Social context` (4,418), `Event` (3,222), `SNOMED CT Model Component` (1,866), `Environment or geographical location` (1,858), `Specimen` (1,769), `Staging and scales` (1,568), `Special concept` (637), `Record artifact` (511), `Physical force` (172).

### Stated OWL Axioms & Concrete Values

- **Stated Relationships (`sct2_StatedRelationship_Snapshot`)**: **1,024,719** rows, **0 active** (100% inactivated). Stated definitions have migrated to OWL.
- **OWL Expressions (`sct2_sRefset_OWLExpressionSnapshot`)**: **382,001** rows (**360,650** active across **359,109** distinct components; **21,351** inactive):
  - `733073007` `OWL axiom reference set`: **360,643** active (`SubClassOf` **227,909**, `EquivalentClasses` **132,588**, `SubObjectPropertyOf` **130**, `SubDataPropertyOf` **10**, `TransitiveObjectProperty` **4**, `ReflexiveObjectProperty` **2**).
  - `762103008` `OWL ontology reference set`: **7** active (`Prefix` **6**, `Ontology` **1**).
- **Concrete Values (`sct2_RelationshipConcreteValues_Snapshot`)**: **34,696** rows (**33,944** active, **752** inactive), 100% numeric (`#`-prefixed) across **7** active attributes for clinical drugs:
  - `Count of base of active ingredient` (15,613), `Has presentation strength numerator/denominator value` (6,098 each), `Has concentration strength numerator/denominator value` (3,043 each), `Count of active ingredient` (28), `Count of base and modification pair` (21).

### Content & Map Refsets

- **Simple Refset**: **20,595** active rows — `723264001` `Lateralizable body structure reference set`.
- **AttributeValue Refset** (**605,658** active): `Description inactivation indicator` (**472,167**) and `Concept inactivation indicator` (**133,491**). Top `valueId`s: `Concept non-current` (375,038), `Nonconformance to editorial policy` (92,266), `Duplicate` (38,703), `Ambiguous` (32,473), `Component moved elsewhere` (22,633), `Limited` (18,536), `Erroneous` (12,854), `Outdated` (9,387).
- **Association Refset** (**168,830** active across 11 refsets): `POSSIBLY EQUIVALENT TO` (48,811), `SAME AS` (43,653), `MOVED TO` (22,626), `WAS A` (19,129), `Anatomy structure and entire` (15,144), `REPLACED BY` (14,197), `REFERS TO concept` (2,664), `ALTERNATIVE` (1,340), `PARTIALLY EQUIVALENT TO` (836), `Anatomy structure and part` (324), `POSSIBLY REPLACED BY` (106).
- **Simple Map** (**524,721** active): `CTV3 simple map` (`900000000000497000`, **500,355**) and `SNOMED CT to ICD-O simple map` (`446608001`, **24,366**).
- **Extended Map** (**142,764** active covering **126,405** distinct active concepts): `SNOMED CT to ICD-10 extended map` (`447562003`), with `mapGroup` up to **5**, `mapPriority` up to **3**, **125** conditional `mapRule` rows, and **25,101** empty `mapTarget` rows (predominantly `447638001` `Map source concept cannot be classified with available data`, 25,065).

---

## 5. Caveats & Gotchas

1. **RF2 files are raw tab-delimited, NOT RFC-4180 CSV**: Quotes (`"`) are literal characters inside terms and OWL strings (`sct2_Description_Snapshot-en` has **332** lines with `"`, `sct2_sRefset_OWLExpressionSnapshot` has **15,860**, `sct2_TextDefinition_Snapshot-en` has **29**, `ExtendedMapSnapshot` has **1**). Always parse with `csv.QUOTE_NONE` or `line.rstrip("\r\n").split("\t")`.
2. **Stated relationships are 100% inactive (`0 / 1,024,719`)**: Do not query `sct2_StatedRelationship` for active stated definitions; use `sct2_sRefset_OWLExpressionSnapshot` for stated OWL 2 axioms and `sct2_Relationship_Snapshot` (`active = 1`) for the inferred form.
3. **Active descriptions on inactive concepts (`351,588` rows)**: When a concept is retired (`concept.active = 0`), its FSN (and often synonyms) retain `description.active = 1` and are instead flagged via `AttributeValueSnapshot` (`Concept non-current`, `900000000000495008`, 375,038 rows). Always join or filter on `concept.active = 1` when searching active concepts!
4. **Empty `Identifier` table**: Both `sct2_Identifier_Snapshot` and `sct2_Identifier_Full` contain only the header row (`0` data rows).
5. **Cross-terminology join with `LOINC/`**: `LOINC/data/AccessoryFiles/PartFile/PartRelatedCodeMapping.csv` (`6,662` SNOMED CT part mappings) and `AnswerList.csv` (`2,428` SNOMED CT answer mappings) reference `http://snomed.info/sct` SCTIDs that join directly to `sct2_Concept_Snapshot.id`.

---

## 6. Helper Scripts (`SNOMED-CT/scripts/`)

All scripts use Python 3.12 standard library only and run directly with `.venv/bin/python`:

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
