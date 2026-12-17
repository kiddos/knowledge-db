# Vector Embedding Text Templates

This document describes the exact `search_doc` text templates used to build dense vector embeddings for each terminology in `knowledge-db`.

## How `search_doc` Is Encoded

During vector index construction, `build_corpus_vectors()` in `src/knowledge_db/hybrid.py` reads `SELECT search_doc FROM <summary_table> ORDER BY vec_idx` and passes the strings to `encode_corpus_to_memmap()`, which calls `embedder.encode_passages(...)` if defined, or `embedder.encode(...)` otherwise (`src/knowledge_db/embeddings.py`):

| Embedder Class | Model ID(s) | Prefix Applied to `search_doc` |
| --- | --- | --- |
| `GteMultilingualEmbedder` | `Alibaba-NLP/gte-multilingual-base` (default) | *(none — raw `search_doc`)* |
| `PubMedBertEmbedder` | `NeuML/pubmedbert-base-embeddings` | *(none — raw `search_doc`)* |
| `Qwen3Embedder` | `Qwen/Qwen3-Embedding-0.6B` | *(none — raw `search_doc`)* |
| `MultilingualE5Embedder` | `intfloat/multilingual-e5-small` | `"passage: "` |
| `EmbeddingGemma2Embedder` | `google/embeddinggemma-2` | `"title: none \| text: "` |

---

## Summary by Terminology

| Terminology | Summary Table | Builder Source | Indexed Scope |
| --- | --- | --- | --- |
| **SNOMED CT** | `concept_summary` | `src/knowledge_db/snomed/builder.py` | Active concepts (`concept.active = 1`) |
| **LOINC** | `loinc_summary` | `src/knowledge_db/loinc/builder.py` | All rows in `Loinc.csv` |
| **ICD-10-CM** | `icd10cm_summary` | `src/knowledge_db/icd10cm/builder.py` | Non-placeholder `<diag>` nodes |
| **ICD-10-PCS** | `icd10pcs_summary` | `src/knowledge_db/icd10pcs/builder.py` | All rows in Order File (3-char tables + 7-char codes) |
| **ICD-11 MMS** | `icd11_summary` | `src/knowledge_db/icd11/builder.py` | Category nodes (`class_kind == "category"`, `code != "_NOCODEASSIGNED"`) |
| **RxNorm** | `rxnorm_summary` | `src/knowledge_db/rxnorm/builder.py` | Active `SAB='RXNORM'` concepts (`SUPPRESS='N'`) |
| **HPO** | `term_summary` | `src/knowledge_db/hpo/builder.py` | Non-obsolete terms (`not is_obsolete`) |
| **UCUM** | `ucum_summary` | `src/knowledge_db/ucum/builder.py` | Prefixes, base/derived units, and common clinical/lab units |
| **HL7** | `hl7_summary` | `src/knowledge_db/hl7/builder.py` | All THO `CodeSystem` headers (`935`), `ValueSet` headers (`2,540`), and `CodeSystem` concepts (`20,476`) |

---

## 1. SNOMED CT

- **Builder**: `src/knowledge_db/snomed/builder.py` (lines 329–344)
- **Table**: `concept_summary`

### Template

Lines are joined with `"\n"`. Optional lines are omitted when their underlying values are empty:

```text
{preferred}
FSN: {fsn}
Tag: {sem_tag} | Branch: {top_hier}
Synonyms: {syn_1}; {syn_2}; ...
Parents: {parent_1}; {parent_2}; ...
Attributes: {type_name_1}: {value_name_1}; {type_name_2}: {value_name_2}; ...
Definition: {definition[:300]}
ICD-10: {code_1}, {code_2}, ...
```

### Field Rules

- `preferred`: Preferred term (`label_for(cid)`).
- `FSN: {fsn}`: Always included (falls back to `cid` if missing).
- `Tag: ... | Branch: ...`: Included if `sem_tag` or `top_hier` is non-empty.
- `Synonyms`: Up to `15` unique synonyms (case-insensitive deduplication, excluding `preferred`).
- `Parents`: Up to `8` direct `Is-A` parent preferred terms.
- `Attributes`: Up to `10` unique `"{type_name}: {value_name}"` defining attribute pairs.
- `Definition`: First `300` characters of the text definition, if present.
- `ICD-10`: Up to `4` mapped ICD-10 codes, if present.

