#!/usr/bin/env python3
"""Interactive / CLI lookup for HPO terms in hp.obo."""

from __future__ import annotations

import argparse
import collections
import json

from hpo_common import HP_OBO, parse_obo


def main() -> None:
    parser = argparse.ArgumentParser(description="Look up an HPO term by ID or keyword.")
    parser.add_argument("query", help="HP ID (e.g. HP:0000118 or 0000118) or search substring.")
    parser.add_argument("-k", "--limit", type=int, default=10, help="Max keyword matches.")
    parser.add_argument("--json", action="store_true", help="Output JSON.")
    args = parser.parse_args()

    ont = parse_obo(HP_OBO)
    terms = ont.terms

    # Build reverse children map
    children: dict[str, list[str]] = collections.defaultdict(list)
    for tid, t in terms.items():
        if not t.is_obsolete:
            for p in t.is_a:
                children[p].append(tid)

    q = args.query.strip()
    if q.isdigit() and len(q) == 7:
        q = f"HP:{q}"

    if q in terms:
        t = terms[q]
        payload = {
            "id": t.id,
            "name": t.name,
            "is_obsolete": t.is_obsolete,
            "definition": t.definition,
            "comment": t.comment,
            "alt_ids": t.alt_ids,
            "parents": [{
                "id": p,
                "name": terms[p].name if p in terms else "?"
            } for p in t.is_a],
            "children": [{
                "id": c,
                "name": terms[c].name
            } for c in sorted(children.get(t.id, []))[:25]],
            "children_total": len(children.get(t.id, [])),
            "relationships": t.relationships,
            "synonyms": [{
                "text": s,
                "scope": sc,
                "type": tp
            } for s, sc, tp in t.synonyms],
            "xrefs": t.xrefs,
            "subsets": t.subsets,
            "replaced_by": t.replaced_by,
            "consider": t.consider,
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return

    # Substring search across active term names and synonyms
    q_low = q.lower()
    matches = []
    for tid, t in terms.items():
        if t.is_obsolete:
            continue
        if q_low in t.name.lower() or any(q_low in s.lower() for s, _, _ in t.synonyms):
            matches.append({"id": tid, "name": t.name, "synonyms": [s for s, _, _ in t.synonyms]})
            if len(matches) >= args.limit:
                break

    if args.json:
        print(json.dumps(matches, indent=2, ensure_ascii=False))
    else:
        for m in matches:
            print(f"{m['id']}  {m['name']}")


if __name__ == "__main__":
    main()
