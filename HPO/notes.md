# Human Phenotype Ontology (HPO `2026-12-09`) Data Exploration Notes

- **Dataset root**: `HPO/data/` (**105.53 MiB** / **110,652,043 bytes** total on disk across **3** release files)
- **Release version**: `hp/releases/2026-12-09` (`owl:versionInfo "2026-12-09"`, root term `IAO:0000700 HP:0000001` "All")
- **Inventory scale**:
  - **20,606** total `HP:` classes (**19,999** active, **607** obsolete)
  - **24,546** active `is_a` edges forming a single-root, cycle-free DAG (`0` dangling edges, `0` unreachable active terms, max depth `16`)
  - **3,991** `alt_id` aliases, **26,487** synonyms across **11,587** active terms, **17,546** textual definitions (**87.7%** of active terms), and **651** external `xref`s across **560** active terms
- **Documentation**: [Human Phenotype Ontology Documentation](https://obophenotype.github.io/human-phenotype-ontology/)

---

## 1. File Catalog & Format Comparison

| File | Path | Format | Size | Lines | SHA-256 (prefix) | Scope |
| --- | --- | --- | ---: | ---: | --- | --- |
| `hp.obo` | `HPO/data/hp.obo` | OBO `1.2` flat text | 10.45 MiB (10,958,642 B) | 194,773 | `af1b95a96840e915...` | `20,606` `HP:` terms, `3` typedefs, `1` subsetdef, `6` synonymtypedefs |
| `hp.json` | `HPO/data/hp.json` | OBO Graphs JSON | 21.06 MiB (22,079,181 B) | 531,645 | `2f2b06e78020bb00...` | `20,656` nodes (`20,606` `HP:` classes + `46` properties + `4` metadata), `24,546` `is_a` edges, `1` propertyChainAxiom |
| `hp.owl` | `HPO/data/hp.owl` | OWL RDF/XML | 74.02 MiB (77,614,220 B) | 1,233,357 | `1cf2066da5a10927...` | `32,949` named classes (`20,606` `HP:` + `12,343` imported external classes), `237` object properties, `126` annotation properties |

### Format Equivalence & Differences

- **`hp.obo` vs. `hp.json`**: **100% identical** on all `HP:` terms (`20,606 / 20,606` IDs match, `0` missing in either direction, `0` label mismatches, and `24,546` `is_a` edges in both). Neither `hp.obo` nor `hp.json` carries EQ logical definitions (`logicalDefinitionAxioms: 0` in `hp.json`, `relationship` edges: `0` in `hp.obo`).
- **`hp.owl`**: The full OWL edition includes **12,343** imported external ontology classes used in logical axioms (`owl:equivalentClass`) and property hierarchies, plus **4** deprecated imported classes (`611` total `owl:deprecated` classes vs. `607` obsolete `HP:` terms):
  - `UBERON`: **5,646** (anatomy)
  - `GO`: **2,451** (biological processes / cellular components)
  - `CHEBI`: **1,972** (chemical entities)
  - `CL`: **1,230** (cell types)
  - `PATO`: **567** (phenotypic qualities)
  - `PR`: **321** (proteins)
  - `MPATH`: **75** (mouse pathology)
  - `NBO`: **64** (neurobehavior)
  - `HsapDv`: **16** (human developmental stages)
  - `RO`: **1** (Relation Ontology)

> **Takeaway for indexing**: `hp.obo` (or `hp.json`) is the clean, self-contained source for HPO term search, hierarchy traversal, synonyms, definitions, and xrefs without needing an OWL reasoner.

---

## 2. Ontology Structure & DAG Topology (`hp.obo`)

### Active vs. Obsolete Terms & `alt_id` Aliases

- **Total `HP:` terms**: **20,606**
  - **Active terms**: **19,999** (`97.05%`)
  - **Obsolete terms (`is_obsolete: true`)**: **607** (`2.95%`)
    - With `replaced_by`: **526** (`86.7%`)
    - With `consider`: **81** (`13.3%`)
    - With neither `replaced_by` nor `consider`: **0**
- **`alt_id` aliases**: **3,991** total (`3,991` unique, `0` multi-target collisions).
  - **Caveat**: **546** of the `3,991` `alt_id`s also appear as `is_obsolete: true` `[Term]` stanzas in `hp.obo` (e.g., `HP:0001425`, `HP:0010985`, `HP:0001452`), while the remaining **3,445** `alt_id`s exist solely as `alt_id:` tags on surviving active terms. Any SQLite alias/redirect table should deduplicate or prioritize `alt_id` -> surviving `id` alongside `replaced_by`/`consider`.

### Hierarchy & Multiple Inheritance

- **Acyclicity & Reachability**: Verified DAG (`is_directed_acyclic_graph = True`), **24,546** active `is_a` edges, `0` dangling `is_a` parents, `0` unreachable active terms from `HP:0000001` ("All").
- **Leaf vs. Internal**: **13,964** leaf terms (`69.8%`) and **6,035** internal terms (`30.2%`).
- **Max depth from `HP:0000001`**: **16** hops; max direct children on a single term: **195**.
- **Multiple inheritance (parents per active term)**:
  - `0` parents: **1** (`HP:0000001` root)
  - `1` parent: **16,147** (`80.7%`)
  - `2` parents: **3,199** (`16.0%`)
  - `3` parents: **609** (`3.0%`)
  - `4` parents: **41** (`0.2%`)
  - `5` parents: **2** (`0.01%`)
  - Total multi-parent terms (`>= 2` parents): **3,851** (`19.3%`)

### Top-Level Branches (Direct Children of `HP:0000001`)

| HPO ID | Branch Name | Subtree Terms | Leaf Terms | Max Depth |
| --- | --- | ---: | ---: | ---: |
| `HP:0000118` | Phenotypic abnormality | 19,254 | 13,337 | 15 |
| `HP:0012823` | Clinical modifier | 385 | 331 | 5 |
| `HP:0032443` | Past medical history | 208 | 185 | 3 |
| `HP:0020228` | Biospecimen phenotypic feature | 94 | 69 | 6 |
| `HP:0000005` | Mode of inheritance | 41 | 30 | 3 |
| `HP:0032223` | Blood group | 9 | 6 | 2 |
| `HP:0040279` | Frequency | 7 | 6 | 1 |

#### Organ-System Sub-Branches Under `HP:0000118` ("Phenotypic abnormality", 23 direct children)

- `HP:0033127` Abnormality of the musculoskeletal system (**4,784**)
- `HP:0040064` Abnormality of limbs (**3,029**)
- `HP:0000707` Abnormality of the nervous system (**2,831**)
- `HP:0001939` Abnormality of metabolism/homeostasis (**2,494**)
- `HP:0002715` Abnormality of the immune system (**1,790**)
- `HP:0000119` Abnormality of the genitourinary system (**1,715**)
- `HP:0001626` Abnormality of the cardiovascular system (**1,510**)
- `HP:0000152` Abnormality of head or neck (**1,493**)
- `HP:0000478` Abnormality of the eye (**1,225**)
- `HP:0001574` Abnormality of the integument (**1,131**)
- `HP:0001871` Abnormality of blood and blood-forming tissues (**921**)
- `HP:0025031` Abnormality of the digestive system (**910**)
- `HP:0002664` Neoplasm (**715**)
- `HP:0002086` Abnormality of the respiratory system (**668**)
- `HP:0000818` Abnormality of the endocrine system (**475**)
- `HP:0000598` Abnormality of the ear (**314**)
- `HP:0025354` Abnormal cellular phenotype (**307**)
- `HP:0001197` Abnormality of prenatal development or birth (**301**)
- `HP:0025142` Constitutional symptom (**160**)
- `HP:0001507` Growth abnormality (**103**)
- `HP:0000769` Abnormality of the breast (**56**)
- `HP:0001608` Abnormality of the voice (**28**)
- `HP:0045027` Abnormality of the thoracic cavity (**7**)

*(Note: Subtree counts sum to more than `19,254` because `3,851` terms have multiple parents across branches.)*

---

## 3. Textual Annotations, Synonyms & Cross-References

- **Language**: **100% English** (`19,998 / 19,999` active term names are pure ASCII; only `HP:5200418` `Folie à deux` contains non-ASCII characters).
- **Definitions & Comments**: **17,546** active terms (`87.7%`) have a `def`, and **4,768** (`23.8%`) have a `comment`.
- **Synonyms**: **26,487** synonyms across **11,587** active terms (`57.9%`):
  - **Scopes**: `EXACT` (**23,882**), `RELATED` (**1,502**), `BROAD` (**562**), `NARROW` (**541**).
  - **Synonym types (`synonymtypedef`)**: `layperson` (**8,066**), `uk_spelling` (**1,076**), `abbreviation` (**623**), `plural_form` (**191**), `allelic_requirement` (**6**), `obsolete_synonym` (**4**).
  - The `layperson` synonyms are especially valuable for patient-facing / non-specialist queries.
- **Subsets**: Only `secondary_consequence` (**7** terms).
- **Cross-references (`xref`)**: **651** total xrefs across **560** active terms (`2.8%`):
  - Top prefixes: `Fyler` (**222**), `NCIT` (**221**), `MEDDRA` (**92**), `ICD-10` (**38**, plus `ICD10`: **1**), `PMID` (**32**), `EPCC` (**13**), `MP` (**10**), `ORPHA` (**6**), `MPATH` (**4**), `ICD-O` (**3**), `ICD-9` (**3**, plus `ICD9`: **1**), `DOID` (**2**), `COHD` (**1**), `EFO` (**1**), `MONDO` (**1**).
  - **ICD-10-CM DB overlap**: Out of **29** unique `ICD-10:*` codes in `hp.obo`, **28** match `ICD10-CM/db/icd10cm_2027.sqlite` (`diag.code`). The single unmatched xref is `HP:0011671` (*Interrupted inferior vena cava with azygous continuation*), which has a typo `ICD-10:26.8` (missing `Q` prefix for `Q26.8`).
  - **Note on UMLS / SNOMED CT**: `hp.obo` `2026-12-09` contains **0** `UMLS` or `SNOMEDCT_US` xrefs.

---

## 4. Exploration Scripts (`HPO/scripts/`)

- `HPO/scripts/hpo_common.py`: Shared paths and parsers (`parse_obo`, `load_hp_json`, `iri_to_curie`).
- `HPO/scripts/inspect_catalog.py`: File inventory (sizes, line counts, SHA-256) and top-level comparison across `hp.obo`, `hp.json`, and `hp.owl`.
- `HPO/scripts/profile_hpo.py`: Full quantitative profile (obsoletes, `alt_id` collisions, DAG topology, branch sizes, synonym scopes/types, xrefs, and `ICD10-CM` overlap).
- `HPO/scripts/lookup_hpo.py`: CLI term inspector and substring search on `hp.obo` (e.g., `.venv/bin/python HPO/scripts/lookup_hpo.py HP:0000003`).
