"""Hue behaviors (button and motion rules run by the bridge) → Home Assistant automations (pure).

A behavior is generated when it involves a migrated device:
- its source (button / motion sensor) is now in ZHA: the bridge no longer runs it, the automation
  drives every target light (migrated ones through ZHA, the others through the Hue integration);
- its source stays on the bridge (e.g. a Hue Tap, Green Power) but some target lights moved to ZHA:
  the bridge keeps driving the lights it still has, the automation drives the migrated ones only.

Hue scenes become Home Assistant scenes (light by light: brightness 1-254, color temperature in kelvin
or xy), listing the lights by entity ID: they keep working whatever is migrated next. Buttons in ZHA use
ZHA device triggers (zha-quirks Philips remotes). What cannot be reproduced exactly is listed in `notes`
(codes explained in docs/design.md).
"""

from __future__ import annotations

import math
from typing import Any

import yaml

BUTTON_SCRIPT = "67d9395b-4403-42cc-b5f0-740b699d67c6"
# ZHA device trigger subtype per model and Hue control_id (zha-quirks: PhilipsROM001, PhilipsRWL021, wall switch).
ZHA_SUBTYPES = {
    **{m: {1: "turn_on"} for m in ("ROM001", "RDM003", "RDM005")},
    **{m: {1: "turn_on", 2: "dim_up", 3: "dim_down", 4: "turn_off"} for m in ("RWL020", "RWL021", "RWL022")},
    **{m: {1: "turn_on", 2: "right"} for m in ("RDM001", "RDM004")},
}
# Hue behavior event -> (ZHA device trigger type, hue_event type)
EVENTS = {
    "on_initial_press": ("remote_button_short_press", "initial_press"),
    "on_short_release": ("remote_button_short_release", "short_release"),
    "on_long_press": ("remote_button_long_press", "long_press"),
    "on_repeat": ("remote_button_long_press", "repeat"),  # ZHA repeats the long press while held
    "on_long_release": ("remote_button_long_release", "long_release"),
}
DIM_STEP = 15


def _index(resources: list[dict]) -> dict[str, dict]:
    return {r["id"]: r for r in resources if "id" in r}


