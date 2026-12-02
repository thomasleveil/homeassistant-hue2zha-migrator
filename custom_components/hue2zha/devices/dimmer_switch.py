"""Hue dimmer switch (RWL020, RWL021, RWL022, and any other RWL model): On, +, -, Off.

ZHA reports a double press, as for every Philips remote (validated on a RWL021); Off switches back on (last scene)
when everything is off, as the real remote does; the RWL022 triggers are not validated.
"""

from __future__ import annotations

from .profile import Icons, Pairing, Profile, Remote

PROFILE = Profile(
    name="dimmer_switch",
    kind="remote",
    category="dimmer",
    models=frozenset({"RWL020", "RWL021", "RWL022"}),
    prefixes=("RWL",),
    pairing=Pairing("reset_button_battery"),
    icons=Icons(hue="dimmer-switch", mdi="mdi:remote", prefixes={"RWL": "dimmer-switch"}),
    remote=Remote(buttons={1: "turn_on", 2: "dim_up", 3: "dim_down", 4: "turn_off"}, double_press=True,
                  off_toggle=True, to_check=frozenset({"RWL022"})),
)
