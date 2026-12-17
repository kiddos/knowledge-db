# HL7 Terminology (THO 7.5.0) Data Exploration Notes

- **Dataset root**: `HL7/data/` (**66.8 MiB** / **70,000,373 bytes** total on disk: `package.tgz` [**4.7 MiB** / **4,971,278 bytes**] + extracted `package/` [**62.0 MiB** / **65,029,095 bytes**])
- **Package identity**: `hl7.terminology` version **`7.5.0`** (`http://terminology.hl7.org/7.5.0`, FHIR **`5.0.0`**, license `CC0-1.0`, built `2026-10-27T07:45:07+11:00` by HL7 International - Vocabulary Work Group)
- **Inventory scale**: **4,235** regular files (`4,224` `.json`, `9` `.sch`, `1` `.db`, `1` `.internals`), covering **4,220** indexed FHIR resources (**2,540** `ValueSet`, **935** `CodeSystem`, **705** `NamingSystem`, **16** `Bundle`, **14** `List`, **9** `StructureDefinition`, **1** `ImplementationGuide`)
- **Archive verification**: All **4,235** extracted files under `HL7/data/package/` match `HL7/data/package.tgz` (`0` missing, `0` extra, `0` size mismatches, `0` SHA-256 hash mismatches)
- **Helper scripts**: `HL7/scripts/` (`hl7_common.py`, `inspect_catalog.py`, `profile_hl7.py`, `lookup_hl7.py`, standard library only, `.venv/bin/python`)

---

## 1. Directory Layout & File Catalog

| Component | Path (under `HL7/data/`) | Purpose | Files | Size / Share |
| --- | --- | --- | ---: | ---: |
| Source Archive | `package.tgz` | NPM-style FHIR IG package tarball | 1 (4,235 inside) | 4.7 MiB |
| Provenance Bundles | `package/Bundle-hxutg*.json` | UTG governance history (`Provenance` collections) | 16 | 27.8 MiB (44.85%) |
| Code Systems | `package/CodeSystem-*.json` | Canonical HL7 / THO code systems & concepts | 935 | 14.4 MiB (23.16%) |
| Value Sets | `package/ValueSet-*.json` | Intensional & extensional value set definitions | 2,540 | 7.9 MiB (12.73%) |
| IG Build Artifacts | `package/other/*` | `spec.internals`, `validation-oo.json`, `validation-summary.json` | 3 | 5.2 MiB (8.34%) |
| IG Manifest | `package/ImplementationGuide-hl7.terminology.json` | Master IG resource listing 4,219 member resources | 1 | 2.2 MiB (3.58%) |
| Rendering Manifests | `package/List-*.json` | Domain publishing & rendering manifests (V2/V3/CDA/FHIR/etc.) | 14 | 1.7 MiB (2.77%) |
| Naming Systems | `package/NamingSystem-*.json` | OID/URI registry for code & identifier systems | 705 | 1.7 MiB (2.68%) |
| Package Metadata | `package/{package.json,.index.json,.index.db}` | NPM manifest & IG Publisher resource index | 3 | 1.0 MiB (1.65%) |
| Extension Profiles | `package/StructureDefinition-*.json` | MIF relationship & NamingSystem extensions | 9 | 150.0 KiB (0.24%) |
| Schematron Rules | `package/xml/*.sch` | XML Schematron rules matching the 9 extensions | 9 | 7.3 KiB (0.01%) |

### Packaging & Index Caveats

- **`.index.json` vs `.index.db`**: `.index.json` (index-version `2`) indexes all **4,220** top-level FHIR resource JSON files with `0` missing and `0` stale entries. By contrast, `.index.db` (`12,288` bytes) contains the `ResourceList` table schema with **`0` rows** (empty SQLite shell).
- **Bundle storage weight**: Nearly half of the extracted package size (**44.85%**, **27.8 MiB**) is historical `Provenance` JSON inside the 16 `Bundle-hxutg*.json` files rather than active terminology definitions.

---

## 2. Resource Architecture & Cross-Reference Model

```
ImplementationGuide-hl7.terminology.json (4,219 resource entries)
  ├──< List-*.json (14 rendering/publishing manifests partitioning V2, V3, CDA, FHIR, retired, identifiers)
  ├──< CodeSystem-*.json (935 systems; 20,476 concepts total; nested concept[] + subsumedBy properties)
  │       ├──< CodeSystem-v2-tables.json (628 v2 table metadata concepts -> v2-0* CodeSystems/ValueSets & OIDs)
  │       └──< ValueSet-*.json (2,540 compose-only definitions; 862 internal + 41 external systems; 73 import ValueSets)
  ├──< NamingSystem-*.json (705 OID/URI records: 371 codesystem, 334 identifier)
  ├──< Bundle-hxutg*.json (16 collection Bundles -> 12,713 Provenance records targeting CS/VS/NS/external URLs)
  └──< StructureDefinition-*.json (9 FHIR Extensions for MIF concept/relationship properties & NamingSystem metadata)
```

