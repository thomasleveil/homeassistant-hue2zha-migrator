"""Backup (what the Hue bridge did) vs current Home Assistant (what exists now) (pure).

For every automation generated from the backup: is it already in Home Assistant (same id), or is another
automation already fired by the same remote (made by hand, a blueprint...)? Are its scenes there, with
entities added by the user? Are its helpers there, or helpers made by hand playing the same role?

Statuses: missing (create) / identical (nothing to do) / different (update, diff shown) / conflict (another
automation on the same remote: adopt it, update it, or replace it; never a second one silently) / disabled
(disabled on Hue: listed only). Scene entities added by the user are kept, except by "replace", which lists
them before.
"""

from __future__ import annotations

import copy
import difflib
import json
import re
from typing import Any

import yaml

HELPER_RE = re.compile(r"\b(input_(?:number|boolean|datetime|text|select)\.[a-z0-9_]+)")


def device_ids(cfg: dict, aliases: dict[str, str] | None = None) -> set[str]:
    """Devices whose events fire the automation (device triggers, zha_event / hue_event by device id or
    IEEE, blueprint inputs). aliases: IEEE -> device id."""
    aliases = aliases or {}
    out: set[str] = set()
    for t in (cfg.get("triggers") or cfg.get("trigger") or []):
        if not isinstance(t, dict):
            continue
        if isinstance(t.get("device_id"), str):
            out.add(t["device_id"])
        for key in ("device_id", "device_ieee"):
            if isinstance((t.get("event_data") or {}).get(key), str):
                out.add(t["event_data"][key])
    for v in ((cfg.get("use_blueprint") or {}).get("input") or {}).values():
        if isinstance(v, str):
            out.add(v)
    return {aliases.get(d.lower(), d) for d in out if d and not d.startswith("<")}


def _tail(a: str, b: str) -> int:
    x, y = a.split(".", 1)[1].split("_")[::-1], b.split(".", 1)[1].split("_")[::-1]
    n = 0
    while n < min(len(x), len(y)) and x[n] == y[n]:
        n += 1
    return n


def map_helpers(generated: list[str], existing: set[str]) -> dict[str, str]:
    """Generated helper -> helper used by a hand-made automation for the same role (same name ending)."""
    out = {}
    for g in generated:
        cands = sorted(((_tail(g, c), c) for c in existing if c != g and c.split(".")[0] == g.split(".")[0]), reverse=True)
        if cands and cands[0][0] >= 2 and (len(cands) == 1 or cands[1][0] < cands[0][0]):
            out[g] = cands[0][1]
    return out


def _same(a: Any, b: Any, key: str = "") -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        tol = 10 if "kelvin" in key else 1 if key == "brightness" else 0.002
        return abs(a - b) <= tol
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return all(_same(x, y, key) for x, y in zip(a, b, strict=True))
    return a == b


def scene_diff(gen: dict, ha: dict | None) -> dict:
    if ha is None:
        return {"id": gen["id"], "name": gen.get("name"), "status": "missing", "added_by_user": [], "removed": [],
                "changed": {}, "removed_on_replace": []}
    ge, he = gen.get("entities") or {}, ha.get("entities") or {}
    added = sorted(set(he) - set(ge))
    removed = sorted(set(ge) - set(he))
    changed = {}
    for e, st in ge.items():
        if e not in he:
            continue
        diff = [k for k, v in st.items() if not _same((he[e] or {}).get(k), v, k)]
        if diff:
            changed[e] = {"ha": {k: (he[e] or {}).get(k) for k in diff}, "backup": {k: st[k] for k in diff}}
    status = "identical" if not (added or removed or changed) else "different"
    return {"id": gen["id"], "name": gen.get("name"), "status": status, "added_by_user": added, "removed": removed,
            "changed": changed, "removed_on_replace": added}


def _dump(cfg: dict) -> list[str]:
    return yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False, width=120).splitlines()


def _diff(old: dict, new: dict) -> list[str]:
    return list(difflib.unified_diff(_dump(old), _dump(new), "home-assistant", "hue2zha", n=1, lineterm=""))


def _rename(cfg: dict, mapping: dict[str, str]) -> dict:
    text = json.dumps(cfg, ensure_ascii=False)
    for a, b in mapping.items():
        text = re.sub(rf"\b{re.escape(a)}\b", b, text)
    return json.loads(text)


