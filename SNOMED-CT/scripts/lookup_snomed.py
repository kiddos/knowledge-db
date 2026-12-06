#!/usr/bin/env python3
"""Search and inspect SNOMED CT concepts across terminology, hierarchy, OWL, refsets, and maps."""

from __future__ import annotations

import argparse
import collections
import json
import pathlib
import re
import sqlite3
from typing import Any

from snomed_common import (
    ACCEPTABILITY_LABELS,
    CHARACTERISTIC_TYPE_LABELS,
    DATA_DIR,
    DEFINITION_STATUS_LABELS,
    DESCRIPTION_TYPE_LABELS,
    IS_A_TYPE_ID,
    LANGUAGE_REFSET_LABELS,
    find_release_dir,
    get_release_tables,
    load_concept_labels,
)

SEMANTIC_TAG_RE = re.compile(r"\(([^()]+)\)\s*$")


def search_rf2(
    tables: dict[str, pathlib.Path],
    query: str,
    active_only: bool,
    semantic_tag: str | None,
    limit: int,
) -> list[dict[str, str]]:
    needle = query.lower()
    active_concepts: set[str] | None = None
    if active_only:
        active_concepts = set()
        with tables["concept"].open("r", encoding="utf-8") as fh:
            fh.readline()
            for line in fh:
                parts = line.rstrip("\r\n").split("\t")
                if parts[2] == "1":
                    active_concepts.add(parts[0])

    fsn_by_concept: dict[str, str] = {}
    matched_concepts: dict[str, str] = {}
    fsn_id = "900000000000003001"

    with tables["description"].open("r", encoding="utf-8") as fh:
        fh.readline()
        for line in fh:
            _did, _eff, act, _mod, cid, _lang, tid, term, _csid = line.rstrip("\r\n").split("\t")
            if active_only and act != "1":
                continue
            if active_concepts is not None and cid not in active_concepts:
                continue
            if tid == fsn_id and cid not in fsn_by_concept:
                fsn_by_concept[cid] = term
            if needle in term.lower() or needle == cid:
                if cid not in matched_concepts:
                    matched_concepts[cid] = term

    results: list[dict[str, str]] = []
    tag_needle = semantic_tag.lower() if semantic_tag else None
    for cid, matched_term in matched_concepts.items():
        fsn = fsn_by_concept.get(cid, "")
        if tag_needle:
            m = SEMANTIC_TAG_RE.search(fsn)
            if not m or tag_needle not in m.group(1).lower():
                continue
        results.append({"conceptId": cid, "fsn": fsn, "matchedTerm": matched_term})
        if len(results) >= limit:
            break
    return results


