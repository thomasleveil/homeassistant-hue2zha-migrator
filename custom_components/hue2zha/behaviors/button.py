"""Hue button rule (Hue Accessories: dimmer switch, smart button, Tap, wall module) -> one automation.

Behaviour validated on a real RDM005 and RWL021 (01/12/2026): short press (ZHA remote_button_short_press only)
= scene of the current time slot, further short presses within the window cycle through the slots (index
shared by the remotes of the same lights), with_off = a press on lit lights switches them off; RWL Off =
toggle (off, or back to the last scene); +/- = one 15 % step per press and continuous while held, floor 3;
dim_alternate = first down, alternating.

A remote now in ZHA fires ZHA device triggers (zha-quirks Philips remotes); a remote left on the bridge (a Tap,
Green Power) fires hue_event, and the automation then drives its migrated lights only. A Hue Tap now in ZHA has
no device trigger: its buttons are event entities (zha-quirks philips/hue_tap.py) that report a press and
nothing else, so a hold or a release of its Hue rule is reported in the notes (`tap_press_only`).

Two shapes of rule: "Hue Accessories" lists the buttons in a `buttons` map keyed by button id; "Tap Switch", the
script a real bridge gives a tap dial (RDM002, 2026-12-21), names them `button1`..`button4`. That the number is
the control_id is inferred (buttons and ZHA subtypes button_1..button_4 in the same order; button 2 checked on a
real RDM002). Both become the same button map here.

The dial of a tap dial (`rotary` key) in ZHA: the zha-quirks triggers `remote_button_short_press` `dim_up` /
`dim_down`, one per step of the dial. On a real RDM002 (2026-12-21) turning the dial fired its ZHA event both ways,
and a rule on `dim_up` ran; `dim_down` as a trigger was not seen running. Up brightens the lit lights, or runs
`on_dim_on` (`last_on`) when they are all off; down dims lamp by lamp to the floor, then runs `on_dim_off`
(`all_off`). A dial left on the bridge is reported (`rotary_left_on_bridge`), not converted.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..devices import REGISTRY as DEVICES
from .draft import MIN_LEVEL, Draft
from .home import Home
from .registry import Converter
from .syntax import next_index, since, slot_chain, stamp

BUTTON_SCRIPT = "67d9395b-4403-42cc-b5f0-740b699d67c6"
# Hue behavior event -> (ZHA device trigger type, hue_event type)
EVENTS = {
    "on_initial_press": ("remote_button_short_press", "initial_press"),
    # the Philips quirk fires remote_button_short_press for a short click (validated on a RDM005); short_release
    # is not used as well, or each click would run twice
    "on_short_release": ("remote_button_short_press", "short_release"),
    "on_long_press": ("remote_button_long_press", "long_press"),
    "on_repeat": ("remote_button_long_press", "repeat"),  # ZHA repeats the long press while held
    "on_long_release": ("remote_button_long_release", "long_release"),
    # ZHA only (validated on a RWL021). zha-quirks computes it for every Philips remote: two releases within
    # 300 ms give this event and no short press, so a rule that ignores it does nothing on a quick double press
    "double_press": ("remote_button_double_press", None),
}
BUTTON_LABEL = {"turn_on": "on", "turn_off": "off", "dim_up": "plus", "dim_down": "moins", "right": "droite"}
DIAL_MAX_RUNS = 3  # one run per dial step: a fast turn on a real RDM002 queued runs for seconds after it stopped
CYCLE_WINDOW = 2  # s (validated 01/12/2026): short presses closer than this cycle through the time slots (Hue time_based_extended)
DIM_WINDOW = 10  # s: without a long press for this long, dimming starts downwards again

Handler = tuple[str, str, list[dict]]  # (trigger id suffix, Hue event, steps)


def _numbered(key: str) -> int | None:
    """The control_id of a "Tap Switch" button key (button1..button4), None for any other key."""
    n = key.removeprefix("button")
    return int(n) if n != key and n.isdecimal() else None


class _Remote:
    """What the rule says of the remote itself: its device, its model, where its own helpers live."""

    def __init__(self, home: Home, b: dict) -> None:
        self.cfg: dict = b.get("configuration") or {}
        self.dev_id: str | None = (self.cfg.get("device") or {}).get("rid")
        dev = home.r.get(self.dev_id or "") or {}
        self.model = (self.cfg.get("model_id") or (dev.get("product_data") or {}).get("model_id") or "").upper()
        self.migrated = self.dev_id in home.migrated
        # what the remote's family says of its ZHA triggers (devices/): nothing about a model is decided here
        self.subtypes = DEVICES.zha_subtypes(self.model)  # Hue control_id -> ZHA trigger subtype, None: unknown
        self.double_press = DEVICES.supports_double_press(self.model)
        self.off_toggle = DEVICES.off_button_toggles(self.model)
        self.to_check = DEVICES.zha_trigger_to_check(self.model)
        green_power = DEVICES.green_power_switch(self.model)
        # in ZHA, a Green Power switch has event entities, one per button, that report a press only
        self.event_entities = green_power.entities if green_power and self.migrated else None
        if self.event_entities is not None and green_power is not None:
            self.to_check = green_power.to_check
        self.buttons, self.cids = _buttons(home, self.cfg)
        self.single = len(self.buttons) == 1
        self.base = f"hue2zha {home.own_name(self.dev_id)}"  # helpers of this remote only

    def where(self, bcfg: dict) -> list | None:
        return bcfg.get("where") or self.cfg.get("where")


def _buttons(home: Home, cfg: dict) -> tuple[dict[str, dict], dict[str, int]]:
    """(Hue events by button key, control_id by button key), from either shape of rule."""
    if "buttons" in cfg:
        buttons: dict[str, dict] = cfg.get("buttons") or {}
        return buttons, {bid: ((home.r.get(bid) or {}).get("metadata") or {}).get("control_id") or 1 for bid in buttons}
    numbered = {key: (cid, bcfg) for key, bcfg in cfg.items()
                if (cid := _numbered(key)) is not None and isinstance(bcfg, dict)}
    return {key: bcfg for key, (_, bcfg) in numbered.items()}, {key: cid for key, (cid, _) in numbered.items()}


@dataclass
class _Button:
    """One button of the remote, with the lights it drives."""

    cfg: dict  # its Hue events
    cid: int  # Hue control_id
    sub: str | None  # ZHA subtype, when the model is known
    lights: list[str]
    allowed: set[str]

    @property
    def targets(self) -> list[str]:
        return [lid for lid in self.lights if lid in self.allowed]

    @property
    def tag(self) -> str:
        return BUTTON_LABEL.get(self.sub or "", f"b{self.cid}")


def recognizes(b: dict) -> bool:
    cfg = b.get("configuration") or {}
    return "buttons" in cfg or any(_numbered(key) is not None for key in cfg)


def convert(home: Home, b: dict) -> dict | None:
    d = Draft(home)
    remote = _Remote(home, b)
    d.src_migrated = remote.migrated
    d.dev_base = remote.base
    notes: set[str] = set()
    triggers: list[dict] = []
    branches: list[dict] = []
    all_lights: list[str] = []
    slots_by_group = _remote_slots(d, remote)
    for bid, bcfg in remote.buttons.items():
        cid = remote.cids[bid]
        where = remote.where(bcfg)
        lights = home.where_lights(where)
        allowed = home.allowed(lights, remote.migrated)
        if not allowed:
            continue
        d.shared = home.group_base(where)
        d.remote_slots = slots_by_group.get(d.shared) or []
        all_lights += [lid for lid in lights if lid not in all_lights]
        button = _Button(bcfg, cid, (remote.subtypes or {}).get(cid), lights, allowed)
        for key, event, steps in _handlers(d, remote, button, notes):
            if not steps:
                continue
            trig = _trigger(d, remote, button, key, event, notes)
            if trig is None:
                continue
            triggers.append(trig)
            branches.append({"conditions": [{"condition": "trigger", "id": trig["id"]}], "sequence": steps})
    max_runs = 20
    rotary = remote.cfg.get("rotary")
    if isinstance(rotary, dict):
        where = remote.where(rotary)
        lights = home.where_lights(where)
        allowed = home.allowed(lights, remote.migrated)
        if allowed and not remote.migrated:
            notes.add("rotary_left_on_bridge")  # the Hue integration has no trigger for the dial's steps
        elif allowed:
            # the dial's own group, not the one left by the last button (its where may differ)
            d.shared = home.group_base(where)
            d.remote_slots = slots_by_group.get(d.shared) or []
            all_lights += [lid for lid in lights if lid not in all_lights]
            for trig, steps in _rotary(d, remote, rotary, lights, allowed, notes):
                triggers.append(trig)
                branches.append({"conditions": [{"condition": "trigger", "id": trig["id"]}], "sequence": steps})
                max_runs = DIAL_MAX_RUNS
    if not triggers:
        return None
    involved = [remote.dev_id] + [o for o in home.owners(all_lights) if o != remote.dev_id]
    return d.proposal(b, remote.dev_id, involved, triggers, branches, notes, remote.migrated, mode="queued",
                      max_runs=max_runs)


def _remote_slots(d: Draft, remote: _Remote) -> dict[str, list[tuple[int, str]]]:
    """The time slots of this remote (its On button), by group of lights: the scene index of the group and
    the RWL Off toggle follow them."""
    out: dict[str, list[tuple[int, str]]] = {}
    for bcfg in remote.buttons.values():
        where = remote.where(bcfg)
        allowed = d.home.allowed(d.home.where_lights(where), remote.migrated)
        ev = bcfg.get("on_short_release") or bcfg.get("on_initial_press") or {}
        kind = next((k for k in ev if k.startswith("time_based")), None)
        if kind and isinstance(ev[kind], dict):
            out.setdefault(d.home.group_base(where), d.slot_scenes(ev[kind], allowed, set()))
    return out


def _handlers(d: Draft, remote: _Remote, button: _Button, notes: set[str]) -> list[Handler]:
    """The presses of one button: short (and double), hold, release; a +/- without a short press steps on a
    short press as well."""
    short_ev = button.cfg.get("on_short_release") or button.cfg.get("on_initial_press")
    hold_ev = button.cfg.get("on_repeat") or button.cfg.get("on_long_press")
    if remote.event_entities is not None and (hold_ev or button.cfg.get("on_long_release")):
        notes.add("tap_press_only")  # no hold nor release in ZHA: those parts of the rule are not recreated
        hold_ev = None
    hold_action = (hold_ev or {}).get("action")
    alternate = hold_action == "dim_alternate"
    base = remote.base if remote.single else f"{remote.base} {button.tag}"
    handlers: list[Handler] = []
    if short_ev:
        handlers += _short_press(d, remote, button, short_ev, base, alternate, notes)
    if hold_ev:
        steps = _dim_alternate(d, button.targets, base) if alternate else d.event_steps(hold_ev, button.lights, button.allowed, notes)
        handlers.append(("hold", "on_repeat" if button.cfg.get("on_repeat") else "on_long_press", steps))
        if not short_ev and hold_action in ("dim_up", "dim_down"):  # one step per press as well
            handlers.insert(0, ("short", "on_short_release", steps))
    release = _long_release(d, button, base, alternate, notes) if remote.event_entities is None else []
    if release:
        handlers.append(("release", "on_long_release", release))
    return handlers


def _short_press(d: Draft, remote: _Remote, button: _Button, short_ev: dict, base: str, alternate: bool,
                 notes: set[str]) -> list[Handler]:
    """Short press, and the double press of a remote whose family reports one in ZHA (two quick presses: two
    scenes ahead)."""
    if remote.off_toggle and button.sub == "turn_off" and short_ev.get("action") == "all_off":
        notes.add("rwl_off_toggle")  # observed on the real remote: Off also switches back on
        steps = _off_toggle(d, button.targets, d.remote_slots)
        double: list[dict] = []
    else:
        last_short = (remote.base, "dernier appui court" if remote.single else f"dernier appui {button.tag}")
        steps, double = _slot_press(d, short_ev, button.targets, button.allowed, notes, last_short,
                                    remote.double_press and remote.migrated)
    if alternate and steps:  # a short press resets the dimming direction (down first)
        steps.append({"action": "input_boolean.turn_off", "target": {"entity_id": _direction(d, base)}})
    handlers: list[Handler] = [("short", "on_short_release" if button.cfg.get("on_short_release") else "on_initial_press", steps)]
    if double:
        handlers.append(("double", "double_press", double))
    return handlers


def _long_release(d: Draft, button: _Button, base: str, alternate: bool, notes: set[str]) -> list[dict]:
    """Release after a long press; with dim_alternate, the next long press dims the other way."""
    release = (d.event_steps(button.cfg["on_long_release"], button.lights, button.allowed, notes)
               if button.cfg.get("on_long_release") else [])
    if alternate:
        release = [{"action": "input_boolean.toggle", "target": {"entity_id": _direction(d, base)}},
                   stamp(d.helper(base, "dernier appui long", "input_datetime", {"has_date": True, "has_time": True}))] + release
    return release


def _trigger(d: Draft, remote: _Remote, button: _Button, key: str, event: str, notes: set[str]) -> dict | None:
    """ZHA device trigger for a remote in ZHA, hue_event for one left on the bridge (None: no Hue event)."""
    zha_type, hue_type = EVENTS[event]
    tid = f"b{button.cid}_{key}"
    if remote.event_entities is not None:  # a Green Power switch in ZHA: a press of its button's event entity
        suffix = remote.event_entities.get(button.cid)
        if suffix is None or event not in ("on_short_release", "on_initial_press"):
            notes.add("tap_press_only")
            return None
        if remote.to_check:
            notes.add("zha_trigger_to_check")
        return {"trigger": "state", "entity_id": d.home.event_entity(remote.dev_id, suffix, notes),
                "not_from": "unavailable", "not_to": "unavailable", "id": tid}
    if remote.migrated:
        if remote.to_check:
            notes.add("zha_trigger_to_check")
        return {"trigger": "device", "domain": "zha", "device_id": d.home.device_id(remote.dev_id, zha=True, notes=notes),
                "type": zha_type, "subtype": button.sub or f"button_{button.cid}", "id": tid}
    if hue_type is None:
        return None
    return {"trigger": "event", "event_type": "hue_event", "id": tid,
            "event_data": {"device_id": d.home.device_id(remote.dev_id, zha=False, notes=notes),
                           "type": hue_type, "subtype": button.cid}}


def _slot_press(d: Draft, ev: dict, targets: list[str], allowed: set[str], notes: set[str], last_short: tuple[str, str],
                double: bool) -> tuple[list[dict], list[dict]]:
    """(short press steps, double press steps) of a press recalling the scene of the current time slot; with
    time_based_extended, presses within the window cycle through the slots. Other events: their steps."""
    kind = next((k for k in ev if k.startswith("time_based")), None)
    value = ev.get(kind) if kind else None
    if not isinstance(value, dict) or not value.get("slots"):
        return d.event_steps(ev, targets, allowed, notes), []
    slots = d.slot_scenes(value, allowed, notes)
    if not slots:
        return [], []
    n = len(slots)
    with_off = (value.get("with_off") or {}).get("enabled")
    cycle = kind == "time_based_extended" and n > 1
    variables: dict[str, Any] = {"lights": d.home.entities(targets), "scenes": [e for _, e in slots], "slot": slot_chain(slots),
                                 "lit": "{{ lights | select('is_state', 'on') | list | count > 0 }}"}
    recall_slot = [{"action": "scene.turn_on", "target": {"entity_id": "{{ scenes[slot | int] }}"}, "data": {"transition": 0.4}}]
    if not cycle:
        if with_off:
            return [{"variables": variables}, {"choose": [{"conditions": [{"condition": "template", "value_template": "{{ lit }}"}],
                     "sequence": [{"action": "light.turn_off", "target": {"entity_id": "{{ lights }}"}, "data": {"transition": 0.4}}]}],
                     "default": recall_slot}], []
        return [{"variables": variables}, *recall_slot], []
    index, window = d.index_helper(), _window_helper(d)
    last = d.helper(*last_short, "input_datetime", {"has_date": True, "has_time": True})
    recall_slot = recall_slot + [{"action": "input_number.set_value", "target": {"entity_id": index}, "data": {"value": "{{ slot }}"}}]

    def cycle_press(step: int) -> list[dict]:
        var = variables | {"window": f"{{{{ states('{window}') | float({CYCLE_WINDOW}) }}}}", "since": f"{{{{ {since(last)} }}}}",
                           "next": next_index(index, n, step)}
        branches = [{"conditions": [{"condition": "template", "value_template": "{{ lit and since < window }}"}],
                     "sequence": [{"action": "scene.turn_on", "target": {"entity_id": "{{ scenes[next | int] }}"}, "data": {"transition": 0.4}},
                                  {"action": "input_number.set_value", "target": {"entity_id": index}, "data": {"value": "{{ next }}"}}]}]
        if with_off:
            branches.append({"conditions": [{"condition": "template", "value_template": "{{ lit }}"}],
                             "sequence": [{"action": "light.turn_off", "target": {"entity_id": "{{ lights }}"}, "data": {"transition": 0.4}}]})
        return [{"variables": var}, {"choose": branches, "default": recall_slot}, stamp(last)]

    return cycle_press(1), (cycle_press(2) if double else [])


def _off_toggle(d: Draft, targets: list[str], slots: list[tuple[int, str]]) -> list[dict]:
    """RWL Off: lit -> everything off; all off -> the last scene (shared index), else the slot scene."""
    ents = d.home.entities(targets)
    if not ents:
        return []
    if not slots:
        return [{"if": [d.any_on(targets)], "then": d.off(targets),
                 "else": [{"action": "light.turn_on", "target": {"entity_id": ents}}]}]
    index = d.index_helper()
    n = len(slots)
    variables = {"lights": ents, "scenes": [e for _, e in slots], "slot": slot_chain(slots),
                 "lit": "{{ lights | select('is_state', 'on') | list | count > 0 }}",
                 "last": f"{{% set i = states('{index}') | float(-1) | int(-1) %}}{{{{ i if 0 <= i < {n} else slot | int }}}}"}
    return [{"variables": variables},
            {"if": [{"condition": "template", "value_template": "{{ lit }}"}],
             "then": [{"action": "light.turn_off", "target": {"entity_id": "{{ lights }}"}, "data": {"transition": 0.4}}],
             "else": [{"action": "scene.turn_on", "target": {"entity_id": "{{ scenes[last | int] }}"}, "data": {"transition": 0.4}},
                      {"action": "input_number.set_value", "target": {"entity_id": index}, "data": {"value": "{{ last }}"}}]}]


def _dim_alternate(d: Draft, targets: list[str], base: str) -> list[dict]:
    """Long press: up or down by the direction helper; down after DIM_WINDOW s without one, up when all off."""
    direction = _direction(d, base)
    window = d.helper(base, "fenetre variation", "input_number",
                      {"min": 1, "max": 60, "step": 1, "mode": "box", "unit_of_measurement": "s", "icon": "mdi:timer-outline"}, DIM_WINDOW)
    last = d.helper(base, "dernier appui long", "input_datetime", {"has_date": True, "has_time": True})
    return [
        {"variables": {"lights": d.home.entities(targets)}},
        {"if": [{"condition": "template", "value_template": f"{{{{ {since(last)} > (states('{window}') | float({DIM_WINDOW})) }}}}"}],
         "then": [{"action": "input_boolean.turn_off", "target": {"entity_id": direction}}]},
        {"if": [{"condition": "template", "value_template": "{{ lights | select('is_state', 'on') | list | count == 0 }}"}],
         "then": [{"action": "input_boolean.turn_on", "target": {"entity_id": direction}}]},
        {"if": [{"condition": "state", "entity_id": direction, "state": "on"}],
         "then": d.dim_up(targets)[1:], "else": d.dim_down(targets)[1:]},
        stamp(last),
    ]


def _rotary(d: Draft, remote: _Remote, rotary: dict, lights: list[str], allowed: set[str],
            notes: set[str]) -> list[tuple[dict, list[dict]]]:
    """(trigger, steps) of the dial turned up and down."""
    targets = [lid for lid in lights if lid in allowed]
    if not d.home.entities(targets):
        return []
    on_steps = d.event_steps(rotary["on_dim_on"], lights, allowed, notes) if rotary.get("on_dim_on") else []
    off_steps = d.event_steps(rotary["on_dim_off"], lights, allowed, notes) if rotary.get("on_dim_off") else []
    # without on_dim_on, turning up with everything off switches the lamps on one step up
    up = [{"if": [d.any_on(targets)], "then": d.dim_up(targets), "else": on_steps or d.dim_up(targets)}]
    down_vars, *dim_down = d.dim_down(targets)
    lit = "lights | select('is_state', 'on')"
    at_floor = f"{{{{ ({lit} | map('state_attr', 'brightness') | map('int', 0) | list + [0]) | max <= {MIN_LEVEL} }}}}"
    # nothing lit: the run stops here, so the dial steps still queued after the off do nothing. Without
    # on_dim_off, turning down stays at the floor
    down = [down_vars, {"condition": "template", "value_template": f"{{{{ {lit} | list | count > 0 }}}}"},
            {"if": [{"condition": "template", "value_template": at_floor}], "then": off_steps or dim_down, "else": dim_down}]
    if remote.to_check:
        notes.add("zha_trigger_to_check")
    device_id = d.home.device_id(remote.dev_id, zha=True, notes=notes)
    return [({"trigger": "device", "domain": "zha", "device_id": device_id, "type": "remote_button_short_press",
              "subtype": f"dim_{way}", "id": f"rotary_{way}"}, steps) for way, steps in (("up", up), ("down", down))]


def _window_helper(d: Draft) -> str:
    return d.helper(d.shared, "fenetre cycle", "input_number",
                    {"min": 1, "max": 60, "step": 1, "mode": "box", "unit_of_measurement": "s", "icon": "mdi:timer-outline"},
                    CYCLE_WINDOW)


def _direction(d: Draft, base: str) -> str:
    return d.helper(base, "variation montante", "input_boolean", {"icon": "mdi:arrow-up-down"})


CONVERTER = Converter(BUTTON_SCRIPT, "button", convert, recognizes)