---

## 2. LOINC

- **Builder**: `src/knowledge_db/loinc/builder.py` (lines 340–392)
- **Table**: `loinc_summary`

### Template

Lines are joined with `"\n"` (bilingual English + Traditional Chinese `zh-TW` converted via OpenCC `s2twp`):

```text
{LONG_COMMON_NAME or SHORTNAME or COMPONENT}
Short: {SHORTNAME} | Display: {DisplayName} | Consumer: {consumer_name}
Axes: Component={COMPONENT} | Property={PROPERTY} | Time={TIME_ASPCT} | System={SYSTEM} | Scale={SCALE_TYP} | Method={METHOD_TYP}
Class: {CLASS} ({classtype_label}) | Units: {EXAMPLE_UCUM_UNITS}
Hierarchy: {hier_parent_1}; {hier_parent_2}; ...
繁中軸線: 成分={zh_comp} | 檢體={zh_sys} | 性質={zh_prop} | 尺度={zh_scale} | 方法={zh_meth} | 類別={zh_cls}
```

### Field Rules

- **Line 1**: `LONG_COMMON_NAME`, falling back to `SHORTNAME`, then `COMPONENT`.
- **Line 2 (`Short` / `Display` / `Consumer`)**: Only non-empty fields that differ from `LONG_COMMON_NAME` are included, joined by `" | "`. Omitted if none qualify.
- **Line 3 (`Axes`)**: `Component`, `Property`, `Time`, `System`, and `Scale` are always included; `Method={METHOD_TYP}` is appended if non-empty.
- **Line 4 (`Class`)**: Always included; `| Units: {EXAMPLE_UCUM_UNITS}` is appended if non-empty.
- **Line 5 (`Hierarchy`)**: Up to `4` unique LOINC hierarchy parent labels, if present.
- **Line 6 (`繁中軸線`)**: Included if `zh_comp` or `zh_sys` is non-empty; `成分={zh_comp}` is always first, followed by non-empty `檢體`, `性質`, `尺度`, `方法`, and `類別` segments.
- `RELATEDNAMES2` and `zh_tw_related` are intentionally excluded from `search_doc` to avoid boilerplate dilution (they are indexed in `loinc_fts` and used during reranking).

---

## 3. ICD-10-CM

- **Builder**: `src/knowledge_db/icd10cm/builder.py` (lines 870–875)
- **Table**: `icd10cm_summary`

### Template

```text
{desc}
```

### Field Rules

- Kept as the standalone clinical `<desc>` so cross-lingual `zh-TW` dense embeddings are not diluted by boilerplate.
- Inclusion terms and index/drug/neoplasm synonyms are indexed in `icd10cm_fts` and included in rerank context instead.

---

## 4. ICD-10-PCS

- **Builder**: `src/knowledge_db/icd10pcs/builder.py` (line 420)
- **Table**: `icd10pcs_summary`

### Template

```text
{long_desc}
```

### Field Rules

- Uses the full `long_desc` from the CMS Order File.
- `short_desc` and section/body-system/root-operation axis labels are indexed in `icd10pcs_fts`.

---

## 5. ICD-11 MMS

- **Builder**: `src/knowledge_db/icd11/builder.py` (`_compose_search_doc`, lines 149–177)
- **Table**: `icd11_summary`

### Template

```text
{title_en}[ | {title_zh_tw}][; {extra_1}; {extra_2}; ...]
```

### Field Rules

- **Base**: `{title_en}`, with `" | {title_zh_tw}"` appended if `title_zh_tw` is non-empty and differs from `title_en` (case-insensitive).
- **Extras** (appended after `"; "` and joined by `"; "`):
  - `fsn_en` if non-empty and `fsn_en.lower() != title_en.lower()`.
  - `fsn_zh_tw` if non-empty and `fsn_zh_tw != title_zh_tw`.
  - If neither FSN extra was added, `is_residual` is true, and `parent_title_en` is non-empty: appends `parent_title_en` (plus `parent_title_zh_tw` if non-empty and `!= parent_title_en`).
- Exclusions, definitions, and inclusions are omitted from `search_doc` to avoid boilerplate dilution.

---

## 6. RxNorm