def search_sqlite(
    conn: sqlite3.Connection,
    query: str,
    active_only: bool,
    semantic_tag: str | None,
    limit: int,
) -> list[dict[str, str]]:
    if query.isdigit():
        rows = conn.execute(
            """
            SELECT c.id,
                   COALESCE((SELECT d.term FROM description d WHERE d.conceptId = c.id AND d.active = 1 AND d.typeId = '900000000000003001' LIMIT 1), '') AS fsn,
                   COALESCE((SELECT d.term FROM description d WHERE d.conceptId = c.id AND d.active = 1 LIMIT 1), '') AS matched
            FROM concept c
            WHERE c.id = ?
            """,
            (query,),
        ).fetchall()
        return [{"conceptId": r[0], "fsn": r[1], "matchedTerm": r[2]} for r in rows]

    has_fts = bool(
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='description_fts'").fetchone())
    active_clause = "AND c.active = 1 AND d.active = 1" if active_only else ""
    if has_fts and active_only:
        tokens = [t.strip() for t in re.split(r"\s+", query.strip()) if t.strip()]
        fts_query = " ".join(f'"{t.replace(chr(34), "")}"' for t in tokens)
        sql = """
            SELECT DISTINCT f.conceptId,
                   COALESCE((SELECT d2.term FROM description d2 WHERE d2.conceptId = f.conceptId AND d2.active = 1 AND d2.typeId = '900000000000003001' LIMIT 1), '') AS fsn,
                   f.term
            FROM description_fts f
            JOIN concept c ON c.id = f.conceptId
            WHERE description_fts MATCH ? AND c.active = 1
            LIMIT ?
        """
        rows = conn.execute(sql, (fts_query, limit * 5)).fetchall()
    else:
        sql = f"""
            SELECT DISTINCT d.conceptId,
                   COALESCE((SELECT d2.term FROM description d2 WHERE d2.conceptId = d.conceptId AND d2.active = 1 AND d2.typeId = '900000000000003001' LIMIT 1), '') AS fsn,
                   d.term
            FROM description d
            JOIN concept c ON c.id = d.conceptId
            WHERE LOWER(d.term) LIKE ? {active_clause}
            LIMIT ?
        """
        rows = conn.execute(sql, (f"%{query.lower()}%", limit * 5)).fetchall()

    results: list[dict[str, str]] = []
    seen: set[str] = set()
    tag_needle = semantic_tag.lower() if semantic_tag else None
    for cid, fsn, matched in rows:
        if cid in seen:
            continue
        if tag_needle:
            m = SEMANTIC_TAG_RE.search(fsn)
            if not m or tag_needle not in m.group(1).lower():
                continue
        seen.add(cid)
        results.append({"conceptId": cid, "fsn": fsn, "matchedTerm": matched})
        if len(results) >= limit:
            break
    return results


def search_map_target_rf2(tables: dict[str, pathlib.Path], target: str,
                          limit: int) -> list[dict[str, str]]:
    needle = target.lower()
    matches: list[dict[str, str]] = []
    for map_name in ("extended_map", "simple_map"):
        with tables[map_name].open("r", encoding="utf-8") as fh:
            header = fh.readline().rstrip("\r\n").split("\t")
            for line in fh:
                row = dict(zip(header, line.rstrip("\r\n").split("\t")))
                if row["active"] == "1" and needle in row["mapTarget"].lower():
                    matches.append({"source": map_name, **row})
                    if len(matches) >= limit:
                        return matches
    return matches


def search_map_target_sqlite(conn: sqlite3.Connection, target: str,
                             limit: int) -> list[dict[str, str]]:
    matches: list[dict[str, str]] = []
    for map_name in ("extended_map", "simple_map"):
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            f'SELECT * FROM "{map_name}" WHERE active = 1 AND LOWER(mapTarget) LIKE ? LIMIT ?',
            (f"%{target.lower()}%", limit - len(matches)),
        ).fetchall()
        for r in rows:
            matches.append({"source": map_name, **{k: str(r[k]) for k in r.keys()}})
        if len(matches) >= limit:
            break
    return matches


