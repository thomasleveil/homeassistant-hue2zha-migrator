"""Home Assistant port over the registries, the state machine, automations.yaml / scenes.yaml and actions.

The YAML files are read and written the way the Home Assistant automation and scene editors do: the whole
list, one entry per id, an atomic write, then a reload of the domain.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from ..oplog import OpLog
from . import logged_call


class HomeAssistantAdapter:
    def __init__(self, hass: HomeAssistant, oplog: OpLog | None = None, run_id: str | None = None) -> None:
        self.hass = hass
        self.oplog = oplog
        self.run_id = run_id

    def _call(self, call: str, **fields: Any):
        return logged_call(self.oplog, self.run_id, "ha_api", call, **fields)

    # --- registries ---------------------------------------------------------------------------------
    def hue_device(self, hue_device_id: str) -> dr.DeviceEntry | None:
        dev_reg = dr.async_get(self.hass)  # identifiers are unique per config entry: ask each bridge's entry
        for entry in self.hass.config_entries.async_entries("hue"):
            if device := dev_reg.async_get_device_by_identifier(("hue", hue_device_id), entry.entry_id):
                return device
        return None

    def device_entities(self, device_id: str) -> list[er.RegistryEntry]:
        return er.async_entries_for_device(er.async_get(self.hass), device_id, True)

    def entity(self, entity_id: str) -> er.RegistryEntry | None:
        return er.async_get(self.hass).async_get(entity_id)

    def entity_id_for(self, domain: str, platform: str, unique_id: str) -> str | None:
        return er.async_get(self.hass).async_get_entity_id(domain, platform, unique_id)

    def automation_entities(self) -> dict[str, str]:
        return {e.unique_id: e.entity_id for e in er.async_get(self.hass).entities.values()
                if e.domain == "automation" and e.platform == "automation"}

    def area_name(self, area_id: str) -> str | None:
        area = ar.async_get(self.hass).async_get_area(area_id)
        return area.name if area else None

    def area_id_by_name(self, name: str) -> str | None:
        area = ar.async_get(self.hass).async_get_area_by_name(name)
        return area.id if area else None

    def update_device(self, device_id: str, **changes: Any) -> None:
        with self._call("device_registry.update", input={"device_id": device_id, **changes}):
            dr.async_get(self.hass).async_update_device(device_id, **changes)

    def rename_entity(self, entity_id: str, new_entity_id: str) -> None:
        with self._call("entity_registry.update", input={"entity_id": entity_id, "new_entity_id": new_entity_id}):
            er.async_get(self.hass).async_update_entity(entity_id, new_entity_id=new_entity_id)

    # --- states -------------------------------------------------------------------------------------
    def state(self, entity_id: str) -> State | None:
        return self.hass.states.get(entity_id)

    def entity_ids_with_state(self, domains: Iterable[str]) -> set[str]:
        return {s.entity_id for s in self.hass.states.async_all(tuple(domains))}

    # --- YAML configuration -------------------------------------------------------------------------
    async def automations(self) -> list[dict]:
        return await self.hass.async_add_executor_job(_load_list, self.hass.config.path("automations.yaml"))

    async def scenes(self) -> list[dict]:
        return await self.hass.async_add_executor_job(_load_list, self.hass.config.path("scenes.yaml"))

    async def save_automations(self, configs: list[dict]) -> None:
        with self._call("automations.yaml", input={"ids": [c["id"] for c in configs]}):
            await self.hass.async_add_executor_job(_write_by_id, self.hass.config.path("automations.yaml"), configs)
            await self.hass.services.async_call("automation", "reload", {}, blocking=True)

    async def save_scenes(self, scenes: list[dict]) -> None:
        with self._call("scenes.yaml", input={"ids": [sc["id"] for sc in scenes]}):
            await self.hass.async_add_executor_job(_write_by_id, self.hass.config.path("scenes.yaml"), scenes)
            await self.hass.services.async_call("scene", "reload", {}, blocking=True)

    # --- actions ------------------------------------------------------------------------------------
    async def turn_off_automation(self, entity_id: str) -> None:
        with self._call("automation.turn_off", input={"entity_id": entity_id}):
            await self.hass.services.async_call("automation", "turn_off", {"entity_id": entity_id}, blocking=True)

    async def select_option(self, entity_id: str, option: str) -> None:
        data = {"entity_id": entity_id, "option": option}
        with self._call("select.select_option", input=data):
            await self.hass.services.async_call("select", "select_option", data, blocking=True)

    async def set_light(self, entity_id: str, on: bool, attributes: Mapping[str, Any]) -> None:
        service = "turn_on" if on else "turn_off"
        data = {"entity_id": entity_id} | dict(attributes)
        with self._call(f"light.{service}", input=data):
            await self.hass.services.async_call("light", service, data, blocking=True)


def _load_list(path: str) -> list[dict]:
    import json
    import os

    from homeassistant.util.yaml import load_yaml

    data = load_yaml(path) if os.path.exists(path) else []
    # plain types (HA's loader returns Node* subclasses that a plain yaml dump refuses)
    return [a for a in json.loads(json.dumps(data or [], default=str)) if isinstance(a, dict)]


def _write_by_id(path: str, configs: list[dict]) -> None:
    import os

    from homeassistant.util.file import write_utf8_file_atomic
    from homeassistant.util.yaml import dump, load_yaml

    current = load_yaml(path) if os.path.exists(path) else []
    current = list(current or [])
    for cfg in configs:
        idx = next((i for i, a in enumerate(current) if isinstance(a, dict) and a.get("id") == cfg["id"]), None)
        if idx is None:
            current.append(cfg)
        else:
            current[idx] = cfg
    write_utf8_file_atomic(path, dump(current))
