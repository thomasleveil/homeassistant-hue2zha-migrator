"""Hue motion rule -> one automation.

On motion, when dark and none of its lights is on, the scene of the current slot; after the slot's delay without
motion on every sensor, off. Lights the sensor did not switch on (switched on by hand, already on) are left
alone, as Hue does: helper "allumé par le capteur". Pre-extinction (as Hue, t480u): PRE_OFF s before the off,
the lights the sensor switched on go to half brightness (floor PRE_OFF_FLOOR); a motion during it recalls the
slot's scene. A smart scene recalled by the sensor moves to its own next slot while the sensor keeps the lights.
"""

from __future__ import annotations

from .draft import Draft
from .home import Home
from .registry import Converter
from .syntax import lux_of, slot_start, slot_template

MOTION_SCRIPT = "bba79770-19f1-11ec-9621-0242ac130002"
PRE_OFF, PRE_OFF_FLOOR = 30, 3  # half brightness 30 s before the off (as Hue), never below 3
ALWAYS_DARK = 65534  # Hue dark_threshold from which the rule ignores daylight


def recognizes(b: dict) -> bool:
    cfg = b.get("configuration") or {}
    return "source" in cfg and ("motion" in cfg or "when" in cfg)


def convert(home: Home, b: dict) -> dict | None:
    d = Draft(home)
    cfg = b.get("configuration") or {}
    motion = cfg.get("motion") or cfg
    sources = home.source_devices(cfg.get("source") or {})
    src_migrated = any(s in home.migrated for s in sources)
    d.src_migrated = src_migrated
    where = motion.get("where") or cfg.get("where")
    d.shared = home.group_base(where)
    lights = home.where_lights(where)
    allowed = home.allowed(lights, src_migrated)
    if not allowed:
        return None
    notes: set[str] = {"motion_manual_lights"}
    motion_ents, lux_ents = _sensor_entities(home, sources, notes)
    dark_cond = _darkness(cfg, lux_ents, notes)
    targets = [lid for lid in lights if lid in allowed]
    ents = home.entities(targets)
    timeslots = (motion.get("when") or {}).get("timeslots", [])
    starts = [slot_start(ts.get("start_time")) for ts in timeslots]
    if "sunset" in starts:
        notes.add("sunset_needs_sun")
    slot_var = {"variables": {"slot": slot_template(starts) if len(starts) > 1 else "0"}}
    owner = d.helper(f"hue2zha {(b.get('metadata') or {}).get('name') or b['id']}", "allumé par le capteur",
                     "input_boolean", {"icon": "mdi:motion-sensor"})
    # "no light of the rule is on": a lamp cut at the wall (unavailable, unknown) does not block the rule
    none_on = {"condition": "not", "conditions": [d.any_on(targets)]}
    on_choose = [{"conditions": [{"condition": "template", "value_template": f"{{{{ slot | int == {i} }}}}"}],
                  "sequence": steps}
                 for i, ts in enumerate(timeslots) if (steps := d.event_steps(ts.get("on_motion") or {}, lights, allowed, notes))]
    trig_ent = motion_ents[0] if len(motion_ents) == 1 else motion_ents
    triggers = [{"trigger": "state", "entity_id": trig_ent, "to": "on", "id": "motion"}]
    motion_if: dict = {"if": [none_on, *dark_cond],
                       "then": [{"choose": on_choose}, {"action": "input_boolean.turn_on", "target": {"entity_id": owner}}]}
    branches = [{"conditions": [{"condition": "trigger", "id": "motion"}], "sequence": [slot_var, motion_if]}]
    delays, offs, waits = _slots_no_motion(d, timeslots, lights, allowed, targets, ents, notes)
    no_motion = _no_motion_triggers(trig_ent, delays, waits, starts)
    triggers += no_motion
    if no_motion:
        ids = list(dict.fromkeys(t["id"] for t in no_motion))
        branches.append(no_motion_branch(slot_var, ids, motion_ents, owner, ents, delays, waits, offs))
    if any(w is not None for w in waits) and on_choose:
        motion_if["else"] = _motion_during_pre_extinction(d, motion_ents, waits, owner, targets, on_choose)
    smart_triggers, smart_branches = _smart_scene_slots(d, timeslots, slot_var, owner, targets, allowed, notes)
    triggers += smart_triggers
    branches += smart_branches
    if ents:  # switched off by hand (or cut at the wall): the next motion may switch them on again
        triggers.append({"trigger": "state", "entity_id": ents, "from": "on", "id": "lights_off"})
        branches.append({"conditions": [{"condition": "trigger", "id": "lights_off"}, none_on],
                         "sequence": [{"action": "input_boolean.turn_off", "target": {"entity_id": owner}}]})
    involved = sources + [o for o in home.owners(lights) if o not in sources]
    return d.proposal(b, sources[0] if sources else None, involved, triggers, branches, notes, src_migrated,
                      mode="queued")


