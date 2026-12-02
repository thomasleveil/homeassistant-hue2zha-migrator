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

import slugify as unicode_slug  # python-slugify, a Home Assistant core requirement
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
    # the Philips quirk fires remote_button_short_press for a short click (validated on a RDM005); short_release
    # is not used as well, or each click would run twice
    "on_short_release": ("remote_button_short_press", "short_release"),
    "on_long_press": ("remote_button_long_press", "long_press"),
    "on_repeat": ("remote_button_long_press", "repeat"),  # ZHA repeats the long press while held
    "on_long_release": ("remote_button_long_release", "long_release"),
    "double_press": ("remote_button_double_press", None),  # ZHA only (validated on a RWL021)
}
DIM_STEP = 15
PRE_OFF, PRE_OFF_FLOOR = 30, 3  # motion: half brightness 30 s before the off (as Hue), never below 3
INDEX_MAX = 19  # shared scene index: remotes of the same lights may have different slot counts
BUTTON_LABEL = {"turn_on": "on", "turn_off": "off", "dim_up": "plus", "dim_down": "moins", "right": "droite"}
MOTION_SCRIPT = "bba79770-19f1-11ec-9621-0242ac130002"
WAKE_UP_SCRIPT = "ff8957e3-2eb9-4699-a0c8-ad2cb3ede704"
LEAVING_HOME_SCRIPT = "0194752a-2d53-4f92-8209-dfdc52745af3"
MIN_LEVEL = 3  # lowest ZHA level sent: level 1 is the ZCL MinLevel, invisible on most Hue lamps
CYCLE_WINDOW = 2  # s (validated 01/12/2026): short presses closer than this cycle through the time slots (Hue time_based_extended)
DIM_WINDOW = 10  # s: without a long press for this long, dimming starts downwards again


def _index(resources: list[dict]) -> dict[str, dict]:
    return {r["id"]: r for r in resources if "id" in r}


