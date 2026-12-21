"""No deprecated Home Assistant API and no blocking call in the event loop: Home Assistant logs both as warnings
(`device_registry.devices` used as a mapping and `DeviceEntry.config_entries` stop working in 2027.9 and 2027.10,
`device_registry.async_get_device` in 2027.8, a blocking `open()` in the loop is detected by the loop)."""

from __future__ import annotations

import asyncio
import logging

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry

from custom_components.hue2zha.adapters.home_assistant import HomeAssistantAdapter
from custom_components.hue2zha.adapters.zha import ZhaAdapter
from custom_components.hue2zha.oplog import async_versions

from .test_ports_contract import MAC, RealWorld

MESSAGES = ("deprecated", "blocking call", "Detected")


def _bad(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records
            if r.levelno >= logging.WARNING and any(m in r.getMessage() for m in MESSAGES)]


async def test_the_zha_adapter_lists_devices_without_the_deprecated_registry_api(hass: HomeAssistant, caplog) -> None:
    world = RealWorld(hass)
    lamp = world.join(MAC)
    world.add_device(hue_id="dev-1")  # the Hue device of the same address is not the ZHA one
    assert ZhaAdapter(hass).device_ids_by_mac() == {MAC: lamp.id}
    assert _bad(caplog) == []


async def test_the_hue_device_is_found_without_async_get_device(hass: HomeAssistant, caplog) -> None:
    world = RealWorld(hass)
    device = world.add_device(hue_id="dev-1", name="Hue lamp")
    assert HomeAssistantAdapter(hass).hue_device("dev-1").id == device.id
    assert HomeAssistantAdapter(hass).hue_device("dev-2") is None
    assert _bad(caplog) == []


async def test_a_hue_device_of_the_second_bridge_is_found(hass: HomeAssistant) -> None:
    world = RealWorld(hass)
    second = MockConfigEntry(domain="hue", title="Hue 2")
    second.add_to_hass(hass)
    from homeassistant.helpers import device_registry as dr

    device = dr.async_get(hass).async_get_or_create(config_entry_id=second.entry_id, identifiers={("hue", "dev-9")})
    assert world.ha.hue_device("dev-9").id == device.id


async def test_the_platform_is_read_outside_the_event_loop(hass: HomeAssistant, monkeypatch, caplog) -> None:
    """platform.platform() opens files (the libc of the interpreter, /etc/os-release): not in the loop."""
    in_loop: list[bool] = []

    def platform_platform() -> str:
        try:
            asyncio.get_running_loop()
            in_loop.append(True)
        except RuntimeError:
            in_loop.append(False)
        return "test-platform"

    monkeypatch.setattr("platform.platform", platform_platform)
    versions = await async_versions(hass)
    assert versions["platform"] == "test-platform"
    assert in_loop == [False]
    assert _bad(caplog) == []