def _sensor_entities(home: Home, sources: list[str], notes: set[str]) -> tuple[list[str], list[str]]:
    """(motion entities, illuminance entities) of the sensors; a placeholder when no motion entity is known."""
    sensors = [(home.ctx.get("sensor_entities") or {}).get(s) or {} for s in sources]
    motion_ents = [s["motion"] for s in sensors if s.get("motion")]
    lux_ents = [s["illuminance"] for s in sensors if s.get("illuminance")]
    if not motion_ents:
        notes.add("motion_entity_unknown")
        motion_ents = [f"binary_sensor.<{home.name(sources[0]) if sources else '?'}_motion>"]
    return motion_ents, lux_ents


def _darkness(cfg: dict, lux_ents: list[str], notes: set[str]) -> list[dict]:
    """The "dark enough" condition: below the Hue threshold in lux (the average of several sensors)."""
    daylight = (cfg.get("settings") or {}).get("daylight_sensitivity") or (
        ((cfg.get("light_level") or {}).get("daylight") or {}).get("daylight_sensitivity") or {}).get("settings") or {}
    dark = daylight.get("dark_threshold")
    if dark is None or dark >= ALWAYS_DARK:
        return []
    dark_cond: list[dict] = []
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
    return dark_cond


def _slots_no_motion(d: Draft, timeslots: list[dict], lights: list[str], allowed: set[str], targets: list[str],
                     ents: list[str], notes: set[str]) -> tuple[list[int | None], list[list[dict]], list[int | None]]:
    """Per slot: its delay without motion (s), its off steps, and the wait before its pre-extinction (s). A
    pre-extinction only when the slot switches its lights off and its delay is longer than PRE_OFF."""
    delays: list[int | None] = []
    offs: list[list[dict]] = []
    for ts in timeslots:
        nm = ts.get("on_no_motion") or {}
        after = (nm.get("after") or {}).get("minutes")
        delays.append(after * 60 if after is not None else None)
        offs.append((d.event_steps(nm, lights, allowed, notes) or d.off(targets)) if after is not None else [])
    waits: list[int | None] = [
        dl - PRE_OFF if dl is not None and dl > PRE_OFF and d.dimmable(ents) and all(st.get("action", "").endswith(".turn_off") for st in off)
        else None for dl, off in zip(delays, offs, strict=True)]
    return delays, offs, waits


