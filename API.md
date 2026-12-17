# Knowledge DB REST API Reference

Base URL (default): `http://127.0.0.1:8000`

Interactive OpenAPI / Swagger UI is available at `http://127.0.0.1:8000/docs`.

> **Note:** If `HTTP_PROXY` / `HTTPS_PROXY` is set in your shell, pass `--noproxy 127.0.0.1` to `curl` or use `httpx.Client(trust_env=False)` in Python.

---

## Table of Contents

- [System & Metadata](#system--metadata)
  - [`GET /health`](#get-health)
  - [`GET /api/v1/models`](#get-apiv1models)
  - [`GET /api/v1/stats`](#get-apiv1stats)
- [SNOMED-CT](#snomed-ct)
  - [`POST /api/v1/snomed/query`](#post-apiv1snomedquery)
  - [`GET /api/v1/snomed/concepts/{sctid}`](#get-apiv1snomedconceptssctid)
  - [`GET /api/v1/snomed/concepts/{sctid}/hierarchy`](#get-apiv1snomedconceptssctidhierarchy)
  - [`GET /api/v1/snomed/maps/icd10/{icd10_code}`](#get-apiv1snomedmapsicd10icd10_code)
- [LOINC](#loinc)
  - [`POST /api/v1/loinc/query`](#post-apiv1loincquery)
  - [`GET /api/v1/loinc/codes/{loinc_num}`](#get-apiv1loinccodesloinc_num)
  - [`GET /api/v1/loinc/panels/{loinc_num}`](#get-apiv1loincpanelsloinc_num)
  - [`GET /api/v1/loinc/maps/snomed/{sctid}`](#get-apiv1loincmapssnomedsctid)
- [ICD-10-CM](#icd-10-cm)
  - [`POST /api/v1/icd10cm/query`](#post-apiv1icd10cmquery)
  - [`GET /api/v1/icd10cm/codes/{code}`](#get-apiv1icd10cmcodescode)
  - [`GET /api/v1/icd10cm/codes/{code}/hierarchy`](#get-apiv1icd10cmcodescodehierarchy)
  - [`GET /api/v1/icd10cm/conversion/{code}`](#get-apiv1icd10cmconversioncode)
  - [`GET /api/v1/icd10cm/drugs`](#get-apiv1icd10cmdrugs)
  - [`GET /api/v1/icd10cm/neoplasms`](#get-apiv1icd10cmneoplasms)
- [ICD-10-PCS](#icd-10-pcs)
  - [`POST /api/v1/icd10pcs/query`](#post-apiv1icd10pcsquery)
  - [`GET /api/v1/icd10pcs/codes/{code}`](#get-apiv1icd10pcscodescode)
  - [`GET /api/v1/icd10pcs/codes/{code}/hierarchy`](#get-apiv1icd10pcscodescodehierarchy)
  - [`GET /api/v1/icd10pcs/range`](#get-apiv1icd10pcsrange)
  - [`GET /api/v1/icd10pcs/addenda`](#get-apiv1icd10pcsaddenda)
- [RxNorm](#rxnorm)
  - [`POST /api/v1/rxnorm/query`](#post-apiv1rxnormquery)
  - [`GET /api/v1/rxnorm/codes/{rxcui}`](#get-apiv1rxnormcodesrxcui)
  - [`GET /api/v1/rxnorm/codes/{rxcui}/relations`](#get-apiv1rxnormcodesrxcuirelations)
  - [`GET /api/v1/rxnorm/ndc/{ndc}`](#get-apiv1rxnormndcndc)
  - [`GET /api/v1/rxnorm/maps/snomed/{sctid}`](#get-apiv1rxnormmapssnomedsctid)
  - [`GET /api/v1/rxnorm/maps/atc/{atc_code}`](#get-apiv1rxnormmapsatcatc_code)
- [UCUM](#ucum)
  - [`POST /api/v1/ucum/query`](#post-apiv1ucumquery)
  - [`GET /api/v1/ucum/codes/{code}`](#get-apiv1ucumcodescode)
  - [`GET /api/v1/ucum/validate`](#get-apiv1ucumvalidate)
  - [`GET /api/v1/ucum/convert`](#get-apiv1ucumconvert)
  - [`GET /api/v1/ucum/prefixes`](#get-apiv1ucumprefixes)
  - [`GET /api/v1/ucum/classes`](#get-apiv1ucumclasses)
- [ICD-11](#icd-11)
  - [`POST /api/v1/icd11/query`](#post-apiv1icd11query)
  - [`GET /api/v1/icd11/chapters`](#get-apiv1icd11chapters)
  - [`GET /api/v1/icd11/codes/{code}`](#get-apiv1icd11codescode)
  - [`GET /api/v1/icd11/codes/{code}/hierarchy`](#get-apiv1icd11codescodehierarchy)
  - [`GET /api/v1/icd11/entities/{entity_id}`](#get-apiv1icd11entitiesentity_id)
  - [`GET /api/v1/icd11/postcoordination`](#get-apiv1icd11postcoordination)
- [HL7 Terminology (THO 7.5.0)](#hl7-terminology-tho-750-endpoints)
  - [`POST /api/v1/hl7/query`](#post-apiv1hl7query-alias-post-hl7query)
  - [`GET /api/v1/hl7/codesystems/{cs_id}`](#get-apiv1hl7codesystemscs_id)
  - [`GET /api/v1/hl7/codesystems/{cs_id}/concepts/{code}`](#get-apiv1hl7codesystemscs_idconceptscode)
  - [`GET /api/v1/hl7/codesystems/{cs_id}/concepts/{code}/hierarchy`](#get-apiv1hl7codesystemscs_idconceptscodehierarchy)
  - [`GET /api/v1/hl7/valuesets/{vs_id}`](#get-apiv1hl7valuesetsvs_id)
  - [`GET /api/v1/hl7/valuesets/{vs_id}/expand`](#get-apiv1hl7valuesetsvs_idexpand)
  - [`GET /api/v1/hl7/v2-tables/{table_id}`](#get-apiv1hl7v2-tablestable_id)
  - [`GET /api/v1/hl7/oid/{oid_or_uri}`](#get-apiv1hl7oidoid_or_uri)
- [Error Responses](#error-responses)

---

## System & Metadata

### `GET /health`

Returns service health, active embedding/reranker models, database readiness flags, and available vector indexes.

**Response (`200 OK`)**

```json
{
  "status": "ok",
  "embed_model": "Alibaba-NLP/gte-multilingual-base",
  "rerank_model": "Qwen/Qwen3-Reranker-0.6B",
  "snomed_ready": true,
  "loinc_ready": true,
  "icd10cm_ready": true,
  "icd10pcs_ready": true,
  "rxnorm_ready": true,
  "ucum_ready": true,
  "icd11_ready": true,
  "available_models": {
    "default_embed_model": "Alibaba-NLP/gte-multilingual-base",
    "snomed": [
      {
        "model_id": "Alibaba-NLP/gte-multilingual-base",
        "usearch_path": "/storage/knowledge-db/SNOMED-CT/db/snomed_20261201.Alibaba-NLP__gte-multilingual-base.usearch",
        "vectors_path": "/storage/knowledge-db/SNOMED-CT/db/snomed_20261201.Alibaba-NLP__gte-multilingual-base.vectors.f16.npy",
        "ndim": 768,
        "count": 389089,
        "legacy": false
      }
    ],
    "loinc": [
      {
        "model_id": "Alibaba-NLP/gte-multilingual-base",
        "usearch_path": "/storage/knowledge-db/LOINC/db/loinc_2.83.Alibaba-NLP__gte-multilingual-base.usearch",
        "vectors_path": "/storage/knowledge-db/LOINC/db/loinc_2.83.Alibaba-NLP__gte-multilingual-base.vectors.f16.npy",
        "ndim": 768,
        "count": 112405,
        "legacy": false
      },
      {
        "model_id": "NeuML/pubmedbert-base-embeddings",
        "usearch_path": "/storage/knowledge-db/LOINC/db/loinc_2.83.NeuML__pubmedbert-base-embeddings.usearch",
        "vectors_path": "/storage/knowledge-db/LOINC/db/loinc_2.83.NeuML__pubmedbert-base-embeddings.vectors.f16.npy",
        "ndim": 768,
        "count": 112405,
        "legacy": false
      }
    ],
    "icd10cm": [
      {
        "model_id": "Alibaba-NLP/gte-multilingual-base",
        "usearch_path": "/storage/knowledge-db/ICD10-CM/db/icd10cm_2027.Alibaba-NLP__gte-multilingual-base.usearch",
        "vectors_path": "/storage/knowledge-db/ICD10-CM/db/icd10cm_2027.Alibaba-NLP__gte-multilingual-base.vectors.f16.npy",
        "ndim": 768,
        "count": 46780,
        "legacy": false
      },
      {
        "model_id": "NeuML/pubmedbert-base-embeddings",
        "usearch_path": "/storage/knowledge-db/ICD10-CM/db/icd10cm_2027.NeuML__pubmedbert-base-embeddings.usearch",
        "vectors_path": "/storage/knowledge-db/ICD10-CM/db/icd10cm_2027.NeuML__pubmedbert-base-embeddings.vectors.f16.npy",
        "ndim": 768,
        "count": 46780,
        "legacy": false
      }
    ],
    "icd10pcs": [
      {
        "model_id": "Alibaba-NLP/gte-multilingual-base",
        "usearch_path": "/storage/knowledge-db/ICD10-PCS/db/icd10pcs_2027.Alibaba-NLP__gte-multilingual-base.usearch",
        "vectors_path": "/storage/knowledge-db/ICD10-PCS/db/icd10pcs_2027.Alibaba-NLP__gte-multilingual-base.vectors.f16.npy",
        "ndim": 768,
        "count": 80271,
        "legacy": false
      },
      {
        "model_id": "NeuML/pubmedbert-base-embeddings",
        "usearch_path": "/storage/knowledge-db/ICD10-PCS/db/icd10pcs_2027.NeuML__pubmedbert-base-embeddings.usearch",
        "vectors_path": "/storage/knowledge-db/ICD10-PCS/db/icd10pcs_2027.NeuML__pubmedbert-base-embeddings.vectors.f16.npy",
        "ndim": 768,
        "count": 80271,
        "legacy": false
      }
    ],
    "rxnorm": [
      {
        "model_id": "Alibaba-NLP/gte-multilingual-base",
        "usearch_path": "/storage/knowledge-db/RxNORM/db/rxnorm_20261207.Alibaba-NLP__gte-multilingual-base.usearch",
        "vectors_path": "/storage/knowledge-db/RxNORM/db/rxnorm_20261207.Alibaba-NLP__gte-multilingual-base.vectors.f16.npy",
        "ndim": 768,
        "count": 125553,
        "legacy": false
      }
    ]
  }
}
```

---

### `GET /api/v1/models`

Lists the default embedding model and all built USearch vector indexes per terminology.

**Response (`200 OK`)**

```json
{
  "default_embed_model": "Alibaba-NLP/gte-multilingual-base",
  "snomed": [
    {
      "model_id": "Alibaba-NLP/gte-multilingual-base",
      "usearch_path": "/storage/knowledge-db/SNOMED-CT/db/snomed_20261201.Alibaba-NLP__gte-multilingual-base.usearch",
      "vectors_path": "/storage/knowledge-db/SNOMED-CT/db/snomed_20261201.Alibaba-NLP__gte-multilingual-base.vectors.f16.npy",
      "ndim": 768,
      "count": 389089,
      "legacy": false
    }
  ],
  "loinc": [
    {
      "model_id": "Alibaba-NLP/gte-multilingual-base",
      "usearch_path": "/storage/knowledge-db/LOINC/db/loinc_2.83.Alibaba-NLP__gte-multilingual-base.usearch",
      "vectors_path": "/storage/knowledge-db/LOINC/db/loinc_2.83.Alibaba-NLP__gte-multilingual-base.vectors.f16.npy",
      "ndim": 768,
      "count": 112405,
      "legacy": false
    },
    {
      "model_id": "NeuML/pubmedbert-base-embeddings",
      "usearch_path": "/storage/knowledge-db/LOINC/db/loinc_2.83.NeuML__pubmedbert-base-embeddings.usearch",
      "vectors_path": "/storage/knowledge-db/LOINC/db/loinc_2.83.NeuML__pubmedbert-base-embeddings.vectors.f16.npy",
      "ndim": 768,
      "count": 112405,
      "legacy": false
    }
  ],
  "icd10cm": [
    {
      "model_id": "Alibaba-NLP/gte-multilingual-base",
      "usearch_path": "/storage/knowledge-db/ICD10-CM/db/icd10cm_2027.Alibaba-NLP__gte-multilingual-base.usearch",
      "vectors_path": "/storage/knowledge-db/ICD10-CM/db/icd10cm_2027.Alibaba-NLP__gte-multilingual-base.vectors.f16.npy",
      "ndim": 768,
      "count": 46780,
      "legacy": false
    },
    {
      "model_id": "NeuML/pubmedbert-base-embeddings",
      "usearch_path": "/storage/knowledge-db/ICD10-CM/db/icd10cm_2027.NeuML__pubmedbert-base-embeddings.usearch",
      "vectors_path": "/storage/knowledge-db/ICD10-CM/db/icd10cm_2027.NeuML__pubmedbert-base-embeddings.vectors.f16.npy",
      "ndim": 768,
      "count": 46780,
      "legacy": false
    }
  ],
  "icd10pcs": [
    {
      "model_id": "Alibaba-NLP/gte-multilingual-base",
      "usearch_path": "/storage/knowledge-db/ICD10-PCS/db/icd10pcs_2027.Alibaba-NLP__gte-multilingual-base.usearch",
      "vectors_path": "/storage/knowledge-db/ICD10-PCS/db/icd10pcs_2027.Alibaba-NLP__gte-multilingual-base.vectors.f16.npy",
      "ndim": 768,
      "count": 80271,
      "legacy": false
    },
    {
      "model_id": "NeuML/pubmedbert-base-embeddings",
      "usearch_path": "/storage/knowledge-db/ICD10-PCS/db/icd10pcs_2027.NeuML__pubmedbert-base-embeddings.usearch",
      "vectors_path": "/storage/knowledge-db/ICD10-PCS/db/icd10pcs_2027.NeuML__pubmedbert-base-embeddings.vectors.f16.npy",
      "ndim": 768,
      "count": 80271,
      "legacy": false
    }
  ],
  "rxnorm": [
    {
      "model_id": "Alibaba-NLP/gte-multilingual-base",
      "usearch_path": "/storage/knowledge-db/RxNORM/db/rxnorm_20261207.Alibaba-NLP__gte-multilingual-base.usearch",
      "vectors_path": "/storage/knowledge-db/RxNORM/db/rxnorm_20261207.Alibaba-NLP__gte-multilingual-base.vectors.f16.npy",
      "ndim": 768,
      "count": 125553,
      "legacy": false
    }
  ]
}
```

---

### `GET /api/v1/stats`

Returns summary counts and distributions for SNOMED-CT, LOINC, ICD-10-CM, ICD-10-PCS, and RxNorm.

**Response (`200 OK`)** *(abbreviated `branches` list)*

```json
{
  "snomed": {
    "total_concepts": 541388,
    "active_concepts_indexed": 389089,
    "branches": [
      {
        "branch": "Clinical finding",
        "count": 129964
      },
      {
        "branch": "Procedure",
        "count": 63049
      },
      {
        "branch": "Body structure",
        "count": 46145
      }
    ]
  },
  "loinc": {
    "total_terms": 112405,
    "statuses": [
      {
        "status": "ACTIVE",
        "count": 99737
      },
      {
        "status": "TRIAL",
        "count": 5436
      },
      {
        "status": "DEPRECATED",
        "count": 5008
      },
      {
        "status": "DISCOURAGED",
        "count": 2224
      }
    ],
    "classtypes": [
      {
        "classtype": "1",
        "count": 69651
      },
      {
        "classtype": "2",
        "count": 28786
      },
      {
        "classtype": "3",
        "count": 1161
      },
      {
        "classtype": "4",
        "count": 12807
      }
    ]
  },
  "icd10cm": {
    "release_version": "2027",
    "chapters": 22,
    "sections": 297,
    "total_diag_nodes": 47025,
    "placeholder_nodes": 245,
    "indexed_nodes": 46780,
    "leaf_nodes": 36449,
    "billable_codes": 74955,
    "seven_chr_defs": 508,
    "index_entries": 84120,
    "drug_rows": 7313,
    "neoplasm_rows": 1895,
    "conversion_rows": 6074,
    "vectors": 46780
  },
  "icd10pcs": {
    "release_version": "2027",
    "sections": 17,
    "tables": 920,
    "headers": 920,
    "valid_codes": 79351,
    "total_records": 80271,
    "addenda_rows": 95,
    "vectors": 80271
  },
  "rxnorm": {
    "release_version": "RXNORM_20AA_261207F",
    "total_concepts": 230946,
    "active_concepts": 125553,
    "prescribable_concepts": 82013,
    "ndc_links": 527638,
    "rel_edges": 1690010,
    "vectors": 125553,
    "tty_counts": [
      {
        "tty": "SCD",
        "count": 17669
      },
      {
        "tty": "IN",
        "count": 14732
      },
      {
        "tty": "SCDC",
        "count": 14459
      }
    ]
  }
}
```

---

## SNOMED-CT

### `POST /api/v1/snomed/query`

Alias: `POST /snomed/query`

Hybrid bilingual (English / Traditional Chinese) search over active SNOMED-CT concepts.

**Request Body**

```json
{
  "text": "第二型糖尿病",
  "k": 2,
  "semantic_tag": "disorder",
  "top_hierarchy": null,
  "has_icd10": null,
  "rerank": false,
  "rerank_candidates": 40,
  "embed_model": null
}
```

**Response (`200 OK`)**

```json
{
  "terminology": "SNOMED-CT",
  "query": "第二型糖尿病",
  "k": 2,
  "reranked": false,
  "embed_model": "Alibaba-NLP/gte-multilingual-base",
  "count": 2,
  "results": [
    {
      "code": "44054006",
      "preferred_term": "Type 2 diabetes mellitus",
      "fsn": "Diabetes mellitus type 2 (disorder)",
      "semantic_tag": "disorder",
      "top_hierarchy": "Clinical finding",
      "score": 0.028021,
      "scores": {
        "dense": 0.686209,
        "lexical": null,
        "rrf": 0.028021,
        "rerank": null,
        "exact_match": false
      },
      "synonyms": [
        "Diabetes mellitus type II",
        "Diabetes mellitus type 2",
        "Type II diabetes mellitus",
        "T2DM - diabetes mellitus type 2"
      ],
      "parents": [
        {
          "id": "73211009",
          "term": "Diabetes mellitus"
        }
      ],
      "icd10_maps": [
        "E11.9"
      ],
      "definition": ""
    },
    {
      "code": "422014003",
      "preferred_term": "Disorder due to type 2 diabetes mellitus",
      "fsn": "Disorder due to type 2 diabetes mellitus (disorder)",
      "semantic_tag": "disorder",
      "top_hierarchy": "Clinical finding",
      "score": 0.025019,
      "scores": {
        "dense": 0.662782,
        "lexical": null,
        "rrf": 0.025019,
        "rerank": null,
        "exact_match": false
      },
      "synonyms": [
        "Disorder due to type II diabetes mellitus"
      ],
      "parents": [
        {
          "id": "74627003",
          "term": "Complication due to diabetes mellitus"
        }
      ],
      "icd10_maps": [
        "E11.8"
      ],
      "definition": ""
    }
  ]
}
```

---

### `GET /api/v1/snomed/concepts/{sctid}`

Returns full details for a SNOMED-CT concept (active or retired), including descriptions, `Is-A` ancestors/descendants, defining attributes, ICD-10/simple maps, and inactivation/association links.

**Query Parameters**
- `max_depth` (int, default `3`, range `1..6`)
- `descendant_limit` (int, default `50`, range `1..200`)

**Example Request**

`GET /api/v1/snomed/concepts/44054006?max_depth=1&descendant_limit=2`

**Response (`200 OK`)** *(abbreviated `descriptions` list)*

```json
{
  "concept_id": "44054006",
  "active": true,
  "effective_time": "20020131",
  "module_id": "900000000000207008",
  "definition_status": "Primitive",
  "preferred_term": "Type 2 diabetes mellitus",
  "fsn": "Diabetes mellitus type 2 (disorder)",
  "semantic_tag": "disorder",
  "top_hierarchy": "Clinical finding",
  "definition": "",
  "descriptions": [
    {
      "id": "781138016",
      "active": true,
      "type": "FSN",
      "term": "Diabetes mellitus type 2 (disorder)"
    },
    {
      "id": "197761014",
      "active": true,
      "type": "Synonym",
      "term": "Type 2 diabetes mellitus"
    }
  ],
  "ancestors": [
    {
      "id": "73211009",
      "depth": 1,
      "preferred_term": "Diabetes mellitus",
      "fsn": "Diabetes mellitus (disorder)",
      "semantic_tag": "disorder"
    }
  ],
  "descendants": [
    {
      "id": "237599002",
      "depth": 1,
      "preferred_term": "Insulin treated type 2 diabetes mellitus",
      "fsn": "Insulin treated type 2 diabetes mellitus (disorder)",
      "semantic_tag": "disorder"
    },
    {
      "id": "237627000",
      "depth": 1,
      "preferred_term": "Pregnancy and type 2 diabetes mellitus",
      "fsn": "Pregnancy and type 2 diabetes mellitus (disorder)",
      "semantic_tag": "disorder"
    }
  ],
  "attributes": [
    {
      "group": 1,
      "type_id": "363698007",
      "type_name": "Finding site",
      "value_id": "113331007",
      "value_name": "Structure of endocrine system"
    }
  ],
  "concrete_values": [],
  "icd10_maps": [
    {
      "group": 1,
      "priority": 1,
      "rule": "TRUE",
      "advice": "ALWAYS E11.9",
      "target": "E11.9"
    }
  ],
  "simple_maps": [
    {
      "refset_id": "900000000000497000",
      "target": "X40J5"
    }
  ],
  "inactivation_reasons": [],
  "associations": []
}
```

---

### `GET /api/v1/snomed/concepts/{sctid}/hierarchy`

Traverses `Is-A` ancestors and/or descendants of a SNOMED-CT concept via BFS.

**Query Parameters**
- `direction` (`"ancestors" | "descendants" | "both"`, default `"both"`)
- `max_depth` (int, default `3`, range `1..6`)
- `limit` (int, default `50`, range `1..200`)

**Example Request**

`GET /api/v1/snomed/concepts/44054006/hierarchy?direction=both&max_depth=1&limit=3`

**Response (`200 OK`)**

```json
{
  "concept_id": "44054006",
  "active": true,
  "preferred_term": "Type 2 diabetes mellitus",
  "fsn": "Diabetes mellitus type 2 (disorder)",
  "ancestors": [
    {
      "id": "73211009",
      "depth": 1,
      "preferred_term": "Diabetes mellitus",
      "fsn": "Diabetes mellitus (disorder)",
      "semantic_tag": "disorder"
    }
  ],
  "descendants": [
    {
      "id": "237599002",
      "depth": 1,
      "preferred_term": "Insulin treated type 2 diabetes mellitus",
      "fsn": "Insulin treated type 2 diabetes mellitus (disorder)",
      "semantic_tag": "disorder"
    },
    {
      "id": "237627000",
      "depth": 1,
      "preferred_term": "Pregnancy and type 2 diabetes mellitus",
      "fsn": "Pregnancy and type 2 diabetes mellitus (disorder)",
      "semantic_tag": "disorder"
    },
    {
      "id": "359642000",
      "depth": 1,
      "preferred_term": "Type 2 diabetes mellitus in nonobese",
      "fsn": "Diabetes mellitus type 2 in nonobese (disorder)",
      "semantic_tag": "disorder"
    }
  ]
}
```

---

### `GET /api/v1/snomed/maps/icd10/{icd10_code}`

Reverse lookup of SNOMED-CT concepts mapped to an ICD-10 target code.

**Query Parameters**
- `limit` (int, default `20`, range `1..100`)

**Example Request**

`GET /api/v1/snomed/maps/icd10/E11.9?limit=2`

**Response (`200 OK`)**

```json
{
  "icd10_code": "E11.9",
  "count": 2,
  "results": [
    {
      "code": "9859006",
      "preferred_term": "Acanthosis nigricans due to type 2 diabetes mellitus",
      "fsn": "Acanthosis nigricans due to type 2 diabetes mellitus (disorder)",
      "semantic_tag": "disorder",
      "top_hierarchy": "Clinical finding",
      "icd10_target": "E11.9",
      "map_rule": "TRUE",
      "map_advice": "ALWAYS E11.9"
    },
    {
      "code": "445353002",
      "preferred_term": "Brittle type 2 diabetes mellitus",
      "fsn": "Brittle type II diabetes mellitus (finding)",
      "semantic_tag": "finding",
      "top_hierarchy": "Clinical finding",
      "icd10_target": "E11.9",
      "map_rule": "TRUE",
      "map_advice": "ALWAYS E11.9"
    }
  ]
}
```

---

## LOINC

### `POST /api/v1/loinc/query`

Alias: `POST /loinc/query`

Hybrid bilingual (English / Traditional Chinese) search over LOINC terms.

**Request Body**

```json
{
  "text": "糖化血色素",
  "k": 2,
  "statuses": ["ACTIVE"],
  "classtype": "1",
  "loinc_class": null,
  "scale_typ": null,
  "system": null,
  "exclude_third_party_copyright": false,
  "rerank": false,
  "rerank_candidates": 40,
  "embed_model": null
}
```

**Response (`200 OK`)** *(abbreviated `snomed_mappings`)*

```json
{
  "terminology": "LOINC",
  "query": "糖化血色素",
  "k": 2,
  "reranked": false,
  "embed_model": "Alibaba-NLP/gte-multilingual-base",
  "count": 2,
  "results": [
    {
      "code": "718-7",
      "long_common_name": "Hemoglobin [Mass/volume] in Blood",
      "shortname": "Hgb Bld-mCnc",
      "display_name": "Hemoglobin (Bld) [Mass/Vol]",
      "consumer_name": "Hemoglobin, Blood",
      "status": "ACTIVE",
      "classtype": "1",
      "loinc_class": "HEM/BC",
      "order_obs": "Both",
      "copyright_origin": "LOINC",
      "axes": {
        "component": "Hemoglobin",
        "property": "MCnc",
        "time_aspect": "Pt",
        "system": "Bld",
        "scale_type": "Qn",
        "method_type": ""
      },
      "example_ucum_units": "g/dL",
      "zh_tw": {
        "component": "血紅蛋白",
        "system": "全血",
        "method": "",
        "related": "可用數量表示的; 定量性; 數值型; 數量型; 連續數值型標尺; 時刻; 隨機; 隨意; 瞬間; 氧血紅蛋白; 血紅朊; 血紅素; 血色素; 水平; 濃度; 質量濃度(單位體積); 血; 血液; 血液學/細胞計數; 血液學與細胞計數"
      },
      "score": 0.038917,
      "scores": {
        "dense": null,
        "lexical": 26.952635,
        "rrf": 0.038917,
        "rerank": null,
        "exact_match": false
      },
      "snomed_mappings": [
        {
          "part_number": "LP14449-0",
          "part_name": "Hemoglobin",
          "part_type": "COMPONENT",
          "snomed_id": "38082009",
          "snomed_name": "Hemoglobin (substance)",
          "equivalence": "equivalent"
        }
      ]
    },
    {
      "code": "17856-6",
      "long_common_name": "Hemoglobin A1c/Hemoglobin.total in Blood by HPLC",
      "shortname": "HbA1c MFr Bld HPLC",
      "display_name": "HbA1c HPLC (Bld) [Mass fraction]",
      "consumer_name": "HbA1c/Total Hgb, Blood",
      "status": "ACTIVE",
      "classtype": "1",
      "loinc_class": "CHEM",
      "order_obs": "Both",
      "copyright_origin": "LOINC",
      "axes": {
        "component": "Hemoglobin A1c/Hemoglobin.total",
        "property": "MFr",
        "time_aspect": "Pt",
        "system": "Bld",
        "scale_type": "Qn",
        "method_type": "HPLC"
      },
      "example_ucum_units": "%",
      "zh_tw": {
        "component": "血紅蛋白 A1c/血紅蛋白.總計",
        "system": "全血",
        "method": "高效液相色譜分析法",
        "related": "GHb; HA1c; HBA1c; Hgb; A1c; 糖化血紅蛋白; 糖基化血紅蛋白; 血紅蛋白; （糖化血紅蛋白）; MFr; 全體數量; 全部; 共計; 化學; 化學檢驗專案; 化學檢驗專案類; 化學類; 化學試驗; 非刺激耐受型化學檢驗專案; 非刺激耐受型化學檢驗專案類; 非刺激耐受型化學試驗; 非刺激耐受型化學試驗類; 可用數量表示的; 定量性; 數值型; 數量型; 連續數值型標尺; 總; 總和; 總數; 總血紅蛋白"
      },
      "score": 0.035835,
      "scores": {
        "dense": null,
        "lexical": 28.194118,
        "rrf": 0.035835,
        "rerank": null,
        "exact_match": false
      },
      "snomed_mappings": [
        {
          "part_number": "LP6319-0",
          "part_name": "HPLC",
          "part_type": "METHOD",
          "snomed_id": "258035006",
          "snomed_name": "High pressure liquid chromatography (qualifier value)",
          "equivalence": "equivalent"
        }
      ]
    }
  ]
}
```

---

### `GET /api/v1/loinc/codes/{loinc_num}`

Returns full details for a LOINC term, including 6-axis definitions, `zh_tw` translations, parts, SNOMED-CT mappings, hierarchy, parent panels, panel members, groups, answer lists, and `MapTo` links.

**Example Request**

`GET /api/v1/loinc/codes/4548-4`

**Response (`200 OK`)** *(abbreviated lists)*

```json
{
  "loinc_num": "4548-4",
  "long_common_name": "Hemoglobin A1c/Hemoglobin.total in Blood",
  "shortname": "HbA1c MFr Bld",
  "display_name": "HbA1c (Bld) [Mass fraction]",
  "consumer_name": "HbA1c/Total Hgb, Blood",
  "status": "ACTIVE",
  "classtype": "1",
  "loinc_class": "CHEM",
  "order_obs": "Both",
  "panel_type": "",
  "definition": "",
  "formula": "",
  "example_ucum_units": "%",
  "example_units": "%",
  "external_copyright_notice": "",
  "version_first_released": "1.0",
  "version_last_changed": "2.73",
  "axes": {
    "component": "Hemoglobin A1c/Hemoglobin.total",
    "property": "MFr",
    "time_aspect": "Pt",
    "system": "Bld",
    "scale_type": "Qn",
    "method_type": ""
  },
  "zh_tw": {
    "component": "血紅蛋白 A1c/血紅蛋白.總計",
    "property": "質量分數",
    "time_aspect": "時間點",
    "system": "全血",
    "scale_type": "定量型",
    "method_type": "",
    "class": "化學試驗類",
    "related": "GHb; HA1c; HBA1c; Hgb; A1c; 糖化血紅蛋白; 糖基化血紅蛋白; 血紅蛋白; （糖化血紅蛋白）"
  },
  "parts": [
    {
      "part_number": "LP286151-8",
      "part_name": "Hemoglobin A1c/Hemoglobin.total",
      "part_type": "COMPONENT",
      "link_type": "Primary",
      "property": "http://loinc.org/property/COMPONENT"
    }
  ],
  "snomed_mappings": [
    {
      "part_number": "LP6831-4",
      "part_name": "MFr",
      "part_type": "PROPERTY",
      "snomed_id": "118542001",
      "snomed_name": "Mass fraction (property) (qualifier value)",
      "equivalence": "equivalent"
    }
  ],
  "hierarchy": [
    {
      "immediate_parent": "LP248770-2",
      "immediate_parent_name": "Lab terms not yet categorized",
      "path_to_root": "LP432695-7.LP29693-6.LP248770-2"
    }
  ],
  "parent_panels": [
    {
      "parent_loinc": "55399-0",
      "parent_name": "Diabetes tracking Pnl",
      "required": ""
    }
  ],
  "panel_members": [],
  "groups": [
    {
      "category": "Flowsheet - laboratory",
      "group_id": "LG51070-7",
      "group_name": "Hemoglobin A1c/Hemoglobin.total|MFr|Pt|ANYBldSerPl",
      "parent_group": "Chem_DrugTox_Chal_Sero_Allergy<SAME:Comp|Prop|Tm|Syst (except intravascular and urine)><ANYBldSerPlas,ANYUrineUrineSed><ROLLUP:Method>"
    }
  ],
  "answer_lists": [],
  "map_to": []
}
```

---

### `GET /api/v1/loinc/panels/{loinc_num}`

Expands parent panels and member items for a LOINC panel code.

**Example Request**

`GET /api/v1/loinc/panels/58410-2`

**Response (`200 OK`)** *(abbreviated `members` list)*

```json
{
  "loinc_num": "58410-2",
  "long_common_name": "CBC panel - Blood by Automated count",
  "panel_type": "Panel",
  "parent_panels": [
    {
      "parent_loinc": "57022-6",
      "parent_name": "CBC W Reflex Manual Diff Bld",
      "required": ""
    },
    {
      "parent_loinc": "57021-8",
      "parent_name": "CBC W Auto Diff Bld",
      "required": ""
    },
    {
      "parent_loinc": "57782-5",
      "parent_name": "CBC W ordered manual diff Bld",
      "required": ""
    }
  ],
  "members": [
    {
      "sequence": "1",
      "loinc": "6690-2",
      "name": "WBC # Bld Auto",
      "display_name": "",
      "required": "R",
      "cardinality": ""
    },
    {
      "sequence": "2",
      "loinc": "789-8",
      "name": "RBC # Bld Auto",
      "display_name": "",
      "required": "R",
      "cardinality": ""
    },
    {
      "sequence": "3",
      "loinc": "718-7",
      "name": "Hgb Bld-mCnc",
      "display_name": "",
      "required": "R",
      "cardinality": ""
    }
  ]
}
```

---

### `GET /api/v1/loinc/maps/snomed/{sctid}`

Reverse lookup of LOINC terms whose parts map to a given SNOMED-CT concept ID.

**Query Parameters**
- `limit` (int, default `50`, range `1..200`)

**Example Request**

`GET /api/v1/loinc/maps/snomed/38082009?limit=2`

**Response (`200 OK`)**

```json
{
  "snomed_id": "38082009",
  "count": 2,
  "results": [
    {
      "code": "103750-6",
      "long_common_name": "Hemoglobin [Moles/volume] in Venous cord blood",
      "shortname": "Hgb BldCoV-SCnc",
      "status": "ACTIVE",
      "loinc_class": "HEM/BC",
      "system": "BldCoV",
      "scale_typ": "Qn",
      "matched_part": {
        "part_number": "LP14449-0",
        "part_name": "Hemoglobin",
        "part_type": "COMPONENT",
        "equivalence": "equivalent"
      }
    },
    {
      "code": "104738-0",
      "long_common_name": "Hemoglobin [Presence] in Stool from gastrointestinal lower",
      "shortname": "Hgb Stl gastro lower Ql",
      "status": "ACTIVE",
      "loinc_class": "HEM/BC",
      "system": "Stool^Patient.gastrointestinal.lower",
      "scale_typ": "Ord",
      "matched_part": {
        "part_number": "LP14449-0",
        "part_name": "Hemoglobin",
        "part_type": "COMPONENT",
        "equivalence": "equivalent"
      }
    }
  ]
}
```

---

## ICD-10-CM

### `POST /api/v1/icd10cm/query`

Alias: `POST /icd10cm/query`

Hybrid bilingual (English / Traditional Chinese) search over ICD-10-CM (FY 2027) diagnosis codes.

**Request Body**

```json
{
  "text": "第二型糖尿病",
  "k": 2,
  "chapter": null,
  "section": null,
  "billable_only": true,
  "has_7th_char": null,
  "rerank": false,
  "rerank_candidates": 40,
  "embed_model": null
}
```

**Response (`200 OK`)**

```json
{
  "terminology": "ICD-10-CM",
  "query": "第二型糖尿病",
  "k": 2,
  "reranked": false,
  "embed_model": "Alibaba-NLP/gte-multilingual-base",
  "count": 2,
  "results": [
    {
      "code": "E16.A2",
      "desc": "Hypoglycemia level 2",
      "chapter_num": "4",
      "chapter_desc": "Endocrine, nutritional and metabolic diseases (E00-E89)",
      "section_id": "E15-E16",
      "section_desc": "Other disorders of glucose regulation and pancreatic internal secretion (E15-E16)",
      "parent_code": "E16.A",
      "is_leaf": true,
      "is_billable_direct": true,
      "has_7th_char": false,
      "ancestors": [
        {
          "code": "E16",
          "desc": "Other disorders of pancreatic internal secretion"
        },
        {
          "code": "E16.A",
          "desc": "Hypoglycemia level"
        }
      ],
      "inclusion_terms": [
        "Decreased blood glucose level 2"
      ],
      "seven_chr_extensions": [],
      "score": 0.018033,
      "scores": {
        "dense": 0.80768,
        "lexical": null,
        "rrf": 0.018033,
        "rerank": null,
        "exact_match": false
      }
    },
    {
      "code": "E11.65",
      "desc": "Type 2 diabetes mellitus with hyperglycemia",
      "chapter_num": "4",
      "chapter_desc": "Endocrine, nutritional and metabolic diseases (E00-E89)",
      "section_id": "E08-E13",
      "section_desc": "Diabetes mellitus (E08-E13)",
      "parent_code": "E11.6",
      "is_leaf": true,
      "is_billable_direct": true,
      "has_7th_char": false,
      "ancestors": [
        {
          "code": "E11",
          "desc": "Type 2 diabetes mellitus"
        },
        {
          "code": "E11.6",
          "desc": "Type 2 diabetes mellitus with other specified complications"
        }
      ],
      "inclusion_terms": [],
      "seven_chr_extensions": [],
      "score": 0.017742,
      "scores": {
        "dense": 0.795361,
        "lexical": null,
        "rrf": 0.017742,
        "rerank": null,
        "exact_match": false
      }
    }
  ]
}
```

---

### `GET /api/v1/icd10cm/codes/{code}`

Returns full details for an ICD-10-CM code (or 7th-character billable code), including chapter/section metadata, billability, 7th-character extensions, ancestors, children, tabular notes, alphabetic index entries, historical conversion links, and SNOMED-CT mappings.

**Example Request**

`GET /api/v1/icd10cm/codes/E11.9`

**Response (`200 OK`)** *(abbreviated `snomed_mappings`)*

```json
{
  "code": "E11.9",
  "requested_code": "E11.9",
  "desc": "Type 2 diabetes mellitus without complications",
  "chapter_num": "4",
  "chapter_desc": "Endocrine, nutritional and metabolic diseases (E00-E89)",
  "section_id": "E08-E13",
  "section_desc": "Diabetes mellitus (E08-E13)",
  "parent_code": "E11",
  "depth": 2,
  "is_leaf": true,
  "is_placeholder": false,
  "is_billable_direct": true,
  "has_7th_char": false,
  "seven_chr_source": null,
  "seven_chr_extensions": [],
  "billable_codes": [
    {
      "billable_code": "E11.9",
      "seventh_char": "",
      "seventh_char_desc": "",
      "full_desc": "Type 2 diabetes mellitus without complications"
    }
  ],
  "ancestors": [
    {
      "code": "E11",
      "desc": "Type 2 diabetes mellitus"
    }
  ],
  "children": [],
  "notes": {
    "excludes1": [
      "type 2 diabetes mellitus, without complications in remission (E11.A)"
    ]
  },
  "index_entries": [
    {
      "source": "index",
      "term_path": "Diabetes, diabetic (mellitus) (sugar)",
      "code": "E11.9",
      "manif": ""
    },
    {
      "source": "index",
      "term_path": "Diabetes, diabetic (mellitus) (sugar), type 2",
      "code": "E11.9",
      "manif": ""
    }
  ],
  "conversion": {
    "code": "E11.9",
    "as_current": [],
    "as_previous": [
      {
        "current_code": "E11.A",
        "effective_date": "2025",
        "previous_codes": "E11.9",
        "anomaly_note": null
      }
    ]
  },
  "snomed_mappings": [
    {
      "concept_id": "44054006",
      "preferred_term": "Type 2 diabetes mellitus",
      "fsn": "Diabetes mellitus type 2 (disorder)",
      "semantic_tag": "disorder",
      "map_target": "E11.9",
      "map_rule": "TRUE",
      "map_advice": "ALWAYS E11.9"
    }
  ]
}
```

---

### `GET /api/v1/icd10cm/codes/{code}/hierarchy`

Traverses ancestors and/or descendants of an ICD-10-CM code.

**Query Parameters**
- `direction` (`"ancestors" | "descendants" | "both"`, default `"both"`)
- `max_depth` (int, default `3`, range `1..6`)
- `limit` (int, default `50`, range `1..200`)

**Example Request**

`GET /api/v1/icd10cm/codes/E11.9/hierarchy?direction=both&max_depth=2&limit=3`

**Response (`200 OK`)**

```json
{
  "code": "E11.9",
  "desc": "Type 2 diabetes mellitus without complications",
  "chapter_num": "4",
  "chapter_desc": "Endocrine, nutritional and metabolic diseases (E00-E89)",
  "section_id": "E08-E13",
  "section_desc": "Diabetes mellitus (E08-E13)",
  "ancestors": [
    {
      "code": "E11",
      "desc": "Type 2 diabetes mellitus"
    }
  ],
  "descendants": []
}
```

---

### `GET /api/v1/icd10cm/conversion/{code}`

Looks up ICD-10-CM historical code conversions (`as_current` and `as_previous`).

**Example Request**

`GET /api/v1/icd10cm/conversion/E11.9`

**Response (`200 OK`)**

```json
{
  "code": "E11.9",
  "as_current": [],
  "as_previous": [
    {
      "current_code": "E11.A",
      "effective_date": "2025",
      "previous_codes": "E11.9",
      "anomaly_note": null
    }
  ]
}
```

---

### `GET /api/v1/icd10cm/drugs`

Searches the ICD-10-CM Table of Drugs and Chemicals by substance name or T-code.

**Query Parameters**
- `q` (string, required, min length `1`)
- `limit` (int, default `25`, range `1..100`)

**Example Request**

`GET /api/v1/icd10cm/drugs?q=acetaminophen&limit=2`

**Response (`200 OK`)**

```json
{
  "query": "acetaminophen",
  "count": 1,
  "results": [
    {
      "letter": "A",
      "substance": "Acetaminophen",
      "term_path": "Acetaminophen",
      "nemod": "",
      "poisoning_accidental": "T39.1X1",
      "poisoning_self_harm": "T39.1X2",
      "poisoning_assault": "T39.1X3",
      "poisoning_undetermined": "T39.1X4",
      "adverse_effect": "T39.1X5",
      "underdosing": "T39.1X6",
      "see": "",
      "see_also": ""
    }
  ]
}
```

---

### `GET /api/v1/icd10cm/neoplasms`

Searches the ICD-10-CM Table of Neoplasms by anatomical site or C/D code.

**Query Parameters**
- `q` (string, required, min length `1`)
- `limit` (int, default `25`, range `1..100`)

**Example Request**

`GET /api/v1/icd10cm/neoplasms?q=lung&limit=2`

**Response (`200 OK`)**

```json
{
  "query": "lung",
  "count": 2,
  "results": [
    {
      "term_path": "lung",
      "nemod": "",
      "malignant_primary": "C34.9-",
      "malignant_secondary": "C78.0-",
      "ca_in_situ": "D02.2-",
      "benign": "D14.3-",
      "uncertain_behavior": "D38.1",
      "unspecified_behavior": "D49.1",
      "see": "",
      "see_also": ""
    },
    {
      "term_path": "bronchiogenic, bronchogenic (lung)",
      "nemod": "(lung)",
      "malignant_primary": "C34.9-",
      "malignant_secondary": "C78.0-",
      "ca_in_situ": "D02.2-",
      "benign": "D14.3-",
      "uncertain_behavior": "D38.1",
      "unspecified_behavior": "D49.1",
      "see": "",
      "see_also": ""
    }
  ]
}
```

---

## ICD-10-PCS

### `POST /api/v1/icd10pcs/query`

Alias: `POST /icd10pcs/query`

Hybrid bilingual (English / Traditional Chinese) search over ICD-10-PCS FY 2027 procedure codes and 3-character table headers.

**Request Body**

| Field | Type | Default | Description |
|---|---|---|---|
| `text` | `string` | *(required)* | English or Traditional Chinese query text |
| `k` | `int` | `10` | Number of results (`1`–`100`) |
| `section` | `string \| null` | `null` | Section code or name, e.g. `"0"` or `"Medical and Surgical"` |
| `table` | `string \| null` | `null` | 3-character table prefix, e.g. `"021"` or `"3E0"` |
| `body_system` | `string \| null` | `null` | Body system code or name, e.g. `"2"` or `"Heart and Great Vessels"` |
| `root_operation` | `string \| null` | `null` | Root operation code or name, e.g. `"1"` or `"Bypass"` |
| `approach` | `string \| null` | `null` | Approach code or name, e.g. `"0"`, `"3"`, `"Percutaneous"` |
| `billable_only` | `bool \| null` | `null` | Filter to valid 7-character billable codes (`true`) or 3-character headers (`false`) |
| `new_tech_group` | `int \| null` | `null` | New Technology Group number filter (Section `X`, `1`–`99`) |
| `is_addendum` | `bool \| null` | `null` | Filter to FY 2027 addenda additions (`true`) or baseline codes (`false`) |
| `rerank` | `bool` | `false` | Apply optional second-stage reranking |
| `rerank_candidates` | `int` | `40` | Candidate pool size for reranker (`1`–`120`) |
| `embed_model` | `string \| null` | `null` | Optional embedding model ID selecting a specific built USearch DB |

```json
{
  "text": "冠狀動脈繞道手術",
  "k": 2,
  "billable_only": true,
  "rerank": false
}
```

**Response (`200 OK`)**

```json
{
  "terminology": "ICD-10-PCS",
  "query": "冠狀動脈繞道手術",
  "k": 2,
  "reranked": false,
  "embed_model": "Alibaba-NLP/gte-multilingual-base",
  "count": 2,
  "results": [
    {
      "code": "02Q03ZZ",
      "order_number": 5382,
      "table_code": "02Q",
      "section_code": "0",
      "section_name": "Medical and Surgical",
      "body_system_code": "2",
      "body_system_name": "Heart and Great Vessels",
      "root_operation_code": "Q",
      "root_operation_name": "Repair",
      "approach_code": "3",
      "approach_name": "Percutaneous",
      "is_billable": true,
      "is_addendum": false,
      "new_tech_group": null,
      "short_desc": "Repair Coronary Artery, One Artery, Percutaneous Approach",
      "long_desc": "Repair Coronary Artery, One Artery, Percutaneous Approach",
      "score": 0.018033,
      "scores": {
        "dense": 0.802586,
        "lexical": null,
        "rrf": 0.018033,
        "rerank": null,
        "exact_match": false
      }
    },
    {
      "code": "02Q04ZZ",
      "order_number": 5383,
      "table_code": "02Q",
      "section_code": "0",
      "section_name": "Medical and Surgical",
      "body_system_code": "2",
      "body_system_name": "Heart and Great Vessels",
      "root_operation_code": "Q",
      "root_operation_name": "Repair",
      "approach_code": "4",
      "approach_name": "Percutaneous Endoscopic",
      "is_billable": true,
      "is_addendum": false,
      "new_tech_group": null,
      "short_desc": "Repair Coronary Artery, One Artery, Perc Endo Approach",
      "long_desc": "Repair Coronary Artery, One Artery, Percutaneous Endoscopic Approach",
      "score": 0.017742,
      "scores": {
        "dense": 0.802216,
        "lexical": null,
        "rrf": 0.017742,
        "rerank": null,
        "exact_match": false
      }
    }
  ]
}
```

---

### `GET /api/v1/icd10pcs/codes/{code}`

Returns full details for a 7-character billable ICD-10-PCS code or 3-character table header, including decoded 7-axis metadata, table header summary, and addenda/new-tech flags.

**Response (`200 OK`)** *(for `GET /api/v1/icd10pcs/codes/021009W`)*

```json
{
  "code": "021009W",
  "order_number": 3212,
  "table_code": "021",
  "section": {
    "code": "0",
    "name": "Medical and Surgical"
  },
  "body_system": {
    "code": "2",
    "name": "Heart and Great Vessels"
  },
  "root_operation": {
    "code": "1",
    "name": "Bypass"
  },
  "axes": {
    "section": "0",
    "body_system": "2",
    "root_operation": "1",
    "body_part": "0",
    "approach": "0",
    "approach_name": "Open",
    "device": "9",
    "qualifier": "W"
  },
  "is_billable": true,
  "is_addendum": false,
  "addendum_action": null,
  "new_tech_group": null,
  "short_desc": "Bypass 1 Cor Art from Aorta with Autol Vn, Open Approach",
  "long_desc": "Bypass Coronary Artery, One Artery from Aorta with Autologous Venous Tissue, Open Approach",
  "table_header": {
    "table_code": "021",
    "order_number": 3200,
    "short_desc": "Heart and Great Vessels, Bypass",
    "long_desc": "Heart and Great Vessels, Bypass",
    "valid_code_count": 848
  },
  "children_sample": []
}
```

---

### `GET /api/v1/icd10pcs/codes/{code}/hierarchy`

Returns section/table ancestors and valid 7-character descendant codes for a 3-character table header or 7-character code.

**Query Parameters**: `direction` (`ancestors` | `descendants` | `both`, default `both`), `limit` (`1`–`500`, default `50`).

**Response (`200 OK`)** *(for `GET /api/v1/icd10pcs/codes/021/hierarchy?limit=2`)*

```json
{
  "code": "021",
  "order_number": 3200,
  "is_billable": false,
  "short_desc": "Heart and Great Vessels, Bypass",
  "long_desc": "Heart and Great Vessels, Bypass",
  "ancestors": [
    {
      "level": "section",
      "code": "0",
      "name": "Medical and Surgical"
    }
  ],
  "total_descendants": 848,
  "descendants": [
    {
      "code": "0210083",
      "order_number": 3201,
      "is_billable": true,
      "is_addendum": false,
      "short_desc": "Bypass 1 Cor Art from Cor Art with Zooplastic, Open Approach",
      "long_desc": "Bypass Coronary Artery, One Artery from Coronary Artery with Zooplastic Tissue, Open Approach"
    },
    {
      "code": "0210088",
      "order_number": 3202,
      "is_billable": true,
      "is_addendum": false,
      "short_desc": "Bypass 1 Cor Art from R Int Mammary w Zooplastic, Open",
      "long_desc": "Bypass Coronary Artery, One Artery from Right Internal Mammary with Zooplastic Tissue, Open Approach"
    }
  ]
}
```

---

### `GET /api/v1/icd10pcs/range`

Looks up ICD-10-PCS codes within an inclusive CMS tabular order range `[start, end]`.

**Query Parameters**: `start` (required, 1–7 chars), `end` (required, 1–7 chars), `billable_only` (`bool | null`, default `true`), `limit` (`1`–`1000`, default `200`).

**Response (`200 OK`)** *(for `GET /api/v1/icd10pcs/range?start=0210093&end=021009W&limit=2`)*

```json
{
  "start": "0210093",
  "end": "021009W",
  "order_start": 3207,
  "order_end": 3212,
  "total_in_range": 6,
  "count": 2,
  "results": [
    {
      "code": "0210093",
      "order_number": 3207,
      "table_code": "021",
      "section_code": "0",
      "is_billable": true,
      "is_addendum": false,
      "new_tech_group": null,
      "short_desc": "Bypass 1 Cor Art from Cor Art with Autol Vn, Open Approach",
      "long_desc": "Bypass Coronary Artery, One Artery from Coronary Artery with Autologous Venous Tissue, Open Approach"
    },
    {
      "code": "0210098",
      "order_number": 3208,
      "table_code": "021",
      "section_code": "0",
      "is_billable": true,
      "is_addendum": false,
      "new_tech_group": null,
      "short_desc": "Bypass 1 Cor Art from R Int Mammary w Autol Vn, Open",
      "long_desc": "Bypass Coronary Artery, One Artery from Right Internal Mammary with Autologous Venous Tissue, Open Approach"
    }
  ]
}
```

---

### `GET /api/v1/icd10pcs/addenda`

Lists FY 2027 ICD-10-PCS Order File addenda additions (`order_addenda_2027.txt`).

**Query Parameters**: `section` (`string | null`, optional section code/name filter), `limit` (`1`–`1000`, default `200`).

**Response (`200 OK`)** *(for `GET /api/v1/icd10pcs/addenda?limit=2`)*

```json
{
  "total": 95,
  "count": 2,
  "results": [
    {
      "code": "02703Z7",
      "action": "Add",
      "order_number": 4176,
      "table_code": "027",
      "section_code": "0",
      "is_billable": true,
      "new_tech_group": null,
      "short_desc": "Dilation of 1 Cor Art, Cut Bln, Perc Approach",
      "long_desc": "Dilation of Coronary Artery, One Artery, Cutting Balloon, Percutaneous Approach"
    },
    {
      "code": "02703Z8",
      "action": "Add",
      "order_number": 4177,
      "table_code": "027",
      "section_code": "0",
      "is_billable": true,
      "new_tech_group": null,
      "short_desc": "Dilation of 1 Cor Art, Scor Bln, Perc Approach",
      "long_desc": "Dilation of Coronary Artery, One Artery, Scoring Balloon, Percutaneous Approach"
    }
  ]
}
```

---

## RxNorm

### `POST /api/v1/rxnorm/query`

Alias: `POST /rxnorm/query`

Hybrid bilingual (English / Traditional Chinese) search over active `SAB='RXNORM'` (`SUPPRESS='N'`) concepts, supporting exact matching on `RXCUI`, normalized 11-digit or hyphenated `NDC`, `ATC` code, `DrugBank` ID, `FDA_UNII_CODE`, and drug names/synonyms.

**Request Body**

```json
{
  "text": "acetaminophen 500 mg tablet",
  "k": 2,
  "tty": null,
  "ttys": null,
  "prescribable_only": true,
  "is_brand": null,
  "has_ndc": null,
  "rerank": false,
  "rerank_candidates": 40,
  "embed_model": null
}
```

**Response (`200 OK`)**

```json
{
  "terminology": "RxNorm",
  "query": "acetaminophen 500 mg tablet",
  "k": 2,
  "reranked": false,
  "embed_model": "Alibaba-NLP/gte-multilingual-base",
  "count": 2,
  "results": [
    {
      "code": "198440",
      "rxcui": "198440",
      "tty": "SCD",
      "name": "acetaminophen 500 MG Oral Tablet",
      "psn": "acetaminophen 500 MG Oral Tablet",
      "is_prescribable": true,
      "is_brand": false,
      "ndc_count": 2267,
      "spl_count": 471,
      "rxterm_form": "Tab",
      "strength": "500 MG",
      "atc_codes": [],
      "snomed_ids": [
        "322236009"
      ],
      "score": 0.097912,
      "scores": {
        "dense": 0.97643,
        "lexical": 14.421143,
        "rrf": 0.097912,
        "rerank": null,
        "exact_match": false
      }
    },
    {
      "code": "307686",
      "rxcui": "307686",
      "tty": "SCD",
      "name": "acetaminophen 500 MG / caffeine 65 MG Oral Tablet",
      "psn": "acetaminophen 500 MG / caffeine 65 MG Oral Tablet",
      "is_prescribable": true,
      "is_brand": false,
      "ndc_count": 113,
      "spl_count": 32,
      "rxterm_form": "Tab",
      "strength": "500 MG / 65 MG",
      "atc_codes": [],
      "snomed_ids": [
        "348315009"
      ],
      "score": 0.091772,
      "scores": {
        "dense": 0.866261,
        "lexical": 12.895777,
        "rrf": 0.091772,
        "rerank": null,
        "exact_match": false
      }
    }
  ]
}
```

---

### `GET /api/v1/rxnorm/codes/{rxcui}`

Returns full details for an active or obsolete RxNorm concept (or retired/merged lineage from `RXNCUI`/`RXNCUICHANGES`/`RXNATOMARCHIVE`), including semantic types, synonyms, attributes, normalized 11-digit NDCs, public external mappings (`ATC`, `DRUGBANK`, `MTHSPL`, `SNOMEDCT_US`, `USP`, `VANDF`, `CVX`), and outgoing `rxnorm_rel` graph relations.

**Response (`200 OK`)** *(abbreviated arrays for `GET /api/v1/rxnorm/codes/161`)*

```json
{
  "code": "161",
  "rxcui": "161",
  "tty": "IN",
  "name": "acetaminophen",
  "psn": null,
  "suppress": "N",
  "is_active": true,
  "is_prescribable": true,
  "is_brand": false,
  "ndc_count": 0,
  "spl_count": 0,
  "rxterm_form": null,
  "strength": null,
  "human_drug": false,
  "vet_drug": false,
  "obsoleted_date": null,
  "activated_date": null,
  "semantic_types": [
    {
      "tui": "T109",
      "sty": "Organic Chemical"
    },
    {
      "tui": "T121",
      "sty": "Pharmacologic Substance"
    }
  ],
  "synonyms": [],
  "attributes": {
    "ATC_LEVEL": [
      "5"
    ],
    "FDA_UNII_CODE": [
      "362O9ITL9D"
    ],
    "SID": [
      "APRD00252"
    ]
  },
  "ndcs": [],
  "external_maps": {
    "ATC": [
      {
        "code": "N02BE01",
        "tty": "IN",
        "str": "paracetamol",
        "active": true
      }
    ],
    "SNOMEDCT_US": [
      {
        "code": "387517004",
        "tty": "PT",
        "str": "Acetaminophen",
        "active": true,
        "snomed_preferred_term": "Acetaminophen"
      }
    ]
  },
  "relations": {
    "ingredient_of": [
      {
        "rxcui": "198440",
        "tty": "SCD",
        "name": "acetaminophen 500 MG Oral Tablet",
        "is_active": true,
        "is_prescribable": true
      }
    ]
  },
  "merged_from": []
}
```

---

### `GET /api/v1/rxnorm/codes/{rxcui}/relations`

Inspects outgoing `CUI`-to-`CUI` RxNorm drug-graph edges (`has_ingredient`, `ingredient_of`, `has_tradename`, `tradename_of`, `dose_form_of`, `consists_of`, `constitutes`, `isa`, `inverse_isa`, `has_part`, `has_boss`, etc.).

**Query Parameters**: `rela` (`string | null`, optional exact `RELA` filter), `limit` (`1`–`500`, default `100`).

**Response (`200 OK`)** *(for `GET /api/v1/rxnorm/codes/617314/relations?limit=6`)*

```json
{
  "rxcui": "617314",
  "tty": "SBD",
  "name": "atorvastatin 10 MG Oral Tablet [Lipitor]",
  "is_active": true,
  "is_prescribable": true,
  "total": 8,
  "count": 6,
  "by_rela": {
    "constitutes": [
      {
        "rxcui": "597970",
        "tty": "SCDC",
        "name": "atorvastatin 10 MG",
        "is_active": true,
        "is_prescribable": true
      },
      {
        "rxcui": "617313",
        "tty": "SBDC",
        "name": "atorvastatin 10 MG [Lipitor]",
        "is_active": true,
        "is_prescribable": true
      }
    ],
    "dose_form_of": [
      {
        "rxcui": "317541",
        "tty": "DF",
        "name": "Oral Tablet",
        "is_active": true,
        "is_prescribable": true
      }
    ],
    "has_tradename": [
      {
        "rxcui": "617312",
        "tty": "SCD",
        "name": "atorvastatin 10 MG Oral Tablet",
        "is_active": true,
        "is_prescribable": true
      }
    ],
    "ingredient_of": [
      {
        "rxcui": "153165",
        "tty": "BN",
        "name": "Lipitor",
        "is_active": true,
        "is_prescribable": true
      }
    ],
    "inverse_isa": [
      {
        "rxcui": "1177400",
        "tty": "SBDG",
        "name": "Lipitor Oral Product",
        "is_active": true,
        "is_prescribable": true
      }
    ]
  },
  "relations": [
    {
      "rel": "RO",
      "rela": "constitutes",
      "rxcui": "597970",
      "tty": "SCDC",
      "name": "atorvastatin 10 MG",
      "is_active": true,
      "is_prescribable": true
    }
  ]
}
```

---

### `GET /api/v1/rxnorm/ndc/{ndc}`

Resolves an 11-digit HIPAA NDC, 12-digit `VANDF` NDC, or hyphenated FDA NDC (e.g. `00093-5059-10`) to RxNorm concepts.

**Query Parameters**: `limit` (`1`–`200`, default `50`).

**Response (`200 OK`)** *(for `GET /api/v1/rxnorm/ndc/00093-5059-10?limit=3`)*

```json
{
  "query_ndc": "00093-5059-10",
  "ndc11": "00093505910",
  "count": 1,
  "results": [
    {
      "code": "617310",
      "rxcui": "617310",
      "tty": "SCD",
      "name": "atorvastatin 20 MG Oral Tablet",
      "psn": "atorvastatin calcium 20 MG Oral Tablet",
      "is_active": true,
      "is_prescribable": true,
      "is_brand": false,
      "ndc11": "00093505910",
      "raw_ndc": "00093505910",
      "ndc_sab": "RXNORM",
      "ndc_active": true
    }
  ]
}
```

---

### `GET /api/v1/rxnorm/maps/snomed/{sctid}`

Reverse-looks up RxNorm concepts linked to a SNOMED CT concept ID.

**Query Parameters**: `limit` (`1`–`200`, default `50`).

**Response (`200 OK`)** *(for `GET /api/v1/rxnorm/maps/snomed/387517004?limit=3`)*

```json
{
  "snomed_id": "387517004",
  "count": 1,
  "results": [
    {
      "code": "161",
      "rxcui": "161",
      "tty": "IN",
      "name": "acetaminophen",
      "psn": null,
      "is_active": true,
      "is_prescribable": true,
      "ndc_count": 0,
      "snomed_tty": "PT",
      "snomed_term": "Acetaminophen"
    }
  ]
}
```

---

### `GET /api/v1/rxnorm/maps/atc/{atc_code}`

Reverse-looks up RxNorm concepts linked to an exact ATC code or ATC prefix (e.g. `N02BE01` or `C10AA`).

**Query Parameters**: `limit` (`1`–`200`, default `50`).

**Response (`200 OK`)** *(for `GET /api/v1/rxnorm/maps/atc/N02BE01?limit=3`)*

```json
{
  "atc_code": "N02BE01",
  "count": 1,
  "results": [
    {
      "code": "161",
      "rxcui": "161",
      "tty": "IN",
      "name": "acetaminophen",
      "psn": null,
      "is_active": true,
      "is_prescribable": true,
      "ndc_count": 0,
      "atc_code": "N02BE01",
      "atc_tty": "IN",
      "atc_term": "paracetamol"
    }
  ]
}
```

---

## UCUM

### `POST /api/v1/ucum/query`

Bilingual (English + Traditional Chinese `zh-TW`) hybrid search across **UCUM 2.3** prefixes (`24`), base/derived units (`320`), and common clinical/laboratory unit expressions (`848`). Alias: `POST /ucum/query`.

**Request Body**

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `text` | `string` | *(required)* | English or Traditional Chinese query text, or exact UCUM code (e.g. `"mg/dL"`, `"體積"`) |
| `k` | `integer` | `10` | Number of results (`1`–`100`) |
| `entry_type` | `string \| null` | `null` | Filter by `'prefix'`, `'base-unit'`, `'unit'`, or `'common-unit'` |
| `class_name` | `string \| null` | `null` | Filter by UCUM class (e.g. `'si'`, `'chemical'`, `'clinical'`, `'common-units'`) |
| `property_name` | `string \| null` | `null` | Filter by UCUM property (e.g. `'length'`, `'mass'`, `'volume'`, `'pressure'`) |
| `is_metric` | `boolean \| null` | `null` | Filter to metric (prefixable) units (`true`) or non-metric (`false`) |
| `is_arbitrary` | `boolean \| null` | `null` | Filter to arbitrary units (`true`) |
| `is_special` | `boolean \| null` | `null` | Filter to special scale units (`true`) |
| `is_common` | `boolean \| null` | `null` | Filter to common clinical/lab expressions (`true`) |
| `rerank` | `boolean` | `false` | Enable optional second-stage cross-encoder reranking |
| `rerank_candidates` | `integer` | `40` | Candidate pool size for reranker (`1`–`120`) |
| `embed_model` | `string \| null` | `null` | Optional embedding model ID selecting a built USearch DB |

---

### `GET /api/v1/ucum/codes/{code}`

Look up a UCUM unit, prefix, or common-unit expression by code (supports `/` in compound codes such as `mg/dL` or `nmol/mmol{creat}`).

**Query Parameters**

- `case_sensitive` (`boolean`, default `true`): Match case-sensitive `Code` first; falls back to case-insensitive `CODE` when `false` or when no exact case-sensitive match exists (e.g., `L` returns both `l` and `L`; `[IU]` returns both `[iU]` and `[IU]`).

---

### `GET /api/v1/ucum/validate`

Validate and perform 7D SI base dimensional analysis (`L, T, M, A, C, Q, F`) on any compound UCUM expression (e.g. `mg/dL`, `10*3/uL`, `nmol/mmol{creat}`).

**Query Parameters**

- `expr` (`string`, required): UCUM expression to parse and validate.
- `case_sensitive` (`boolean`, default `true`): Use case-sensitive UCUM token resolution.

---

### `GET /api/v1/ucum/convert`

Convert a numeric value between two commensurable UCUM unit expressions (including linear units and special temperature scales `Cel`, `[degF]`, `[degRe]`, `K`). Returns `422 Unprocessable Entity` for incompatible dimensions or arbitrary units.

**Query Parameters**

- `value` (`float`, required): Numeric value to convert.
- `from_expr` (`string`, required): Source UCUM unit expression.
- `to_expr` (`string`, required): Target UCUM unit expression.
- `case_sensitive` (`boolean`, default `true`): Use case-sensitive UCUM token resolution.

---

### `GET /api/v1/ucum/prefixes`

List all `24` UCUM SI decimal and IEC binary prefixes.

---

### `GET /api/v1/ucum/classes`

List UCUM unit class counts (`20` classes) and property counts (`102` properties).

---

## ICD-11

### `POST /api/v1/icd11/query`

Bilingual (English + Traditional Chinese `zh-TW` via WHO ICD-API `zh` + OpenCC `s2twp`) hybrid search across **ICD-11 MMS** coded categories (`35,674` valid coded categories spanning Chapters `01`–`26`, `V`, and `X`). Alias: `POST /icd11/query`.

**Request Body**

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `text` | `string` | *(required)* | English or Traditional Chinese query text, ICD-11 code (`"1A00"`, `"1A030"`), or WHO URI |
| `k` | `integer` | `10` | Number of results (`1`–`100`) |
| `chapter` | `string \| null` | `null` | Filter by chapter (`'01'`–`'26'`, `'V'`, `'X'`, or chapter title substring) |
| `primary_tabulation` | `boolean \| null` | `null` | Filter to Primary tabulation categories (`true`) or non-primary (`false`) |
| `is_residual` | `boolean \| null` | `null` | Filter to residual categories (`.Y`/`.Z`) (`true`) or non-residuals (`false`) |
| `is_extension` | `boolean \| null` | `null` | Filter to Chapter `X` extension codes (`true`) or stem/core chapters (`false`) |
| `is_leaf` | `boolean \| null` | `null` | Filter to leaf categories (`true`) or non-leaf categories (`false`) |
| `exclude_residuals` | `boolean` | `false` | Exclude `.Y`/`.Z` residual categories when `true` |
| `exclude_extension` | `boolean` | `false` | Exclude Chapter `X` extension codes when `true` |
| `rerank` | `boolean` | `false` | Enable optional second-stage cross-encoder reranking |
| `rerank_candidates` | `integer` | `40` | Candidate pool size for reranker (`1`–`120`) |
| `embed_model` | `string \| null` | `null` | Optional embedding model ID selecting a built USearch DB |

---

### `GET /api/v1/icd11/chapters`

List all `28` ICD-11 MMS chapters (`01`–`26`, `V`, `X`) with bilingual titles, definitions, and row/block/category/residual counts.

---

### `GET /api/v1/icd11/codes/{code}`

Look up an ICD-11 code (dotted or dotless, e.g. `1A00`, `NC92.71`, `NC9271`), entity ID/URI, or postcoordination expression (e.g. `1A00&XN62R`, `2A20.4/1A00&XN62R`). Returns bilingual titles, FSN, definitions, coding notes, inclusions, exclusions, index terms, postcoordination scales, ancestor breadcrumbs, children, and WHO URIs.

---

### `GET /api/v1/icd11/codes/{code}/hierarchy`

Traverse parent/ancestor and descendant nodes in the ICD-11 MMS tree.

**Query Parameters**: `direction` (`ancestors` | `descendants` | `both`, default `both`), `max_depth` (`1`–`10`, default `3`), `limit` (`1`–`500`, default `50`).

---

### `GET /api/v1/icd11/entities/{entity_id}`

Look up any ICD-11 node (chapter, block, or category—including `_NOCODEASSIGNED` and residual tails such as `344162786/other`) by WHO entity ID or linearization tail.

---

### `GET /api/v1/icd11/postcoordination`

Parse and validate an ICD-11 cluster (`/`) and extension (`&`) postcoordination expression offline against the local SQLite database.

**Query Parameters**: `expr` (`string`, required; e.g. `1A00&XN62R` or `BD54/5A11`).

---

## HPO (`2026-12-09`) Endpoints

### `POST /api/v1/hpo/query` (alias: `POST /hpo/query`)

Hybrid semantic + FTS5 + graph-centrality search across **19,999** active Human Phenotype Ontology (HPO) terms (with exact `HP:XXXXXXX`, `alt_id`, and `xref` matching).

**Request Body (`HpoQueryRequest`)**:

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `text` | `string` | required | English or Traditional Chinese query text, HPO ID, or xref |
| `k` | `integer` | `10` | Number of results (`1`–`100`) |
| `branch` | `string \| null` | `null` | Top-level branch ID or name (e.g. `HP:0000118` or `Mode of inheritance`) |
| `organ_system` | `string \| null` | `null` | Organ-system sub-branch ID or name under Phenotypic abnormality |
| `ancestor` | `string \| null` | `null` | Ancestor HPO ID (e.g. `HP:0001250`) restricting search to its subtree |
| `leaf_only` | `boolean \| null` | `null` | Filter to leaf terms (`true`) or internal grouping terms (`false`) |
| `has_xref` | `boolean \| null` | `null` | Filter to terms with external cross-references |
| `rerank` | `boolean` | `false` | Apply optional second-stage cross-encoder reranking |
| `rerank_candidates` | `integer` | `40` | Candidate pool size (`1`–`120`) |
| `embed_model` | `string \| null` | `null` | Optional embedding model ID selecting a specific USearch DB |

---

### `GET /api/v1/hpo/terms/{hp_id}`

Look up an HPO term by canonical `HP:XXXXXXX`, colonless `HPXXXXXXX`, 7-digit ID, or `alt_id` (resolving `alt_id` transparently and returning `parents`, `children`, `synonyms`, `xrefs`, `subsets`, `branches`, and `replaced_by`/`consider` for obsolete terms).

---

### `GET /api/v1/hpo/terms/{hp_id}/ancestors` & `/descendants`

BFS `is_a` hierarchy traversal for an HPO term.

**Query Parameters**: `max_depth` (`integer`, default `5`, `1`–`20`), `limit` (`integer`, default `200`, `1`–`1000`).

---

### `GET /api/v1/hpo/xref/{xref_code}`

Reverse lookup from an external cross-reference (e.g. `ICD-10:Q21.0`, `NCIT:C3449`, or bare code `Q21.0`) to matching HPO terms.

---

### `GET /api/v1/hpo/branches`

List the 7 top-level HPO branches and 23 organ-system sub-branches under `HP:0000118` with term counts.

---

## HL7 Terminology (THO 7.5.0) Endpoints

### `POST /api/v1/hl7/query` (alias: `POST /hl7/query`)

Hybrid semantic + FTS5 + active/selectable-prior search across **23,951** indexed HL7 Terminology (`hl7.terminology` `7.5.0`) records (`935` `CodeSystem` headers, `2,540` `ValueSet` headers, and `20,476` `CodeSystem` concepts) with exact `record_id`, canonical `url`, `oid`, `cs_id#code`, and `code` matching.

**Request Body (`Hl7QueryRequest`)**:

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `text` | `string` | required | English or Traditional Chinese query text, code, `cs_id#code`, URL, or OID |
| `k` | `integer` | `10` | Number of results (`1`–`100`) |
| `entry_type` | `string \| null` | `null` | Filter by `'codesystem'`, `'valueset'`, or `'concept'` |
| `domain` | `string \| null` | `null` | Filter by `'v2'`, `'v3'`, `'cda'`, `'fhir'`, `'unified'`, or `'other'` |
| `codesystem_id` | `string \| null` | `null` | Filter by `CodeSystem` / resource ID (e.g. `'v3-ActCode'`, `'v2-0001'`) |
| `valueset_id` | `string \| null` | `null` | Restrict concepts to expanded membership of a `ValueSet` ID |
| `status` | `string \| null` | `null` | Filter by status (`'active'`, `'retired'`, `'draft'`, `'deprecated'`, `'N'`, `'B'`) |
| `active_only` | `boolean \| null` | `null` | Filter to active items (`true`) or retired/deprecated items (`false`) |
| `selectable_only` | `boolean \| null` | `null` | Filter to selectable concepts (`true`) or `notSelectable` grouping nodes (`false`) |
| `content` | `string \| null` | `null` | Filter by content mode (`'complete'`, `'fragment'`, `'not-present'`, `'compose'`) |
| `oid` | `string \| null` | `null` | Filter by OID (with or without `urn:oid:` prefix) |
| `rerank` | `boolean` | `false` | Apply optional second-stage cross-encoder reranking |
| `rerank_candidates` | `integer` | `40` | Candidate pool size (`1`–`120`) |
| `embed_model` | `string \| null` | `null` | Optional embedding model ID selecting a specific USearch DB |

---

### `GET /api/v1/hl7/codesystems/{cs_id}`

Inspect a `CodeSystem` by `id` or canonical `url` (metadata, OID, referencing `ValueSet`s, and up to `concept_limit` concepts).

**Query Parameters**: `concept_limit` (`integer`, default `100`, `1`–`500`).

---

### `GET /api/v1/hl7/codesystems/{cs_id}/concepts/{code}`

Inspect a specific concept inside a `CodeSystem`, including properties, multilingual designations, unified `nested` + `subsumedBy` parents/children, and containing `ValueSet`s.

---

### `GET /api/v1/hl7/codesystems/{cs_id}/concepts/{code}/hierarchy`

BFS ancestor/descendant traversal over unified `nested` + `subsumedBy` edges.

**Query Parameters**: `direction` (`'ancestors' | 'descendants' | 'both'`, default `'both'`), `max_depth` (`integer`, default `3`, `1`–`10`), `limit` (`integer`, default `50`, `1`–`500`).

---

### `GET /api/v1/hl7/valuesets/{vs_id}`

Inspect a `ValueSet` by `id` or canonical `url`, including `compose` rules, explicit/filter/exclude counts, `expanded_count`, and `has_external_rules`.

---

### `GET /api/v1/hl7/valuesets/{vs_id}/expand`

Return paginated materialized expansion members for a `ValueSet`.

**Query Parameters**: `filter_text` (`string | null`), `offset` (`integer`, default `0`), `count` (`integer`, default `100`, `1`–`500`).

---

### `GET /api/v1/hl7/v2-tables/{table_id}`

Look up an HL7 v2 table entry from `v2-tables` (accepts `0001`, `1`, or `v2-0001`) with table/CS/VS OIDs, URIs, and `v2-where-used`.

---

### `GET /api/v1/hl7/oid/{oid_or_uri}`

Resolve an OID (with or without `urn:oid:`) or URI across `CodeSystem`, `ValueSet`, and `NamingSystem` records.

---

## Error Responses

### `404 Not Found`

Returned when a requested SNOMED-CT concept, LOINC code/panel, ICD-10-CM code, ICD-10-PCS code/range, ICD-11 code/entity, RxNorm `RxCUI`, or specified `embed_model` index does not exist.

```json
{
  "detail": "SNOMED-CT concept '999999999' not found"
}
```

### `422 Unprocessable Entity`

Returned when request validation fails (for example, a blank `text` or `q` parameter, an invalid ICD-10-PCS range where `start > end`, an invalid RxNorm `NDC` format, or out-of-range `k` / `limit` / `max_depth`).

```json
{
  "detail": "text must not be blank"
}
```