def inspect_concepts_rf2(tables: dict[str, pathlib.Path],
                         concept_ids: set[str]) -> dict[str, dict[str, Any]]:
    data: dict[str, dict[str, Any]] = {
        cid: {
            "concept": None,
            "descriptions": [],
            "text_definitions": [],
            "inferred_parents": [],
            "inferred_children": [],
            "inferred_attributes": [],
            "stated_parents": [],
            "stated_attributes": [],
            "concrete_values": [],
            "owl_expressions": [],
            "simple_refsets": [],
            "attribute_values": [],
            "associations_out": [],
            "associations_in": [],
            "simple_maps": [],
            "extended_maps": [],
        } for cid in concept_ids
    }

    with tables["concept"].open("r", encoding="utf-8") as fh:
        header = fh.readline().rstrip("\r\n").split("\t")
        for line in fh:
            parts = line.rstrip("\r\n").split("\t")
            if parts[0] in concept_ids:
                data[parts[0]]["concept"] = dict(zip(header, parts))

    desc_ids: dict[str, str] = {}
    with tables["description"].open("r", encoding="utf-8") as fh:
        header = fh.readline().rstrip("\r\n").split("\t")
        for line in fh:
            parts = line.rstrip("\r\n").split("\t")
            if parts[4] in concept_ids:
                row = dict(zip(header, parts))
                row["languageAcceptability"] = []
                data[parts[4]]["descriptions"].append(row)
                desc_ids[parts[0]] = parts[4]

    with tables["text_definition"].open("r", encoding="utf-8") as fh:
        header = fh.readline().rstrip("\r\n").split("\t")
        for line in fh:
            parts = line.rstrip("\r\n").split("\t")
            if parts[4] in concept_ids:
                row = dict(zip(header, parts))
                row["languageAcceptability"] = []
                data[parts[4]]["text_definitions"].append(row)
                desc_ids[parts[0]] = parts[4]

    if desc_ids:
        lang_by_desc: dict[str, list[dict[str, str]]] = collections.defaultdict(list)
        with tables["language_refset"].open("r", encoding="utf-8") as fh:
            header = fh.readline().rstrip("\r\n").split("\t")
            for line in fh:
                parts = line.rstrip("\r\n").split("\t")
                if parts[5] in desc_ids and parts[2] == "1":
                    lang_by_desc[parts[5]].append({
                        "refsetId": parts[4],
                        "refsetLabel": LANGUAGE_REFSET_LABELS.get(parts[4], parts[4]),
                        "acceptabilityId": parts[6],
                        "acceptabilityLabel": ACCEPTABILITY_LABELS.get(parts[6], parts[6]),
                    })
        for cid in concept_ids:
            for d in data[cid]["descriptions"]:
                d["languageAcceptability"] = lang_by_desc.get(d["id"], [])
            for td in data[cid]["text_definitions"]:
                td["languageAcceptability"] = lang_by_desc.get(td["id"], [])

    def scan_rels(path: pathlib.Path, parent_key: str, attr_key: str,
                  child_key: str | None) -> None:
        with path.open("r", encoding="utf-8") as fh:
            header = fh.readline().rstrip("\r\n").split("\t")
            for line in fh:
                parts = line.rstrip("\r\n").split("\t")
                if parts[2] != "1":
                    continue
                src, dst, tid = parts[4], parts[5], parts[7]
                if src in concept_ids:
                    row = dict(zip(header, parts))
                    if tid == IS_A_TYPE_ID:
                        data[src][parent_key].append(row)
                    else:
                        data[src][attr_key].append(row)
                if child_key and dst in concept_ids and tid == IS_A_TYPE_ID:
                    data[dst][child_key].append(dict(zip(header, parts)))

    scan_rels(tables["relationship"], "inferred_parents", "inferred_attributes",
              "inferred_children")
    scan_rels(tables["stated_relationship"], "stated_parents", "stated_attributes", None)

    with tables["relationship_concrete_values"].open("r", encoding="utf-8") as fh:
        header = fh.readline().rstrip("\r\n").split("\t")
        for line in fh:
            parts = line.rstrip("\r\n").split("\t")
            if parts[2] == "1" and parts[4] in concept_ids:
                data[parts[4]]["concrete_values"].append(dict(zip(header, parts)))

    with tables["owl_expression"].open("r", encoding="utf-8") as fh:
        header = fh.readline().rstrip("\r\n").split("\t")
        for line in fh:
            parts = line.rstrip("\r\n").split("\t")
            if parts[2] == "1" and parts[5] in concept_ids:
                data[parts[5]]["owl_expressions"].append(dict(zip(header, parts)))

    for key, tname in (
        ("simple_refsets", "simple_refset"),
        ("attribute_values", "attribute_value_refset"),
        ("simple_maps", "simple_map"),
        ("extended_maps", "extended_map"),
    ):
        with tables[tname].open("r", encoding="utf-8") as fh:
            header = fh.readline().rstrip("\r\n").split("\t")
            for line in fh:
                parts = line.rstrip("\r\n").split("\t")
                if parts[2] == "1" and parts[5] in concept_ids:
                    data[parts[5]][key].append(dict(zip(header, parts)))

    with tables["association_refset"].open("r", encoding="utf-8") as fh:
        header = fh.readline().rstrip("\r\n").split("\t")
        for line in fh:
            parts = line.rstrip("\r\n").split("\t")
            if parts[2] != "1":
                continue
            if parts[5] in concept_ids:
                data[parts[5]]["associations_out"].append(dict(zip(header, parts)))
            if parts[6] in concept_ids:
                data[parts[6]]["associations_in"].append(dict(zip(header, parts)))

    # Resolve all referenced SCTIDs into human-readable labels
    ids_to_label: set[str] = set()
    for cid, rec in data.items():
        if rec["concept"]:
            ids_to_label.add(rec["concept"]["moduleId"])
        for rel in rec["inferred_parents"] + rec["stated_parents"]:
            ids_to_label.add(rel["destinationId"])
        for rel in rec["inferred_children"]:
            ids_to_label.add(rel["sourceId"])
        for rel in rec["inferred_attributes"] + rec["stated_attributes"]:
            ids_to_label.add(rel["typeId"])
            ids_to_label.add(rel["destinationId"])
        for rel in rec["concrete_values"]:
            ids_to_label.add(rel["typeId"])
        for owl in rec["owl_expressions"]:
            ids_to_label.add(owl["refsetId"])
        for sr in rec["simple_refsets"]:
            ids_to_label.add(sr["refsetId"])
        for av in rec["attribute_values"]:
            ids_to_label.add(av["refsetId"])
            ids_to_label.add(av["valueId"])
        for a in rec["associations_out"]:
            ids_to_label.add(a["refsetId"])
            ids_to_label.add(a["targetComponentId"])
        for a in rec["associations_in"]:
            ids_to_label.add(a["refsetId"])
            ids_to_label.add(a["referencedComponentId"])
        for sm in rec["simple_maps"]:
            ids_to_label.add(sm["refsetId"])
        for em in rec["extended_maps"]:
            ids_to_label.add(em["refsetId"])
            if em["mapCategoryId"]:
                ids_to_label.add(em["mapCategoryId"])

    labels = load_concept_labels(tables, target_ids=ids_to_label, active_only=False)
    for rec in data.values():
        rec["_labels"] = labels
    return data


