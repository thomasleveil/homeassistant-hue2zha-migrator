"""Smart plugs (Hue smart plug LOM00x): a light service with the "plug" product archetype.

The archetype decides, not the model id: a LOM model reporting another archetype is a light (the LOM prefix
only gives the icon). Paired like a light: deleting it from the bridge resets it.
"""

from __future__ import annotations

from .profile import Icons, Pairing, Profile

PROFILE = Profile(
    name="plug",
    kind="light",
    category="plug",
    archetypes=frozenset({"plug"}),
    pairing=Pairing("hue_delete_resets", ("touchlink_dimmer", "manufacturer_reset")),
    foreign_pairing=Pairing("manufacturer_reset", ("touchlink_dimmer",)),
    icons=Icons(hue="plug", mdi="mdi:power-socket-eu", archetypes={"plug": "plug"}, prefixes={"LOM": "plug"}),
)
