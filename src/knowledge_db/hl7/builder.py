"""Build the HL7 THO SQLite (relational/graph + FTS5) and USearch vector databases."""

from __future__ import annotations

import collections
import json
import pathlib
import re
import sqlite3
import tarfile
import time
from typing import Any

from knowledge_db.config import HL7_DATA_DIR, HL7_SQLITE_PATH
from knowledge_db.hybrid import (
    build_corpus_vectors,
    finalize_sqlite_build,
    prepare_sqlite_build_conn,
)
from knowledge_db.text_utils import normalize_whitespace, tokenize_for_fts_index

_MAX_SEARCH_DESC = 250
_MAX_RERANK_DESC = 600


def _load_package_resources(
        data_dir: pathlib.Path) -> tuple[dict[str, Any], dict[str, list[dict[str, Any]]]]:
    """Load package.json and categorized FHIR resources from package/ or package.tgz."""
    wanted_prefixes = ("CodeSystem-", "ValueSet-", "NamingSystem-", "List-")
    pkg_meta: dict[str, Any] = {}
    resources: dict[str, list[dict[str, Any]]] = {
        "CodeSystem": [],
        "ValueSet": [],
        "NamingSystem": [],
        "List": [],
    }

    pkg_dir = data_dir / "package"
    if pkg_dir.exists() and (pkg_dir / "package.json").exists():
        pkg_meta = json.loads((pkg_dir / "package.json").read_text(encoding="utf-8"))
        for path in sorted(pkg_dir.glob("*.json")):
            name = path.name
            if not name.startswith(wanted_prefixes):
                continue
            obj = json.loads(path.read_text(encoding="utf-8"))
            rt = obj.get("resourceType")
            if rt in resources:
                resources[rt].append(obj)
        return pkg_meta, resources

    tgz_path = data_dir / "package.tgz"
    if not tgz_path.exists():
        raise FileNotFoundError(f"HL7 package not found under {pkg_dir} or {tgz_path}")

    with tarfile.open(tgz_path, "r:gz") as tf:
        members = sorted((m for m in tf.getmembers() if m.isfile()), key=lambda m: m.name)
        for member in members:
            rel = member.name.removeprefix("package/")
            if "/" in rel:
                continue
            if rel == "package.json":
                fh = tf.extractfile(member)
                if fh is not None:
                    pkg_meta = json.loads(fh.read().decode("utf-8"))
            elif rel.startswith(wanted_prefixes) and rel.endswith(".json"):
                fh = tf.extractfile(member)
                if fh is not None:
                    obj = json.loads(fh.read().decode("utf-8"))
                    rt = obj.get("resourceType")
                    if rt in resources:
                        resources[rt].append(obj)
    return pkg_meta, resources


def _extract_oid(resource: dict[str, Any]) -> str:
    """Return the first urn:oid:* value (stripped of prefix) from resource identifiers."""
    for ident in resource.get("identifier", []):
        val = str(ident.get("value") or "").strip()
        if val.startswith("urn:oid:"):
            return val[len("urn:oid:"):]
        if re.fullmatch(r"[0-9]+(?:\.[0-9]+)+", val):
            return val
    return ""


def _extract_extension_values(resource: dict[str, Any]) -> tuple[str, str]:
    """Return (workgroup, fmm) from HL7 structuredefinition extensions."""
    wg = ""
    fmm = ""
    for ext in resource.get("extension", []):
        url = str(ext.get("url") or "")
        if url.endswith("structuredefinition-wg"):
            wg = str(ext.get("valueCode") or ext.get("valueString") or "").strip()
        elif url.endswith("structuredefinition-fmm"):
            val = ext.get("valueInteger")
            if val is not None:
                fmm = str(val)
    return wg, fmm


def _extract_manifest_domains(lists: list[dict[str, Any]]) -> dict[tuple[str, str], list[str]]:
    """Map (resourceType, id) -> ordered domain tags derived from THO List manifests."""
    list_to_tag = {
        "v2-Publishing": "v2",
        "v2-rendering": "v2",
        "v3-Publishing": "v3",
        "v3-rendering": "v3",
        "cda-Rendering": "cda",
        "fhir-Rendering": "fhir",
        "fhir-Normative": "fhir",
        "unified-Rendering": "unified",
        "retired-Rendering": "retired",
        "deprCSVS-Rendering": "deprecated",
    }
    by_target: dict[tuple[str, str], list[str]] = collections.defaultdict(list)
    for lst in lists:
        tag = list_to_tag.get(str(lst.get("id") or ""))
        if not tag:
            continue
        for entry in lst.get("entry", []):
            ref = str(entry.get("item", {}).get("reference") or "")
            if "/" not in ref:
                continue
            rt, rid = ref.split("/", 1)
            tags = by_target[(rt, rid)]
            if tag not in tags:
                tags.append(tag)
    return by_target


def _resolve_domain(resource_type: str, resource_id: str,
                    manifest_tags: dict[tuple[str, str], list[str]]) -> tuple[str, list[str]]:
    """Determine primary domain ('v2', 'v3', 'cda', 'fhir', 'unified', 'other') and all tags."""
    tags = list(manifest_tags.get((resource_type, resource_id), []))
    for prefix, dom in (("v2-", "v2"), ("v3-", "v3"), ("cda-", "cda"), ("fhir-", "fhir")):
        if resource_id.startswith(prefix) and dom not in tags:
            tags.insert(0, dom)
    for candidate in ("v2", "v3", "cda", "fhir", "unified"):
        if candidate in tags:
            return candidate, tags
    return "other", tags


