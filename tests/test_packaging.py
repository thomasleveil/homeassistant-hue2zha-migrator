"""The repository installs from Home Assistant's Marketplace (2026.11; HACS before it) as a custom repository.

The Marketplace asks for a public GitHub repository with a `hacs.json` at its root and one integration under
`custom_components/` (Home Assistant documentation, integration "marketplace", "Custom repositories"). The
README's buttons are My Home Assistant links: they must open this repository and this integration.
"""

from __future__ import annotations

import json
from pathlib import Path

from homeassistant.components.marketplace.utils.validate import (
    INTEGRATION_MANIFEST_VALUES,
    REPOSITORY_MANIFEST_VALUES,
)

ROOT = Path(__file__).parents[1]
MANIFEST = json.loads((ROOT / "custom_components" / "hue2zha" / "manifest.json").read_text(encoding="utf-8"))


def test_hacs_json_is_what_the_marketplace_reads() -> None:
    hacs = json.loads((ROOT / "hacs.json").read_text(encoding="utf-8"))
    assert hacs["name"] == MANIFEST["name"]
    for key, value in hacs.items():  # the Marketplace's own schemas: a value of another type is left out
        assert REPOSITORY_MANIFEST_VALUES[key](value) == value


def test_one_integration_with_the_manifest_keys_a_custom_repository_needs() -> None:
    integrations = [p.name for p in (ROOT / "custom_components").iterdir() if (p / "manifest.json").exists()]
    assert integrations == [MANIFEST["domain"]]
    assert {"domain", "documentation", "issue_tracker", "codeowners", "name", "version"} <= set(MANIFEST)
    for key, schema in INTEGRATION_MANIFEST_VALUES.items():
        assert schema(MANIFEST[key]) == MANIFEST[key]
    assert MANIFEST["issue_tracker"] == MANIFEST["documentation"] + "/issues"


def test_the_readme_buttons_open_this_repository_and_this_integration() -> None:
    owner, repository = MANIFEST["documentation"].removeprefix("https://github.com/").split("/")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert ("https://my.home-assistant.io/redirect/marketplace_repository/"
            f"?owner={owner}&repository={repository}&category=integration") in readme
    assert f"https://my.home-assistant.io/redirect/config_flow_start/?domain={MANIFEST['domain']}" in readme
    assert f"`{owner}/{repository}`" in readme  # what "Add from link" takes