---

## 3. `CodeSystem` Findings (`935` files, `20,476` concepts)

### Distribution & Metadata

- **Status**: `active` (**894**), `retired` (**36**), `draft` (**5**).
- **Content mode**: `complete` (**928**), `fragment` (**5**), `not-present` (**2**).
- **Domain prefixes** (by filename): `v2-*` (**418** = `v2-tables` + `417` table CodeSystems), `v3-*` (**183**), `other` (**334**).
- **Canonical URL domains**: `http://terminology.hl7.org/CodeSystem/*` (**930**), plus **5** external-domain CodeSystems shipped in-package:
  - `CodeSystem-CMSPlaceofServiceCodes.json` (`https://www.cms.gov/Medicare/.../Place_of_Service_Code_Set`, `active`, `complete`)
  - `CodeSystem-presentOnAdmission.json` (`https://www.cms.gov/Medicare/.../HospitalAcqCond/Coding`, `active`, `complete`)
  - `CodeSystem-concept-properties.json` (`http://hl7.org/fhir/concept-properties`, `active`, `complete`)
  - `CodeSystem-concept-property-type.json` (`http://hl7.org/fhir/concept-property-type`, `active`, `complete`)
  - `CodeSystem-v3-ada-snodent.json` (`http://www.ada.org/snodent`, `active`, `fragment`, `166` concepts)
- **Structural flags**: `hierarchyMeaning="is-a"` on **612** (`323` omitted); `caseSensitive=True` on **929** (`False` on **6**); `compositional=False` on **421**, `True` on **2**, omitted on **512**; OID `identifier` (`urn:oid:*`) on **865**; implicit all-codes `valueSet` URL on **703**; resource-level `language="en"` on **188**.
- **Governance extensions**: `structuredefinition-wg` on **690** (`oo` 177, `fm` 133, `pa` 116, `inm` 104, `cds` 35, ...), `structuredefinition-fmm` on **224**, `structuredefinition-standards-status` on **27**.

### Concept Inventory, Dual Hierarchies & Caveats

- **Concept counts & completeness**: **20,476** total concepts across **924** CodeSystems with a `concept` array (`0` duplicate codes within any single CodeSystem).
  - `display` present on **20,257** (`98.93%`); `definition` present on **16,740** (`81.75%`); non-ASCII characters appear in **127** concepts.
  - **11 CodeSystems lack a `concept` array**: **2** active `not-present` placeholders (`color-rgb`, `time-period-ranges`) and **9** `retired` V3 external placeholders (`v3-Country`, `v3-EncounterAccident`, `v3-EncounterAcuity`, `v3-ISO3166-1retired`, `v3-ISO3166-2retired`, `v3-ISO3166-3retired`, `v3-MaterialForm`, `v3-MaterialType`, `v3-iso4217-HL7`).
  - **5 `fragment` CodeSystems**: `insurance-plan-type` (`11`), `triggerEventID` (`11`), `v2-0005` (`5`, retired), `v3-HealthcareProviderTaxonomyHIPAA` (`654`, retired), `v3-ada-snodent` (`166`).
- **Dual hierarchy representation (important for graph builders)**:
  - **4,270** parent-child edges are encoded via nested `concept.concept` arrays (max depth **8** in `CodeSystem-conceptdomains.json`).
  - **3,485** additional hierarchy edges are encoded flatly via concept `property` `{ "code": "subsumedBy", "valueCode": ... }` across **16** CodeSystems (notably `v3-ActCode`, `v3-RoleCode`, `v3-EntityCode`). Relying solely on nested `concept` arrays misses the V3 polyhierarchy!
- **Concept `status` & `notSelectable` properties**:
  - **741** concepts carry `notSelectable=true` (abstract/grouping nodes such as `_ActAccountCode`).
  - `property[code="status"]` values: `active` (**14,006**), `retired` (**365**), `deprecated` (**304**), `inactive` (**2**), plus HL7 v2-specific status codes **`N`** (New, **210**) and **`B`** (Backwards compatible, **6**) across **26** `v2-*` CodeSystems (e.g., `v2-0001`, `v2-0003`, `v2-0357`).
