# ICD-10-CM FY 2027 Data Exploration Notes

- **Dataset root**: `ICD10-CM/data/`
- **Release version**: **ICD-10-CM FY 2027** (CDC / NCHS, effective **October 1, 2026**; `<version>2027</version>`)
- **Inventory scale**: **2 files** on disk (~**20.1 MiB** total):
  - `icd10cm-table-and-index-2027.zip` (**19.95 MiB** compressed; **13 files** / **130.57 MiB** uncompressed: **5 XMLs** [22.17 MiB, **682,683** lines], **5 PDFs** [108.38 MiB], **3 XSDs** [23.4 KiB, 539 lines])
  - `ICD-10-CM-CONVERSION-TABLE-FY2027.xlsx` (**166.5 KiB**; **6,082** conversion rows across FY 2017–FY 2027 updates)

---

## 1. Directory Layout & File Catalog

`ICD10-CM/data/` holds the official NCHS Table and Index archive (left zipped on disk) and the historical Conversion Table spreadsheet:

| Component | Path | Purpose | Uncompressed Size / Scale |
| --- | --- | --- | ---: |
| Tabular List (XML) | `icd10cm-table-and-index-2027/icd10cm-tabular_-2027.xml` | Authoritative 22-chapter hierarchy, notes, and 7th-char rules | 9.33 MiB / 244,638 lines |
| Tabular Schema (XSD) | `icd10cm-table-and-index-2027/icd10cm-tabular.xsd` | XML Schema for `ICD10CM.tabular` (dated 2011-02-07) | 11.9 KiB / 248 lines |
| Tabular List (PDF) | `icd10cm-table-and-index-2027/icd10cm-tabular-2027.pdf` | Printable Tabular List of Diseases and Injuries | 28.12 MiB |
| Disease Index (XML) | `icd10cm-table-and-index-2027/icd10cm-index-2027.xml` | Alphabetic Index to Diseases and Injuries (`A`–`Z`) | 9.26 MiB / 323,392 lines |
| Disease Index (PDF) | `icd10cm-table-and-index-2027/icd10cm-index-2027.pdf` | Printable Alphabetic Index to Diseases and Injuries | 40.78 MiB |
| External Cause Index (XML) | `icd10cm-table-and-index-2027/icd10cm-eindex-2027.xml` | External Cause of Injuries Index (`A`–`P`, `R`–`W`) | 1.00 MiB / 31,913 lines |
| External Cause Index (PDF) | `icd10cm-table-and-index-2027/icd10cm-eindex-2027.pdf` | Printable External Cause of Injuries Index | 3.96 MiB |
| Index Schema (XSD) | `icd10cm-table-and-index-2027/icd10cm-index.xsd` | XML Schema for `index` and `eindex` (dated 2011-05-29) | 6.2 KiB / 166 lines |
| Table of Drugs & Chemicals (XML) | `icd10cm-table-and-index-2027/icd10cm-drug-2027.xml` | 6-column poisoning / adverse effect / underdosing lookup | 2.03 MiB / 65,794 lines |
| Table of Drugs & Chemicals (PDF) | `icd10cm-table-and-index-2027/icd10cm-drug-2027.pdf` | Printable Table of Drugs and Chemicals | 31.03 MiB |
| Table of Neoplasms (XML) | `icd10cm-table-and-index-2027/icd10cm-neoplasm-2027.xml` | 6-column anatomical neoplasm behavior lookup | 0.56 MiB / 16,946 lines |
| Table of Neoplasms (PDF) | `icd10cm-table-and-index-2027/icd10cm-neoplasm-2027.pdf` | Printable Table of Neoplasms | 4.49 MiB |
| Drug/Neoplasm Schema (XSD) | `icd10cm-table-and-index-2027/icd10cm-drug-neoplasm.xsd` | Shared XML Schema for `drug` and `neoplasm` (dated 2019-05-17) | 5.4 KiB / 125 lines |
| Conversion Table (XLSX) | `ICD-10-CM-CONVERSION-TABLE-FY2027.xlsx` | Historical new-to-previous code map (`2016`–`2026` effective dates) | 166.5 KiB / 6,082 data rows |

---

## 2. Structural Data Model

