#!/usr/bin/env python3
"""Quick CLI wrapper to query SNOMED-CT or LOINC from the built knowledge databases."""

from __future__ import annotations

import argparse
import json

from knowledge_db.client import KnowledgeDBClient
from knowledge_db.config import DEFAULT_RERANK


def main() -> None:
    parser = argparse.ArgumentParser(
        description=
        "Query SNOMED-CT, LOINC, ICD-10-CM, ICD-10-PCS, or RxNorm top-k codes from the built knowledge DB."
    )
    parser.add_argument("target",
                        choices=("snomed", "loinc", "icd10cm", "icd10pcs", "rxnorm", "ucum",
                                 "icd11", "hpo", "hl7"),
                        help="Terminology to query")
    parser.add_argument("text", help="English or Traditional Chinese query text")
    parser.add_argument("-k", type=int, default=10, help="Number of results to return")
    rerank_group = parser.add_mutually_exclusive_group()
    rerank_group.add_argument(
        "--rerank",
        dest="rerank",
        action="store_true",
        help="Enable optional Qwen3 reranker (higher precision, slower)",
    )
    rerank_group.add_argument(
        "--no-rerank",
        dest="rerank",
        action="store_false",
        help="Disable Qwen3 reranker (default fast mode)",
    )
    parser.set_defaults(rerank=DEFAULT_RERANK)
    parser.add_argument("--semantic-tag", default=None, help="SNOMED semantic tag filter")
    parser.add_argument("--branch", default=None, help="SNOMED top-level hierarchy filter")
    parser.add_argument("--classtype", default=None, help="LOINC ClassType (1..4)")
    parser.add_argument("--loinc-class", default=None, help="LOINC CLASS (e.g. CHEM)")
    parser.add_argument("--scale", default=None, help="LOINC SCALE_TYP (e.g. Qn)")
    parser.add_argument("--chapter", default=None, help="ICD-10-CM chapter (e.g. 4 or E00-E89)")
    parser.add_argument("--section", default=None, help="ICD-10-CM/PCS section filter")
    parser.add_argument("--table", default=None, help="ICD-10-PCS 3-char table prefix (e.g. 021)")
    parser.add_argument("--body-system", default=None, help="ICD-10-PCS body system code or name")
    parser.add_argument("--root-operation",
                        default=None,
                        help="ICD-10-PCS root operation code or name")
    parser.add_argument("--approach", default=None, help="ICD-10-PCS approach code or name")
    parser.add_argument("--billable-only",
                        action="store_true",
                        default=None,
                        help="ICD-10-CM/PCS filter to leaf/valid billable codes")
    parser.add_argument("--tty",
                        default=None,
                        help="RxNorm Term Type filter (e.g. IN, BN, SCD, SBD)")
    parser.add_argument("--prescribable-only",
                        action="store_true",
                        default=None,
                        help="RxNorm filter to Current Prescribable Content (CVF=4096)")
    parser.add_argument("--is-brand",
                        action="store_true",
                        default=None,
                        help="RxNorm filter to branded concepts")
    parser.add_argument("--has-ndc",
                        action="store_true",
                        default=None,
                        help="RxNorm filter to concepts with linked NDCs")
    parser.add_argument("--entry-type",
                        default=None,
                        help="UCUM entry type ('prefix', 'base-unit', 'unit', 'common-unit')")
    parser.add_argument("--ucum-class", default=None, help="UCUM class filter (e.g. 'si')")
    parser.add_argument("--property", default=None, help="UCUM property filter (e.g. 'length')")
    parser.add_argument("--exclude-residuals",
                        action="store_true",
                        help="ICD-11 filter to exclude .Y/.Z residual categories")
    parser.add_argument("--exclude-extension",
                        action="store_true",
                        help="ICD-11 filter to exclude Chapter X extension codes")
    parser.add_argument("--organ-system", default=None, help="HPO organ-system sub-branch filter")
    parser.add_argument("--ancestor", default=None, help="HPO ancestor ID filter (e.g. HP:0001250)")
    parser.add_argument("--leaf-only",
                        action="store_true",
                        default=None,
                        help="HPO filter to leaf terms")
    parser.add_argument("--has-xref",
                        action="store_true",
                        default=None,
                        help="HPO filter to terms with external xrefs")
    parser.add_argument("--domain",
                        default=None,
                        help="HL7 domain filter (v2, v3, cda, fhir, unified, other)")
    parser.add_argument("--codesystem-id",
                        default=None,
                        help="HL7 CodeSystem ID filter (e.g. v3-ActCode)")
    parser.add_argument("--valueset-id",
                        default=None,
                        help="HL7 ValueSet ID filter restricting concepts to its expansion")
    parser.add_argument("--active-only",
                        action="store_true",
                        default=None,
                        help="HL7 filter to active items")
    parser.add_argument("--selectable-only",
                        action="store_true",
                        default=None,
                        help="HL7 filter to selectable concepts")
    parser.add_argument("--embed-model", default=None, help="Embedding model ID / vector DB")
    parser.add_argument("--rerank-model", default=None, help="Reranker model ID to use")
    args = parser.parse_args()

    client = KnowledgeDBClient(embed_model=args.embed_model, rerank_model=args.rerank_model)
    if args.target == "snomed":
        results = client.query_snomed(
            text=args.text,
            k=args.k,
            semantic_tag=args.semantic_tag,
            top_hierarchy=args.branch,
            rerank=args.rerank,
        )
    elif args.target == "loinc":
        results = client.query_loinc(
            text=args.text,
            k=args.k,
            classtype=args.classtype,
            loinc_class=args.loinc_class,
            scale_typ=args.scale,
            rerank=args.rerank,
        )
    elif args.target == "icd10cm":
        results = client.query_icd10cm(
            text=args.text,
            k=args.k,
            chapter=args.chapter,
            section=args.section,
            billable_only=args.billable_only,
            rerank=args.rerank,
        )
    elif args.target == "icd10pcs":
        results = client.query_icd10pcs(
            text=args.text,
            k=args.k,
            section=args.section,
            table=args.table,
            body_system=args.body_system,
            root_operation=args.root_operation,
            approach=args.approach,
            billable_only=args.billable_only,
            rerank=args.rerank,
        )
    elif args.target == "rxnorm":
        results = client.query_rxnorm(
            text=args.text,
            k=args.k,
            tty=args.tty,
            prescribable_only=args.prescribable_only,
            is_brand=args.is_brand,
            has_ndc=args.has_ndc,
            rerank=args.rerank,
        )
    elif args.target == "ucum":
        results = client.query_ucum(
            text=args.text,
            k=args.k,
            entry_type=args.entry_type,
            class_name=args.ucum_class,
            property_name=args.property,
            rerank=args.rerank,
        )
    elif args.target == "icd11":
        results = client.query_icd11(
            text=args.text,
            k=args.k,
            chapter=args.chapter,
            exclude_residuals=args.exclude_residuals,
            exclude_extension=args.exclude_extension,
            rerank=args.rerank,
        )
    elif args.target == "hpo":
        results = client.query_hpo(
            text=args.text,
            k=args.k,
            branch=args.branch,
            organ_system=args.organ_system,
            ancestor=args.ancestor,
            leaf_only=args.leaf_only,
            has_xref=args.has_xref,
            rerank=args.rerank,
        )
    else:
        results = client.query_hl7(
            text=args.text,
            k=args.k,
            entry_type=args.entry_type,
            domain=args.domain,
            codesystem_id=args.codesystem_id,
            valueset_id=args.valueset_id,
            active_only=args.active_only,
            selectable_only=args.selectable_only,
            rerank=args.rerank,
        )
    print(json.dumps(results, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