- **Multilingual designations**: **1,528** concepts across **159** CodeSystems carry `designation` entries spanning 9 languages: `de` (**1,311**), `en` (**327**), `nl` (**50**), `fr` (**43**), `it` (**42**), `pl` (**41**), `zh` (**41**), `es` (**41**), `ru` (**39**), plus `1` missing `language`.
- **HL7 v2 table registry (`CodeSystem-v2-tables.json`)**: Lists **628** v2 tables with per-table metadata properties (`v2-table-oid`, `v2-cs-oid`, `v2-cs-uri`, `v2-vs-oid`, `v2-vs-uri`, `v2-table-type`, `v2-where-used`, `v2-version-tbl-introduced`, `vocab-domain`). Exactly **417** have a corresponding `CodeSystem-v2-*.json` file in-package and **211** do not (`0` orphan `v2-*` CodeSystems outside `v2-tables`).

### Largest CodeSystems

| CodeSystem (`id`) | Concepts | Max Nested Depth | `content` | `status` | Notes |
| --- | ---: | ---: | --- | --- | --- |
| `conceptdomains` | 1,345 | 8 | `complete` | `active` | Abstract vocabulary domain tree |
| `v3-ActCode` | 1,302 | 2 | `complete` | `active` | Uses `subsumedBy` polyhierarchy |
| `v3-Race` | 921 | 6 | `complete` | `active` | CDC Race & Ethnicity hierarchy |
| `v3-HealthcareProviderTaxonomyHIPAA` | 654 | 3 | `fragment` | `retired` | Superseded by external NUCC |
| `v2-tables` | 628 | 1 | `complete` | `active` | Master V2 table catalog |
| `service-type` | 596 | 1 | `complete` | `active` | Healthcare service types |
| `v3-TribalEntityUS` | 581 | 2 | `complete` | `active` | Federally recognized tribes |
| `v2-0550` | 442 | 1 | `complete` | `active` | Body Parts |
| `v3-RoleCode` | 413 | 1 | `complete` | `active` | Uses `subsumedBy` polyhierarchy |
| `v3-RouteOfAdministration` | 391 | 1 | `complete` | `active` | Uses `subsumedBy` polyhierarchy |

---

## 4. `ValueSet` Findings (`2,540` files)

- **Status**: `active` (**2,501**), `retired` (**31**), `draft` (**8**).
- **Prefixes**: `v3-*` (**1,755**), `v2-*` (**440**), `other` (**343**), `fhir-*` (**2**). All but 2 (`http://hl7.org/fhir/ValueSet/*`) live under `http://terminology.hl7.org/ValueSet/*`; **2,457** carry `urn:oid:*` identifiers.
- **`compose`-only distribution**: **`0`** ValueSets contain a pre-computed `expansion`. Every ValueSet (`2,540 / 2,540`) defines `compose.include`:
  - `compose.exclude` used on **409** ValueSets.
  - Intensional `filter` clauses used on **1,433** ValueSets (`is-a`: **1,423**, `descendent-of`: **16**, `=`: **12**, `regex`: **3**).
  - Imported `valueSet` references used on **73** ValueSets (`177` unique target URLs, of which **5** are external/missing from the package: 3 DICOM CIDs and 2 FHIR core ValueSets `practitioner-role`, `relatedperson-relationshiptype`).
  - Explicit `concept` enumerations appear on **633** ValueSets totaling **30,260** concept entries — **86.44%** of which come from `ValueSet-snomed-intl-gps.json` (**26,158** SNOMED GPS concepts), followed by `ucum-common` (**848**), `v3-LoincDocumentOntologyInternational` (**691**), and `Languages` (**485**).
- **Referenced `CodeSystem`s**: **903** unique system URLs (**862** in-package, **41** external). Top internal targets: `v3-ActCode` (**311**), `v3-RouteOfAdministration` (**303**), `v3-AmericanIndianAlaskaNativeLanguages` (**193**), `v3-ActRelationshipType` (**158**), `v3-RoleClass` (**134**). Top external targets: `http://loinc.org` (**11**), `http://snomed.info/sct` (**10**), `http://unitsofmeasure.org` (**9**), NCI Thesaurus (**5**), MeSH (**5**), CPT (**5**), ISO 3166 (**5**), NUCC (**5**).
- **Cross-terminology verification against workspace DBs**:
  - `ValueSet-snomed-intl-gps.json` (**26,158** Sept 2020 GPS concepts) matches **26,158 / 26,158** (`100%`) in `SNOMED-CT/db/snomed_20261201.sqlite` (`21,923` active, `4,235` subsequently inactivated).
  - **11** ValueSets referencing `http://loinc.org` contain **707** unique explicit codes: **704** match `loinc` terms in `LOINC/db/loinc_2.83.sqlite`, and the remaining **3** (`LA29518-0`, `LA29519-8`, `LA29520-6` in `ValueSet-pronouns.json`) are LOINC Answer String IDs present in `answer_list` (`LL5144-2`).