class _Gen:
    def __init__(self, resources: list[dict], ctx: dict) -> None:
        self.r = _index(resources)
        self.ctx = ctx
        self.migrated: set[str] = set(ctx.get("migrated") or ())
        self.light_owner = {r["id"]: (r.get("owner") or {}).get("rid") for r in resources if r.get("type") == "light"}
        self.scenes: dict[str, dict] = {}  # HA scenes needed by the current behavior

    # --- references ---------------------------------------------------------------------------------
    def name(self, rid: str | None) -> str:
        res = self.r.get(rid or "") or {}
        return (res.get("metadata") or {}).get("name") or rid or "?"

    def group_lights(self, ref: dict) -> list[str]:
        res = self.r.get(ref.get("rid", "")) or {}
        if res.get("type") == "bridge_home":
            return list(self.light_owner)
        out: list[str] = []
        for child in res.get("children", []):
            if child.get("rtype") == "light":
                out.append(child["rid"])
            elif child.get("rtype") == "device":
                dev = self.r.get(child["rid"]) or {}
                out += [s["rid"] for s in dev.get("services", []) if s.get("rtype") == "light"]
        return [lid for lid in out if lid in self.light_owner]

    def where_lights(self, where: list | None) -> list[str]:
        out: list[str] = []
        for w in where or []:
            for lid in self.group_lights(w.get("group") or {}):
                if lid not in out:
                    out.append(lid)
        return out

    def entity(self, light_rid: str) -> str | None:
        return (self.ctx.get("light_entities") or {}).get(light_rid)

    def entities(self, lights: list[str]) -> list[str]:
        return [e for e in (self.entity(lid) for lid in lights) if e]

    # --- actions ------------------------------------------------------------------------------------
    def scene_steps(self, ref: dict, allowed: set[str], notes: set[str], start: str | None = None) -> list[dict]:
        res = self.r.get(ref.get("rid", "")) or {}
        if ref.get("rtype") == "smart_scene":
            notes.add("smart_scene_approx")
            slots = ((res.get("week_timeslots") or [{}])[0]).get("timeslots") or []
            target = slots[0]["target"] if slots else None
            return self.scene_steps(target, allowed, notes) if target else []
        if (res.get("palette") or {}).get("color") and len(res["palette"]["color"]) > 1:
            notes.add("dynamic_scene_static")
        entities: dict[str, dict] = {}
        partial = False
        for act in res.get("actions", []):
            lid = (act.get("target") or {}).get("rid")
            if lid not in allowed:
                partial = True
                continue
            ent = self.entity(lid)
            if not ent:
                notes.add("light_entity_unknown")
                continue
            a = act.get("action") or {}
            if a.get("gradient") or a.get("effects") or a.get("dynamics"):
                notes.add("scene_effects_dropped")
            if (a.get("on") or {}).get("on") is False:
                entities[ent] = {"state": "off"}
                continue
            st: dict[str, Any] = {"state": "on"}
            if (a.get("dimming") or {}).get("brightness") is not None:
                st["brightness"] = max(1, min(254, round(a["dimming"]["brightness"] * 254 / 100)))
            if (a.get("color_temperature") or {}).get("mirek"):
                st["color_temp_kelvin"] = round(1_000_000 / a["color_temperature"]["mirek"])
            elif (a.get("color") or {}).get("xy"):
                xy = a["color"]["xy"]
                st["xy_color"] = [round(xy["x"], 4), round(xy["y"], 4)]
            entities[ent] = st
        if not entities:
            return []
        group = res.get("group") or {}
        name = f"{self.name(group.get('rid'))} {self.name(res.get('id'))}" + (" (ZHA)" if partial else "")
        sid = f"hue2zha_{res['id']}" + ("_zha" if partial else "")
        self.scenes[sid] = {"id": sid, "name": name, "icon": "mdi:palette", "entities": entities}
        return [{"action": "scene.turn_on", "target": {"entity_id": f"scene.{slug(name)}"}}]

    def recall_steps(self, actions: list, lights: list[str], allowed: set[str], notes: set[str]) -> list[dict]:
        steps: list[dict] = []
        for item in actions or []:
            act = item.get("action", item) if isinstance(item, dict) else item
            if isinstance(act, dict) and "recall" in act:
                steps += self.scene_steps(act["recall"], allowed, notes)
            elif act == "all_off":
                steps += self.off(lights)
        return steps

    def off(self, lights: list[str]) -> list[dict]:
        ents = self.entities(lights)
        return [{"action": "light.turn_off", "target": {"entity_id": ents}}] if ents else []

    def any_on(self, lights: list[str]) -> dict:
        return {"condition": "state", "entity_id": self.entities(lights), "state": "on", "match": "any"}

    def by_time(self, slots: list[tuple[str, list[dict]]]) -> list[dict]:
        slots = [(s, steps) for s, steps in slots if steps]
        if len(slots) <= 1:
            return slots[0][1] if slots else []
        choose = []
        for i, (start, steps) in enumerate(slots):
            end = slots[(i + 1) % len(slots)][0]
            choose.append({"conditions": [{"condition": "time", "after": f"{start}:00", "before": f"{end}:00"}],
                           "sequence": steps})
        return [{"choose": choose}]

    def event_steps(self, ev: dict, lights: list[str], allowed: set[str], notes: set[str]) -> list[dict]:
        targets = [lid for lid in lights if lid in allowed]
        for kind, value in ev.items():
            if kind == "action":
                if value == "all_off":
                    return self.off(targets)
                if value in ("dim_up", "dim_down"):
                    step = DIM_STEP if value == "dim_up" else -DIM_STEP
                    return [{"action": "light.turn_on", "target": {"entity_id": self.entities(targets)},
                             "data": {"brightness_step_pct": step, "transition": 0.4}}]
                if value == "dim_alternate":
                    notes.add("dim_alternate_approx")
                    ents = self.entities(targets)
                    avg = ("{{ expand(" + repr(ents) + ") | selectattr('state', 'eq', 'on') | "
                           "map(attribute='attributes.brightness') | map('int', 0) | list | average(0) < 128 }}")
                    step = lambda s, ents=ents: [{"action": "light.turn_on", "target": {"entity_id": ents},
                                       "data": {"brightness_step_pct": s, "transition": 0.4}}]
                    return [{"if": [{"condition": "template", "value_template": avg}],
                             "then": step(DIM_STEP), "else": step(-DIM_STEP)}]
                if value == "do_nothing":
                    return []
                notes.add(f"action_unsupported:{value}")
                return []
            with_off = isinstance(value, dict) and (value.get("with_off") or {}).get("enabled")
            if kind.startswith("time_based"):
                steps = self.by_time([(_hhmm(sl.get("start_time")), self.recall_steps(sl.get("actions"), targets, allowed, notes))
                                      for sl in value.get("slots", [])])
            elif kind.startswith("recall_single"):
                acts = value if isinstance(value, list) else value.get("actions", [])
                steps = self.recall_steps(acts, targets, allowed, notes)
            elif kind.startswith("scene_cycle"):
                notes.add("scene_cycle_first_only")
                first = (value.get("slots") or [[]])[0]
                steps = self.recall_steps(first, targets, allowed, notes)
            else:
                notes.add(f"event_unsupported:{kind}")
                return []
            if with_off and steps:
                return [{"if": [self.any_on(targets)], "then": self.off(targets), "else": steps}]
            return steps
        return []

    # --- behaviors ----------------------------------------------------------------------------------
    def owners(self, lights: list[str]) -> list[str]:
        return list(dict.fromkeys(self.light_owner[lid] for lid in lights if self.light_owner.get(lid)))

    def button(self, b: dict) -> dict | None:
        self.scenes = {}
        cfg = b.get("configuration") or {}
        dev_id = (cfg.get("device") or {}).get("rid")
        dev = self.r.get(dev_id or "") or {}
        model = cfg.get("model_id") or (dev.get("product_data") or {}).get("model_id") or ""
        src_migrated = dev_id in self.migrated
        notes: set[str] = set()
        triggers: list[dict] = []
        branches: list[dict] = []
        all_lights: list[str] = []
        for bid, bcfg in (cfg.get("buttons") or {}).items():
            cid = ((self.r.get(bid) or {}).get("metadata") or {}).get("control_id") or 1
            lights = self.where_lights(bcfg.get("where") or cfg.get("where"))
            allowed = set(lights) if src_migrated else {lid for lid in lights if self.light_owner.get(lid) in self.migrated}
            if not allowed:
                continue
            all_lights += [lid for lid in lights if lid not in all_lights]
            for event, ev in sorted(bcfg.items()):
                if event == "where" or event not in EVENTS:
                    continue
                steps = self.event_steps(ev, lights, allowed, notes)
                if not steps:
                    continue
                zha_type, hue_type = EVENTS[event]
                tid = f"b{cid}_{event[3:]}"
                if src_migrated:
                    names = ZHA_SUBTYPES.get(model.upper())
                    if names is None or model.upper() == "RWL022":
                        notes.add("zha_trigger_to_check")
                    if event == "on_long_press":
                        notes.add("long_press_repeats_in_zha")
                    trig = {"trigger": "device", "domain": "zha", "id": tid,
                            "device_id": self._device_id(dev_id, zha=True, notes=notes),
                            "type": zha_type, "subtype": (names or {}).get(cid, f"button_{cid}")}
                else:
                    trig = {"trigger": "event", "event_type": "hue_event", "id": tid,
                            "event_data": {"device_id": self._device_id(dev_id, zha=False, notes=notes),
                                           "type": hue_type, "subtype": cid}}
                triggers.append(trig)
                branches.append({"conditions": [{"condition": "trigger", "id": tid}], "sequence": steps})
        if not triggers:
            return None
        involved = [dev_id] + [o for o in self.owners(all_lights) if o != dev_id]
        return self._proposal(b, dev_id, involved, triggers, branches, notes, src_migrated, mode="queued")

    def motion(self, b: dict) -> dict | None:
        self.scenes = {}
        cfg = b.get("configuration") or {}
        motion = cfg.get("motion") or cfg
        daylight = (cfg.get("settings") or {}).get("daylight_sensitivity") or (
            ((cfg.get("light_level") or {}).get("daylight") or {}).get("daylight_sensitivity") or {}).get("settings") or {}
        sources = _source_devices(self.r, cfg.get("source") or {})
        src_migrated = any(s in self.migrated for s in sources)
        lights = self.where_lights(motion.get("where") or cfg.get("where"))
        allowed = set(lights) if src_migrated else {lid for lid in lights if self.light_owner.get(lid) in self.migrated}
        if not allowed:
            return None
        notes: set[str] = set()
        sensors = [(self.ctx.get("sensor_entities") or {}).get(s) or {} for s in sources]
        motion_ents = [s["motion"] for s in sensors if s.get("motion")]
        lux_ents = [s["illuminance"] for s in sensors if s.get("illuminance")]
        if not motion_ents:
            notes.add("motion_entity_unknown")
            motion_ents = [f"binary_sensor.<{self.name(sources[0]) if sources else '?'}_motion>"]
        dark = daylight.get("dark_threshold")
        dark_cond = []
        if dark is not None and dark < 65534 and lux_ents:
            lux = round(10 ** ((dark - 1) / 10000), 1)
            dark_cond = [{"condition": "numeric_state", "entity_id": lux_ents[0], "below": lux}]
            if daylight.get("offset"):
                notes.add("daylight_offset_ignored")
        targets = [lid for lid in lights if lid in allowed]
        on_slots, off_by_delay = [], {}
        for ts in (motion.get("when") or {}).get("timeslots", []):
            start = _hhmm(ts.get("start_time"))
            on_slots.append((start, self.event_steps(ts.get("on_motion") or {}, lights, allowed, notes)))
            nm = ts.get("on_no_motion") or {}
            after = (nm.get("after") or {}).get("minutes")
            if after is not None:
                off_by_delay.setdefault(after, []).append((start, self.event_steps(nm, lights, allowed, notes) or self.off(targets)))
        triggers = [{"trigger": "state", "entity_id": motion_ents[0] if len(motion_ents) == 1 else motion_ents,
                     "to": "on", "id": "motion"}]
        branches = [{"conditions": [{"condition": "trigger", "id": "motion"}, *dark_cond],
                     "sequence": self.by_time(on_slots)}]
        starts = [s for s, _ in on_slots]
        for after, slots in off_by_delay.items():
            tid = f"no_motion_{after}"
            triggers.append({"trigger": "state", "entity_id": triggers[0]["entity_id"], "to": "off",
                             "for": {"minutes": after}, "id": tid})
            if len(slots) == len(starts):
                seq = self.by_time(slots)
            else:  # different delays per time slot: keep each slot's own window
                seq = self.by_time([(s, next((st for s2, st in slots if s2 == s), [])) for s in starts])
            branches.append({"conditions": [{"condition": "trigger", "id": tid}], "sequence": seq})
        involved = sources + [o for o in self.owners(lights) if o not in sources]
        return self._proposal(b, sources[0] if sources else None, involved, triggers, branches, notes, src_migrated,
                              mode="restart")

    def _device_id(self, hue_dev: str | None, *, zha: bool, notes: set[str]) -> str:
        table = self.ctx.get("zha_device_ids" if zha else "hue_device_ids") or {}
        if hue_dev in table:
            return table[hue_dev]
        notes.add("device_id_placeholder")
        return f"<{'ZHA' if zha else 'Hue'} device: {self.name(hue_dev)}>"

    def _proposal(self, b, source, involved, triggers, branches, notes, src_migrated, *, mode) -> dict:
        name = (b.get("metadata") or {}).get("name") or b["id"]
        pid = f"hue2zha_{b['id']}"
        config = {"id": pid, "alias": f"Hue → ZHA: {name}",
                  "description": f"Generated by hue2zha from the Hue behavior “{name}”.",
                  "mode": mode, "max": 10, "triggers": triggers, "conditions": [],
                  "actions": [{"choose": branches}]}
        if mode != "queued":
            config.pop("max")
        scenes = list(self.scenes.values())
        text = yaml.safe_dump([config], allow_unicode=True, sort_keys=False, width=120)
        if scenes:
            text = ("# scenes.yaml\n" + yaml.safe_dump(scenes, allow_unicode=True, sort_keys=False, width=120)
                    + "\n# automations.yaml\n" + text)
        return {"id": pid, "behavior": name, "behavior_id": b["id"], "source": source, "source_on_hue": not src_migrated,
                "devices": [d for d in involved if d], "notes": sorted(notes), "config": config, "scenes": scenes,
                "yaml": text}


