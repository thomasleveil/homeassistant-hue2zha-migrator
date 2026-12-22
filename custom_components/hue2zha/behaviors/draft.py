"""The shared toolkit of every converter: one `Draft` per behavior collects the Home Assistant scenes and helpers
the automation needs, turns Hue events and scene recalls into action steps, and assembles the proposal.

Hue scenes become Home Assistant scenes light by light (brightness 1-254, color temperature in kelvin or xy),
listing the lights by entity id: they keep working whatever is migrated next. Helpers are created by the panel
with the standard helper API, never with `initial`.
"""

from __future__ import annotations

from typing import Any

import yaml

from .home import Home
from .syntax import hhmm, next_index, slot_start, slot_template, slug

MIN_LEVEL = 3  # lowest ZHA level sent: level 1 is the ZCL MinLevel, invisible on most Hue lamps
DIM_STEP = 15
INDEX_MAX = 19  # shared scene index: remotes of the same lights may have different slot counts

# Helper labels of 0.9.3 and earlier, partly French. An install migrated then has helpers named (and entity
# ids built) with them: each helper carries its old entity id, and the audit maps to it (`legacy_entity_id`).
LEGACY_LABELS = {"on by sensor": "allumé par le capteur", "last short press": "dernier appui court",
                 "last long press": "dernier appui long", "cycle window": "fenetre cycle",
                 "dim window": "fenetre variation", "dimming up": "variation montante"}
LEGACY_TAGS = {"minus": "moins", "right": "droite"}  # button tags in helper names ("plus" did not change)


def legacy_label(label: str) -> str:
    """The label of 0.9.3 for a label of today."""
    if label.startswith("last press "):
        tag = label.removeprefix("last press ")
        return f"dernier appui {LEGACY_TAGS.get(tag, tag)}"
    return LEGACY_LABELS.get(label, label)


