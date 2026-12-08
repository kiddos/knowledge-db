# ICD-10-PCS FY 2027 Data Exploration Notes

- **Dataset root**: `ICD10-PCS/` (note: `ICD10-PCS/data/` exists but is currently **empty**; the CMS archive and its extracted files sit directly under `ICD10-PCS/`)
- **Release version**: **ICD-10-PCS FY 2027** (CMS Order File, effective **October 1, 2026**; file timestamps `2026-11-19`)
- **Inventory scale**: **4 files** on disk (**13.07 MiB** / **13,707,590 bytes** total):
  - `zip-file-4-2027-icd-10-pcs-order-file-long-and-abbreviated-titles.zip` (**1.26 MiB** compressed; **3 files** / **11.81 MiB** uncompressed)
  - `icd10pcs_order_2027.txt` (**11.62 MiB**; **80,271** fixed-width lines: **920** 3-character headers + **79,351** 7-character valid billable codes)
  - `order_addenda_2027.txt` (**16.46 KiB**; **117** lines: **95** `Add:` entries [**2** headers + **93** valid codes] and summary footer)
  - `icd10pcsOrderFile.pdf` (**179.30 KiB**; 1-page CMS Order File format specification, dated `2020-05-12`)

---

## 1. Directory Layout & File Catalog

All three files on disk inside `ICD10-PCS/` are byte-for-byte identical (verified via SHA-256) to the entries inside `zip-file-4-2027-icd-10-pcs-order-file-long-and-abbreviated-titles.zip`:

| Component | Path | Purpose | Size / Scale | SHA-256 Prefix |
| --- | --- | --- | ---: | --- |
| Source Archive | `ICD10-PCS/zip-file-4-2027-icd-10-pcs-order-file-long-and-abbreviated-titles.zip` | Official CMS FY 2027 Order File bundle | 1.26 MiB (3 files) | — |
| Order File | `ICD10-PCS/icd10pcs_order_2027.txt` | Authoritative fixed-width table of headers & billable codes | 11.62 MiB / 80,271 lines | `a32fe86f13b3` |
| Order Addenda | `ICD10-PCS/order_addenda_2027.txt` | Incremental additions (`Add:`) + header/code diff summary | 16.46 KiB / 117 lines | `c35205f4b295` |
| Format Spec (PDF) | `ICD10-PCS/icd10pcsOrderFile.pdf` | 1-page CMS specification of fixed-width columns & range rules | 179.30 KiB / 1 page | `7920f53b5e73` |
| Data Subdirectory | `ICD10-PCS/data/` | Currently empty directory (`0` files) | 0 bytes | — |

Unlike `ICD10-CM/data/` (which ships XML/XSD/PDF tabular lists, alphabetic indexes, and drug/neoplasm tables), this `ICD10-PCS` drop contains **only** the flat **Order File** (long and abbreviated titles) rather than the XML `icd10pcs_tables_2027.xml` / `icd10pcs_index_2027.xml` / `icd10pcs_definitions_2027.xml` artifacts.

---

## 2. File Format & Structural Data Model

### Fixed-Width Order File (`icd10pcs_order_2027.txt`)

Per `icd10pcsOrderFile.pdf`, every line represents one code or 3-character table header in official **tabular order** (line length min **85**, max **275** chars; spec cap 400 chars; 100% pure ASCII with `LF` line endings):