def _hhmm(t: dict | None) -> str:
    t = (t or {}).get("time", t or {})
    return f"{t.get('hour', 0):02d}:{t.get('minute', 0):02d}"


def _source_devices(r: dict, ref: dict) -> list[str]:
    if ref.get("rtype") == "device":
        return [ref["rid"]]
    res = r.get(ref.get("rid", "")) or {}
    out: list[str] = []
    for child in res.get("children", []) + res.get("services", []):
        owner = (r.get(child.get("rid", "")) or {}).get("owner") or {}
        if owner.get("rtype") == "device" and owner["rid"] not in out:
            out.append(owner["rid"])
    return out


def generate(resources: list[dict], ctx: dict) -> list[dict]:
    """Automation proposals for every enabled behavior involving a migrated device."""
    gen = _Gen(resources, ctx)
    out = []
    for b in resources:
        if b.get("type") != "behavior_instance" or not b.get("enabled"):
            continue
        cfg = b.get("configuration") or {}
        if "buttons" in cfg:
            p = gen.button(b)
        elif "source" in cfg and ("motion" in cfg or "when" in cfg):
            p = gen.motion(b)
        else:
            continue
        if p:
            out.append(p)
    return out


def owned_by(proposals: list[dict], device: str, *, remaining: set[str]) -> list[dict]:
    """Proposals to review when `device` finishes: it is their source, or the last of their devices
    still to migrate (one review per automation, once everything it drives is in place)."""
    out = []
    for p in proposals:
        if device not in p["devices"]:
            continue
        if p["source"] == device or not (set(p["devices"]) & remaining):
            out.append(p)
    return out