def inspect_concepts_sqlite(conn: sqlite3.Connection,
                            concept_ids: set[str]) -> dict[str, dict[str, Any]]:
    conn.row_factory = sqlite3.Row
    data: dict[str, dict[str, Any]] = {}
    ids_to_label: set[str] = set()

    def q(sql: str, params: tuple[Any, ...]) -> list[dict[str, str]]:
        return [{
            k: str(r[k]) if r[k] is not None else "" for k in r.keys()
        } for r in conn.execute(sql, params).fetchall()]

    for cid in concept_ids:
        c_rows = q("SELECT * FROM concept WHERE id = ?", (cid,))
        descs = q("SELECT * FROM description WHERE conceptId = ? ORDER BY active DESC, typeId, id",
                  (cid,))
        tdefs = q("SELECT * FROM text_definition WHERE conceptId = ? ORDER BY active DESC, id",
                  (cid,))
        for d in descs + tdefs:
            langs = q(
                "SELECT * FROM language_refset WHERE referencedComponentId = ? AND active = 1",
                (d["id"],))
            d["languageAcceptability"] = [{
                "refsetId":
                    l["refsetId"],
                "refsetLabel":
                    LANGUAGE_REFSET_LABELS.get(l["refsetId"], l["refsetId"]),
                "acceptabilityId":
                    l["acceptabilityId"],
                "acceptabilityLabel":
                    ACCEPTABILITY_LABELS.get(l["acceptabilityId"], l["acceptabilityId"]),
            } for l in langs]

        inf_parents = q(
            "SELECT * FROM relationship WHERE sourceId = ? AND active = 1 AND typeId = ?",
            (cid, IS_A_TYPE_ID))
        inf_children = q(
            "SELECT * FROM relationship WHERE destinationId = ? AND active = 1 AND typeId = ?",
            (cid, IS_A_TYPE_ID))
        inf_attrs = q(
            "SELECT * FROM relationship WHERE sourceId = ? AND active = 1 AND typeId != ?",
            (cid, IS_A_TYPE_ID))
        st_parents = q(
            "SELECT * FROM stated_relationship WHERE sourceId = ? AND active = 1 AND typeId = ?",
            (cid, IS_A_TYPE_ID))
        st_attrs = q(
            "SELECT * FROM stated_relationship WHERE sourceId = ? AND active = 1 AND typeId != ?",
            (cid, IS_A_TYPE_ID))
        cvals = q("SELECT * FROM relationship_concrete_values WHERE sourceId = ? AND active = 1",
                  (cid,))
        owls = q("SELECT * FROM owl_expression WHERE referencedComponentId = ? AND active = 1",
                 (cid,))
        srefs = q("SELECT * FROM simple_refset WHERE referencedComponentId = ? AND active = 1",
                  (cid,))
        avals = q(
            "SELECT * FROM attribute_value_refset WHERE referencedComponentId = ? AND active = 1",
            (cid,))
        aout = q("SELECT * FROM association_refset WHERE referencedComponentId = ? AND active = 1",
                 (cid,))
        ain = q("SELECT * FROM association_refset WHERE targetComponentId = ? AND active = 1",
                (cid,))
        smaps = q("SELECT * FROM simple_map WHERE referencedComponentId = ? AND active = 1", (cid,))
        emaps = q(
            "SELECT * FROM extended_map WHERE referencedComponentId = ? AND active = 1 ORDER BY mapGroup, mapPriority",
            (cid,))

        rec = {
            "concept": c_rows[0] if c_rows else None,
            "descriptions": descs,
            "text_definitions": tdefs,
            "inferred_parents": inf_parents,
            "inferred_children": inf_children,
            "inferred_attributes": inf_attrs,
            "stated_parents": st_parents,
            "stated_attributes": st_attrs,
            "concrete_values": cvals,
            "owl_expressions": owls,
            "simple_refsets": srefs,
            "attribute_values": avals,
            "associations_out": aout,
            "associations_in": ain,
            "simple_maps": smaps,
            "extended_maps": emaps,
        }
        if rec["concept"]:
            ids_to_label.add(rec["concept"]["moduleId"])
        for rel in inf_parents + st_parents:
            ids_to_label.add(rel["destinationId"])
        for rel in inf_children:
            ids_to_label.add(rel["sourceId"])
        for rel in inf_attrs + st_attrs:
            ids_to_label.add(rel["typeId"])
            ids_to_label.add(rel["destinationId"])
        for rel in cvals:
            ids_to_label.add(rel["typeId"])
        for owl in owls:
            ids_to_label.add(owl["refsetId"])
        for sr in srefs:
            ids_to_label.add(sr["refsetId"])
        for av in avals:
            ids_to_label.add(av["refsetId"])
            ids_to_label.add(av["valueId"])
        for a in aout:
            ids_to_label.add(a["refsetId"])
            ids_to_label.add(a["targetComponentId"])
        for a in ain:
            ids_to_label.add(a["refsetId"])
            ids_to_label.add(a["referencedComponentId"])
        for sm in smaps:
            ids_to_label.add(sm["refsetId"])
        for em in emaps:
            ids_to_label.add(em["refsetId"])
            if em["mapCategoryId"]:
                ids_to_label.add(em["mapCategoryId"])
        data[cid] = rec

    labels: dict[str, str] = {}
    if ids_to_label:
        placeholders = ",".join("?" for _ in ids_to_label)
        rows = conn.execute(
            f"""
            SELECT conceptId, typeId, term
            FROM description
            WHERE conceptId IN ({placeholders}) AND active = 1
            ORDER BY CASE WHEN typeId = '900000000000003001' THEN 0 ELSE 1 END
            """,
            tuple(ids_to_label),
        ).fetchall()
        for r in rows:
            if r["conceptId"] not in labels:
                labels[r["conceptId"]] = r["term"]
    for rec in data.values():
        rec["_labels"] = labels
    return data