### Tabular List (`ICD10CM.tabular`)

```
ICD10CM.tabular
  ├── version ("2027")
  ├── introduction (9 <introSection> instructional definitions)
  └──< chapter (22 chapters: <name>, <desc>, <sectionIndex>, instructional notes)
        └──< section (297 <section id="...">; 289 in <sectionIndex>, 8 wrapper headers)
              └──< diag (recursive up to depth 5; <name> [code], <desc>, @placeholder="true")
                    ├── instructional notes (<inclusionTerm>, <includes>, <excludes1/2>, ...)
                    ├── <sevenChrNote> / <sevenChrDef> (<extension char="...">)
                    └──< diag (child subcategories / codes)
```

### Indexes & Lookup Tables (`ICD10CM.index`)

```
ICD10CM.index
  ├── index / eindex: <letter> -> <mainTerm> -> <term level="1..9">
  │     ├── <title> (+ optional <nemod> non-essential modifiers)
  │     ├── <code> (exact code or truncated e.g. "E11.-"), <manif>, <subcat>, <seecat>
  │     └── <see> / <seeAlso> cross-references
  └── drug / neoplasm: <indexHeading> (7 <head col="1..7">) -> <letter> -> <mainTerm> -> <term level="1..4">
        └── <cell col="2..7"> (target code, "C79.8-" truncated code, "-" [neoplasm], or "--" [drug])
```

- All 5 XML files represent the **full FY 2027 release** (`0` `<diff>`, `<new>`, `<old>`, or `<unc>` addenda markup tags; `0` `<deactivated>` elements).

---

## 3. Tabular List Findings (`icd10cm-tabular_-2027.xml`)

- **Top-level structure**:
  - **22 chapters** (`1`–`22`, covering `A00-B99` through `U00-U85`).
  - **297 `<section>`** elements vs **289 `<sectionRef>`** entries in `<sectionIndex>`: the 8 extra `<section>` elements are group wrapper headers containing **0 `<diag>` nodes** (`C00-C96`, `C00-C75` in Ch. 2; `M00-M25`, `M40-M54`, `M60-M79`, `M80-M94` in Ch. 13; `T07-T88`, `T20-T32` in Ch. 19).
- **`<diag>` node inventory**:
  - **47,025** total `<diag>` nodes (**10,576** non-leaf category/subcategory headers; **36,449** leaf `<diag>` nodes).
  - Depth under `<section>`: depth 1 = **1,921** (3-character categories), depth 2 = **10,109**, depth 3 = **14,631**, depth 4 = **20,155**, depth 5 = **209** (e.g., `C44.1021`–`C44.1992` eyelid skin neoplasms).
  - `placeholder="true"` appears on **245** non-leaf intermediate nodes (e.g., `T36.0X`, `H21.1X`) and **0** leaf nodes.
- **7th-Character Extensions & Billable Code Expansion**:
  - **508 `<sevenChrDef>`** blocks appear in the tabular list (all attached to `<diag>` nodes; **24** override an ancestor `<sevenChrDef>` with a narrower set, e.g., `S12.8`, `S52.01`).
  - Extension counts per `<sevenChrDef>`: **3** (`411` blocks, typically `A`/`D`/`S`), **4** (`28`), **5** (`16`), **6** (`28`), **7** (`21`), **16** (`3`, Gustilo open fracture classifications), **2** (`1`).
  - **12,948** leaf `<diag>` nodes inherit an active `<sevenChrDef>` (`64` length-3 codes like `T07`/`W06`, `1,074` length-5 codes like `O32.0`/`M97.8`, `2,217` length-6 codes, and `9,593` length-7 codes like `E08.321` or `S02.001`). Expanding each with `"X"` padding to the 6th alphanumeric character plus the 7th character yields **51,454** 7th-character billable codes.
  - Combined with **23,501** leaf `<diag>` nodes that do not take a 7th character, FY 2027 defines **74,955 unique billable ICD-10-CM codes** (lengths including `.`: 3 chars = **215**, 5 chars = **5,397**, 6 chars = **7,179**, 7 chars = **10,501**, 8 chars = **51,663**).