def _truncate_clean(text: str | None, limit: int) -> str:
    """Normalize whitespace and truncate text cleanly at a word boundary."""
    norm = normalize_whitespace(text or "")
    if len(norm) <= limit:
        return norm
    cut = norm[:limit].rsplit(" ", 1)[0].strip()
    return (cut if len(cut) >= limit // 2 else norm[:limit].strip()) + "..."


def _flatten_concepts(
    concepts: list[dict[str, Any]],
    cs_status: str,
) -> tuple[list[dict[str, Any]], list[tuple[str, str, str]]]:
    """Flatten nested CodeSystem concepts and unify nested + subsumedBy hierarchy edges."""
    flat: list[dict[str, Any]] = []
    edges: list[tuple[str, str, str]] = []
    stack: list[tuple[dict[str, Any], str | None, int]] = [(c, None, 1) for c in reversed(concepts)]

    while stack:
        c, parent_code, depth = stack.pop()
        code = str(c.get("code") or "")
        if not code:
            continue

        props_map: dict[str, list[Any]] = {}
        for prop in c.get("property", []):
            pcode = str(prop.get("code") or "")
            if not pcode:
                continue
            val: Any = None
            for k, v in prop.items():
                if k.startswith("value"):
                    val = v
                    break
            props_map.setdefault(pcode, []).append(val)

        if parent_code is not None:
            edges.append((code, parent_code, "nested"))
        for sup in props_map.get("subsumedBy", []):
            if sup is not None and str(sup).strip():
                edges.append((code, str(sup).strip(), "subsumedBy"))

        raw_statuses = props_map.get("status")
        concept_status = str(raw_statuses[0]) if raw_statuses else cs_status
        not_selectable = 1 if any(bool(v) for v in props_map.get("notSelectable", [])) else 0
        is_abstract = 1 if any(bool(v) for v in props_map.get("abstract", [])) else 0

        designations: list[dict[str, str]] = []
        for desig in c.get("designation", []):
            val = normalize_whitespace(str(desig.get("value") or ""))
            if not val:
                continue
            designations.append({
                "language": str(desig.get("language") or ""),
                "use": str(desig.get("use", {}).get("code") or ""),
                "value": val,
            })

        flat.append({
            "code": code,
            "display": normalize_whitespace(str(c.get("display") or "")),
            "definition": normalize_whitespace(str(c.get("definition") or "")),
            "status": concept_status,
            "is_abstract": is_abstract,
            "not_selectable": not_selectable,
            "nested_parent_code": parent_code,
            "nested_depth": depth,
            "props_map": props_map,
            "designations": designations,
        })

        children = c.get("concept") or []
        for child in reversed(children):
            stack.append((child, code, depth + 1))

    return flat, edges


def _eval_property_filter(
    concept_info: dict[str, Any],
    prop_name: str,
    op: str,
    val: str,
) -> bool:
    """Evaluate a non-hierarchy FHIR ValueSet filter (=, regex, in, not-in) on a concept."""
    if prop_name == "concept":
        candidates = [concept_info["code"]]
    elif prop_name == "inactive":
        is_inactive = concept_info["status"] not in {"active", "N", "B"}
        candidates = ["true" if is_inactive else "false"]
    elif prop_name == "notSelectable":
        candidates = ["true" if concept_info["not_selectable"] else "false"]
    elif prop_name == "status":
        candidates = [concept_info["status"]]
    else:
        raw = concept_info["props_map"].get(prop_name, [])
        candidates = [str(v).lower() if isinstance(v, bool) else str(v) for v in raw]

    if op == "=":
        return val in candidates
    if op == "regex":
        try:
            pattern = re.compile(val)
        except re.error:
            return False
        return any(pattern.search(cand) is not None for cand in candidates)
    if op == "in":
        allowed = {part.strip() for part in val.split(",") if part.strip()}
        return any(cand in allowed for cand in candidates)
    if op == "not-in":
        disallowed = {part.strip() for part in val.split(",") if part.strip()}
        return all(cand not in disallowed for cand in candidates)
    return False


def _expand_all_valuesets(
    valuesets: list[dict[str, Any]],
    cs_by_url: dict[str, dict[str, Any]],
    cs_concepts_by_id: dict[str, dict[str, dict[str, Any]]],
    cs_children_by_id: dict[str, dict[str, set[str]]],
) -> tuple[dict[str, dict[tuple[str, str], tuple[str | None, str]]], set[str]]:
    """Materialize ValueSet compose rules over internal CodeSystems and explicit refs."""
    vs_by_url: dict[str, dict[str, Any]] = {
        str(vs.get("url") or ""): vs for vs in valuesets if vs.get("url")
    }
    vs_by_id: dict[str, dict[str, Any]] = {
        str(vs.get("id") or ""): vs for vs in valuesets if vs.get("id")
    }
    descendants_cache: dict[tuple[str, str], set[str]] = {}
    expanded_cache: dict[str, dict[tuple[str, str], tuple[str | None, str]]] = {}
    external_rule_vs: set[str] = set()

    def _get_descendants(cs_id: str, root_code: str) -> set[str]:
        key = (cs_id, root_code)
        cached = descendants_cache.get(key)
        if cached is not None:
            return cached
        children_map = cs_children_by_id.get(cs_id, {})
        seen: set[str] = set()
        queue = collections.deque(children_map.get(root_code, ()))
        while queue:
            cur = queue.popleft()
            if cur in seen:
                continue
            seen.add(cur)
            queue.extend(children_map.get(cur, ()))
        descendants_cache[key] = seen
        return seen

    def _eval_block(
        vs_id: str,
        block: dict[str, Any],
        visiting: set[str],
    ) -> dict[tuple[str, str], tuple[str | None, str]]:
        sys_url = str(block.get("system") or "")
        explicit = block.get("concept") or []
        filters = block.get("filter") or []
        imported_vs_urls = block.get("valueSet") or []

        imported_union: dict[tuple[str, str], tuple[str | None, str]] | None = None
        if imported_vs_urls:
            imported_union = {}
            for raw_ref in imported_vs_urls:
                base_url = str(raw_ref).split("|", 1)[0]
                target_vs = vs_by_url.get(base_url)
                if target_vs is None:
                    external_rule_vs.add(vs_id)
                    continue
                target_id = str(target_vs.get("id") or "")
                imported_union.update(_expand(target_id, visiting))

        if not sys_url:
            return imported_union or {}

        cs = cs_by_url.get(sys_url)
        if cs is None:
            external_rule_vs.add(vs_id)
            out: dict[tuple[str, str], tuple[str | None, str]] = {}
            for item in explicit:
                code = str(item.get("code") or "")
                if code:
                    disp = normalize_whitespace(str(item.get("display") or ""))
                    out[(sys_url, code)] = (None, disp)
            if imported_union is not None:
                return {k: v for k, v in out.items() if k in imported_union}
            return out

        cs_id = str(cs["id"])
        concepts_map = cs_concepts_by_id.get(cs_id, {})

        if explicit:
            selected_codes = [str(item.get("code") or "") for item in explicit if item.get("code")]
            explicit_displays = {
                str(item["code"]): normalize_whitespace(str(item.get("display") or ""))
                for item in explicit
                if item.get("code")
            }
        else:
            selected_codes = list(concepts_map.keys())
            explicit_displays = {}

        if filters:
            allowed_codes: set[str] | None = None
            for flt in filters:
                op = str(flt.get("op") or "")
                prop = str(flt.get("property") or "concept")
                val = str(flt.get("value") or "")
                if op == "is-a":
                    matched = ({val} | _get_descendants(cs_id, val)) & set(concepts_map)
                elif op == "descendent-of":
                    matched = _get_descendants(cs_id, val) & set(concepts_map)
                elif op in {"=", "regex", "in", "not-in"}:
                    matched = {
                        c_code for c_code in selected_codes if c_code in concepts_map and
                        _eval_property_filter(concepts_map[c_code], prop, op, val)
                    }
                else:
                    matched = set()
                    external_rule_vs.add(vs_id)
                allowed_codes = matched if allowed_codes is None else (allowed_codes & matched)
            selected_codes = [c for c in selected_codes if allowed_codes and c in allowed_codes]

        out = {}
        for code in selected_codes:
            c_info = concepts_map.get(code)
            disp = (c_info["display"] if c_info and c_info["display"] else explicit_displays.get(
                code, ""))
            key = (sys_url, code)
            if imported_union is not None and key not in imported_union:
                continue
            out[key] = (cs_id, disp)
        return out

    def _expand(vs_id: str, visiting: set[str]) -> dict[tuple[str, str], tuple[str | None, str]]:
        if vs_id in expanded_cache:
            return expanded_cache[vs_id]
        if vs_id in visiting:
            return {}
        vs = vs_by_id.get(vs_id)
        if vs is None:
            return {}

        visiting.add(vs_id)
        compose = vs.get("compose") or {}
        included: dict[tuple[str, str], tuple[str | None, str]] = {}
        for block in compose.get("include", []):
            included.update(_eval_block(vs_id, block, visiting))
        for block in compose.get("exclude", []):
            for key in _eval_block(vs_id, block, visiting):
                included.pop(key, None)
        visiting.remove(vs_id)
        expanded_cache[vs_id] = included
        return included

    for vs in valuesets:
        vs_id = str(vs.get("id") or "")
        if vs_id:
            _expand(vs_id, set())

    return expanded_cache, external_rule_vs


def build_hl7_sqlite(
    data_dir: pathlib.Path = HL7_DATA_DIR,
    sqlite_path: pathlib.Path = HL7_SQLITE_PATH,
) -> pathlib.Path:
    """Parse HL7 THO package into SQLite relational tables + FTS5 + summary docs."""
    t0 = time.monotonic()
    print(f"[HL7] Reading package from {data_dir}...", flush=True)
    pkg_meta, resources = _load_package_resources(data_dir)
    codesystems = sorted(resources["CodeSystem"], key=lambda d: str(d.get("id") or ""))
    valuesets = sorted(resources["ValueSet"], key=lambda d: str(d.get("id") or ""))
    namingsystems = sorted(resources["NamingSystem"], key=lambda d: str(d.get("id") or ""))
    manifest_tags = _extract_manifest_domains(resources["List"])

    cs_by_url: dict[str, dict[str, Any]] = {}
    cs_rows: list[tuple[Any, ...]] = []
    cs_concepts_by_id: dict[str, dict[str, dict[str, Any]]] = {}
    cs_children_by_id: dict[str, dict[str, set[str]]] = {}
    cs_parents_by_id: dict[str, dict[str, list[str]]] = {}
    concept_rows: list[tuple[Any, ...]] = []
    hierarchy_rows: list[tuple[str, str, str, str]] = []
    designation_rows: list[tuple[str, str, str, str, str]] = []
    v2_table_rows: list[tuple[Any, ...]] = []

    v2_cs_ids = {
        str(cs.get("id") or "").removeprefix("v2-")
        for cs in codesystems
        if str(cs.get("id") or "").startswith("v2-") and cs.get("id") != "v2-tables"
    }

    for cs in codesystems:
        cs_id = str(cs.get("id") or "")
        url = str(cs.get("url") or "")
        cs_status = str(cs.get("status") or "active")
        cs_content = str(cs.get("content") or "complete")
        domain, tags = _resolve_domain("CodeSystem", cs_id, manifest_tags)
        oid = _extract_oid(cs)
        wg, fmm = _extract_extension_values(cs)
        title = normalize_whitespace(str(cs.get("title") or cs.get("name") or cs_id))
        desc = normalize_whitespace(str(cs.get("description") or ""))
        cs_by_url[url] = cs

        flat_concepts, edges = _flatten_concepts(cs.get("concept") or [], cs_status)
        cs_concepts_by_id[cs_id] = {c["code"]: c for c in flat_concepts}
        children_map: dict[str, set[str]] = collections.defaultdict(set)
        parents_map: dict[str, list[str]] = collections.defaultdict(list)
        seen_edges: set[tuple[str, str, str]] = set()
        for child_code, parent_code, source in edges:
            edge_key = (child_code, parent_code, source)
            if edge_key in seen_edges:
                continue
            seen_edges.add(edge_key)
            hierarchy_rows.append((cs_id, child_code, parent_code, source))
            children_map[parent_code].add(child_code)
            if parent_code not in parents_map[child_code]:
                parents_map[child_code].append(parent_code)
        cs_children_by_id[cs_id] = children_map
        cs_parents_by_id[cs_id] = parents_map

        for c in flat_concepts:
            concept_rows.append((
                cs_id,
                c["code"],
                c["display"],
                c["definition"],
                c["status"],
                c["is_abstract"],
                c["not_selectable"],
                c["nested_parent_code"],
                c["nested_depth"],
                json.dumps(c["props_map"], ensure_ascii=False),
                json.dumps(c["designations"], ensure_ascii=False),
            ))
            for desig in c["designations"]:
                designation_rows.append((
                    cs_id,
                    c["code"],
                    desig["language"],
                    desig["use"],
                    desig["value"],
                ))
            if cs_id == "v2-tables":
                pm = c["props_map"]
                v2_table_rows.append((
                    c["code"],
                    c["display"],
                    c["definition"],
                    str((pm.get("v2-table-oid") or [""])[0] or ""),
                    str((pm.get("v2-cs-oid") or [""])[0] or ""),
                    str((pm.get("v2-cs-uri") or [""])[0] or ""),
                    str((pm.get("v2-vs-oid") or [""])[0] or ""),
                    str((pm.get("v2-vs-uri") or [""])[0] or ""),
                    str((pm.get("v2-table-type") or [""])[0] or ""),
                    str((pm.get("v2-where-used") or [""])[0] or ""),
                    str((pm.get("steward") or [""])[0] or ""),
                    str((pm.get("vocab-domain") or [""])[0] or ""),
                    str((pm.get("v2-version-tbl-introduced") or [""])[0] or ""),
                    str((pm.get("v2-version-csvs-introduced") or [""])[0] or ""),
                    1 if c["code"] in v2_cs_ids else 0,
                ))

        cs_rows.append((
            cs_id,
            url,
            str(cs.get("version") or ""),
            str(cs.get("name") or ""),
            title,
            cs_status,
            cs_content,
            domain,
            json.dumps(tags),
            desc,
            str(cs.get("publisher") or ""),
            str(cs.get("copyright") or ""),
            str(cs.get("hierarchyMeaning") or ""),
            1 if cs.get("caseSensitive") else (0 if cs.get("caseSensitive") is False else None),
            1 if cs.get("compositional") else (0 if cs.get("compositional") is False else None),
            str(cs.get("valueSet") or ""),
            oid,
            wg,
            fmm,
            str(cs.get("language") or ""),
            len(flat_concepts),
        ))

    print(f"[HL7] Materializing ValueSet compose expansions for {len(valuesets):,} ValueSets...",
          flush=True)
    expanded_by_vs, external_rule_vs = _expand_all_valuesets(
        valuesets=valuesets,
        cs_by_url=cs_by_url,
        cs_concepts_by_id=cs_concepts_by_id,
        cs_children_by_id=cs_children_by_id,
    )

    vs_rows: list[tuple[Any, ...]] = []
    vs_rule_rows: list[tuple[Any, ...]] = []
    vs_explicit_rows: list[tuple[str, str, str, str, str]] = []
    vs_expanded_rows: list[tuple[str, str, str | None, str, str]] = []
    vs_system_titles: dict[str, list[str]] = {}

    for vs in valuesets:
        vs_id = str(vs.get("id") or "")
        url = str(vs.get("url") or "")
        status = str(vs.get("status") or "active")
        domain, tags = _resolve_domain("ValueSet", vs_id, manifest_tags)
        oid = _extract_oid(vs)
        wg, _ = _extract_extension_values(vs)
        title = normalize_whitespace(str(vs.get("title") or vs.get("name") or vs_id))
        desc = normalize_whitespace(str(vs.get("description") or ""))
        compose = vs.get("compose") or {}

        explicit_cnt = 0
        filter_cnt = 0
        exclude_cnt = len(compose.get("exclude", []))
        sys_names: list[str] = []
        seen_explicit: set[tuple[str, str, str]] = set()

        for clause_type in ("include", "exclude"):
            for block in compose.get(clause_type, []):
                sys_url = str(block.get("system") or "")
                filters = block.get("filter") or []
                imported = block.get("valueSet") or []
                explicit = block.get("concept") or []
                if clause_type == "include":
                    explicit_cnt += len(explicit)
                    filter_cnt += len(filters)
                    if sys_url:
                        cs_match = cs_by_url.get(sys_url)
                        sys_label = (normalize_whitespace(
                            str(cs_match.get("title") or cs_match.get("id") or ""))
                                     if cs_match else sys_url.rsplit("/", 1)[-1])
                        if sys_label and sys_label not in sys_names:
                            sys_names.append(sys_label)

                vs_rule_rows.append((
                    vs_id,
                    clause_type,
                    sys_url,
                    str(block.get("version") or ""),
                    1 if sys_url in cs_by_url else 0,
                    json.dumps(filters, ensure_ascii=False) if filters else "[]",
                    json.dumps(imported, ensure_ascii=False) if imported else "[]",
                    len(explicit),
                ))
                for item in explicit:
                    code = str(item.get("code") or "")
                    if not code:
                        continue
                    key = (clause_type, sys_url, code)
                    if key in seen_explicit:
                        continue
                    seen_explicit.add(key)
                    vs_explicit_rows.append((
                        vs_id,
                        clause_type,
                        sys_url,
                        code,
                        normalize_whitespace(str(item.get("display") or "")),
                    ))

        vs_system_titles[vs_id] = sys_names
        exp_map = expanded_by_vs.get(vs_id, {})
        for (sys_url, code), (cs_id, disp) in sorted(exp_map.items()):
            vs_expanded_rows.append((vs_id, sys_url, cs_id, code, disp))

        vs_rows.append((
            vs_id,
            url,
            str(vs.get("version") or ""),
            str(vs.get("name") or ""),
            title,
            status,
            domain,
            json.dumps(tags),
            desc,
            str(vs.get("publisher") or ""),
            str(vs.get("copyright") or ""),
            1 if vs.get("immutable") else (0 if vs.get("immutable") is False else None),
            oid,
            wg,
            explicit_cnt,
            filter_cnt,
            exclude_cnt,
            len(exp_map),
            1 if vs_id in external_rule_vs else 0,
        ))

    ns_rows: list[tuple[Any, ...]] = []
    ns_uid_rows: list[tuple[str, str, str, int | None, str]] = []
    for ns in namingsystems:
        ns_id = str(ns.get("id") or "")
        uids = ns.get("uniqueId") or []
        linked_cs_id: str | None = None
        seen_uid: set[tuple[str, str]] = set()
        for uid in uids:
            utype = str(uid.get("type") or "")
            uval = str(uid.get("value") or "")
            if not utype or not uval:
                continue
            if utype == "uri" and uval in cs_by_url and linked_cs_id is None:
                linked_cs_id = str(cs_by_url[uval].get("id") or "")
            if (utype, uval) not in seen_uid:
                seen_uid.add((utype, uval))
                pref = 1 if uid.get("preferred") is True else (
                    0 if uid.get("preferred") is False else None)
                ns_uid_rows.append((
                    ns_id,
                    utype,
                    uval,
                    pref,
                    normalize_whitespace(str(uid.get("comment") or "")),
                ))
        ns_rows.append((
            ns_id,
            str(ns.get("url") or ""),
            str(ns.get("name") or ""),
            normalize_whitespace(str(ns.get("title") or ns.get("name") or ns_id)),
            str(ns.get("status") or ""),
            str(ns.get("kind") or ""),
            normalize_whitespace(str(ns.get("description") or "")),
            normalize_whitespace(str(ns.get("responsible") or "")),
            normalize_whitespace(str(ns.get("publisher") or "")),
            json.dumps(uids, ensure_ascii=False),
            linked_cs_id,
        ))

    # Build unified hl7_summary + hl7_fts rows (CodeSystems + ValueSets + Concepts)
    summary_rows: list[tuple[Any, ...]] = []
    fts_rows: list[tuple[Any, ...]] = []
    vec_idx = 0

    for cs_row in cs_rows:
        (cs_id, url, _ver, name, title, status, content, domain, _tags, desc, _pub, _copy, _hm,
         _case, _comp, _vs, oid, _wg, _fmm, _lang, c_cnt) = cs_row
        rec_id = f"codesystem:{cs_id}"
        parts = [f"HL7 CodeSystem: {title} ({cs_id})"]
        if domain != "other":
            parts[0] += f" | Domain: {domain}"
        if oid:
            parts[0] += f" | OID: {oid}"
        if desc:
            parts.append(f"Description: {_truncate_clean(desc, _MAX_SEARCH_DESC)}")
        search_doc = "\n".join(parts)

        rerank_parts = [f"HL7 CodeSystem: {title} ({cs_id}) | domain={domain} | status={status}"]
        if oid:
            rerank_parts[0] += f" | oid={oid}"
        if desc:
            rerank_parts.append(f"Description: {_truncate_clean(desc, _MAX_RERANK_DESC)}")
        rerank_doc = "\n".join(rerank_parts)

        fts_text = normalize_whitespace(f"{cs_id} {name} {title} {url} {oid} {domain} {desc}")
        is_active = 1 if status == "active" else 0
        summary_rows.append((
            vec_idx,
            rec_id,
            "codesystem",
            cs_id,
            cs_id,
            url,
            title,
            title,
            domain,
            status,
            is_active,
            1,
            content,
            oid,
            desc,
            search_doc,
            rerank_doc,
        ))
        fts_rows.append((
            vec_idx,
            rec_id,
            "codesystem",
            cs_id,
            domain,
            status,
            is_active,
            1,
            content,
            oid,
            cs_id,
            title,
            fts_text,
            tokenize_for_fts_index(fts_text),
        ))
        vec_idx += 1

    for vs_row in vs_rows:
        (vs_id, url, _ver, name, title, status, domain, _tags, desc, _pub, _copy, _imm, oid, _wg,
         _exp_cnt, _flt_cnt, _exc_cnt, _expanded_cnt, _ext) = vs_row
        rec_id = f"valueset:{vs_id}"
        sys_names = vs_system_titles.get(vs_id, [])
        header = f"HL7 ValueSet: {title} ({vs_id})"
        if domain != "other":
            header += f" | Domain: {domain}"
        if oid:
            header += f" | OID: {oid}"
        if sys_names:
            header += f" | Systems: {', '.join(sys_names[:3])}"
        parts = [header]
        if desc:
            parts.append(f"Description: {_truncate_clean(desc, _MAX_SEARCH_DESC)}")
        search_doc = "\n".join(parts)

        rerank_parts = [f"HL7 ValueSet: {title} ({vs_id}) | domain={domain} | status={status}"]
        if sys_names:
            rerank_parts[0] += f" | Systems: {', '.join(sys_names[:6])}"
        if desc:
            rerank_parts.append(f"Description: {_truncate_clean(desc, _MAX_RERANK_DESC)}")
        rerank_doc = "\n".join(rerank_parts)

        fts_text = normalize_whitespace(
            f"{vs_id} {name} {title} {url} {oid} {domain} {' '.join(sys_names)} {desc}")
        is_active = 1 if status == "active" else 0
        summary_rows.append((
            vec_idx,
            rec_id,
            "valueset",
            vs_id,
            vs_id,
            url,
            title,
            "",
            domain,
            status,
            is_active,
            1,
            "compose",
            oid,
            desc,
            search_doc,
            rerank_doc,
        ))
        fts_rows.append((
            vec_idx,
            rec_id,
            "valueset",
            vs_id,
            domain,
            status,
            is_active,
            1,
            "compose",
            oid,
            vs_id,
            title,
            fts_text,
            tokenize_for_fts_index(fts_text),
        ))
        vec_idx += 1

    cs_meta_lookup = {
        r[0]: {
            "url": r[1],
            "title": r[4],
            "content": r[6],
            "domain": r[7],
            "oid": r[16]
        } for r in cs_rows
    }

    for cs in codesystems:
        cs_id = str(cs.get("id") or "")
        cs_meta = cs_meta_lookup[cs_id]
        cs_title = cs_meta["title"]
        concepts_map = cs_concepts_by_id[cs_id]
        parents_map = cs_parents_by_id[cs_id]

        for code, c in concepts_map.items():
            rec_id = f"concept:{cs_id}#{code}"
            display = c["display"] or code
            defn = c["definition"]
            status = c["status"]
            is_active = 1 if status in {"active", "N", "B"} else 0
            is_selectable = 0 if c["not_selectable"] else 1

            # Collect parent labels (up to 4)
            parent_labels: list[str] = []
            for p_code in parents_map.get(code, []):
                p_info = concepts_map.get(p_code)
                p_disp = (p_info["display"] if p_info and p_info["display"] else p_code)
                if p_disp and p_disp not in parent_labels:
                    parent_labels.append(p_disp)

            # Separate concise en/zh designations for search_doc vs all designations for FTS/rerank
            all_desigs: list[str] = []
            en_zh_desigs: list[str] = []
            seen_d: set[str] = {display.lower()}
            for d in c["designations"]:
                val = d["value"]
                low = val.lower()
                if low in seen_d:
                    continue
                seen_d.add(low)
                all_desigs.append(f"{val} [{d['language']}]" if d["language"] else val)
                if d["language"] in {"en", "zh", "zh-TW", "zh-Hant", ""}:
                    en_zh_desigs.append(val)

            search_parts = [f"{display} ({code}) | {cs_title} ({cs_id})"]
            if en_zh_desigs:
                search_parts.append(f"Designations: {'; '.join(en_zh_desigs[:6])}")
            if parent_labels:
                search_parts.append(f"Parents: {'; '.join(parent_labels[:4])}")
            if defn:
                search_parts.append(f"Definition: {_truncate_clean(defn, _MAX_SEARCH_DESC)}")
            search_doc = "\n".join(search_parts)

            rerank_parts = [
                f"{display} ({code}) | {cs_title} ({cs_id}) | domain={cs_meta['domain']} | status={status}"
            ]
            if not is_selectable:
                rerank_parts[0] += " | notSelectable"
            if all_desigs:
                rerank_parts.append(f"Designations: {'; '.join(all_desigs[:12])}")
            if parent_labels:
                rerank_parts.append(f"Parents: {'; '.join(parent_labels[:6])}")
            where_used = c["props_map"].get("v2-where-used")
            if where_used:
                rerank_parts.append(f"V2 Where Used: {', '.join(str(x) for x in where_used)}")
            if defn:
                rerank_parts.append(f"Definition: {_truncate_clean(defn, _MAX_RERANK_DESC)}")
            rerank_doc = "\n".join(rerank_parts)

            extra_props = " ".join(str(x) for x in (where_used or []))
            fts_text = normalize_whitespace(
                f"{code} {cs_id} {display} {cs_title} {' '.join(d['value'] for d in c['designations'])} "
                f"{' '.join(parent_labels)} {extra_props} {defn}")

            summary_rows.append((
                vec_idx,
                rec_id,
                "concept",
                cs_id,
                code,
                cs_meta["url"],
                display,
                cs_title,
                cs_meta["domain"],
                status,
                is_active,
                is_selectable,
                cs_meta["content"],
                cs_meta["oid"],
                defn,
                search_doc,
                rerank_doc,
            ))
            fts_rows.append((
                vec_idx,
                rec_id,
                "concept",
                cs_id,
                cs_meta["domain"],
                status,
                is_active,
                is_selectable,
                cs_meta["content"],
                cs_meta["oid"],
                code,
                display,
                fts_text,
                tokenize_for_fts_index(fts_text),
            ))
            vec_idx += 1

    print(
        f"[HL7] Writing SQLite DB ({len(cs_rows):,} CodeSystems, {len(vs_rows):,} ValueSets, "
        f"{len(concept_rows):,} Concepts, {len(vs_expanded_rows):,} expanded VS rows)...",
        flush=True,
    )
    sqlite_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = sqlite_path.with_suffix(".sqlite.tmp")
    if tmp_path.exists():
        tmp_path.unlink()
    conn = prepare_sqlite_build_conn(tmp_path)
    try:
        conn.executescript("""
            CREATE TABLE hl7_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE codesystem (
                id TEXT PRIMARY KEY,
                url TEXT NOT NULL UNIQUE,
                version TEXT,
                name TEXT,
                title TEXT,
                status TEXT NOT NULL,
                content TEXT NOT NULL,
                domain TEXT NOT NULL,
                domains_json TEXT,
                description TEXT,
                publisher TEXT,
                copyright TEXT,
                hierarchy_meaning TEXT,
                case_sensitive INTEGER,
                compositional INTEGER,
                value_set TEXT,
                oid TEXT,
                workgroup TEXT,
                fmm TEXT,
                language TEXT,
                concept_count INTEGER NOT NULL
            );

            CREATE TABLE codesystem_concept (
                cs_id TEXT NOT NULL,
                code TEXT NOT NULL,
                display TEXT,
                definition TEXT,
                status TEXT NOT NULL,
                is_abstract INTEGER NOT NULL,
                not_selectable INTEGER NOT NULL,
                nested_parent_code TEXT,
                nested_depth INTEGER NOT NULL,
                properties_json TEXT,
                designations_json TEXT,
                PRIMARY KEY (cs_id, code)
            );

            CREATE TABLE concept_hierarchy (
                cs_id TEXT NOT NULL,
                child_code TEXT NOT NULL,
                parent_code TEXT NOT NULL,
                source TEXT NOT NULL,
                PRIMARY KEY (cs_id, child_code, parent_code, source)
            );

            CREATE TABLE concept_designation (
                cs_id TEXT NOT NULL,
                code TEXT NOT NULL,
                language TEXT,
                use_code TEXT,
                value TEXT NOT NULL
            );

            CREATE TABLE v2_table (
                table_id TEXT PRIMARY KEY,
                display TEXT,
                definition TEXT,
                table_oid TEXT,
                cs_oid TEXT,
                cs_uri TEXT,
                vs_oid TEXT,
                vs_uri TEXT,
                table_type TEXT,
                where_used TEXT,
                steward TEXT,
                vocab_domain TEXT,
                version_introduced TEXT,
                version_csvs_introduced TEXT,
                has_codesystem INTEGER NOT NULL
            );

            CREATE TABLE valueset (
                id TEXT PRIMARY KEY,
                url TEXT NOT NULL UNIQUE,
                version TEXT,
                name TEXT,
                title TEXT,
                status TEXT NOT NULL,
                domain TEXT NOT NULL,
                domains_json TEXT,
                description TEXT,
                publisher TEXT,
                copyright TEXT,
                immutable INTEGER,
                oid TEXT,
                workgroup TEXT,
                explicit_count INTEGER NOT NULL,
                filter_count INTEGER NOT NULL,
                exclude_count INTEGER NOT NULL,
                expanded_count INTEGER NOT NULL,
                has_external_rules INTEGER NOT NULL
            );

            CREATE TABLE valueset_compose_rule (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                vs_id TEXT NOT NULL,
                clause_type TEXT NOT NULL,
                system_url TEXT,
                system_version TEXT,
                is_internal_system INTEGER NOT NULL,
                filter_json TEXT,
                value_sets_json TEXT,
                explicit_concept_count INTEGER NOT NULL
            );

            CREATE TABLE valueset_explicit_concept (
                vs_id TEXT NOT NULL,
                clause_type TEXT NOT NULL,
                system_url TEXT NOT NULL,
                code TEXT NOT NULL,
                display TEXT,
                PRIMARY KEY (vs_id, clause_type, system_url, code)
            );

            CREATE TABLE valueset_expanded_concept (
                vs_id TEXT NOT NULL,
                system_url TEXT NOT NULL,
                cs_id TEXT,
                code TEXT NOT NULL,
                display TEXT,
                PRIMARY KEY (vs_id, system_url, code)
            );

            CREATE TABLE namingsystem (
                id TEXT PRIMARY KEY,
                url TEXT NOT NULL,
                name TEXT,
                title TEXT,
                status TEXT NOT NULL,
                kind TEXT NOT NULL,
                description TEXT,
                responsible TEXT,
                publisher TEXT,
                unique_ids_json TEXT,
                linked_cs_id TEXT
            );

            CREATE TABLE namingsystem_uid (
                ns_id TEXT NOT NULL,
                type TEXT NOT NULL,
                value TEXT NOT NULL,
                preferred INTEGER,
                comment TEXT,
                PRIMARY KEY (ns_id, type, value)
            );

            CREATE TABLE hl7_summary (
                vec_idx INTEGER PRIMARY KEY,
                record_id TEXT NOT NULL UNIQUE,
                entry_type TEXT NOT NULL,
                resource_id TEXT NOT NULL,
                code TEXT NOT NULL,
                canonical_url TEXT NOT NULL,
                title TEXT NOT NULL,
                cs_title TEXT,
                domain TEXT NOT NULL,
                status TEXT NOT NULL,
                is_active INTEGER NOT NULL,
                is_selectable INTEGER NOT NULL,
                content TEXT,
                oid TEXT,
                description TEXT,
                search_doc TEXT NOT NULL,
                rerank_doc TEXT NOT NULL
            );

            CREATE VIRTUAL TABLE hl7_fts USING fts5(
                vec_idx UNINDEXED,
                record_id UNINDEXED,
                entry_type UNINDEXED,
                resource_id UNINDEXED,
                domain UNINDEXED,
                status UNINDEXED,
                is_active UNINDEXED,
                is_selectable UNINDEXED,
                content UNINDEXED,
                oid UNINDEXED,
                code,
                title,
                term_text,
                fts_tokens,
                tokenize='unicode61'
            );
            """)

        meta_items = [
            ("package_name", str(pkg_meta.get("name") or "hl7.terminology")),
            ("package_version", str(pkg_meta.get("version") or "7.5.0")),
            ("fhir_version", ",".join(pkg_meta.get("fhirVersions") or ["5.0.0"])),
            ("package_date", str(pkg_meta.get("date") or "")),
            ("total_indexed", str(len(summary_rows))),
        ]
        conn.executemany("INSERT INTO hl7_meta VALUES (?, ?)", meta_items)
        conn.executemany(
            "INSERT INTO codesystem VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            cs_rows,
        )
        conn.executemany(
            "INSERT INTO codesystem_concept VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            concept_rows,
        )
        conn.executemany(
            "INSERT INTO concept_hierarchy VALUES (?, ?, ?, ?)",
            hierarchy_rows,
        )
        conn.executemany(
            "INSERT INTO concept_designation VALUES (?, ?, ?, ?, ?)",
            designation_rows,
        )
        conn.executemany(
            "INSERT INTO v2_table VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            v2_table_rows,
        )
        conn.executemany(
            "INSERT INTO valueset VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            vs_rows,
        )
        conn.executemany(
            """INSERT INTO valueset_compose_rule
               (vs_id, clause_type, system_url, system_version, is_internal_system,
                filter_json, value_sets_json, explicit_concept_count)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            vs_rule_rows,
        )
        conn.executemany(
            "INSERT INTO valueset_explicit_concept VALUES (?, ?, ?, ?, ?)",
            vs_explicit_rows,
        )
        conn.executemany(
            "INSERT INTO valueset_expanded_concept VALUES (?, ?, ?, ?, ?)",
            vs_expanded_rows,
        )
        conn.executemany(
            "INSERT INTO namingsystem VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ns_rows,
        )
        conn.executemany(
            "INSERT INTO namingsystem_uid VALUES (?, ?, ?, ?, ?)",
            ns_uid_rows,
        )
        conn.executemany(
            "INSERT INTO hl7_summary VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            summary_rows,
        )
        conn.executemany(
            "INSERT INTO hl7_fts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            fts_rows,
        )

        conn.executescript("""
            CREATE INDEX idx_cs_oid ON codesystem(oid);
            CREATE INDEX idx_cs_domain ON codesystem(domain, status);
            CREATE INDEX idx_concept_code ON codesystem_concept(code);
            CREATE INDEX idx_hier_parent ON concept_hierarchy(cs_id, parent_code);
            CREATE INDEX idx_hier_child ON concept_hierarchy(cs_id, child_code);
            CREATE INDEX idx_desig_key ON concept_designation(cs_id, code);
            CREATE INDEX idx_vs_oid ON valueset(oid);
            CREATE INDEX idx_vs_domain ON valueset(domain, status);
            CREATE INDEX idx_vs_rule_vs ON valueset_compose_rule(vs_id);
            CREATE INDEX idx_vs_exp_cs_code ON valueset_expanded_concept(cs_id, code);
            CREATE INDEX idx_ns_uid_val ON namingsystem_uid(type, value);
            CREATE INDEX idx_summary_type ON hl7_summary(entry_type, domain, status);
            CREATE INDEX idx_summary_resource ON hl7_summary(resource_id, entry_type);
            CREATE INDEX idx_summary_code ON hl7_summary(code);
            CREATE INDEX idx_summary_url ON hl7_summary(canonical_url);
            CREATE INDEX idx_summary_oid ON hl7_summary(oid);
            """)
        finalize_sqlite_build(conn, fts_tables=("hl7_fts",))
    finally:
        conn.close()
    tmp_path.replace(sqlite_path)

    print(f"[HL7] SQLite built at {sqlite_path} in {time.monotonic() - t0:.1f}s", flush=True)
    return sqlite_path


def build_hl7_vectors(
    sqlite_path: pathlib.Path = HL7_SQLITE_PATH,
    vectors_path: pathlib.Path | None = None,
    usearch_path: pathlib.Path | None = None,
    embedder: object | None = None,
    embed_model: str | None = None,
    batch_size: int = 64,
    chunk_size: int = 4096,
) -> int:
    """Encode hl7_summary search_doc rows into float16 memmap + USearch HNSW index."""
    return build_corpus_vectors(
        terminology="hl7",
        sqlite_path=sqlite_path,
        summary_table="hl7_summary",
        label="HL7",
        vectors_path=vectors_path,
        usearch_path=usearch_path,
        embedder=embedder,
        embed_model=embed_model,
        batch_size=batch_size,
        chunk_size=chunk_size,
    )
