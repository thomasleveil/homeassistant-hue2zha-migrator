"""Cache-busting of the panel: it is an entry plus ES modules, a change in ANY of them must change what the browser loads."""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from urllib.parse import urljoin

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.hue2zha import _async_register_panel, _digest
from custom_components.hue2zha.const import STATIC_URL

FRONTEND = Path(__file__).parents[1] / "custom_components" / "hue2zha" / "frontend"
FILES = sorted(p.relative_to(FRONTEND).as_posix() for p in FRONTEND.rglob("*") if p.is_file())
IMPORT = re.compile(r'''(?:import|export)\b[^;"']*?from\s*["'](\./[^"']+)["']''')


def _copy(tmp_path: Path, name: str = "frontend") -> Path:
    target = tmp_path / name
    shutil.copytree(FRONTEND, target)
    return target


async def _register(frontend: Path) -> tuple[str, list]:
    """What the browser is asked to load for this directory: the module URL and the static paths registered."""
    http = SimpleNamespace(async_register_static_paths=AsyncMock())

    async def in_executor(func, *args):
        return func(*args)

    hass = SimpleNamespace(config=SimpleNamespace(components={"frontend"}), http=http, async_add_executor_job=in_executor)
    with patch("homeassistant.components.panel_custom.async_register_panel", AsyncMock()) as register:
        await _async_register_panel(hass, frontend)
    return register.await_args.kwargs["module_url"], http.async_register_static_paths.await_args.args[0]


def test_the_panel_is_split_into_modules() -> None:
    assert "hue2zha-panel.js" in FILES and len(FILES) > 10


def test_digest_is_stable(tmp_path) -> None:
    assert _digest(_copy(tmp_path, "a")) == _digest(_copy(tmp_path, "b")) == _digest(FRONTEND)


@pytest.mark.parametrize("module", FILES)
def test_digest_changes_with_any_file(tmp_path, module) -> None:
    frontend = _copy(tmp_path)
    before = _digest(frontend)
    with (frontend / module).open("a", encoding="utf-8") as f:
        f.write("\n// edited\n")
    assert _digest(frontend) != before


def test_digest_changes_when_a_file_is_added_or_renamed(tmp_path) -> None:
    frontend = _copy(tmp_path)
    before = _digest(frontend)
    (frontend / "i18n" / "de.js").write_text("export default {};\n", encoding="utf-8")
    added = _digest(frontend)
    assert added != before
    (frontend / "i18n" / "de.js").rename(frontend / "i18n" / "nl.js")
    assert _digest(frontend) not in (before, added)


async def test_module_url_changes_with_any_module(tmp_path) -> None:
    frontend = _copy(tmp_path)
    url, [config] = await _register(frontend)
    assert url == f"{config.url_path}/hue2zha-panel.js" and config.url_path.startswith(f"{STATIC_URL}/")
    assert Path(config.path) == frontend
    seen = {url}
    for module in FILES:  # one edit at a time, each on a fresh copy
        edited = _copy(tmp_path, f"edit-{module.replace('/', '-')}")
        with (edited / module).open("a", encoding="utf-8") as f:
            f.write("\n// edited\n")
        changed, _ = await _register(edited)
        assert changed not in seen, f"editing {module} does not change the module URL"
        seen.add(changed)


async def test_every_import_is_served_under_the_versioned_url(hass: HomeAssistant, hass_client, tmp_path) -> None:
    """The entry is loaded at <static>/<digest>/hue2zha-panel.js; its relative imports must resolve under the same directory."""
    hass.config.config_dir = str(tmp_path)
    hass.config.components.add("frontend")
    with patch("homeassistant.components.panel_custom.async_register_panel", AsyncMock()) as register:
        assert await async_setup_component(hass, "hue2zha", {"hue2zha": {}})
    entry = register.await_args.kwargs["module_url"]
    client = await hass_client()
    todo, served = [entry], {}
    while todo:
        url = todo.pop()
        if url in served:
            continue
        resp = await client.get(url)
        assert resp.status == 200, url
        served[url] = await resp.text()
        todo += [urljoin(url, rel) for rel in IMPORT.findall(served[url])]
    base = entry.rsplit("/", 1)[0] + "/"
    assert all(u.startswith(base) for u in served)  # nothing escapes the versioned directory
    assert sorted(u.removeprefix(base) for u in served) == FILES  # and every file of frontend/ is reachable from the entry