def format_concept_report(cid: str, rec: dict[str, Any], show_inactive: bool = False) -> str:
    labels: dict[str, str] = rec.get("_labels", {})
    c = rec["concept"]
    if not c:
        return f"Concept {cid}: NOT FOUND"

    status = "ACTIVE" if c["active"] == "1" else "INACTIVE"
    def_status = DEFINITION_STATUS_LABELS.get(c["definitionStatusId"], c["definitionStatusId"])
    mod_label = labels.get(c["moduleId"], c["moduleId"])

    lines = [
        f"=== Concept {cid} [{status}] ===",
        f"EffectiveTime   : {c['effectiveTime']}",
        f"DefinitionStatus: {def_status} ({c['definitionStatusId']})",
        f"Module          : {mod_label} ({c['moduleId']})",
    ]

    descs = [d for d in rec["descriptions"] if show_inactive or d["active"] == "1"]
    if descs:
        lines.append("Descriptions:")
        for d in descs:
            tlabel = DESCRIPTION_TYPE_LABELS.get(d["typeId"], d["typeId"])
            st = "" if d["active"] == "1" else " [INACTIVE]"
            acc = ", ".join(
                f"{x['refsetLabel']}:{x['acceptabilityLabel']}" for x in d["languageAcceptability"])
            acc_str = f" [{acc}]" if acc else ""
            lines.append(f"  - [{tlabel}]{st} {d['term']}{acc_str} (id={d['id']})")

    tdefs = [d for d in rec["text_definitions"] if show_inactive or d["active"] == "1"]
    if tdefs:
        lines.append("Text Definitions:")
        for td in tdefs:
            st = "" if td["active"] == "1" else " [INACTIVE]"
            lines.append(f"  - {st} {td['term']} (id={td['id']})")

    if rec["inferred_parents"]:
        lines.append(f"Inferred IS-A Parents ({len(rec['inferred_parents'])}):")
        for r in rec["inferred_parents"]:
            did = r["destinationId"]
            lines.append(f"  <- {did} | {labels.get(did, '')}")

    if rec["inferred_children"]:
        lines.append(f"Inferred Direct Active Children ({len(rec['inferred_children'])}):")
        for r in rec["inferred_children"][:25]:
            sid = r["sourceId"]
            lines.append(f"  -> {sid} | {labels.get(sid, '')}")
        if len(rec["inferred_children"]) > 25:
            lines.append(f"  ... ({len(rec['inferred_children']) - 25} more)")

    if rec["inferred_attributes"] or rec["concrete_values"]:
        lines.append("Inferred Attribute & Concrete Value Relationships:")
        by_group: dict[int, list[str]] = collections.defaultdict(list)
        for r in rec["inferred_attributes"]:
            grp = int(r["relationshipGroup"])
            tlab = labels.get(r["typeId"], r["typeId"])
            dlab = labels.get(r["destinationId"], r["destinationId"])
            by_group[grp].append(f"{tlab} ({r['typeId']}) = {dlab} ({r['destinationId']})")
        for r in rec["concrete_values"]:
            grp = int(r["relationshipGroup"])
            tlab = labels.get(r["typeId"], r["typeId"])
            by_group[grp].append(f"{tlab} ({r['typeId']}) = {r['value']} [concrete]")
        for grp in sorted(by_group):
            lines.append(f"  Group {grp}:")
            for item in by_group[grp]:
                lines.append(f"    * {item}")

    if rec["owl_expressions"]:
        lines.append(f"OWL Expressions ({len(rec['owl_expressions'])}):")
        for owl in rec["owl_expressions"]:
            lines.append(
                f"  - [{labels.get(owl['refsetId'], owl['refsetId'])}] {owl['owlExpression']}")

    if rec["simple_refsets"]:
        lines.append("Simple Refset Memberships:")
        for sr in rec["simple_refsets"]:
            lines.append(f"  - {labels.get(sr['refsetId'], sr['refsetId'])} ({sr['refsetId']})")

    if rec["attribute_values"]:
        lines.append("AttributeValue Refsets:")
        for av in rec["attribute_values"]:
            lines.append(f"  - {labels.get(av['refsetId'], av['refsetId'])}: "
                         f"{labels.get(av['valueId'], av['valueId'])} ({av['valueId']})")

    if rec["associations_out"]:
        lines.append("Outgoing Historical Associations:")
        for a in rec["associations_out"]:
            lines.append(f"  - {labels.get(a['refsetId'], a['refsetId'])} -> "
                         f"{a['targetComponentId']} | {labels.get(a['targetComponentId'], '')}")

    if rec["associations_in"]:
        lines.append(f"Incoming Historical Associations ({len(rec['associations_in'])}):")
        for a in rec["associations_in"][:15]:
            lines.append(
                f"  - {a['referencedComponentId']} | {labels.get(a['referencedComponentId'], '')} "
                f"--[{labels.get(a['refsetId'], a['refsetId'])}]--> {cid}")
        if len(rec["associations_in"]) > 15:
            lines.append(f"  ... ({len(rec['associations_in']) - 15} more)")

    if rec["simple_maps"]:
        lines.append("Simple Maps:")
        for sm in rec["simple_maps"]:
            lines.append(f"  - {labels.get(sm['refsetId'], sm['refsetId'])}: {sm['mapTarget']}")

    if rec["extended_maps"]:
        lines.append("Extended Maps:")
        for em in sorted(rec["extended_maps"],
                         key=lambda x: (int(x["mapGroup"]), int(x["mapPriority"]))):
            cat = labels.get(em["mapCategoryId"], em["mapCategoryId"])
            lines.append(
                f"  - [{labels.get(em['refsetId'], em['refsetId'])}] "
                f"g{em['mapGroup']}.p{em['mapPriority']} target={em['mapTarget'] or '<UNMAPPED>'} | "
                f"rule={em['mapRule']} | cat={cat}")
            if em["mapAdvice"]:
                lines.append(f"    advice: {em['mapAdvice']}")

    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Search and inspect SNOMED CT concepts.")
    parser.add_argument("--data-dir",
                        type=pathlib.Path,
                        default=DATA_DIR,
                        help="Path to SNOMED-CT/data")
    parser.add_argument("--db",
                        type=pathlib.Path,
                        help="Optional SQLite DB created by build_sqlite.py")
    parser.add_argument("--search", help="Case-insensitive term or SCTID search")
    parser.add_argument("--semantic-tag",
                        help="Filter search results by FSN semantic tag (e.g. disorder)")
    parser.add_argument("--active-only",
                        action="store_true",
                        help="Restrict search to active concepts/descriptions")
    parser.add_argument("--limit", type=int, default=15, help="Max search results")
    parser.add_argument("--concept",
                        action="append",
                        default=[],
                        help="Inspect specific SCTID (repeatable)")
    parser.add_argument("--map-target", help="Reverse lookup by mapTarget (e.g. ICD-10 code E11.9)")
    parser.add_argument("--show-inactive",
                        action="store_true",
                        help="Include inactive descriptions when inspecting")
    parser.add_argument("--format", choices=("text", "json"), default="text")
    args = parser.parse_args()

    if not args.search and not args.concept and not args.map_target:
        parser.error("Provide at least one of --search, --concept, or --map-target.")

    conn: sqlite3.Connection | None = None
    tables: dict[str, pathlib.Path] | None = None
    if args.db:
        if not args.db.exists():
            parser.error(f"SQLite database not found: {args.db}")
        conn = sqlite3.connect(args.db)
    else:
        release_dir = find_release_dir(args.data_dir)
        tables = get_release_tables(release_dir, "Snapshot")

    try:
        if args.search:
            hits = (search_sqlite(conn, args.search, args.active_only,
                                  args.semantic_tag, args.limit) if conn else search_rf2(
                                      tables, args.search, args.active_only, args.semantic_tag,
                                      args.limit))
            if args.format == "json":
                print(json.dumps(hits, indent=2))
            else:
                print(f"Found {len(hits)} matching concepts:")
                for h in hits:
                    print(f"  {h['conceptId']} | {h['fsn'] or h['matchedTerm']}")
                    if h["fsn"] and h["matchedTerm"] != h["fsn"]:
                        print(f"      matched: {h['matchedTerm']}")

        if args.map_target:
            hits = (search_map_target_sqlite(conn, args.map_target, args.limit)
                    if conn else search_map_target_rf2(tables, args.map_target, args.limit))
            if args.format == "json":
                print(json.dumps(hits, indent=2))
            else:
                print(f"Found {len(hits)} map entries for target {args.map_target!r}:")
                for h in hits:
                    print(f"  [{h['source']}] concept={h['referencedComponentId']} "
                          f"refset={h['refsetId']} target={h['mapTarget']}")

        if args.concept:
            cids = set(args.concept)
            inspected = inspect_concepts_sqlite(conn, cids) if conn else inspect_concepts_rf2(
                tables, cids)
            if args.format == "json":
                for rec in inspected.values():
                    rec.pop("_labels", None)
                print(json.dumps(inspected, indent=2))
            else:
                for i, cid in enumerate(args.concept):
                    if i > 0:
                        print()
                    print(
                        format_concept_report(cid, inspected[cid],
                                              show_inactive=args.show_inactive))
    finally:
        if conn:
            conn.close()


if __name__ == "__main__":
    main()