---

## 5. `NamingSystem` Findings (`705` files)

- **Breakdown**: `active` (**514**), `retired` (**191**); `kind="codesystem"` (**371**), `kind="identifier"` (**334**).
- **`uniqueId` entries (`1,366` total)**: `uri` (**743**), `oid` (**620**), `iri-stem` (**2**), `other` (**1**); `preferred=True` on **1,322**, `False` on **40**, omitted on **4**.
- **Scope**: Of the `371` `codesystem` NamingSystems, only **11** match a `CodeSystem` URL shipped in-package; **360** register external code systems (SNOMED, LOINC, ICD-10, CPT, RxNorm, CVX, NUCC, ISO, etc.).
- **Duplicate OIDs/URIs caveat**: **7** OIDs and **6** URIs appear across multiple `NamingSystem` resources. Most pair a `retired` legacy record with an `active` successor (e.g., `CD2` -> `CDT`, `v3-HealthcareProviderTaxonomyHIPAA` -> `v3-nuccProviderCodes`), but **3 pairs are both `active`**:
  - URI `http://hl7.org/fhir/sid/icd-9-cm` shared by `ICD-9CM-diagnosiscodes` (`active`) and `ICD-9CM-procedurecodes` (`active`).
  - Both OID `2.16.840.1.113883.6.301.11` and URI `http://terminology.hl7.org/CodeSystem/v2-0895` shared by `presentOnAdmission` (`active`) and `v2-0895` (`active`).

---

## 6. Governance, Provenance & Validation Artifacts

- **UTG History Bundles (`Bundle-hxutg*.json`)**: **16** `collection` Bundles containing **12,713** `Provenance` resources (`2010-01-01T12:00:00+10:00` to `2026-10-25T17:14:10.96-07:00`). Activities: `UPDATE` (**12,003**), `CREATE` (**653**), `DEPRECATE` (**57**). Targets: `ValueSet/*` (**6,812**), external/canonical URLs (**3,216**), `CodeSystem/*` (**1,743**), `NamingSystem/*` (**942**).
- **Manifest Lists (`List-*.json`)**: **14** `current` `working` manifests (`allHL7-Rendering`: `3,400`, `v3-Publishing`: `1,903`, `v3-rendering`: `1,888`, `v2-rendering`: `855`, `v2-Publishing`: `850`, `fhir-Rendering`: `630`, `identifiers-Rendering`: `334`, `retired-techids-Rendering`: `188`, `cda-Rendering`: `78`, `retired-Rendering`: `52`, `unified-Rendering`: `26`, `deprCSVS-Rendering`: `19`, `fhir-Normative`: `2`, `retired-ext-cs-fragment-Rendering`: `2`).
- **Extensions (`StructureDefinition-*.json` + `xml/*.sch`)**: **9** extension definitions (`7` MIF concept/relationship metadata extensions for `CodeSystem.property` / `ValueSet`, plus `2` NamingSystem title/version extensions).
- **Validation (`other/validation-oo.json`)**: `OperationOutcome` bundle with **0** validation issues across the published package.

---

## 7. Exploration Scripts (`HL7/scripts/`)

```bash
# 1. File catalog, package.tgz SHA-256 verification, and .index.json/.index.db check
.venv/bin/python HL7/scripts/inspect_catalog.py
.venv/bin/python HL7/scripts/inspect_catalog.py --json

# 2. Full statistical profile (or --section codesystem|valueset|namingsystem|bundle|governance)
.venv/bin/python HL7/scripts/profile_hl7.py
.venv/bin/python HL7/scripts/profile_hl7.py --section codesystem

# 3. Search & inspect CodeSystems, ValueSets, NamingSystems, and concepts
.venv/bin/python HL7/scripts/lookup_hl7.py search "Administrative Sex" -k 10
.venv/bin/python HL7/scripts/lookup_hl7.py cs v3-ActCode --code ACCTRECEIVABLE
.venv/bin/python HL7/scripts/lookup_hl7.py vs snomed-intl-gps
.venv/bin/python HL7/scripts/lookup_hl7.py ns 2.16.840.1.113883.6.96
```
