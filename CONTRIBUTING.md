# Contributing to hue2zha

This file is enough to set up, run the tests and add a device family, a Hue behavior, a panel
language or a change to an adapter. What the tool does is in [README.md](README.md); how it is
built is in [docs/design.md](docs/design.md) (architecture section first).

## Set up and run the tests

Prerequisite: [uv](https://docs.astral.sh/uv/). No hardware, no network, no Hue bridge.

```
uv python install 3.14
uv sync --group dev
make test        # uv run --group dev pytest -q
make lint        # uv run --group dev ruff check .  (line length 110)
```

CI runs `ruff check .` and `pytest -q` (`.github/workflows/tests.yml`). `tests/test_panel_js.py` runs the panel in
headless Chrome and is skipped when none is found (`CHROME=/path/to/chrome` forces one).

## Rules of the repository

- **Red test first, then the fix.** Write the test, run it, see it fail for the right reason, commit it
  as `Red tests: <what must hold>`, then fix in the next commit. `git log --oneline | grep "Red tests"`
  shows the pattern; it applies to bug fixes and to changes of behavior alike.
- **Nothing is validated on real hardware unless it says so.** Real mode has only run against mocks and
  fakes. Write "validated on <model>, <date>" only if you did it, and put what is not validated in
  `docs/design.md`, section "Not validated on hardware". Do not word a guess as a fact.
- **No real home data.** `dumps/` (your own bridge dump) is ignored by git: never read it into a test,
  a fixture or a doc. Test MACs are fake (`00:17:88:01:aa:00:00:xx`, see `tests/hue_factory.py`).
  `scripts/check_no_real_macs.py` refuses a commit containing an address found in `dumps/`; wire it once:
  `printf '#!/bin/sh\nexec python3 scripts/check_no_real_macs.py\n' > .git/hooks/pre-commit && chmod +x .git/hooks/pre-commit`
- **Golden files pin behavior.** `tests/golden/devices.json` (what the code answers for a wide matrix of
  devices) and `tests/golden/behaviors.json` (the automations generated for every test home) are compared
  byte for byte by `tests/test_devices_golden.py` and `tests/test_behaviors_golden.py`. A failure means
  the output of the tool changed. Read the diff of the failure first: if you did not mean to change it,
  your change has a side effect, fix the code. Regenerate only when the change is intended, and read the
  diff of the golden file before committing it (it must contain only what you meant to change):
  ```
  uv run python -m tests.test_devices_golden
  uv run python -m tests.test_behaviors_golden
  ```
  Never regenerate to turn a red test green.
- Python 3.14, ruff clean. Code, comments, docs and commit messages are in English.

## Where things live

`devices/` (one module per device family) and `behaviors/` (one module per Hue behavior script) hold
what the tool knows about Hue and import no Home Assistant. `plan.py` and `runner.py` are pure.
`backend.py` orchestrates three ports (`ports.py`: Hue bridge, ZHA, Home Assistant) implemented by
`adapters/` and faked by `tests/fakes.py`. `frontend/` is the panel. `domain.py` holds
the TypedDicts of the plan, its items and the run, and the state sets: read it to know which keys exist. The map is in `docs/design.md`.

## Add a device family

A family is one module declaring a `PROFILE`: which devices it claims and what the tool does with them.

1. Get the facts of the device from a bridge dump or backup: `product_data.model_id`,
   `product_archetype`, whether it has `button` / `motion` / `light` services. Keep the dump out of the
   repository.
2. Copy the closest module of `custom_components/hue2zha/devices/` (e.g. `smart_button.py`) to
   `devices/<family>.py` and edit the `PROFILE`:
   ```python
   PROFILE = Profile(
       name="foot_switch",                       # unique
       kind="remote",                            # green_power | motion | light | remote | router | other
       category="foot_switch",                   # the plan category
       models=frozenset({"FSW001"}),             # exact model ids, upper case (strongest claim)
       prefixes=("FSW",),                        # then model prefixes, then `archetypes`
       pairing=Pairing("reset_button_battery"),  # how a Hue device is paired; foreign_pairing: other brands
       icons=Icons(hue="button", mdi="mdi:shoe-print", models={"FSW001": "button"}),
       remote=Remote(buttons={1: "turn_on", 2: "turn_off"}),  # Hue control_id -> ZHA trigger subtype
   )
   ```
   `kind` is read from the bridge (`device_kind`: role and services), you do not choose it freely. A
   profile with no `models`, `prefixes` or `archetypes` is the fallback of its kind: there is exactly one
   per kind, do not add one. `Remote.to_check` lists models whose ZHA triggers are not validated yet.
   A Green Power switch ZHA takes through a zha-quirks quirk declares `green_power=GreenPowerSwitch(...)`
   (source id range of the quirk, channels, button -> event entity suffix; see `hue_tap.py`); the fallback
   `green_power.py` keeps every other Green Power switch out of the migration.
3. Register it in `devices/__init__.py`: import the module and add it to `FAMILIES`.
4. Add it to the two tables of `tests/test_devices.py` that spell the families out: `test_needs_gesture`
   (every family) and, for a remote, `ZHA_SUBTYPES` (its models).
   `test_double_press_and_trigger_check_follow_the_rules` expects a double press for the Philips remotes
   (RWL, ROM, RDM: zha-quirks computes it for all of them) and an Off toggle for the RWL only, so a remote
   of another make with `double_press=True` needs that test updated too.
5. Check the `hue:` icon names exist in hass-hue-icons: `uv run python scripts/check_hue_icon_names.py`
   (network, downloads in memory only).

Done when `uv run pytest tests/test_devices.py tests/test_devices_golden.py tests/test_icons.py tests/test_plan.py`
passes. `test_devices.py` refuses a model or prefix claimed twice and a category whose families disagree
on pairing or icon; it also checks that every module of `devices/` is in `FAMILIES`. If the golden file
fails, an existing device changed: see the rules above. `tests/test_contributor_path.py` follows this
recipe with a made-up family.

## Add a Hue behavior

A behavior is one Hue behavior script (the `script_id` of a `behavior_instance`), converted into one
Home Assistant automation.

1. Find the script id and the configuration in a bridge backup (`behavior_instance`). Build the same
   configuration in a test with `HueHome.raw_behavior(name, script_id, configuration)`
   (`tests/hue_factory.py`).
2. Write `custom_components/hue2zha/behaviors/<name>.py`: a `SCRIPT` id, a
   `convert(home, behavior) -> proposal | None` and `CONVERTER = Converter(SCRIPT, "<name>", convert)`.
   Build the proposal with a `Draft` (`d.proposal(...)`); `None` means "nothing to generate". The full
   example is in the docstring of `behaviors/__init__.py`; `wake_up.py` is the shortest real one. A
   script that cannot be converted is declared `UNSUPPORTED = Unsupported(SCRIPT, "<reason code>")`
   instead (see `leaving_home.py`), and the reason code is translated in `frontend/i18n/`.
3. Import the module in `behaviors/__init__.py` and add its `CONVERTER` (or `UNSUPPORTED`) to the list.
   The list order is the dispatch order, a new converter goes last. Add the script id to
   `test_registry_keyed_by_script_id_in_dispatch_order` in `tests/test_behaviors.py`.
4. Test it in the Home Assistant engine, not on substrings of the YAML: `rules.generate(...)`, load
   `proposal["config"]` with `async_setup_component(hass, "automation", ...)`, register fake `light` /
   `scene` services, move the clock (`freezer`, `async_fire_time_changed`) and assert on the lights.
   `tests/test_motion_live.py` is the model.
5. Add a home with your behavior to `tests/test_behaviors_golden.py` (a function returning the resources
   and the contexts, listed in `HOMES`), regenerate `tests/golden/behaviors.json` and check in its diff
   that no other behavior moved.
6. Document what is covered, approximated or impossible in the table of `docs/design.md` ("Hue setting →
   HA/ZHA equivalent").

Done when `uv run pytest tests/test_behaviors.py tests/test_behaviors_golden.py tests/test_rules.py`
and your live test pass. `tests/test_contributor_path.py` follows steps 2, 3 and 4 with a made-up script.

## Add a panel language

The panel is native ES modules, no build step (`frontend/`).

1. Copy `custom_components/hue2zha/frontend/i18n/en.js` to `i18n/<code>.js` (`de.js`) and translate the
   strings. Keep the keys, and the placeholders of the functions.
2. Register it in `i18n/index.js`: `import de from "./de.js";` and add `de` to `I18N`. The panel picks the
   language whose code the Home Assistant language starts with, English otherwise.
3. Compare the top-level keys with English, nothing tells you a key is missing otherwise:
   ```
   cd custom_components/hue2zha/frontend/i18n
   diff <(grep -oE '^  [a-z_0-9]+:' en.js | sort) <(grep -oE '^  [a-z_0-9]+:' de.js | sort)
   ```
4. The strings are not the only text: error codes and note codes the backend sends are translated in the
   same file (`errors`, `err_help`, `notes`, `behavior_reasons`). Their keys are the codes found in the code.

Done when the diff above is empty and `uv run pytest tests/test_panel_js.py tests/test_panel_cache_busting.py`
pass: `index.js` imports every language, so a syntax error in yours stops the whole panel, which the
headless test catches. The versioned URL of the panel covers the whole `frontend/` folder, a new file
reaches browsers by itself. The test only mounts English and French: to see yours, set it as the Home
Assistant language, or add a `mount({ lang: "<code>" })` check to `tests/frontend/harness.html`.

## Change an adapter or a fake

The migration talks to three systems through three Protocols in `ports.py`: `HueGateway`, `ZhaGateway`,
`HomeAssistantGateway`. The real implementation is in `adapters/` (the only code that calls aiohue, ZHA and
Home Assistant, and logs each call to the oplog; it decides nothing). The in-memory fakes are in
`tests/fakes.py` (`FakeHue`, `FakeZha`, `FakeHomeAssistant`). `tests/test_ports_contract.py` runs every
assertion twice, on the fake and on the real adapter in a test Home Assistant (`world[fake]`,
`world[real]`): that is what stops the two from drifting.

1. Write the assertion first in `tests/test_ports_contract.py`, using only what both worlds offer
   (`add_area`, `add_device`, `add_entity`, `join`, `set_state`, `put_file`, `hue_device`, `calls`). If
   you need a new arrange helper, add it to `FakeWorld` and `RealWorld` both.
2. If the port changes, edit the Protocol and its docstring in `ports.py` (the docstring is the contract).
3. Make the real adapter pass (`adapters/hue.py`, `zha.py`, `home_assistant.py`), keeping the `logged_call`
   around each real call.
4. Make the fake pass (`tests/fakes.py`).
5. Orchestration logic (what to read, what to change, in which order) goes in `backend.py`, never in an
   adapter; test it on the fakes with `HABackend.from_ports(hue=..., zha=..., ha=..., backup=None)`
   (`tests/test_ha_backend.py`).

Done when `uv run pytest tests/test_ports_contract.py tests/test_ha_backend.py tests/test_panel_api.py`
passes with both `[fake]` and `[real]` variants of the contract. What the fakes do not simulate
(automations loaded at reload, Zigbee timing) is listed at the top of `tests/fakes.py`; an adapter
behavior you cannot assert on both is not covered by the contract.

## Before you open a pull request

- `make lint` and `make test` pass.
- Each bug fix has its `Red tests:` commit before the fix.
- No golden file regenerated without a read diff; no file from `dumps/`; no real MAC address.
- Anything not validated on hardware is said so, in the code comment and in `docs/design.md`
  "Not validated on hardware".
- `README.md` and `docs/design.md` say what the code now does.
