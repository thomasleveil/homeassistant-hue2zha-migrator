"""What Home Assistant reads in a generated rule, written without importing it: entity ids derived from a name,
Jinja templates over the clock and helper states, Hue light levels in lux."""

from __future__ import annotations

import slugify as unicode_slug  # python-slugify, a Home Assistant core requirement


def slug(text: str) -> str:
    """homeassistant.util.slugify, without importing Home Assistant (same python-slugify call, shipped with
    it): the entity ids Home Assistant derives from a helper or scene name (œ -> oe, ß -> ss, ø -> o)."""
    if not text:
        return ""
    return unicode_slug.slugify(text, separator="_") or "unknown"


def lux_of(hue_light_level: int) -> float:
    return 10 ** ((hue_light_level - 1) / 10000) if hue_light_level > 0 else 0.0


def slot_start(st: dict | None) -> int | str:
    """Minutes after midnight, or "sunset"."""
    st = st or {}
    if st.get("kind") == "sunset" or st.get("type") == "sunset":
        return "sunset"
    t = st.get("time", st)
    return t.get("hour", 0) * 60 + t.get("minute", 0)


def hhmm(t: dict | None) -> str:
    t = (t or {}).get("time", t or {})
    return f"{t.get('hour', 0):02d}:{t.get('minute', 0):02d}"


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


def slot_chain(slots: list[tuple[int, str]]) -> str:
    """Index of the current slot for slots sorted by start (minutes), none of them at sunset."""
    n = len(slots)
    expr = " else ".join(f"{i} if {slots[i][0]} <= m < {slots[i + 1][0]}" for i in range(n - 1))
    return "{% set m = now().hour * 60 + now().minute %}{{ " + (f"{expr} else {n - 1}" if n > 1 else "0") + " }}"


def next_index(index: str, n: int, step: int) -> str:
    """The position `step` after the one stored in the `index` helper, among n (an unset helper counts as -1)."""
    return (f"{{% set i = states('{index}') | float(-1) | int(-1) %}}"
            f"{{{{ ((i if 0 <= i < {n} else -1) + {step}) % {n} }}}}")


def stamp(eid: str) -> dict:
    """The step that stores now in an input_datetime."""
    return {"action": "input_datetime.set_datetime", "target": {"entity_id": eid}, "data": {"timestamp": "{{ now().timestamp() }}"}}


def since(eid: str) -> str:
    """Seconds since the time stored in an input_datetime (a Jinja expression)."""
    return f"now().timestamp() - (state_attr('{eid}', 'timestamp') | float(0))"
