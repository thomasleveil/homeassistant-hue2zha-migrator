"""Re-check (network) that every `hue:` icon name used by hue2zha exists in hass-hue-icons.

Downloads dist/hass-hue-icons.js into memory only (CC BY-NC-SA: never saved in this repository).
Usage: uv run python scripts/check_hue_icon_names.py [git ref, default: main]
"""

from __future__ import annotations

import re
import sys
import urllib.request

sys.path.insert(0, "custom_components/hue2zha")
from devices import all_hue_names  # the pure package alone: hue2zha/__init__ needs Home Assistant

ref = sys.argv[1] if len(sys.argv) > 1 else "main"
url = f"https://raw.githubusercontent.com/arallsopp/hass-hue-icons/{ref}/dist/hass-hue-icons.js"
js = urllib.request.urlopen(url, timeout=30).read().decode()
available = set(re.findall(r'^\s*"([a-z0-9-]+)"\s*:\s*\{', js, re.MULTILINE))
missing = sorted(all_hue_names() - available)
print(f"{len(available)} icons in hass-hue-icons@{ref}; used: {len(all_hue_names())}; missing: {missing or 'none'}")
sys.exit(1 if missing else 0)
