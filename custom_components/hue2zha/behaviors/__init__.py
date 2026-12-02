"""Hue behaviors -> Home Assistant automations, one module per Hue behavior script (pure: no Home Assistant
import, only python-slugify and yaml besides the standard library).

- `home.py`: the Hue resources and the migration context, read only (`Home`).
- `draft.py`: the toolkit every converter uses (`Draft`): scenes, event steps, helpers, the proposal.
- `syntax.py`: what Home Assistant reads (entity id slugs, Jinja templates of the clock and helpers, lux).
- `registry.py`: converters keyed by script id; unsupported scripts with their reason.
- `button.py`, `motion.py`, `wake_up.py`: the converters; `leaving_home.py`: declared unsupported.

Adding a Hue behavior
---------------------
1. Write `behaviors/<name>.py`::

       from .draft import Draft
       from .home import Home
       from .registry import Converter

       SCRIPT = "<the behavior_script id, from a bridge backup>"

       def convert(home: Home, b: dict) -> dict | None:
           d = Draft(home)                  # one per behavior: its scenes and helpers
           lights = home.where_lights((b.get("configuration") or {}).get("where"))
           ...                              # triggers + branches, with d.event_steps, d.scene_for, d.helper
           return d.proposal(b, source, involved, triggers, branches, notes, src_migrated, mode="single")

       CONVERTER = Converter(SCRIPT, "<name>", convert)

   Return None when the behavior involves no migrated device. Pass `recognizes=` only when the behavior must
   be recognized by the shape of its configuration rather than by its script id. A script that cannot be
   converted declares `UNSUPPORTED = Unsupported(SCRIPT, "<reason>")` instead.
2. Import the module below and add its CONVERTER (or UNSUPPORTED) to the list. The list order is the dispatch
   order: the first converter that handles a behavior gets it.
3. Test it by running the generated automation in Home Assistant, not by matching substrings of its YAML:
   build the home with tests/hue_factory.py (`HueHome.raw_behavior(name, SCRIPT, configuration)` takes the
   configuration as found in a bridge backup), call `rules.generate`, load `proposal["config"]` with
   `async_setup_component(hass, "automation", ...)` after registering fake `light` / `scene` services, then
   move the clock (`freezer`, `async_fire_time_changed`) and assert on the light states. See
   tests/test_motion_live.py and tests/test_review_conversion.py. Then add the home to
   tests/test_behaviors_golden.py, regenerate tests/golden/behaviors.json
   (`uv run python -m tests.test_behaviors_golden`) and check in its diff that no other behavior moved.
"""

from __future__ import annotations

from . import button, leaving_home, motion, wake_up
from .home import Home
from .registry import Converter, Registry, Unsupported

REGISTRY = Registry(
    converters=[button.CONVERTER, motion.CONVERTER, wake_up.CONVERTER],  # dispatch order
    unsupported=[leaving_home.UNSUPPORTED],
)
converter_for = REGISTRY.converter_for
unsupported_reason = REGISTRY.unsupported_reason

__all__ = ["REGISTRY", "Converter", "Home", "Registry", "Unsupported", "converter_for", "unsupported_reason"]
