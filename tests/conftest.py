"""Shared fixtures: a real `hue` config entry backed by a fake bridge, plus ZHA with a mocked radio."""

from __future__ import annotations

import copy
import json
import re
import uuid
from pathlib import Path
from typing import ClassVar
from unittest.mock import patch

import pytest
from aiohue.v2 import HueBridgeV2
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry

from .zha_fixtures import *

FIXTURE = Path(__file__).parent / "fixtures" / "hue_v2_resources.json"
FAKE_API_KEY = "FAKE-HUE-APP-KEY-0123456789abcdef"
FAKE_HOST = "192.0.2.10"  # TEST-NET-1, never routed


@pytest.fixture(autouse=True)
def fast_simulated_join(monkeypatch):
    """Simulated pairing waits a few seconds in the panel; none in tests."""
    monkeypatch.setattr("custom_components.hue2zha.runner.SIM_JOIN_DELAY", 0)


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Let Home Assistant load custom_components/hue2zha."""
    return


@pytest.fixture
def hue_resources() -> list[dict]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


class FakeHueBridgeV2(HueBridgeV2):
    """Real aiohue V2 client whose HTTP layer is replaced by the JSON fixture (GET only)."""

    resources: ClassVar[list[dict]] = []
    resources_by_host: ClassVar[dict[str, list[dict]]] = {}  # other bridges (multi-bridge tests)
    omit_from_full_state: ClassVar[set[str]] = set()
    calls: ClassVar[list[tuple[str, str]]] = []

    async def request(self, method: str, path: str, **kwargs):
        FakeHueBridgeV2.calls.append((method.lower(), path))
        if method.lower() != "get":
            raise AssertionError(f"write attempted on the Hue bridge: {method} {path}")
        data = copy.deepcopy(FakeHueBridgeV2.resources_by_host.get(self._host, FakeHueBridgeV2.resources))
        if path == "clip/v2/resource":
            return [r for r in data if r["type"] not in FakeHueBridgeV2.omit_from_full_state]
        rtype = path.removeprefix("clip/v2/resource/")
        return [r for r in data if r["type"] == rtype]

    async def initialize(self) -> None:
        # Same as aiohue, minus the event stream (no network in tests).
        await self.fetch_full_state()

    async def close(self) -> None:
        return


@pytest.fixture
def fake_bridge(hue_resources):
    FakeHueBridgeV2.resources = hue_resources
    FakeHueBridgeV2.omit_from_full_state = set()
    FakeHueBridgeV2.resources_by_host = {}
    FakeHueBridgeV2.calls = []
    with patch("homeassistant.components.hue.bridge.HueBridgeV2", FakeHueBridgeV2):
        yield FakeHueBridgeV2


@pytest.fixture
async def setup_hue(hass: HomeAssistant, fake_bridge):
    """Set up the real Hue integration against the fake bridge."""

    async def _setup() -> MockConfigEntry:
        entry = MockConfigEntry(
            domain="hue",
            data={"host": FAKE_HOST, "api_key": FAKE_API_KEY, "api_version": 2},
            unique_id="001788fffeaa0000",
            minor_version=2,
        )
        entry.add_to_hass(hass)
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.state is ConfigEntryState.LOADED, (entry.state, entry.reason)
        return entry

    return _setup


def other_bridge(resources: list[dict], n: int) -> list[dict]:
    """Same home behind another bridge: new resource ids, bridge id and (fake) MACs."""
    text = json.dumps(resources)
    text = re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
                  lambda m: str(uuid.uuid5(uuid.NAMESPACE_OID, f"{n}-{m.group(0)}")), text)
    text = text.replace("001788fffeaa0000", f"001788fffeaa000{n}").replace("00:17:88:01:aa:", f"00:17:88:01:a{n}:")
    return json.loads(text)