def context_from_backup(backup: dict, migrated: set[str]) -> dict:
    """Entity ids from the backup (Hue entities keep their ids: restore renames the ZHA ones to them).
    The real backend overrides it with the registries (ZHA device ids, ZHA entities)."""
    ctx: dict[str, Any] = {"light_entities": {}, "migrated": set(migrated), "zha_device_ids": {},
                           "hue_device_ids": {}, "sensor_entities": {}}
    owner: dict[str, str] = {}
    rtype: dict[str, str] = {}
    for b in backup.get("bridges", []):
        for r in b.get("resources", []):
            rtype[r.get("id")] = r.get("type")
            if (r.get("owner") or {}).get("rtype") == "device":
                owner[r["id"]] = r["owner"]["rid"]
    for view in ((backup.get("ha") or {}).get("devices") or {}).values():
        for e in view.get("entities") or []:
            uid = e.get("unique_id")
            kind = rtype.get(uid)
            if e.get("platform") != "hue" or not kind:
                continue
            dev = owner.get(uid)
            if dev:
                ctx["hue_device_ids"].setdefault(dev, view.get("device_id"))
            if kind == "light":
                ctx["light_entities"][uid] = e["entity_id"]
            elif kind == "motion" and dev:
                ctx["sensor_entities"].setdefault(dev, {})["motion"] = e["entity_id"]
            elif kind == "light_level" and dev:
                ctx["sensor_entities"].setdefault(dev, {})["illuminance"] = e["entity_id"]
    return ctx