class _Gen:
    def __init__(self, resources: list[dict], ctx: dict) -> None:
        self.r = _index(resources)
        self.ctx = ctx
        self.migrated: set[str] = set(ctx.get("migrated") or ())
        self.light_owner = {r["id"]: (r.get("owner") or {}).get("rid") for r in resources if r.get("type") == "light"}
        self.scenes: dict[str, dict] = {}  # HA scenes needed by the current behavior
        self.helpers: dict[str, dict] = {}  # HA helpers (input_*) needed by the current behavior
        self._shared = "hue2zha"  # helpers shared by the remotes of the same lights (current button)
        self._src_migrated = False
        self._remote_slots: list[tuple[int, str]] = []
        self._dev_base = "hue2zha"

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
    def floor(self, light_rid: str) -> int:
        """Hue 0 % is the lamp's own minimum (min_dim_level, in %): never send ZHA level 1 (off-looking)."""
        mdl = ((self.r.get(light_rid) or {}).get("dimming") or {}).get("min_dim_level") or 0
        return max(MIN_LEVEL, round(mdl * 2.54))

    def scene_entities(self, ref: dict, allowed: set[str], notes: set[str]) -> tuple[dict, bool, dict]:
        """Light-by-light states of a Hue scene (or the current-slot scene of a smart scene)."""
        res = self.r.get(ref.get("rid", "")) or {}
        if ref.get("rtype") == "smart_scene":
            notes.add("smart_scene_approx")
            slots = ((res.get("week_timeslots") or [{}])[0]).get("timeslots") or []
            target = slots[0]["target"] if slots else None
            return self.scene_entities(target, allowed, notes) if target else ({}, False, res)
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
                st["brightness"] = max(self.floor(lid), min(254, round(a["dimming"]["brightness"] * 2.54)))
            if (a.get("color_temperature") or {}).get("mirek"):
                st |= {"color_mode": "color_temp", "color_temp_kelvin": round(1_000_000 / a["color_temperature"]["mirek"])}
            elif (a.get("color") or {}).get("xy"):
                xy = a["color"]["xy"]
                st |= {"color_mode": "xy", "xy_color": [round(xy["x"], 4), round(xy["y"], 4)]}
            entities[ent] = st
        return entities, partial, res

    def scene_for(self, refs: list[dict], allowed: set[str], notes: set[str]) -> str | None:
        """One Home Assistant scene for the Hue scenes recalled together (e.g. the same slot in several
        rooms): "hue2zha – Séjour+Cuisine Lecture" -> scene.hue2zha_sejour_cuisine_lecture."""
        entities: dict[str, dict] = {}
        groups: list[str] = []
        names: list[str] = []
        partial = False
        for ref in refs:
            ents, part, res = self.scene_entities(ref, allowed, notes)
            if not ents:
                partial = partial or part
                continue
            entities.update(ents)
            partial = partial or part
            group = self.name((res.get("group") or {}).get("rid"))
            if group not in groups:
                groups.append(group)
            if self.name(res.get("id")) not in names:
                names.append(self.name(res.get("id")))
        if not entities:
            return None
        name = f"hue2zha – {'+'.join(groups)} {' / '.join(names)}" + (" (ZHA)" if partial else "")
        sid = slug(name)
        self.scenes[sid] = {"id": sid, "name": name, "icon": "mdi:palette", "entities": entities}
        return f"scene.{sid}"

    def scene_steps(self, ref: dict, allowed: set[str], notes: set[str]) -> list[dict]:
        eid = self.scene_for([ref], allowed, notes)
        return [{"action": "scene.turn_on", "target": {"entity_id": eid}, "data": {"transition": 0.4}}] if eid else []

    def recall_steps(self, actions: list, lights: list[str], allowed: set[str], notes: set[str]) -> list[dict]:
        steps: list[dict] = []
        refs: list[dict] = []
        targets = [lid for lid in lights if lid in allowed]
        for item in actions or []:
            act = item.get("action", item) if isinstance(item, dict) else item
            if isinstance(act, dict) and "recall" in act:
                if act["recall"].get("rtype") == "smart_scene":
                    steps += self.smart_scene_steps(act["recall"], allowed, notes)
                else:
                    refs.append(act["recall"])
            elif act == "all_off":
                steps += self.off(targets)
            elif act == "last_on":  # Home Assistant turns a light back on with its last state
                ents = self.entities(targets)
                if ents:
                    steps.append({"action": "light.turn_on", "target": {"entity_id": ents}})
        eid = self.scene_for(refs, allowed, notes) if refs else None
        if eid:
            steps.append({"action": "scene.turn_on", "target": {"entity_id": eid}, "data": {"transition": 0.4}})
        return steps

    def smart_scene_steps(self, ref: dict, allowed: set[str], notes: set[str], transition: float = 0.4) -> list[dict]:
        """A Hue smart scene recalls the scene of its own current time slot (sunset included)."""
        res = self.r.get(ref.get("rid", "")) or {}
        weeks = res.get("week_timeslots") or []
        if len(weeks) > 1:
            notes.add("smart_scene_weekdays_approx")
        slots = (weeks[0] if weeks else {}).get("timeslots") or []
        starts, eids = [], []
        for ts in slots:
            eid = self.scene_for([ts.get("target") or {}], allowed, notes)
            if eid:
                starts.append(_start(ts.get("start_time")))
                eids.append(eid)
        if not eids:
            return []
        if len(eids) == 1:
            return [{"action": "scene.turn_on", "target": {"entity_id": eids[0]}, "data": {"transition": transition}}]
        if "sunset" in starts:
            notes.add("sunset_needs_sun")
        return [{"variables": {"smart_slot": slot_template(starts)}},
                {"choose": [{"conditions": [{"condition": "template", "value_template": f"{{{{ smart_slot | int == {i} }}}}"}],
                             "sequence": [{"action": "scene.turn_on", "target": {"entity_id": eid}, "data": {"transition": transition}}]}
                            for i, eid in enumerate(eids)]}]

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

    def dim_up(self, targets: list[str]) -> list[dict]:
        """One 15 % step per press, repeated while held (ZHA repeats the long press)."""
        return [{"variables": {"lights": self.entities(targets)}},
                {"action": "light.turn_on", "target": {"entity_id": "{{ (lights | select('is_state', 'on') | list) or lights }}"},
                 "data": {"brightness_step_pct": DIM_STEP, "transition": 0.8}}]

    def dim_down(self, targets: list[str]) -> list[dict]:
        """Lamp by lamp, never below the floor (a relative step would reach level 1 or switch off)."""
        down = round(DIM_STEP * 2.54)
        return [{"variables": {"lights": self.entities(targets)}},
                {"repeat": {"for_each": "{{ lights | select('is_state', 'on') | list }}", "sequence": [
                    {"action": "light.turn_on", "target": {"entity_id": "{{ repeat.item }}"},
                     "data": {"brightness": f"{{{{ [{MIN_LEVEL}, (state_attr(repeat.item, 'brightness') | int(0)) - {down}] | max }}}}",
                              "transition": 0.8}}]}}]

    def event_steps(self, ev: dict, lights: list[str], allowed: set[str], notes: set[str]) -> list[dict]:
        targets = [lid for lid in lights if lid in allowed]
        for kind, value in ev.items():
            if kind in ("after", "where"):
                continue
            if kind == "action":
                if value == "all_off":
                    return self.off(targets)
                if value == "home_off":  # every light of the home (those the automation may drive)
                    return self.off([lid for lid, dev in self.light_owner.items() if self._src_migrated or dev in self.migrated])
                if value == "dim_up":
                    return self.dim_up(targets)
                if value == "dim_down":
                    return self.dim_down(targets)
                if value == "do_nothing":
                    return []
                notes.add(f"action_unsupported:{value}")
                return []
            if kind == "recall_single" and isinstance(value, list):
                return self.recall_steps(value, lights, allowed, notes)
            with_off = isinstance(value, dict) and (value.get("with_off") or {}).get("enabled")
            if kind.startswith("time_based"):
                steps = self.by_time([(_hhmm(sl.get("start_time")), self.recall_steps(sl.get("actions"), lights, allowed, notes))
                                      for sl in value.get("slots", [])])
            elif kind.startswith("recall_single"):
                steps = self.recall_steps(value.get("actions", []), lights, allowed, notes)
            elif kind.startswith("scene_cycle"):
                return self.scene_cycle(value, targets, allowed, notes)
            else:
                notes.add(f"event_unsupported:{kind}")
                return []
            if with_off and steps:
                return [{"if": [self.any_on(targets)], "then": self.off(targets), "else": steps}]
            return steps
        return []

    def scene_cycle(self, value: dict, targets: list[str], allowed: set[str], notes: set[str]) -> list[dict]:
        """Hue scene cycle: lights on -> next scene of the list, lights off -> first scene (hypothesis, see notes).
        The position is the scene index shared by the remotes of these lights."""
        scenes = []
        for slot in value.get("slots") or []:
            refs = [a["action"]["recall"] for a in slot
                    if isinstance(a, dict) and isinstance(a.get("action"), dict) and "recall" in a["action"]]
            eid = self.scene_for(refs, allowed, notes)
            if eid:
                scenes.append(eid)
        if not scenes:
            return []
        notes.add("scene_cycle_restart_approx")
        # the shared index only when the list is the time slots of this remote, in the same order
        shared = scenes == [e for _, e in self._remote_slots]
        index = self.index_helper() if shared else self.helper(self._dev_base, "index cycle", "input_number",
                                                               {"min": 0, "max": INDEX_MAX, "step": 1, "mode": "box", "icon": "mdi:palette"})
        n = len(scenes)
        variables = {"lights": self.entities(targets), "scenes": scenes,
                     "lit": "{{ lights | select('is_state', 'on') | list | count > 0 }}",
                     "next": _next(index, n, 1), "pick": "{{ (next | int) if lit else 0 }}"}
        recall = [{"action": "scene.turn_on", "target": {"entity_id": "{{ scenes[pick | int] }}"}, "data": {"transition": 0.4}},
                  {"action": "input_number.set_value", "target": {"entity_id": index}, "data": {"value": "{{ pick }}"}}]
        if (value.get("with_off") or {}).get("enabled"):  # after the last scene: off
            return [{"variables": variables},
                    {"if": [{"condition": "template", "value_template": "{{ lit and pick | int == 0 }}"}],
                     "then": [{"action": "light.turn_off", "target": {"entity_id": "{{ lights }}"}}], "else": recall}]
        return [{"variables": variables}, *recall]

    # --- behaviors ----------------------------------------------------------------------------------
    def owners(self, lights: list[str]) -> list[str]:
        return list(dict.fromkeys(self.light_owner[lid] for lid in lights if self.light_owner.get(lid)))

    def group_base(self, where: list | None) -> str:
        """Helpers shared by every remote of the same lights: "hue2zha Séjour+Cuisine"."""
        names = [self.name((w.get("group") or {}).get("rid")) for w in where or []]
        return "hue2zha " + "+".join(dict.fromkeys(names))

    def button(self, b: dict) -> dict | None:
        """Hue button rule -> one automation. Behaviour validated on a real RDM005 and RWL021 (01/12/2026):
        short press (ZHA remote_button_short_press only) = scene of the current time slot, further short presses
        within the window cycle through the slots (index shared by the remotes of the same lights), with_off =
        a press on lit lights switches them off; RWL Off = toggle (off, or back to the last scene); +/- = one
        15 % step per press and continuous while held, floor 3; dim_alternate = first down, alternating."""
        self.scenes = {}
        self.helpers = {}
        cfg = b.get("configuration") or {}
        dev_id = (cfg.get("device") or {}).get("rid")
        dev = self.r.get(dev_id or "") or {}
        model = (cfg.get("model_id") or (dev.get("product_data") or {}).get("model_id") or "").upper()
        src_migrated = dev_id in self.migrated
        self._src_migrated = src_migrated
        rwl = model.startswith("RWL")
        notes: set[str] = set()
        triggers: list[dict] = []
        branches: list[dict] = []
        all_lights: list[str] = []
        buttons = cfg.get("buttons") or {}
        single = len(buttons) == 1
        dev_base = f"hue2zha {self.name(dev_id)}"
        self._dev_base = dev_base
        names = ZHA_SUBTYPES.get(model)
        # the time slots of this remote (On button), also used by the RWL Off toggle
        remote_slots: dict[str, list] = {}
        for bid, bcfg in buttons.items():
            where = bcfg.get("where") or cfg.get("where")
            lights = self.where_lights(where)
            allowed = set(lights) if src_migrated else {lid for lid in lights if self.light_owner.get(lid) in self.migrated}
            ev = bcfg.get("on_short_release") or bcfg.get("on_initial_press") or {}
            kind = next((k for k in ev if k.startswith("time_based")), None)
            if kind and isinstance(ev[kind], dict):
                remote_slots.setdefault(self.group_base(where), self.slot_scenes(ev[kind], allowed, set()))
        for bid, bcfg in buttons.items():
            cid = ((self.r.get(bid) or {}).get("metadata") or {}).get("control_id") or 1
            where = bcfg.get("where") or cfg.get("where")
            lights = self.where_lights(where)
            allowed = set(lights) if src_migrated else {lid for lid in lights if self.light_owner.get(lid) in self.migrated}
            if not allowed:
                continue
            self._shared = self.group_base(where)
            self._remote_slots = remote_slots.get(self._shared) or []
            all_lights += [lid for lid in lights if lid not in all_lights]
            targets = [lid for lid in lights if lid in allowed]
            sub = (names or {}).get(cid)
            tag = BUTTON_LABEL.get(sub or "", f"b{cid}")
            base = dev_base if single else f"{dev_base} {tag}"
            last_short = (dev_base, "dernier appui court" if single else f"dernier appui {tag}")
            short_ev = bcfg.get("on_short_release") or bcfg.get("on_initial_press")
            hold_ev = bcfg.get("on_repeat") or bcfg.get("on_long_press")
            hold_action = (hold_ev or {}).get("action")
            alternate = hold_action == "dim_alternate"
            handlers: list[tuple[str, str, list[dict]]] = []
            if short_ev:
                if rwl and sub == "turn_off" and short_ev.get("action") == "all_off":
                    notes.add("rwl_off_toggle")  # observed on the real remote: Off also switches back on
                    steps = self.off_toggle(targets, remote_slots.get(self._shared) or [])
                    double: list[dict] = []
                else:
                    steps, double = self.short_steps(short_ev, targets, allowed, notes, last_short, rwl and src_migrated)
                if alternate and steps:
                    steps.append({"action": "input_boolean.turn_off", "target": {"entity_id": self.direction(base)}})
                handlers.append(("short", "on_short_release" if bcfg.get("on_short_release") else "on_initial_press", steps))
                if double:
                    handlers.append(("double", "double_press", double))
            if hold_ev:
                steps = self.dim_alternate(targets, base) if alternate else self.event_steps(hold_ev, lights, allowed, notes)
                handlers.append(("hold", "on_repeat" if bcfg.get("on_repeat") else "on_long_press", steps))
                if not short_ev and hold_action in ("dim_up", "dim_down"):  # one step per press as well
                    handlers.insert(0, ("short", "on_short_release", steps))
            release = self.event_steps(bcfg["on_long_release"], lights, allowed, notes) if bcfg.get("on_long_release") else []
            if alternate:
                release = [{"action": "input_boolean.toggle", "target": {"entity_id": self.direction(base)}},
                           self.stamp(self.helper(base, "dernier appui long", "input_datetime", {"has_date": True, "has_time": True}))] + release
            if release:
                handlers.append(("release", "on_long_release", release))
            for key, event, steps in handlers:
                if not steps:
                    continue
                zha_type, hue_type = EVENTS[event]
                tid = f"b{cid}_{key}"
                if src_migrated:
                    if names is None or model == "RWL022":
                        notes.add("zha_trigger_to_check")
                    trig = {"trigger": "device", "domain": "zha", "device_id": self._device_id(dev_id, zha=True, notes=notes),
                            "type": zha_type, "subtype": sub or f"button_{cid}", "id": tid}
                elif hue_type is None:
                    continue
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

    # --- helpers (created by the panel with the standard helper API, never with `initial`) -----------
    def helper(self, base: str, label: str, domain: str, config: dict, value: Any = None) -> str:
        name = f"{base} {label}"
        eid = f"{domain}.{slug(name)}"
        self.helpers[eid] = {"domain": domain, "name": name, "entity_id": eid, "config": config, "value": value}
        return eid

    def index_helper(self) -> str:
        return self.helper(self._shared, "index scene", "input_number",
                           {"min": 0, "max": INDEX_MAX, "step": 1, "mode": "box", "icon": "mdi:palette"})

    def window_helper(self) -> str:
        return self.helper(self._shared, "fenetre cycle", "input_number",
                           {"min": 1, "max": 60, "step": 1, "mode": "box", "unit_of_measurement": "s", "icon": "mdi:timer-outline"},
                           CYCLE_WINDOW)

    def direction(self, base: str) -> str:
        return self.helper(base, "variation montante", "input_boolean", {"icon": "mdi:arrow-up-down"})

    @staticmethod
    def stamp(eid: str) -> dict:
        return {"action": "input_datetime.set_datetime", "target": {"entity_id": eid}, "data": {"timestamp": "{{ now().timestamp() }}"}}

    @staticmethod
    def since(eid: str) -> str:
        return f"now().timestamp() - (state_attr('{eid}', 'timestamp') | float(0))"

    def slot_scenes(self, value: dict, allowed: set[str], notes: set[str]) -> list[tuple[int, str]]:
        slots = []
        for sl in value.get("slots") or []:
            refs = [a["action"]["recall"] for a in sl.get("actions", [])
                    if isinstance(a, dict) and isinstance(a.get("action"), dict) and "recall" in a["action"]]
            eid = self.scene_for(refs, allowed, notes)
            if eid:
                t = (sl.get("start_time") or {}).get("time", sl.get("start_time") or {})
                slots.append((t.get("hour", 0) * 60 + t.get("minute", 0), eid))
        return sorted(slots)

    @staticmethod
    def slot_chain(slots: list[tuple[int, str]]) -> str:
        n = len(slots)
        expr = " else ".join(f"{i} if {slots[i][0]} <= m < {slots[i + 1][0]}" for i in range(n - 1))
        return "{% set m = now().hour * 60 + now().minute %}{{ " + (f"{expr} else {n - 1}" if n > 1 else "0") + " }}"

    def short_steps(self, ev: dict, targets: list[str], allowed: set[str], notes: set[str], last_short: tuple[str, str],
                    double: bool) -> tuple[list[dict], list[dict]]:
        """(short press steps, double press steps)."""
        kind = next((k for k in ev if k.startswith("time_based")), None)
        value = ev.get(kind) if kind else None
        if not isinstance(value, dict) or not value.get("slots"):
            return self.event_steps(ev, targets, allowed, notes), []
        slots = self.slot_scenes(value, allowed, notes)
        if not slots:
            return [], []
        n = len(slots)
        with_off = (value.get("with_off") or {}).get("enabled")
        cycle = kind == "time_based_extended" and n > 1
        variables: dict[str, Any] = {"lights": self.entities(targets), "scenes": [e for _, e in slots], "slot": self.slot_chain(slots),
                                     "lit": "{{ lights | select('is_state', 'on') | list | count > 0 }}"}
        recall_slot = [{"action": "scene.turn_on", "target": {"entity_id": "{{ scenes[slot | int] }}"}, "data": {"transition": 0.4}}]
        if not cycle:
            if with_off:
                return [{"variables": variables}, {"choose": [{"conditions": [{"condition": "template", "value_template": "{{ lit }}"}],
                         "sequence": [{"action": "light.turn_off", "target": {"entity_id": "{{ lights }}"}, "data": {"transition": 0.4}}]}],
                         "default": recall_slot}], []
            return [{"variables": variables}, *recall_slot], []
        index, window = self.index_helper(), self.window_helper()
        last = self.helper(*last_short, "input_datetime", {"has_date": True, "has_time": True})
        recall_slot = recall_slot + [{"action": "input_number.set_value", "target": {"entity_id": index}, "data": {"value": "{{ slot }}"}}]

        def build(step: int) -> list[dict]:
            var = variables | {"window": f"{{{{ states('{window}') | float({CYCLE_WINDOW}) }}}}", "since": f"{{{{ {self.since(last)} }}}}",
                               "next": _next(index, n, step)}
            branches = [{"conditions": [{"condition": "template", "value_template": "{{ lit and since < window }}"}],
                         "sequence": [{"action": "scene.turn_on", "target": {"entity_id": "{{ scenes[next | int] }}"}, "data": {"transition": 0.4}},
                                      {"action": "input_number.set_value", "target": {"entity_id": index}, "data": {"value": "{{ next }}"}}]}]
            if with_off:
                branches.append({"conditions": [{"condition": "template", "value_template": "{{ lit }}"}],
                                 "sequence": [{"action": "light.turn_off", "target": {"entity_id": "{{ lights }}"}, "data": {"transition": 0.4}}]})
            return [{"variables": var}, {"choose": branches, "default": recall_slot}, self.stamp(last)]

        return build(1), (build(2) if double else [])

    def off_toggle(self, targets: list[str], slots: list[tuple[int, str]]) -> list[dict]:
        """RWL Off: lit -> everything off; all off -> the last scene (shared index), else the slot scene."""
        ents = self.entities(targets)
        if not ents:
            return []
        if not slots:
            return [{"if": [self.any_on(targets)], "then": self.off(targets),
                     "else": [{"action": "light.turn_on", "target": {"entity_id": ents}}]}]
        index = self.index_helper()
        n = len(slots)
        variables = {"lights": ents, "scenes": [e for _, e in slots], "slot": self.slot_chain(slots),
                     "lit": "{{ lights | select('is_state', 'on') | list | count > 0 }}",
                     "last": f"{{% set i = states('{index}') | float(-1) | int(-1) %}}{{{{ i if 0 <= i < {n} else slot | int }}}}"}
        return [{"variables": variables},
                {"if": [{"condition": "template", "value_template": "{{ lit }}"}],
                 "then": [{"action": "light.turn_off", "target": {"entity_id": "{{ lights }}"}, "data": {"transition": 0.4}}],
                 "else": [{"action": "scene.turn_on", "target": {"entity_id": "{{ scenes[last | int] }}"}, "data": {"transition": 0.4}},
                          {"action": "input_number.set_value", "target": {"entity_id": index}, "data": {"value": "{{ last }}"}}]}]

    def dim_alternate(self, targets: list[str], base: str) -> list[dict]:
        direction = self.direction(base)
        window = self.helper(base, "fenetre variation", "input_number",
                             {"min": 1, "max": 60, "step": 1, "mode": "box", "unit_of_measurement": "s", "icon": "mdi:timer-outline"}, DIM_WINDOW)
        last = self.helper(base, "dernier appui long", "input_datetime", {"has_date": True, "has_time": True})
        return [
            {"variables": {"lights": self.entities(targets)}},
            {"if": [{"condition": "template", "value_template": f"{{{{ {self.since(last)} > (states('{window}') | float({DIM_WINDOW})) }}}}"}],
             "then": [{"action": "input_boolean.turn_off", "target": {"entity_id": direction}}]},
            {"if": [{"condition": "template", "value_template": "{{ lights | select('is_state', 'on') | list | count == 0 }}"}],
             "then": [{"action": "input_boolean.turn_on", "target": {"entity_id": direction}}]},
            {"if": [{"condition": "state", "entity_id": direction, "state": "on"}],
             "then": self.dim_up(targets)[1:], "else": self.dim_down(targets)[1:]},
            self.stamp(last),
        ]

    def motion(self, b: dict) -> dict | None:
        """Hue motion rule: on motion, when dark and all its lights are off, the scene of the current slot;
        after the slot's delay without motion on every sensor, off. Lights the sensor did not switch on
        (switched on by hand, already on) are left alone, as Hue does: helper "allumé par le capteur".
        Pre-extinction (as Hue, t480u): PRE_OFF s before the off, the lights the sensor switched on go to
        half brightness (floor 3); a motion during it recalls the slot's scene."""
        self.scenes = {}
        self.helpers = {}
        cfg = b.get("configuration") or {}
        motion = cfg.get("motion") or cfg
        daylight = (cfg.get("settings") or {}).get("daylight_sensitivity") or (
            ((cfg.get("light_level") or {}).get("daylight") or {}).get("daylight_sensitivity") or {}).get("settings") or {}
        sources = _source_devices(self.r, cfg.get("source") or {})
        src_migrated = any(s in self.migrated for s in sources)
        self._src_migrated = src_migrated
        where = motion.get("where") or cfg.get("where")
        self._shared = self.group_base(where)
        lights = self.where_lights(where)
        allowed = set(lights) if src_migrated else {lid for lid in lights if self.light_owner.get(lid) in self.migrated}
        if not allowed:
            return None
        notes: set[str] = {"motion_manual_lights"}
        sensors = [(self.ctx.get("sensor_entities") or {}).get(s) or {} for s in sources]
        motion_ents = [s["motion"] for s in sensors if s.get("motion")]
        lux_ents = [s["illuminance"] for s in sensors if s.get("illuminance")]
        if not motion_ents:
            notes.add("motion_entity_unknown")
            motion_ents = [f"binary_sensor.<{self.name(sources[0]) if sources else '?'}_motion>"]
        dark = daylight.get("dark_threshold")
        dark_cond: list[dict] = []
        if dark is not None and dark < 65534:  # 65534 and above: always dark for Hue
            lux = round(lux_of(dark), 1)
            if len(lux_ents) == 1:
                dark_cond = [{"condition": "numeric_state", "entity_id": lux_ents[0], "below": lux}]
            elif lux_ents:
                dark_cond = [{"condition": "template", "value_template":
                              "{{ " + repr(lux_ents) + f" | map('states') | map('float', 0) | list | average(0) < {lux} }}}}"}]
            else:
                notes.add("illuminance_entity_unknown")
            if daylight.get("offset"):
                notes.add("daylight_offset_ignored")
        targets = [lid for lid in lights if lid in allowed]
        ents = self.entities(targets)
        timeslots = (motion.get("when") or {}).get("timeslots", [])
        starts = [_start(ts.get("start_time")) for ts in timeslots]
        if "sunset" in starts:
            notes.add("sunset_needs_sun")
        slot_var = {"variables": {"slot": slot_template(starts) if len(starts) > 1 else "0"}}
        owner = self.helper(f"hue2zha {(b.get('metadata') or {}).get('name') or b['id']}", "allumé par le capteur",
                            "input_boolean", {"icon": "mdi:motion-sensor"})
        # "no light of the rule is on": a lamp cut at the wall (unavailable, unknown) does not block the rule
        none_on = {"condition": "not", "conditions": [self.any_on(targets)]}
        on_choose = [{"conditions": [{"condition": "template", "value_template": f"{{{{ slot | int == {i} }}}}"}],
                      "sequence": steps}
                     for i, ts in enumerate(timeslots) if (steps := self.event_steps(ts.get("on_motion") or {}, lights, allowed, notes))]
        trig_ent = motion_ents[0] if len(motion_ents) == 1 else motion_ents
        triggers = [{"trigger": "state", "entity_id": trig_ent, "to": "on", "id": "motion"}]
        motion_if: dict = {"if": [none_on, *dark_cond],
                           "then": [{"choose": on_choose}, {"action": "input_boolean.turn_on", "target": {"entity_id": owner}}]}
        branches = [{"conditions": [{"condition": "trigger", "id": "motion"}], "sequence": [slot_var, motion_if]}]
        # per slot: delay without motion (s), its off steps, and the wait before its pre-extinction (s)
        delays: list[int | None] = []
        offs: list[list[dict]] = []
        for ts in timeslots:
            nm = ts.get("on_no_motion") or {}
            after = (nm.get("after") or {}).get("minutes")
            delays.append(after * 60 if after is not None else None)
            offs.append((self.event_steps(nm, lights, allowed, notes) or self.off(targets)) if after is not None else [])
        pre_off: list[int | None] = [
            d - PRE_OFF if d is not None and d > PRE_OFF and ents and all(st.get("action") == "light.turn_off" for st in off)
            else None for d, off in zip(delays, offs, strict=True)]
        no_motion_ids: list[str] = []
        for d in dict.fromkeys(d for d in delays if d is not None):  # one timer per distinct delay (and its pre-extinction)
            no_motion_ids.append(f"no_motion_{d // 60}")
            triggers.append({"trigger": "state", "entity_id": trig_ent, "to": "off", "for": {"minutes": d // 60},
                             "id": no_motion_ids[-1]})
            if d - PRE_OFF in pre_off:
                no_motion_ids.append(f"pre_off_{d // 60}")
                triggers.append({"trigger": "state", "entity_id": trig_ent, "to": "off", "for": {"seconds": d - PRE_OFF},
                                 "id": no_motion_ids[-1]})
        if no_motion_ids and len(set(zip(delays, pre_off, strict=True))) > 1:
            # the delay changes with the slot: check again when a slot starts (the new delay may be over already)
            for st in dict.fromkeys(starts):
                no_motion_ids.append("slot_start")
                triggers.append({"trigger": "sun", "event": "sunset", "id": "slot_start"} if st == "sunset" else
                                {"trigger": "time", "at": f"{st // 60:02d}:{st % 60:02d}:00", "id": "slot_start"})
        if no_motion_ids:
            branches.append(self.no_motion_branch(slot_var, list(dict.fromkeys(no_motion_ids)), motion_ents, owner, ents,
                                                  delays, pre_off, offs))
        if any(w is not None for w in pre_off) and on_choose:
            # a motion during the pre-extinction (every sensor off for at least its wait): the slot's scene again;
            # otherwise a light the sensor switched on keeps what it is (brightness changed by hand)
            waits = [w if w is not None else 10**9 for w in pre_off]
            during = ("{% set t = " + repr(waits) + "[slot | int] - 1 %}"
                      "{% set f = trigger.from_state %}"
                      "{% set ns = namespace(ok=f is not none and f.state == 'off' and (now() - f.last_changed).total_seconds() >= t) %}"
                      "{% for e in " + repr(motion_ents) + " if e != trigger.entity_id %}"
                      "{% if is_state(e, 'on') or (now() - states[e].last_changed).total_seconds() < t %}{% set ns.ok = false %}{% endif %}"
                      "{% endfor %}{{ ns.ok }}")
            motion_if["else"] = [{"if": [{"condition": "state", "entity_id": owner, "state": "on"}, self.any_on(targets),
                                         {"condition": "template", "value_template": during}],
                                  "then": [{"choose": on_choose}]}]
        # Hue smart scene recalled by the sensor: it moves to its next slot with a slow transition
        # (transition_duration) while it stays active, i.e. while the lights the sensor switched on stay on
        for ref, idxs in self.smart_refs(timeslots).items():
            res = self.r.get(ref) or {}
            fade = round((res.get("transition_duration") or 0) / 1000, 1)
            steps = self.smart_scene_steps({"rid": ref, "rtype": "smart_scene"}, allowed, notes, transition=fade or 0.4)
            ts_list = ((res.get("week_timeslots") or [{}])[0]).get("timeslots") or []
            if not steps or len(ts_list) < 2:
                continue
            for st in dict.fromkeys(_start(ts.get("start_time")) for ts in ts_list):
                triggers.append({"trigger": "sun", "event": "sunset", "id": "smart_slot"} if st == "sunset" else
                                {"trigger": "time", "at": f"{st // 60:02d}:{st % 60:02d}:00", "id": "smart_slot"})
            branches.append({"conditions": [{"condition": "trigger", "id": "smart_slot"}], "sequence": [
                slot_var,
                {"condition": "state", "entity_id": owner, "state": "on"},
                {"condition": "template", "value_template": f"{{{{ slot | int in {idxs} }}}}"},
                self.any_on(targets), *steps]})
        if ents:  # switched off by hand (or cut at the wall): the next motion may switch them on again
            triggers.append({"trigger": "state", "entity_id": ents, "from": "on", "id": "lights_off"})
            branches.append({"conditions": [{"condition": "trigger", "id": "lights_off"}, none_on],
                             "sequence": [{"action": "input_boolean.turn_off", "target": {"entity_id": owner}}]})
        involved = sources + [o for o in self.owners(lights) if o not in sources]
        return self._proposal(b, sources[0] if sources else None, involved, triggers, branches, notes, src_migrated,
                              mode="queued")

    @staticmethod
    def no_motion_branch(slot_var: dict, ids: list[str], motion_ents: list[str], owner: str, ents: list[str],
                         delays: list[int | None], waits: list[int | None], offs: list[list[dict]]) -> dict:
        """Off once every sensor has been without motion for the delay of the slot current now (its own off
        steps, once: the "allumé par le capteur" flag is reset); pre-extinction PRE_OFF s before. Checked
        when any sensor's timer ends and when a slot starts. `quiet`: seconds since the last change of the
        sensor that changed last, -1 while one sees motion. `latest`: the timer is the one of the sensor
        that went quiet last (one pre-extinction, not one per sensor)."""
        sensors = repr(motion_ents)
        quiet = ("{% set ns = namespace(q=10**9) %}{% for e in " + sensors + " %}{% set s = states[e] %}"
                 "{% if s is not none %}{% set ns.q = -1 if s.state == 'on' else "
                 "[ns.q, (now() - s.last_changed).total_seconds()] | min %}{% endif %}{% endfor %}"
                 "{{ ns.q if ns.q < 10**9 else -1 }}")
        latest = ("{% if trigger.platform != 'state' %}{{ true }}{% else %}"
                  "{% set ns = namespace(ok=true) %}{% for e in " + sensors + " %}"
                  "{% if states[e] is not none and states[e].last_changed > trigger.to_state.last_changed %}"
                  "{% set ns.ok = false %}{% endif %}{% endfor %}{{ ns.ok }}{% endif %}")
        lit = [(i, s) for i, s in enumerate(offs) if delays[i] is not None]
        same = all(s == lit[0][1] for _, s in lit)
        off = lit[0][1] if same else [{"choose": [
            {"conditions": [{"condition": "template", "value_template": f"{{{{ slot | int == {i} }}}}"}], "sequence": s}
            for i, s in lit]}]
        choose = [{"conditions": [{"condition": "template", "value_template":
                                   "{{ delays[slot | int] is not none and quiet >= delays[slot | int] - 1 }}"}],
                   "sequence": [*off, {"action": "input_boolean.turn_off", "target": {"entity_id": owner}}]}]
        if any(w is not None for w in waits):
            # a sensor timer: only the one of this slot's pre-extinction; a slot start: its window is reached
            choose.append({"conditions": [{"condition": "template", "value_template":
                                           "{% set w = waits[slot | int] %}{{ latest and w is not none and "
                                           "w - 1 <= quiet < delays[slot | int] - 1 and (trigger.platform != 'state' "
                                           "or (trigger.for is not none and trigger.for.total_seconds() == w)) }}"}],
                           "sequence": [{"repeat": {"for_each": ents, "sequence": [{
                               "if": [{"condition": "template", "value_template": "{{ is_state(repeat.item, 'on') }}"}],
                               "then": [{"action": "light.turn_on", "target": {"entity_id": "{{ repeat.item }}"},
                                         "data": {"brightness": "{{ [(state_attr(repeat.item, 'brightness') | int(0)) // 2, "
                                                                f"{PRE_OFF_FLOOR}] | max }}}}", "transition": 1}}]}]}}]})
        return {"conditions": [{"condition": "trigger", "id": ids}], "sequence": [
            {"variables": slot_var["variables"] | {"delays": delays, "waits": waits, "quiet": quiet, "latest": latest}},
            {"condition": "state", "entity_id": owner, "state": "on"},
            {"choose": choose}]}

    @staticmethod
    def smart_refs(timeslots: list[dict]) -> dict[str, list[int]]:
        out: dict[str, list[int]] = {}
        for i, ts in enumerate(timeslots):
            for item in (ts.get("on_motion") or {}).get("recall_single") or []:
                act = item.get("action") if isinstance(item, dict) else None
                rec = act.get("recall") if isinstance(act, dict) else None
                if rec and rec.get("rtype") == "smart_scene":
                    out.setdefault(rec["rid"], []).append(i)
        return out

    def wake_up(self, b: dict) -> dict | None:
        """Hue wake-up: lights from the minimum to end_brightness over fade_in_duration, at a time on some days."""
        self.scenes = {}
        self.helpers = {}
        self._src_migrated = False
        cfg = b.get("configuration") or {}
        lights = [lid for lid in self.where_lights(cfg.get("where")) if self.light_owner.get(lid) in self.migrated]
        ents = self.entities(lights)
        if not ents:
            return None
        notes: set[str] = set()
        when = cfg.get("when") or {}
        days = [d[:3] for d in when.get("recurrence_days") or []]
        fade = (cfg.get("fade_in_duration") or {}).get("seconds", 0)
        if cfg.get("style") == "sunrise":
            notes.add("wake_up_sunrise_approx")
        seq: list[dict] = [{"action": "light.turn_on", "target": {"entity_id": ents}, "data": {"brightness_pct": 1}},
                           {"action": "light.turn_on", "target": {"entity_id": ents},
                            "data": {"brightness_pct": round(cfg.get("end_brightness", 100)), "transition": fade}}]
        off_after = (cfg.get("turn_lights_off_after") or {}).get("seconds")
        if off_after:
            seq += [{"delay": {"seconds": fade + off_after}}, {"action": "light.turn_off", "target": {"entity_id": ents}}]
        conds = [{"condition": "trigger", "id": "wake"}] + ([{"condition": "time", "weekday": days}] if days else [])
        triggers = [{"trigger": "time", "at": f"{_hhmm(when.get('time_point'))}:00", "id": "wake"}]
        return self._proposal(b, None, self.owners(lights), triggers, [{"conditions": conds, "sequence": seq}], notes, False,
                              mode="single")

    def _device_id(self, hue_dev: str | None, *, zha: bool, notes: set[str]) -> str:
        table = self.ctx.get("zha_device_ids" if zha else "hue_device_ids") or {}
        if hue_dev in table:
            return table[hue_dev]
        notes.add("device_id_placeholder")
        return f"<{'ZHA' if zha else 'Hue'} device: {self.name(hue_dev)}>"

    def _proposal(self, b, source, involved, triggers, branches, notes, src_migrated, *, mode) -> dict:
        name = (b.get("metadata") or {}).get("name") or b["id"]
        pid = f"hue2zha_{b['id']}"
        disabled = not b.get("enabled")
        if disabled:
            notes.add("hue_rule_disabled")
        config = {"id": pid, "alias": f"Hue → ZHA: {name}",
                  "description": f"Generated by hue2zha from the Hue behavior “{name}”.",
                  "mode": mode, "max": 20, "max_exceeded": "silent", "triggers": triggers, "conditions": [],
                  "actions": [{"choose": branches}]}
        if mode != "queued":
            config.pop("max")
            config.pop("max_exceeded")
        helpers = list(self.helpers.values())
        scenes = list(self.scenes.values())
        text = yaml.safe_dump([config], allow_unicode=True, sort_keys=False, width=120)
        if scenes:
            text = ("# scenes.yaml\n" + yaml.safe_dump(scenes, allow_unicode=True, sort_keys=False, width=120)
                    + "\n# automations.yaml\n" + text)
        if helpers:
            text = ("# helpers (created through Settings > Helpers, no initial value)\n"
                    + yaml.safe_dump(helpers, allow_unicode=True, sort_keys=False, width=120) + "\n" + text)
        return {"id": pid, "behavior": name, "behavior_id": b["id"], "source": source, "source_on_hue": not src_migrated,
                "devices": [d for d in involved if d], "notes": sorted(notes), "config": config, "scenes": scenes,
                "helpers": helpers, "disabled": disabled,
                "yaml": text}


def _next(index: str, n: int, step: int) -> str:
    return (f"{{% set i = states('{index}') | float(-1) | int(-1) %}}"
            f"{{{{ ((i if 0 <= i < {n} else -1) + {step}) % {n} }}}}")


def _start(st: dict | None) -> int | str:
    """Minutes after midnight, or "sunset"."""
    st = st or {}
    if st.get("kind") == "sunset" or st.get("type") == "sunset":
        return "sunset"
    t = st.get("time", st)
    return t.get("hour", 0) * 60 + t.get("minute", 0)


def slot_template(starts: list[int | str]) -> str:
    """Index of the current slot: the latest start already passed today, else the last one of the day."""
    pre = "{% set m = now().hour * 60 + now().minute %}"
    if "sunset" in starts:
        pre += ("{% set ss = as_local(as_datetime(state_attr('sun.sun', 'next_setting'))) %}"
                "{% set sunset = ss.hour * 60 + ss.minute %}")
    lst = "[" + ", ".join(str(s) for s in starts) + "]"
    return (pre + "{% set ns = namespace(i=-1, best=-1, top=-1, last=0) %}{% for x in " + lst + " %}"
            "{% if x <= m and x > ns.best %}{% set ns.best = x %}{% set ns.i = loop.index0 %}{% endif %}"
            "{% if x > ns.top %}{% set ns.top = x %}{% set ns.last = loop.index0 %}{% endif %}{% endfor %}"
            "{{ ns.i if ns.i >= 0 else ns.last }}")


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
    """Automation proposals for every behavior involving a migrated device. Behaviors disabled on Hue are
    generated with `disabled` (listed, never created nor reviewed)."""
    gen = _Gen(resources, ctx)
    out = []
    for b in resources:
        if b.get("type") != "behavior_instance":
            continue
        cfg = b.get("configuration") or {}
        if "buttons" in cfg:
            p = gen.button(b)
        elif "source" in cfg and ("motion" in cfg or "when" in cfg):
            p = gen.motion(b)
        elif b.get("script_id") == WAKE_UP_SCRIPT:
            p = gen.wake_up(b)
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
        if p.get("disabled") or device not in p["devices"]:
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
    """homeassistant.util.slugify, without importing Home Assistant (same python-slugify call, shipped with
    it): the entity ids Home Assistant derives from a helper or scene name (œ -> oe, ß -> ss, ø -> o)."""
    if not text:
        return ""
    return unicode_slug.slugify(text, separator="_") or "unknown"


def hue_leftovers(resources: list[dict], migrated: set[str]) -> dict:
    """What stays on the bridge without its lights: rooms/zones whose lights all moved to ZHA, scenes whose
    lights all moved (orphans), Hue automations hue2zha cannot reproduce (e.g. leaving home). Read only: to clean up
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
        elif r.get("type") == "behavior_instance":
            cfg = r.get("configuration") or {}
            handled = "buttons" in cfg or ("source" in cfg and ("motion" in cfg or "when" in cfg)) or r.get("script_id") == WAKE_UP_SCRIPT
            if not handled:
                reason = "leaving_home_unsupported" if r.get("script_id") == LEAVING_HOME_SCRIPT else "behavior_unsupported"
                out["behaviors"].append({"name": gen.name(r["id"]), "reason": reason, "enabled": bool(r.get("enabled"))})
    return out


def lux_of(hue_light_level: int) -> float:
    return 10 ** ((hue_light_level - 1) / 10000) if hue_light_level > 0 else 0.0


__all__ = ["context_from_backup", "generate", "hue_leftovers", "lux_of", "math", "owned_by", "slug"]
