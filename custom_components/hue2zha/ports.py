"""The three systems a real migration talks to, as ports.

- A port (this module) says what the migration needs from one system, in the migration's words: "is this
  device still on the bridge", "open the pairing", "rename this entity". No Home Assistant import, no API
  detail, no logic: a Protocol per system, plus the read-only shapes of what they return.
- An adapter (`adapters/`) is the only place that calls the system's real API (aiohue, the ZHA gateway and
  actions, the Home Assistant registries, states, YAML files and reloads) and logs each call to the oplog.
  It decides nothing.
- The backend (`backend.HABackend`) is the orchestration over the three ports: what to read, what to
  change and in which order, what to report. It never touches an API.

`tests/fakes.py` holds one in-memory fake per port; `tests/test_ports_contract.py` runs the same
assertions against each fake and its real adapter, so the two cannot drift apart unnoticed.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Protocol


class Device(Protocol):
    """A device as Home Assistant knows it (a device registry entry)."""

    @property
    def id(self) -> str: ...
    @property
    def name(self) -> str | None: ...
    @property
    def name_by_user(self) -> str | None: ...
    @property
    def area_id(self) -> str | None: ...
    @property
    def manufacturer(self) -> str | None: ...
    @property
    def model(self) -> str | None: ...


class Entity(Protocol):
    """An entity as Home Assistant knows it (an entity registry entry)."""

    @property
    def entity_id(self) -> str: ...
    @property
    def domain(self) -> str: ...
    @property
    def unique_id(self) -> str: ...
    @property
    def translation_key(self) -> str | None: ...
    @property
    def device_class(self) -> str | None: ...
    @property
    def original_device_class(self) -> str | None: ...
    @property
    def entity_category(self) -> Any: ...  # None for a primary entity; "config" / "diagnostic" otherwise


class EntityState(Protocol):
    """The current state of an entity."""

    @property
    def state(self) -> str: ...
    @property
    def attributes(self) -> Mapping[str, Any]: ...


class HueGateway(Protocol):
    """What the migration needs from a Hue bridge (CLIP v2). `bridge` is the Hue config entry id."""

    async def has_device(self, bridge: str, hue_device_id: str) -> bool:
        """The device is still declared on the bridge."""

    async def is_reachable(self, bridge: str, hue_device_id: str) -> bool:
        """The bridge talks to the device right now; a device with no connectivity resource counts as
        reachable (nothing says it is not)."""

    async def delete_device(self, bridge: str, hue_device_id: str) -> None:
        """Remove the device from the bridge. Irreversible: the device resets and can join ZHA."""


class ZhaGateway(Protocol):
    """What the migration needs from ZHA. A device is addressed by its IEEE address (`mac`)."""

    async def open_pairing(self, duration: int, *, device: str | None) -> None:
        """Let new devices join for `duration` seconds (`device`: the plan item, for the log only)."""

    def device(self, mac: str) -> Device | None:
        """The Home Assistant device ZHA created for this address, if any."""

    def device_ids_by_mac(self) -> dict[str, str]:
        """Every ZHA device: lower-case address -> Home Assistant device id."""

    def network_channel(self) -> int | None:
        """The Zigbee channel the ZHA network runs on; None when it cannot be read (ZHA not running)."""

    async def wait_ready(self, mac: str, timeout: float) -> bool:
        """Wait until the device is in ZHA with at least one entity (its interview is done)."""

    def cluster_endpoint(self, mac: str, cluster_id: int) -> int:
        """The endpoint serving this input cluster (the Hue light endpoint when it cannot be told)."""

    async def write_attribute(self, mac: str, endpoint: int, cluster_id: int, attribute: int, value: Any, *,
                              device: str | None) -> None:
        """Write a ZCL attribute on the device (`device`: the plan item, for the log only)."""

    async def read_attribute(self, mac: str, endpoint: int, cluster_id: int, attribute: int) -> Any:
        """Read a ZCL attribute from the device, bypassing the cache; None when it cannot be read."""


class HomeAssistantGateway(Protocol):
    """What the migration needs from Home Assistant itself: registries, states, YAML config, reloads."""

    # registries
    def hue_device(self, hue_device_id: str) -> Device | None:
        """The Home Assistant device of a Hue v2 device id (Hue integration identifiers)."""

    def device_entities(self, device_id: str) -> list[Entity]:
        """Every entity of the device, disabled ones included, in registry order."""

    def entity(self, entity_id: str) -> Entity | None:
        """The registry entry holding this entity id (None: the id is free)."""

    def entity_id_for(self, domain: str, platform: str, unique_id: str) -> str | None:
        """The current entity id of the entity a platform registered under this unique id."""

    def automation_entities(self) -> dict[str, str]:
        """Every automation loaded from automations.yaml: its config id -> its entity id."""

    def area_name(self, area_id: str) -> str | None:
        """The name of an area (None: no such area)."""

    def area_id_by_name(self, name: str) -> str | None:
        """The id of the area with this name (None: no such area)."""

    def update_device(self, device_id: str, **changes: Any) -> None:
        """Change the device's user name (`name_by_user`) and/or area (`area_id`)."""

    def rename_entity(self, entity_id: str, new_entity_id: str) -> None:
        """Give an entity a new entity id."""

    # states
    def state(self, entity_id: str) -> EntityState | None:
        """The current state of an entity (None: no state)."""

    def entity_ids_with_state(self, domains: Iterable[str]) -> set[str]:
        """Every entity id of these domains that has a state."""

    # YAML configuration, as the Home Assistant editors write it
    async def automations(self) -> list[dict]:
        """automations.yaml as plain dicts ([] when the file does not exist)."""

    async def scenes(self) -> list[dict]:
        """scenes.yaml as plain dicts ([] when the file does not exist)."""

    async def save_automations(self, configs: list[dict]) -> None:
        """Write these automations into automations.yaml (replacing the same ids), then reload them."""

    async def save_scenes(self, scenes: list[dict]) -> None:
        """Write these scenes into scenes.yaml (replacing the same ids), then reload them."""

    # actions
    async def turn_off_automation(self, entity_id: str) -> None:
        """Disable an automation (it stays in automations.yaml)."""

    async def select_option(self, entity_id: str, option: str) -> None:
        """Choose an option of a select entity."""

    async def set_light(self, entity_id: str, on: bool, attributes: Mapping[str, Any]) -> None:
        """Turn a light on with these attributes (brightness, colour), or off."""