- **Builder**: `src/knowledge_db/rxnorm/builder.py` (lines 510–526)
- **Table**: `rxnorm_summary`

### Template

Parts are joined with `" | "`:

```text
{name}[ | {psn}][ | {alt_name_1}][ | {alt_name_2}]
```

### Field Rules

- `name`: Always included first.
- `psn` (Prescribable Name): Appended if non-empty and `psn.lower() != name.lower()`.
- `alt_name_1`, `alt_name_2`: Only when `tty` is `"IN"`, `"PIN"`, or `"MIN"`, up to `2` unique alternative strings from `ATC` (`TTY` in `{"IN", "PT", "RXN_IN", "RXN_PT"}`) or `SNOMEDCT_US` (`TTY == "PT"`) are appended (case-insensitive deduplication).

---

## 7. HPO (Human Phenotype Ontology)

- **Builder**: `src/knowledge_db/hpo/builder.py` (`_build_search_doc`, lines 259–277)
- **Table**: `term_summary`

### Template

Parts are joined with `"; "`:

```text
{term.name}[; {syn_1}; {syn_2}; ...]
```

### Field Rules

- Starts with `term.name`.
- Appends synonyms where `scope == "EXACT"` or `syn_type == "layperson"`, deduplicated case-insensitively after stripping whitespace.
- Broad/narrow/related synonyms, definitions, and comments are reserved for `rerank_doc` and `hpo_fts`.

---

## 8. UCUM (Unified Code for Units of Measure)

- **Builder**: `src/knowledge_db/ucum/builder.py` (lines 404–510)
- **Table**: `ucum_summary`

`search_doc` uses one of three templates depending on the entry category:

### Prefixes (`prefix:{code}`)

```text
UCUM prefix {name} ({code}[, symbol {print_symbol}]): factor {value_str}
```

### Base & Derived Units (`unit:{code}`)

```text
UCUM {entry_type} {names_joined} ({code}[, symbol {print_symbol}]) — {property} [{class_name}]
```

- `names_joined`: `" / ".join(names)` if `names` is non-empty, otherwise `primary_name`.

### Common Clinical / Lab Unit Expressions (`common:{row_num}`)

```text
UCUM common unit {description} ({code})
```

### Field Rules

- `[, symbol {print_symbol}]` is included only when `print_symbol` is non-empty.
- Case-insensitive codes, unit definitions, flags (`metric`, `arbitrary`, `special`), and comments are reserved for `rerank_doc` and `ucum_fts`.

---

## 9. HL7 Terminology (THO 7.5.0)

- **Builder**: `src/knowledge_db/hl7/builder.py` (`build_hl7_sqlite`)
- **Table**: `hl7_summary`

`search_doc` uses one of three templates depending on `entry_type`:

### CodeSystem Headers (`codesystem:{cs_id}`)

```text
HL7 CodeSystem: {title} ({cs_id})[ | Domain: {domain}][ | OID: {oid}]
[Description: {description[:250]}]
```

### ValueSet Headers (`valueset:{vs_id}`)

```text
HL7 ValueSet: {title} ({vs_id})[ | Domain: {domain}][ | OID: {oid}][ | Systems: {sys_1}, ...]
[Description: {description[:250]}]
```

### CodeSystem Concepts (`concept:{cs_id}#{code}`)

```text
{display or code} ({code}) | {cs_title} ({cs_id})
[Designations: {desig_1}; {desig_2}; ...]
[Parents: {parent_1}; {parent_2}; ...]
[Definition: {definition[:250]}]
```

### Field Rules

- `Domain`: Included when `domain != "other"` (`v2`, `v3`, `cda`, `fhir`, `unified`).
- `Systems` (ValueSets): Up to `3` distinct included CodeSystem titles/names.
- `Designations` (Concepts): Up to `6` deduplicated `en` / `zh` designations (excluding `display`). Non-`en`/`zh` designations (e.g., `de`, `nl`, `fr`, `it`, `pl`, `es`, `ru`), full definitions (`<=600` chars), and `v2-where-used` metadata are indexed in `hl7_fts` and included in `rerank_doc`.
- `Parents` (Concepts): Up to `4` unified parent labels (from both nested `concept.concept` and `subsumedBy` properties).
- `Description` / `Definition`: Normalized whitespace, word-boundary truncated at `250` characters.