- **Instructional & Clinical Metadata Tags** (across chapter / section / diag):
  - `inclusionTerm`: **6,842** | `excludes1`: **2,648** | `excludes2`: **1,172** | `useAdditionalCode`: **847** | `sevenChrNote`: **508** | `sevenChrDef`: **508** | `includes`: **414** | `codeFirst`: **364** | `codeAlso`: **333** | `notes`: **86** | `visualImpairment`: **1** (nested acuity table on `H54`).
- **Largest Chapters (by non-placeholder leaf `<diag>` / unexpanded leaves)**:
  - Ch. 19 (`Injury, poisoning...`, `S00-T88`): **13,352** `<diag>` (**10,167** leaves)
  - Ch. 13 (`Musculoskeletal...`, `M00-M99`): **7,133** `<diag>` (**5,468** leaves)
  - Ch. 20 (`External causes...`, `V00-Y99`): **3,636** `<diag>` (**2,817** leaves)
  - Ch. 7 (`Eye and adnexa`, `H00-H59`): **3,216** `<diag>` (**2,481** leaves)
  - Ch. 2 (`Neoplasms`, `C00-D49`): **2,181** `<diag>` (**1,730** leaves)

---

## 4. Indexes, Lookup Tables & Conversion Table

### Alphabetic Indexes (`index` & `eindex`)

- **Disease Index (`icd10cm-index-2027.xml`)**:
  - **26** `<letter>`s (`A`–`Z`), **8,130** `<mainTerm>`s, **73,512** nested `<term>`s (`level` 1–9).
  - **63,260** `<code>` entries (**20,403** unique): **56,270** match a tabular `<diag>` directly (**49,182** directly billable), **6,989** end with `-` (e.g., `E11.-`, `100%` of which match a tabular `<diag>` after `rstrip(".-")`), and **1** does not exist in tabular (`Z15.08`, see Caveats).
  - Cross-references & modifiers: **12,677** `<nemod>`, **12,147** `<see>`, **2,062** `<seeAlso>`, **769** `<manif>` (manifestation codes, e.g., `I43`, `J99`), **130** `<subcat>`, **15** `<seecat>`.
- **External Cause Index (`icd10cm-eindex-2027.xml`)**:
  - **22** `<letter>`s (`A`–`P`, `R`–`W`; no `Q`, `X`, `Y`, `Z`), **314** `<mainTerm>`s, **7,776** nested `<term>`s (`level` 1–8).
  - **6,671** `<code>` entries (**2,718** unique): **6,431** match a tabular `<diag>` (**1,121** directly billable; most require 7th char `A`/`D`/`S`), **240** end with `-`. Includes **788** `<see>`, **98** `<seeAlso>`, **1,575** `<nemod>`, **11** `<subcat>`, **4** `<seecat>`.

### Structured Tables (`neoplasm` & `drug`)

- **Table of Neoplasms (`icd10cm-neoplasm-2027.xml`)**:
  - **1** `<letter>` (`N`), **1** `<mainTerm>` (`Neoplasm, neoplastic`), **1,939** anatomical subterms (`level` 1–4).
  - **10,922** `<cell>` values across 6 behavior columns (`Malignant Primary`, `Malignant Secondary`, `Ca in situ`, `Benign`, `Uncertain Behavior`, `Unspecified Behavior`): **7,930** match tabular `<diag>`s (**7,919** billable), **1,091** are dash-suffixed codes (e.g., `C79.8-`, `100%` match tabular on `rstrip(".-")`), and **1,901** are literal `"-"` (not applicable).
- **Table of Drugs and Chemicals (`icd10cm-drug-2027.xml`)**:
  - **27** `<letter>`s (`#`, `A`–`Z`), **5,184** `<mainTerm>`s, **2,252** nested `<term>`s (`level` 1–4).
  - **43,260** `<cell>` values across 6 intent/effect columns (`Poisoning Accidental`, `Intentional self-harm`, `Assault`, `Undetermined`, `Adverse effect`, `Underdosing`): **40,060** coded cells (**1,622** unique `T36`–`T65` stems, **100%** match `<diag>` nodes and **0** are directly billable without adding 7th char `A`/`D`/`S`) plus **3,200** `"--"` cells.

### Historical Conversion Table (`ICD-10-CM-CONVERSION-TABLE-FY2027.xlsx`)