def audit_rules(proposals: list[dict], ha: dict) -> dict[str, dict]:
    """ha: {"automations": [configs], "scenes": [configs], "states": set of entity ids,
    "automation_entities": {automation id: entity id}, "device_aliases": {IEEE: device id}}."""
    autos = ha.get("automations") or []
    by_id = {a.get("id"): a for a in autos}
    scenes = {s.get("id"): s for s in ha.get("scenes") or []}
    states = set(ha.get("states") or ())
    out = {}
    for p in proposals:
        aliases = ha.get("device_aliases") or {}
        devs = device_ids(p["config"], aliases)
        matches = []
        for a in autos:
            same = a.get("id") == p["id"]
            if same or (devs & device_ids(a, aliases)):
                matches.append({"id": a.get("id"), "alias": a.get("alias"), "same_id": same,
                                "entity_id": (ha.get("automation_entities") or {}).get(a.get("id")),
                                "by": "id" if same else "device"})
        foreign = [m for m in matches if not m["same_id"]]
        refs: set[str] = set()
        for m in foreign:
            refs |= set(HELPER_RE.findall(json.dumps(by_id[m["id"]])))
        gen_helpers = [h["entity_id"] for h in p.get("helpers") or []]
        mapped = map_helpers(gen_helpers, refs)
        helpers = {"present": [h for h in gen_helpers if h in states], "mapped": mapped,
                   "missing": [h for h in gen_helpers if h not in states and h not in mapped]}
        scene_rows = [scene_diff(sc, scenes.get(sc["id"])) for sc in p.get("scenes") or []]
        row: dict[str, Any] = {"id": p["id"], "automations": matches, "duplicate": len(matches) >= 2,
                               "helpers": helpers, "scenes": scene_rows, "config_diff": []}
        own = by_id.get(p["id"])
        if p.get("disabled"):
            row |= {"status": "disabled", "actions": []}
        elif foreign:
            row |= {"status": "conflict", "actions": ["adopt", "update", "replace"]}
            row["config_diff"] = _diff(by_id[foreign[0]["id"]], adapt(p, row, ha, "update")["config"])
        elif own is not None:
            row["config_diff"] = _diff(own, p["config"]) if own != p["config"] else []
            different = row["config_diff"] or helpers["missing"] or any(s["status"] != "identical" for s in scene_rows)
            row |= {"status": "different", "actions": ["update"]} if different else {"status": "identical", "actions": []}
        else:
            row |= {"status": "missing", "actions": ["create"]}
        out[p["id"]] = row
    return out


def adapt(p: dict, row: dict, ha: dict, mode: str) -> dict:
    """The proposal as it will be written. update/create: under the id of the automation already on this
    remote, with its helpers, scenes merged (user additions kept). replace: as generated, the other
    automations of the remote to disable, scenes as generated."""
    scenes = {s.get("id"): s for s in ha.get("scenes") or []}
    foreign = [m for m in row["automations"] if not m["same_id"]]
    if mode == "replace":
        return p | {"config": copy.deepcopy(p["config"]), "disable": [m["entity_id"] or f"automation.{m['id']}" for m in foreign]}
    mapped = row["helpers"]["mapped"]
    config = _rename(p["config"], mapped)
    if foreign:
        config["id"] = foreign[0]["id"]
    merged = []
    for sc in p.get("scenes") or []:
        old = (scenes.get(sc["id"]) or {}).get("entities") or {}
        merged.append(sc | {"entities": {**{e: v for e, v in old.items() if e not in sc["entities"]}, **sc["entities"]}})
    return p | {"config": config, "helpers": [h for h in p.get("helpers") or [] if h["entity_id"] not in mapped],
                "scenes": merged, "disable": []}


def extra_in_ha(proposals: list[dict], ha: dict) -> dict[str, list[str]]:
    """hue2zha automations / scenes present in Home Assistant that the backup does not produce."""
    rows = audit_rules(proposals, ha)
    matched = {a["id"] for r in rows.values() for a in r["automations"]}
    scene_ids = {sc["id"] for p in proposals for sc in p.get("scenes") or []}
    return {"automations": [a.get("id") for a in ha.get("automations") or []
                            if str(a.get("id", "")).startswith("hue2zha") and a.get("id") not in matched],
            "scenes": [s.get("id") for s in ha.get("scenes") or []
                       if str(s.get("id", "")).startswith("hue2zha") and s.get("id") not in scene_ids]}
