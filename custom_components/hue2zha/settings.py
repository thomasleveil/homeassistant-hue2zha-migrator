"""Hue per-device settings → ZHA equivalents (pure).

Power-on behavior: the Hue bridge stores it as `light.powerup` and writes it to the bulb as the ZCL
start-up attributes. A bulb reset by its deletion from the bridge comes back with its factory values
(On, full brightness), so they are written again from the backup.
"""

from __future__ import annotations

from typing import Any

ON_OFF, LEVEL, COLOR = 0x0006, 0x0008, 0x0300
START_UP_ON_OFF, START_UP_LEVEL, START_UP_MIREDS = 0x4003, 0x4000, 0x4010
PREVIOUS_ON_OFF, PREVIOUS_LEVEL, PREVIOUS_MIREDS = 0xFF, 0xFF, 0xFFFF


def _write(cluster: int, attribute: int, value: int, name: str) -> dict[str, Any]:
    return {"cluster_id": cluster, "attribute": attribute, "value": value, "name": name}


def powerup_writes(powerup: dict | None) -> tuple[list[dict], list[str]]:
    """ZCL attribute writes for a Hue `powerup` object, and notes for what has no ZCL equivalent."""
    if not powerup:
        return [], []
    writes: list[dict] = []
    notes: list[str] = []
    on = powerup.get("on") or {}
    if on.get("mode") == "previous":
        writes.append(_write(ON_OFF, START_UP_ON_OFF, PREVIOUS_ON_OFF, "start_up_on_off"))
    elif on.get("mode") == "toggle":
        writes.append(_write(ON_OFF, START_UP_ON_OFF, 0x02, "start_up_on_off"))
    elif on.get("mode") == "on":
        writes.append(_write(ON_OFF, START_UP_ON_OFF, 1 if (on.get("on") or {}).get("on", True) else 0,
                             "start_up_on_off"))
    dim = powerup.get("dimming") or {}
    if dim.get("mode") == "previous":
        writes.append(_write(LEVEL, START_UP_LEVEL, PREVIOUS_LEVEL, "start_up_current_level"))
    elif dim.get("mode") == "dimming" and (dim.get("dimming") or {}).get("brightness") is not None:
        level = max(1, min(254, round(dim["dimming"]["brightness"] * 254 / 100)))
        writes.append(_write(LEVEL, START_UP_LEVEL, level, "start_up_current_level"))
    color = powerup.get("color") or {}
    if color.get("mode") == "previous":
        writes.append(_write(COLOR, START_UP_MIREDS, PREVIOUS_MIREDS, "start_up_color_temperature"))
    elif color.get("mode") == "color_temperature" and (color.get("color_temperature") or {}).get("mirek"):
        writes.append(_write(COLOR, START_UP_MIREDS, int(color["color_temperature"]["mirek"]),
                             "start_up_color_temperature"))
    elif color.get("mode") == "color":
        notes.append("powerup_color_xy_unsupported")  # ZCL has no start-up xy color
    return writes, notes


# Hue v1 sensors (SML001): sensitivity 0..2. Hue v2 sensors (SML002/3/4): 0..4. Names: ZHA select options.
V1_SENSITIVITY = ("Low", "Medium", "High")
V2_SENSITIVITY = ("Lowest", "Low", "Medium", "High", "Highest")


def motion_sensitivity_option(model_id: str | None, value: int | None) -> str | None:
    if value is None:
        return None
    options = V1_SENSITIVITY if (model_id or "").upper() == "SML001" else V2_SENSITIVITY
    return options[value] if 0 <= value < len(options) else None