| 1-Based Pos | Length | Slice (0-based) | Field | Notes |
| --- | ---: | --- | --- | --- |
| `1`–`5` | 5 | `[0:5]` | `order_number` | Zero-padded 5-digit integer, strictly contiguous `00001`–`80271` |
| `6` | 1 | `[5:6]` | Blank | Always `' '` |
| `7`–`13` | 7 | `[6:13]` | `code` | Left-justified, space-padded to 7 chars (`'001    '` for headers; 7 chars for valid codes) |
| `14` | 1 | `[13:14]` | Blank | Always `' '` |
| `15` | 1 | `[14:15]` | `valid_flag` | `'0'` = 3-char header (not HIPAA-billable); `'1'` = 7-char valid HIPAA code |
| `16` | 1 | `[15:16]` | Blank | Always `' '` |
| `17`–`76` | 60 | `[16:76]` | `short_desc` | Space-padded to 60 chars; stripped length **8**–**60** chars (**7,220** rows hit 60 chars) |
| `77` | 1 | `[76:77]` | Blank | Always `' '` |
| `78`–EOL | var | `[77:]` | `long_desc` | Full descriptive title; length **8**–**198** chars (no leading/trailing whitespace) |

### Hierarchical & Multi-Axial Structure

```
ICD-10-PCS Order File (80,271 rows; 100% English, 34-char code alphabet)
  └── 17 Sections (Char 1: 0–9, B–D, F–H, X)
        └── 920 Table Headers (flag='0', length 3: Section + Body System + Root Operation/Type)
              └── 79,351 Valid Billable Codes (flag='1', length 7: all 7 axes populated)
```

- **34-character code alphabet**: `0123456789ABCDEFGHJKLMNPQRSTUVWXYZ` (letters `I` and `O` are omitted by ICD-10-PCS design to avoid confusion with `1` and `0`).
- **Strict tree contiguity & sort**:
  - Every 3-char header (`920`) has at least 1 valid 7-char code (`min = 1`, `max = 1,560` per table), and every valid code's 3-char prefix matches one of the `920` headers (`0` orphan headers, `0` orphan codes).
  - Each header immediately precedes all of its valid 7-char children in a single contiguous block (`0` discontiguous groups).
  - All `80,271` codes are strictly sorted in **ASCII lexicographical order** (`001` < `0016070` < ... < `XW143GC`).
- **Description uniqueness**:
  - All **79,351** valid `long_desc` strings are unique (`max dup = 1`).
  - All **79,351** valid `short_desc` strings are unique (`max dup = 1`).
  - All **920** header `long_desc` strings are unique (`max dup = 1`).
  - `short_desc == long_desc` on **22,331** rows (**21,540** valid codes + **791** headers); `short_desc` is abbreviated differently on the remaining **129** headers and **57,811** valid codes.

---

## 3. Section & Axis Findings (`icd10pcs_order_2027.txt`)

### Distribution Across the 17 Sections (Character 1)

| Char | Section Name | Order Range | Headers (`flag=0`) | Valid Codes (`flag=1`) | Share | Max Codes / Table |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| `0` | Medical and Surgical *(omitted in header text)* | `00001`–`69162` | 607 | 68,555 | 86.39% | 1,560 (`041`) |
| `1` | Obstetrics | `69163`–`69479` | 12 | 305 | 0.38% | 160 |
| `2` | Placement | `69480`–`70350` | 10 | 861 | 1.09% | 271 |
| `3` | Administration | `70351`–`71631` | 4 | 1,277 | 1.61% | 1,066 (`3E0`) |
| `4` | Measurement and Monitoring | `71632`–`72057` | 3 | 423 | 0.53% | 222 |
| `5` | Extracorporeal or Systemic Assistance and Performance | `72058`–`72126` | 3 | 66 | 0.08% | 40 |
| `6` | Extracorporeal or Systemic Therapies | `72127`–`72185` | 11 | 48 | 0.06% | 12 |
| `7` | Osteopathic | `72186`–`72286` | 1 | 100 | 0.13% | 100 |
| `8` | Other Procedures | `72287`–`72378` | 2 | 90 | 0.11% | 86 |
| `9` | Chiropractic | `72379`–`72469` | 1 | 90 | 0.11% | 90 |
| `B` | Imaging | `72470`–`75549` | 98 | 2,982 | 3.76% | 224 |
| `C` | Nuclear Medicine | `75550`–`76051` | 39 | 463 | 0.58% | 73 |
| `D` | Radiation Therapy | `76052`–`78165` | 57 | 2,057 | 2.59% | 168 |
| `F` | Physical Rehabilitation and Diagnostic Audiology | `78166`–`79593` | 14 | 1,414 | 1.78% | 502 |
| `G` | Mental Health | `79594`–`79633` | 12 | 28 | 0.04% | 9 |
| `H` | Substance Abuse Treatment | `79634`–`79699` | 7 | 59 | 0.07% | 13 |
| `X` | New Technology | `79700`–`80271` | 39 | 533 | 0.67% | 192 |
| **Total** | **17 sections** | `00001`–`80271` | **920** | **79,351** | **100.00%** | — |