def _no_motion_triggers(trig_ent: str | list[str], delays: list[int | None], waits: list[int | None],
                        starts: list[int | str]) -> list[dict]:
    """One timer per distinct delay (and its pre-extinction); when the delay changes with the slot, a check
    when a slot starts as well (the new delay may be over already)."""
    triggers: list[dict] = []
    for dl in dict.fromkeys(x for x in delays if x is not None):
        triggers.append({"trigger": "state", "entity_id": trig_ent, "to": "off", "for": {"minutes": dl // 60},
                         "id": f"no_motion_{dl // 60}"})
        if dl - PRE_OFF in waits:
            triggers.append({"trigger": "state", "entity_id": trig_ent, "to": "off", "for": {"seconds": dl - PRE_OFF},
                             "id": f"pre_off_{dl // 60}"})
    if triggers and len(set(zip(delays, waits, strict=True))) > 1:
        triggers += [_at(st, "slot_start") for st in dict.fromkeys(starts)]
    return triggers


def _at(start: int | str, tid: str) -> dict:
    """A trigger at a slot start: minutes after midnight, or sunset."""
    if start == "sunset":
        return {"trigger": "sun", "event": "sunset", "id": tid}
    return {"trigger": "time", "at": f"{start // 60:02d}:{start % 60:02d}:00", "id": tid}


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
        choose.append(_pre_extinction(Draft.dimmable(ents)))
    return {"conditions": [{"condition": "trigger", "id": ids}], "sequence": [
        {"variables": slot_var["variables"] | {"delays": delays, "waits": waits, "quiet": quiet, "latest": latest}},
        {"condition": "state", "entity_id": owner, "state": "on"},
        {"choose": choose}]}


def _pre_extinction(ents: list[str]) -> dict:
    """Half brightness (floor PRE_OFF_FLOOR) for the lit lights. On a sensor timer, only the one of this slot's
    pre-extinction; on a slot start, when its window is reached."""
    return {"conditions": [{"condition": "template", "value_template":
                            "{% set w = waits[slot | int] %}{{ latest and w is not none and "
                            "w - 1 <= quiet < delays[slot | int] - 1 and (trigger.platform != 'state' "
                            "or (trigger.for is not none and trigger.for.total_seconds() == w)) }}"}],
            "sequence": [{"repeat": {"for_each": ents, "sequence": [{
                "if": [{"condition": "template", "value_template": "{{ is_state(repeat.item, 'on') }}"}],
                "then": [{"action": "light.turn_on", "target": {"entity_id": "{{ repeat.item }}"},
                          "data": {"brightness": "{{ [(state_attr(repeat.item, 'brightness') | int(0)) // 2, "
                                                 f"{PRE_OFF_FLOOR}] | max }}}}", "transition": 1}}]}]}}]}


def _motion_during_pre_extinction(d: Draft, motion_ents: list[str], waits: list[int | None], owner: str,
                                  targets: list[str], on_choose: list[dict]) -> list[dict]:
    """A motion during the pre-extinction (every sensor off for at least its wait): the slot's scene again;
    otherwise a light the sensor switched on keeps what it is (brightness changed by hand)."""
    w = [x if x is not None else 10**9 for x in waits]
    during = ("{% set t = " + repr(w) + "[slot | int] - 1 %}"
              "{% set f = trigger.from_state %}"
              "{% set ns = namespace(ok=f is not none and f.state == 'off' and (now() - f.last_changed).total_seconds() >= t) %}"
              "{% for e in " + repr(motion_ents) + " if e != trigger.entity_id %}"
              "{% if is_state(e, 'on') or (now() - states[e].last_changed).total_seconds() < t %}{% set ns.ok = false %}{% endif %}"
              "{% endfor %}{{ ns.ok }}")
    return [{"if": [{"condition": "state", "entity_id": owner, "state": "on"}, d.any_on(targets),
                    {"condition": "template", "value_template": during}],
             "then": [{"choose": on_choose}]}]


def _smart_scene_slots(d: Draft, timeslots: list[dict], slot_var: dict, owner: str, targets: list[str],
                       allowed: set[str], notes: set[str]) -> tuple[list[dict], list[dict]]:
    """(triggers, branches): a Hue smart scene recalled by the sensor moves to its next slot with a slow
    transition (transition_duration) while it stays active, i.e. while the lights the sensor switched on stay on."""
    triggers: list[dict] = []
    branches: list[dict] = []
    for ref, idxs in smart_refs(timeslots).items():
        res = d.home.r.get(ref) or {}
        fade = round((res.get("transition_duration") or 0) / 1000, 1)
        steps = d.smart_scene_steps({"rid": ref, "rtype": "smart_scene"}, allowed, notes, transition=fade or 0.4)
        ts_list = ((res.get("week_timeslots") or [{}])[0]).get("timeslots") or []
        if not steps or len(ts_list) < 2:
            continue
        triggers += [_at(st, "smart_slot") for st in dict.fromkeys(slot_start(ts.get("start_time")) for ts in ts_list)]
        branches.append({"conditions": [{"condition": "trigger", "id": "smart_slot"}], "sequence": [
            slot_var,
            {"condition": "state", "entity_id": owner, "state": "on"},
            {"condition": "template", "value_template": f"{{{{ slot | int in {idxs} }}}}"},
            d.any_on(targets), *steps]})
    return triggers, branches


def smart_refs(timeslots: list[dict]) -> dict[str, list[int]]:
    """Smart scenes recalled on motion, with the indexes of the slots recalling them."""
    out: dict[str, list[int]] = {}
    for i, ts in enumerate(timeslots):
        for item in (ts.get("on_motion") or {}).get("recall_single") or []:
            act = item.get("action") if isinstance(item, dict) else None
            rec = act.get("recall") if isinstance(act, dict) else None
            if rec and rec.get("rtype") == "smart_scene":
                out.setdefault(rec["rid"], []).append(i)
    return out


CONVERTER = Converter(MOTION_SCRIPT, "motion", convert, recognizes)