def slug(text: str) -> str:
    """Like Home Assistant's slugify for entity ids (accents dropped, non alphanumerics -> _)."""
    import re
    import unicodedata

    ascii_ = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", ascii_)).strip("_") or "unknown"


def hue_leftovers(resources: list[dict], migrated: set[str]) -> dict:
    """What stays on the bridge without its lights: rooms/zones whose lights all moved to ZHA, scenes whose
    lights all moved (orphans), enabled behaviors still targeting migrated lights. Read only: to clean up
    in the Hue app once the migration is over."""
    gen = _Gen(resources, {"migrated": migrated})
    out: dict[str, list] = {"empty_groups": [], "orphan_scenes": [], "behaviors": []}
    for r in resources:
        if r.get("type") in ("room", "zone"):
            lights = gen.group_lights({"rid": r["id"]})
            if lights and all(gen.light_owner.get(lid) in migrated for lid in lights):
                out["empty_groups"].append({"type": r["type"], "name": gen.name(r["id"])})
        elif r.get("type") == "scene":
            lights = [(a.get("target") or {}).get("rid") for a in r.get("actions", [])]
            if lights and all(gen.light_owner.get(lid) in migrated for lid in lights):
                group = (r.get("group") or {}).get("rid")
                out["orphan_scenes"].append({"name": gen.name(r["id"]), "group": gen.name(group)})
    return out


def lux_of(hue_light_level: int) -> float:
    return 10 ** ((hue_light_level - 1) / 10000) if hue_light_level > 0 else 0.0


__all__ = ["context_from_backup", "generate", "hue_leftovers", "lux_of", "math", "owned_by", "slug"]