### Section `0` (Medical and Surgical) Axes

- **31 Body Systems** (Char 2): `0` (`Central Nervous System and Cranial Nerves`) through `Y` (`Anatomical Regions, Lower Extremities`), excluding `A`, `E`, `I`, `O`, `Z`.
- **31 Root Operations** (Char 3): `0` (`Alteration`) through `Y` (`Transplantation`), excluding `A`, `E`, `I`, `O`, `Z`.
- **7 Approaches** (Char 5 across the `68,555` Section `0` codes):
  - `0` Open: **22,799**
  - `4` Percutaneous Endoscopic: **19,354**
  - `3` Percutaneous: **16,357**
  - `X` External: **4,311**
  - `8` Via Natural or Artificial Opening Endoscopic: **3,323**
  - `7` Via Natural or Artificial Opening: **2,395**
  - `F` Via Natural or Artificial Opening With Percutaneous Endoscopic Assistance: **16**
- **Largest 3-character tables**: `041` (`Lower Arteries, Bypass`, **1,560** codes), `047` (`Lower Arteries, Dilation`, **1,156**), `3E0` (`Administration, Physiological Systems and Anatomical Regions, Introduction`, **1,066**), `0D1` (`Gastrointestinal System, Bypass`, **1,045**), `037` (`Upper Arteries, Dilation`, **888**).
- **Description length extremes**:
  - Shortest valid `long_desc` (**8** chars): `GZFZZZZ` → `Hypnosis`
  - Longest valid `long_desc` (**198** chars): `X2VE3SA` → `Restriction of Descending Thoracic Aorta and Abdominal Aorta using Branched Intraluminal Device, Manufactured Integrated System, Four or More Arteries, Percutaneous Approach, New Technology Group 10`
  - Longest header `long_desc` (**104** chars): `F01` → `Physical Rehabilitation and Diagnostic Audiology, Rehabilitation, Motor and/or Nerve Function Assessment`

### Section `X` (New Technology) Groups

All **533** valid `X` codes carry a `New Technology Group <N>` suffix spanning Groups `2`–`12` (Groups `1` and `4` have `0` remaining codes in FY 2027):
- Group `2`: **9** | Group `3`: **5** | Group `5`: **20** | Group `6`: **25** | Group `7`: **54** | Group `8`: **59** | Group `9`: **47** | Group `10`: **129** | Group `11`: **106** | Group `12`: **79**.

---

## 4. Addenda Findings (`order_addenda_2027.txt`)

- **Structure**: Lines `1`–`95` use a 13-character action prefix (`'Add:         '`) followed by the same fixed-width layout (`[13:20]` 7-char code, `[21:81]` 60-char short title, `[82:]` long title); line `96` is blank; lines `97`–`117` hold the `Headers` and `Codes` summary blocks.
- **Counts**:
  - Headers: `918` → `920` (**+2** additions: `0SD` `Lower Joints, Extraction` and `X2F` `New Technology, Cardiovascular System, Fragmentation`; `0` deletions, `0` revisions).
  - Valid codes: `79,258` → `79,351` (**+93** additions; `0` deletions, `0` revisions).
  - Additions by section: `0` (**63**), `X` (**26**), `F` (**3**), `5` (**2**), `6` (**1**).