class Draft:
    """One automation being written for one Hue behavior. The converter sets the context its steps depend on
    (`src_migrated`, `shared`, `dev_base`, `remote_slots`) before asking for them."""

    def __init__(self, home: Home) -> None:
        self.home = home
        self.scenes: dict[str, dict] = {}  # HA scenes needed by the behavior
        self.helpers: dict[str, dict] = {}  # HA helpers (input_*) needed by the behavior
        self.src_migrated = False  # the source left the bridge: "home_off" may drive every light
        self.shared = "hue2zha"  # base name of the helpers shared by the remotes of the same lights
        self.dev_base = "hue2zha"  # base name of the helpers of this remote only
        self.remote_slots: list[tuple[int, str]] = []  # (start, scene) of the time slots of this remote
        self.legacy_bases: dict[str, str] = {}  # helper base -> its name in 0.9.3 (a button tag translated)

    # --- scenes -------------------------------------------------------------------------------------
    def floor(self, light_rid: str) -> int:
        """Hue 0 % is the lamp's own minimum (min_dim_level, in %): never send ZHA level 1 (off-looking)."""
        mdl = ((self.home.r.get(light_rid) or {}).get("dimming") or {}).get("min_dim_level") or 0
        return max(MIN_LEVEL, round(mdl * 2.54))

    def scene_entities(self, ref: dict, allowed: set[str], notes: set[str]) -> tuple[dict, bool, dict]:
        """Light-by-light states of a Hue scene (or the current-slot scene of a smart scene)."""
        res = self.home.r.get(ref.get("rid", "")) or {}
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
            ent = self.home.entity(lid)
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
            if not ent.startswith("light."):  # a switch (on/off plug, relay): no brightness, no color
                entities[ent] = st
                continue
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
            group = self.home.name((res.get("group") or {}).get("rid"))
            if group not in groups:
                groups.append(group)
            if self.home.name(res.get("id")) not in names:
                names.append(self.home.name(res.get("id")))
        if not entities:
            return None
        name = f"hue2zha – {'+'.join(groups)} {' / '.join(names)}" + (" (ZHA)" if partial else "")
        sid = slug(name)
        self.scenes[sid] = {"id": sid, "name": name, "icon": "mdi:palette", "entities": entities}
        return f"scene.{sid}"

    def slot_scenes(self, value: dict, allowed: set[str], notes: set[str]) -> list[tuple[int, str]]:
        """(start in minutes, scene) of the time slots of a time_based event, sorted by start."""
        slots = []
        for sl in value.get("slots") or []:
            refs = [a["action"]["recall"] for a in sl.get("actions", [])
                    if isinstance(a, dict) and isinstance(a.get("action"), dict) and "recall" in a["action"]]
            eid = self.scene_for(refs, allowed, notes)
            if eid:
                t = (sl.get("start_time") or {}).get("time", sl.get("start_time") or {})
                slots.append((t.get("hour", 0) * 60 + t.get("minute", 0), eid))
        return sorted(slots)

    # --- steps --------------------------------------------------------------------------------------
    @staticmethod
    def dimmable(ents: list[str]) -> list[str]:
        """The entities that take a brightness: lights. A plug or a relay is a `switch.*` in ZHA (on/off only)."""
        lights = [e for e in ents if e.startswith("light.")]
        return ents if len(lights) == len(ents) else lights  # the same list when all are lights (YAML anchors)

    def switching(self, state: str, ents: list[str], data: dict | None = None, *, target: Any = None) -> list[dict]:
        """`turn_on` / `turn_off` of the entities: `light.<state>` for the lights (with `data`), and for the others
        (a `switch.*` of ZHA) `homeassistant.<state>` without data, a switch refuses a transition or a
        brightness. `target` stands for the lights in the steps when it is a template over the same entities:
        used only when every entity is a light."""
        lights = self.dimmable(ents)
        steps: list[dict] = []
        if lights:
            all_lights = len(lights) == len(ents)
            step: dict = {"action": f"light.{state}", "target": {"entity_id": target if all_lights and target else lights}}
            if data:
                step["data"] = data
            steps.append(step)
        if len(lights) < len(ents):
            steps.append({"action": f"homeassistant.{state}", "target": {"entity_id": [e for e in ents if e not in lights]}})
        return steps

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
                ents = self.home.entities(targets)
                steps += self.switching("turn_on", ents)
        eid = self.scene_for(refs, allowed, notes) if refs else None
        if eid:
            steps.append({"action": "scene.turn_on", "target": {"entity_id": eid}, "data": {"transition": 0.4}})
        return steps

    def smart_scene_steps(self, ref: dict, allowed: set[str], notes: set[str], transition: float = 0.4) -> list[dict]:
        """A Hue smart scene recalls the scene of its own current time slot (sunset included)."""
        res = self.home.r.get(ref.get("rid", "")) or {}
        weeks = res.get("week_timeslots") or []
        if len(weeks) > 1:
            notes.add("smart_scene_weekdays_approx")
        slots = (weeks[0] if weeks else {}).get("timeslots") or []
        starts, eids = [], []
        for ts in slots:
            eid = self.scene_for([ts.get("target") or {}], allowed, notes)
            if eid:
                starts.append(slot_start(ts.get("start_time")))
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
        ents = self.home.entities(lights)
        return self.switching("turn_off", ents)

    def any_on(self, lights: list[str]) -> dict:
        """"One of these lights is on". A template, not a `state` condition: that one raises ConditionError for
        an entity that does not exist (a lamp not migrated yet, renamed, removed) and the rule never ran; the
        template counts a missing or unavailable entity as off, like the `lit` variable of the scene cycles."""
        return {"condition": "template", "value_template":
                f"{{{{ {self.home.entities(lights)!r} | select('is_state', 'on') | list | count > 0 }}}}"}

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
        ents = self.home.entities(targets)
        lights = self.dimmable(ents)  # a switch cannot dim
        if ents and not lights:
            return []
        return [{"variables": {"lights": lights}},
                {"action": "light.turn_on", "target": {"entity_id": "{{ (lights | select('is_state', 'on') | list) or lights }}"},
                 "data": {"brightness_step_pct": DIM_STEP, "transition": 0.8}}]

    def dim_down(self, targets: list[str]) -> list[dict]:
        """Lamp by lamp, never below the floor (a relative step would reach level 1 or switch off)."""
        down = round(DIM_STEP * 2.54)
        ents = self.home.entities(targets)
        lights = self.dimmable(ents)  # a switch cannot dim
        if ents and not lights:
            return []
        return [{"variables": {"lights": lights}},
                {"repeat": {"for_each": "{{ lights | select('is_state', 'on') | list }}", "sequence": [
                    {"action": "light.turn_on", "target": {"entity_id": "{{ repeat.item }}"},
                     "data": {"brightness": f"{{{{ [{MIN_LEVEL}, (state_attr(repeat.item, 'brightness') | int(0)) - {down}] | max }}}}",
                              "transition": 0.8}}]}}]

    def event_steps(self, ev: dict, lights: list[str], allowed: set[str], notes: set[str]) -> list[dict]:
        """The steps of one Hue event (an action, a recall, time slots, a scene cycle), with_off included."""
        targets = [lid for lid in lights if lid in allowed]
        for kind, value in ev.items():
            if kind in ("after", "where"):
                continue
            if kind == "action":
                if value == "all_off":
                    return self.off(targets)
                if value == "home_off":  # every light of the home (those the automation may drive)
                    return self.off([lid for lid, dev in self.home.light_owner.items()
                                     if self.src_migrated or dev in self.home.migrated])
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
                steps = self.by_time([(hhmm(sl.get("start_time")), self.recall_steps(sl.get("actions"), lights, allowed, notes))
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
        shared = scenes == [e for _, e in self.remote_slots]
        index = self.index_helper() if shared else self.helper(self.dev_base, "index cycle", "input_number",
                                                               {"min": 0, "max": INDEX_MAX, "step": 1, "mode": "box", "icon": "mdi:palette"})
        n = len(scenes)
        variables = {"lights": self.home.entities(targets), "scenes": scenes,
                     "lit": "{{ lights | select('is_state', 'on') | list | count > 0 }}",
                     "next": next_index(index, n, 1), "pick": "{{ (next | int) if lit else 0 }}"}
        recall = [{"action": "scene.turn_on", "target": {"entity_id": "{{ scenes[pick | int] }}"}, "data": {"transition": 0.4}},
                  {"action": "input_number.set_value", "target": {"entity_id": index}, "data": {"value": "{{ pick }}"}}]
        if (value.get("with_off") or {}).get("enabled"):  # after the last scene: off
            return [{"variables": variables},
                    {"if": [{"condition": "template", "value_template": "{{ lit and pick | int == 0 }}"}],
                     "then": self.switching("turn_off", variables["lights"], target="{{ lights }}"), "else": recall}]
        return [{"variables": variables}, *recall]

    # --- helpers ------------------------------------------------------------------------------------
    def helper(self, base: str, label: str, domain: str, config: dict, value: Any = None) -> str:
        name = f"{base} {label}"
        eid = f"{domain}.{slug(name)}"
        helper = {"domain": domain, "name": name, "entity_id": eid, "config": config, "value": value}
        old = f"{domain}.{slug(f'{self.legacy_bases.get(base, base)} {legacy_label(label)}')}"
        if old != eid:
            helper["legacy_entity_id"] = old
        self.helpers[eid] = helper
        return eid

    def index_helper(self) -> str:
        """The scene index shared by every remote of the same lights."""
        return self.helper(self.shared, "index scene", "input_number",
                           {"min": 0, "max": INDEX_MAX, "step": 1, "mode": "box", "icon": "mdi:palette"})

    # --- proposal -----------------------------------------------------------------------------------
    def proposal(self, b: dict, source: str | None, involved: list[str | None], triggers: list[dict],
                 branches: list[dict], notes: set[str], src_migrated: bool, *, mode: str, max_runs: int = 20) -> dict:
        """The automation (one `choose` over the trigger ids), its scenes and helpers, and their YAML. `max_runs`:
        the runs a `queued` automation keeps waiting, the others are dropped silently."""
        name = (b.get("metadata") or {}).get("name") or b["id"]
        pid = f"hue2zha_{b['id']}"
        disabled = not b.get("enabled")
        if disabled:
            notes.add("hue_rule_disabled")
        config = {"id": pid, "alias": f"Hue → ZHA: {name}",
                  "description": f"Generated by hue2zha from the Hue behavior “{name}”.",
                  "mode": mode, "max": max_runs, "max_exceeded": "silent", "triggers": triggers, "conditions": [],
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
                    + yaml.safe_dump([{k: v for k, v in h.items() if k != "legacy_entity_id"} for h in helpers],
                                     allow_unicode=True, sort_keys=False, width=120) + "\n" + text)
        return {"id": pid, "behavior": name, "behavior_id": b["id"], "source": source, "source_on_hue": not src_migrated,
                "devices": [d for d in involved if d], "notes": sorted(notes), "config": config, "scenes": scenes,
                "helpers": helpers, "disabled": disabled,
                "yaml": text}
