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

from .rules import slug

HELPER_RE = re.compile(r"\b(input_(?:number|boolean|datetime|text|select)\.[a-z0-9_]+)")
LIGHT_RE = re.compile(r"\b(light\.[a-z0-9_]+)")
SCENE_RE = re.compile(r"\b(scene\.[a-z0-9_]+)")
BINARY_RE = re.compile(r"\b(binary_sensor\.[a-z0-9_]+)")


def _triggers(cfg: dict) -> list[dict]:
    """The triggers, `trigger:` (legacy, possibly a single dict) or `triggers:`."""
    raw = cfg.get("triggers") or cfg.get("trigger") or []
    return [t for t in ([raw] if isinstance(raw, dict) else raw) if isinstance(t, dict)]


def _entity_list(value: Any) -> list[str]:
    return [value] if isinstance(value, str) else [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def motion_entities(cfg: dict) -> set[str]:
    """binary_sensor entities whose state fires the automation (state triggers)."""
    return {e for t in _triggers(cfg) if (t.get("trigger") or t.get("platform")) == "state"
            for e in _entity_list(t.get("entity_id")) if e.startswith("binary_sensor.")}


def light_entities(cfg: dict, scenes: dict[str, set[str]] | None = None) -> set[str]:
    """Lights the automation acts on: named in its actions (or blueprint inputs), or members of a scene
    (scenes.yaml) it recalls. scenes: scene entity id -> its light entities."""
    text = json.dumps([cfg.get("actions") or cfg.get("action") or [], (cfg.get("use_blueprint") or {}).get("input") or {}])
    out = set(LIGHT_RE.findall(text))
    for sid in SCENE_RE.findall(text):
        out |= (scenes or {}).get(sid, set())
    return out


def by_entity(gen: dict, other: dict, scenes: dict[str, set[str]] | None = None) -> bool:
    """`other` fires on a motion sensor of `gen` and drives one of its lights (a notification on the same
    sensor is not a conflict). Blueprint inputs count as both trigger and action."""
    sensors = motion_entities(gen)
    if not sensors:
        return False
    watched = motion_entities(other) | set(BINARY_RE.findall(json.dumps((other.get("use_blueprint") or {}).get("input") or {})))
    return bool(sensors & watched) and bool(light_entities(gen) & light_entities(other, scenes))


def device_ids(cfg: dict, aliases: dict[str, str] | None = None) -> set[str]:
    """Devices whose events fire the automation (device triggers, zha_event / hue_event by device id or
    IEEE, blueprint inputs). aliases: IEEE -> device id."""
    aliases = aliases or {}
    out: set[str] = set()
    for t in _triggers(cfg):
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
    "automation_entities": {automation id: entity id}, "device_aliases": {IEEE: device id},
    "automation_enabled": {automation id: bool} (entity state; absent: `initial_state`)}.

    A turned-off automation is listed (`enabled: False`) but never makes a conflict. "update" is offered
    only when it leaves one enabled automation on the remote: never on a blueprint automation (its
    `use_blueprint` would be lost), never when ours and another one are both enabled (`update_blocked`)."""
    autos = ha.get("automations") or []
    by_id = {a.get("id"): a for a in autos}
    scenes = {s.get("id"): s for s in ha.get("scenes") or []}
    scene_lights = {f"scene.{key}": set(LIGHT_RE.findall(" ".join(s.get("entities") or {})))
                    for s in ha.get("scenes") or [] for key in (s.get("id"), slug(s.get("name") or "")) if key}
    states = set(ha.get("states") or ())
    enabled = ha.get("automation_enabled") or {}
    out = {}
    for p in proposals:
        aliases = ha.get("device_aliases") or {}
        devs = device_ids(p["config"], aliases)
        own_scenes = {f"scene.{slug(s.get('name') or '')}": set(s.get("entities") or {}) for s in p.get("scenes") or []}
        gen = {**p["config"], "actions": [p["config"].get("actions"), sorted(e for v in own_scenes.values() for e in v)]}
        matches = []
        for a in autos:
            same = a.get("id") == p["id"]
            by = "id" if same else "device" if devs & device_ids(a, aliases) else "entity" if by_entity(gen, a, scene_lights) else None
            if by:
                matches.append({"id": a.get("id"), "alias": a.get("alias"), "same_id": same,
                                "entity_id": (ha.get("automation_entities") or {}).get(a.get("id")), "by": by,
                                "enabled": enabled.get(a.get("id"), a.get("initial_state", True) is not False),
                                "blueprint": "use_blueprint" in a})
        live = [m for m in matches if m["enabled"]]
        foreign = [m for m in live if not m["same_id"]]
        refs: set[str] = set()
        for m in foreign:
            refs |= set(HELPER_RE.findall(json.dumps(by_id[m["id"]])))
        gen_helpers = [h["entity_id"] for h in p.get("helpers") or []]
        mapped = map_helpers(gen_helpers, refs)
        # migrated by 0.9.3 or earlier: the helper under its old (partly French) name, when only that one exists
        legacy = {h["entity_id"]: h["legacy_entity_id"] for h in p.get("helpers") or []
                  if h.get("legacy_entity_id") and h["entity_id"] not in states and h["entity_id"] not in mapped
                  and h["legacy_entity_id"] in states}
        helpers = {"present": [h for h in gen_helpers if h in states], "mapped": mapped, "legacy": legacy,
                   "missing": [h for h in gen_helpers if h not in states and h not in mapped and h not in legacy]}
        scene_rows = [scene_diff(sc, scenes.get(sc["id"])) for sc in p.get("scenes") or []]
        row: dict[str, Any] = {"id": p["id"], "automations": matches, "duplicate": len(live) >= 2,
                               "helpers": helpers, "scenes": scene_rows, "config_diff": []}
        own = by_id.get(p["id"])
        if p.get("disabled"):
            row |= {"status": "disabled", "actions": []}
        elif foreign:
            blocked = "several" if len(live) > 1 else "blueprint" if foreign[0]["blueprint"] else None
            row |= {"status": "conflict", "update_blocked": blocked,
                    "actions": ["adopt", "replace"] if blocked else ["adopt", "update", "replace"]}
            row["config_diff"] = _diff(by_id[foreign[0]["id"]], adapt(p, row, ha, "replace" if blocked else "update")["config"])
        elif own is not None:
            mine = _rename(p["config"], legacy) if legacy else p["config"]
            row["config_diff"] = _diff(own, mine) if own != mine else []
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
    foreign = [m for m in row["automations"] if not m["same_id"] and m.get("enabled", True)]
    legacy = row["helpers"].get("legacy") or {}  # the helpers of 0.9.3 already there are kept, in every mode
    if mode == "replace":
        return p | {"config": _rename(p["config"], legacy) if legacy else copy.deepcopy(p["config"]),
                    "helpers": [h for h in p.get("helpers") or [] if h["entity_id"] not in legacy],
                    "disable": [m["entity_id"] or f"automation.{m['id']}" for m in foreign]}
    mapped = row["helpers"]["mapped"] | legacy
    config = _rename(p["config"], mapped)
    target = next((m for m in foreign if not m.get("blueprint")), None)  # a blueprint automation is never rewritten
    if target and not row.get("update_blocked"):
        config["id"] = target["id"]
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
