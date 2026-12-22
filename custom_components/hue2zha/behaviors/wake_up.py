"""Hue wake-up -> one automation: the lights from the minimum to end_brightness over fade_in_duration, at a time
on some days, then off after turn_lights_off_after. Only the migrated lights: the bridge keeps the others."""

from __future__ import annotations

from .draft import Draft
from .home import Home
from .registry import Converter
from .syntax import hhmm

WAKE_UP_SCRIPT = "ff8957e3-2eb9-4699-a0c8-ad2cb3ede704"


def convert(home: Home, b: dict) -> dict | None:
    d = Draft(home)
    cfg = b.get("configuration") or {}
    lights = [lid for lid in home.where_lights(cfg.get("where")) if home.light_owner.get(lid) in home.migrated]
    ents = home.entities(lights)
    if not ents:
        return None
    notes: set[str] = set()
    when = cfg.get("when") or {}
    days = [day[:3] for day in when.get("recurrence_days") or []]
    fade = (cfg.get("fade_in_duration") or {}).get("seconds", 0)
    if cfg.get("style") == "sunrise":
        notes.add("wake_up_sunrise_approx")
    dimmable = d.dimmable(ents)  # an on/off plug (`switch.*`) has no fade: it is switched on at the time
    seq: list[dict] = []
    if dimmable:
        seq += [{"action": "light.turn_on", "target": {"entity_id": dimmable}, "data": {"brightness_pct": 1}},
                {"action": "light.turn_on", "target": {"entity_id": dimmable},
                 "data": {"brightness_pct": round(cfg.get("end_brightness", 100)), "transition": fade}}]
    seq += d.switching("turn_on", [e for e in ents if e not in dimmable])
    off_after = (cfg.get("turn_lights_off_after") or {}).get("seconds")
    if off_after:
        seq += [{"delay": {"seconds": fade + off_after}}, *d.switching("turn_off", ents)]
    conds = [{"condition": "trigger", "id": "wake"}] + ([{"condition": "time", "weekday": days}] if days else [])
    triggers = [{"trigger": "time", "at": f"{hhmm(when.get('time_point'))}:00", "id": "wake"}]
    return d.proposal(b, None, home.owners(lights), triggers, [{"conditions": conds, "sequence": seq}], notes, False,
                      mode="single")


CONVERTER = Converter(WAKE_UP_SCRIPT, "wake-up", convert)