- **Already merged into `icd10pcs_order_2027.txt`**: All **95/95** `Add:` entries (both headers and all 93 codes) match `icd10pcs_order_2027.txt` verbatim on code, `short_desc`, and `long_desc` (`0` mismatches).
- **Group 12 scope**: Of the **79** `New Technology Group 12` codes in `icd10pcs_order_2027.txt`, **25** appear in `order_addenda_2027.txt` and **54** were already present in the `79,258`-code pre-addenda FY 2027 baseline.

---

## 5. Caveats & Gotchas

1. **Files sit in `ICD10-PCS/` rather than `ICD10-PCS/data/`**: `ICD10-PCS/data/` is empty, and the zip archive plus its 3 extracted files reside directly in `ICD10-PCS/`. Any future `icd10pcs/builder.py` should either relocate/read from `ICD10-PCS/data/` consistently or support the layout as staged.
2. **Header `long_desc` prefix inconsistency across sections**:
   - **Section `0`** headers omit `"Medical and Surgical, "` and begin directly with `<Body System>, <Root Operation>` (**537** 2-part headers; **23** 4-part headers for `Anatomical Regions, {General|Upper Extremities|Lower Extremities}, <Op>`; **47** 3-part headers for `Ear, Nose, Sinus, <Op>`).
   - **Sections `G` and `H`** omit the Body System `Z` label, producing 2-part headers (`GZ1` → `Mental Health, Psychological Tests`; `HZ2` → `Substance Abuse Treatment, Detoxification Services`).
   - **Section `X`** tables `X0Z` (`New Technology, Nervous System`) and `XEZ` (`New Technology, Physiological Systems and Anatomical Regions`) omit a Root Operation label, producing 2-part headers.
   - **All other sections** prepend `<Section>, <Body System>, <Root Operation/Type>` (with 4–5 comma parts when the body system itself contains commas, e.g., `B90`, `BH0`, `BR0`, `C91`, `D90`, `X9H`, `XHH`, `XHR`, `XKU`). Do **not** parse header levels with a naive `split(",")` without accounting for section `0` omission and internal commas in body-system names.
3. **Order-file-only release (no XML axis tables)**: Because only the Order File is present (not `icd10pcs_tables_2027.xml`), individual character-axis labels (Positions 4–7: Body Part, Approach, Device, Qualifier) are only available concatenated in `long_desc` / `short_desc` rather than as separate relational axis dictionaries.
4. **Range queries must follow `order_number` (per CMS spec)**: Although FY 2027 codes happen to sort in ASCII order, `icd10pcsOrderFile.pdf` explicitly specifies that code ranges (e.g., `0270-0273`) must be resolved via `[order_number_low, order_number_high]` rather than string comparisons on codes, and that `order_number` values are release-specific (not stable keys across fiscal years).
5. **Minor formatting artifacts in CMS source text**:
   - `order_addenda_2027.txt` has **2** `CRLF` lines (`96` and `107`) among `LF` lines, and its footer prints `918 headers in icd10pcs_order_2027.txt` / `79258 codes in icd10pcs_order_2027.txt` for both the prior and updated counts (copy-paste label quirk in the CMS addenda generator).
   - **4** `short_desc` entries contain double spaces (`BT1G0ZZ`, `BT1G1ZZ`, `BT1GYZZ`, `X0H009C`), and **5** `short_desc` entries contain a stray period in `'Insert Pace. Dual Cham ...'` (`0JH606Z`, `0JH636Z`, `0JH806Z`, `0JH836Z`, `0KHX06Z`). `short_desc` also uses `&`, `+`, `.`, and `=` (`<=18 hrs/day`), whereas `long_desc` contains `0` double spaces and uses only `(`, `)`, `,`, `-`, `/`, `<`, `>`.
6. **Language coverage**: All descriptions are **100% English** (same as SNOMED CT RF2 and ICD-10-CM FY 2027 in this workspace).