- Single sheet `ICD-10-CM-Conv-Table-FY27-Oct` with **6,082** data rows (`6,074` unique current codes), mapping each new code (`Current code assignment`), effective date (`Effective`), and prior equivalent (`Previous Code(s) Assignment`).
- **Effective dates**:
  - Annual **October 1** releases (`2016`–`2026`, where `2026` = October 1, 2026 = FY 2027 with **190** new codes; `2016` = **1,970**, `2022` = **1,176**, `2025` = **487**, etc.).
  - Four off-cycle updates stored as Excel 1900 serial dates: `43922` (`2020-04-01`, **2** codes: `U07.0`, `U07.1`), `44197` (`2021-01-01`, **6** codes), `44652` (`2022-04-01`, **3** codes), and `45017` (`2023-04-01`, **42** codes).
- **Previous assignments**: **5,527** single prior codes, **125** `None` (no prior equivalent), and **430** compound/multi-code strings (e.g., `"C50.919, C50.929"`, `"C56.1 and C56.2"`).

---

## 5. Caveats & Gotchas

1. **Filename typo in the zip archive**: The tabular XML is named `icd10cm-tabular_-2027.xml` (with a trailing underscore before `-2027`), whereas its PDF sibling is `icd10cm-tabular-2027.pdf` and all other XMLs omit the underscore.
2. **Orphan index target `Z15.08`**: In `icd10cm-index-2027.xml`, `Genetic -> susceptibility to disease NEC -> malignant neoplasm -> small bowel` points to `<code>Z15.08</code>`, which does not exist in `icd10cm-tabular_-2027.xml` (`Z15.0` skips from `Z15.07` to `Z15.09`).
3. **Different "not applicable" sentinels in Drug vs. Neoplasm XMLs**: `icd10cm-neoplasm-2027.xml` uses `"-"` (**1,901** cells) for empty behavior cells, while `icd10cm-drug-2027.xml` uses `"--"` (**3,200** cells). Neither table expands 7th characters directly (`drug` gives 6-char stems; `index`/`neoplasm` also emit `.-` truncated prefixes).
4. **Conversion Table spreadsheet quirks (`ICD-10-CM-CONVERSION-TABLE-FY2027.xlsx`)**:
   - **Stale AutoFilter range**: `_FilterDatabase` covers `$A$2:$C$6027`, leaving the last **57** data rows (`6028`–`6084`) outside Excel's AutoFilter; row `6087` is a footer (`Total New Codes  2026 | 190`).
   - **Excel serial dates**: Off-cycle updates (`2020-04-01`, `2021-01-01`, `2022-04-01`, `2023-04-01`) are stored as numeric serials (`43922`, `44197`, `44652`, `45017`), whereas October 1 updates are stored as 4-digit year strings/integers (`2016`–`2026`).
   - **Duplicates & whitespace**: **8** codes (`O44.20`–`O44.23`, `O44.30`–`O44.33`) appear twice consecutively with identical values; **81** current-code cells have trailing whitespace (e.g., `'C44.1121  '`).
   - **21 current codes not in the 2027 billable set**: **3** omit the decimal point (`W453XXA`, `W453XXD`, `W453XXS` instead of `W45.3XX*`), **1** appears to be a typo (`E11.3X11` for `E11.37X1` beside `E11.37X2/3/9`), **1** (`Q51.20`, eff. 2018) was later superseded (`Q51.21`/`Q51.22`/`Q51.28`), and **16** older codes (e.g., `E78.01`, `F50.81`, `K35.20`, `O00.10`) subsequently became non-leaf parent headers when further subdivided.
5. **Cross-terminology note with `SNOMED-CT/`**: `SNOMED-CT` `ExtendedMapSnapshot` maps to **WHO ICD-10**, not US ICD-10-CM. Of **10,493** active `ExtendedMap` ICD-10 targets, **8,635 (82.3%)** match an ICD-10-CM 2027 `<diag>` node, **5,017 (47.8%)** are directly billable in ICD-10-CM 2027, and **1,858 (17.7%)** are WHO-only codes absent from ICD-10-CM (e.g., `A08.5`, `A09.0`, `A15.1`–`A16.9`).
