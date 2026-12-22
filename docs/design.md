# hue2zha — design of the migration tool

Goal: a generic tool, usable on any Hue + ZHA installation, that backs up the Hue configuration,
proposes an explained migration plan, lets the user edit it, then runs it (automatic or step by
step) with progress tracking.
No assumption about the devices of a given home: everything comes from the CLIP v2 dump of each
bridge and from the HA registries.

## Architecture

```
browser ── "Hue → ZHA" panel (panel_custom, native ES modules, no build)
              │  HA WebSocket (hue2zha/* commands, progress subscription)
              │  authenticated HTTP (backup download)
HA core ──── custom_components/hue2zha
               │
               │  what the tool knows
               ├─ devices/      pure: one module per Hue device family (a PROFILE), and the registry
               │                that answers every lookup on a device (category, pairing, icons,
               │                sensitivity scale, ZHA triggers of a remote)
               ├─ behaviors/    pure: one module per Hue behavior script (button, motion, wake-up;
               │                leaving home is declared unsupported), a registry keyed by script id,
               │                shared tools (draft.py, home.py, syntax.py)
               ├─ rules.py      pure: public facade of behaviors/ (generate, hue_leftovers, owned_by...)
               ├─ normalize.py  pure: CLIP v2 dump → normalized view
               ├─ settings.py   pure: Hue settings of a device → ZHA equivalents
               ├─ icons.py      pure: icon of a plan item (reads devices/)
               ├─ audit.py      pure: backup vs current Home Assistant
               ├─ issues.py     pure: what a migrated device still needs from the user
               │
               │  the migration
               ├─ plan.py       pure: plan generation, reordering, per-device state machine (reads devices/)
               ├─ runner.py     pure (asyncio): automatic / step by step execution, pause/resume
               ├─ backend.py    effects: dry-run (default) or real, orchestration over the three ports
               ├─ ports.py      the three systems as Protocols: Hue bridge, ZHA, Home Assistant
               ├─ adapters/     the only code that calls aiohue, ZHA and the HA APIs (one per port)
               ├─ domain.py     pure: TypedDicts of the plan, its items and the run, and the state sets
               │                (the stored and transmitted shape stays plain JSON dicts)
               │
               │  Home Assistant side
               ├─ manager.py    glue: storage, backups, subscribers
               ├─ ha.py         read-only access to the bridges and the registries
               ├─ backup.py     full backup (bridges + linked HA config)
               ├─ websocket.py  API of the panel
               ├─ diagnostics.py, oplog.py   diagnostic report, operation log
               ├─ frontend/     the panel: hue2zha-panel.js (entry point) + one module per part of the
               │                page, strings per language in i18n/
               └─ __init__.py   setup, hue2zha.dump action, panel, .storage storage
```

Who depends on whom (main imports of the integration, one line per module):

```
__init__    → manager, websocket, backup, diagnostics, ha, normalize, oplog
websocket   → plan (PlanError), errors            reaches the manager through hass.data
manager     → runner, plan, backend, backup, audit, rules, ha, normalize, oplog, errors
runner      → plan, issues, settings, oplog, errors   (the backend is injected, never imported)
backend     → ports, adapters, rules, audit, plan, runner, settings, backup, normalize, oplog
adapters    → oplog only                          they satisfy the ports without importing them
plan        → devices, icons, domain
icons       → devices
settings    → devices
issues      → settings
audit       → rules
rules       → behaviors, devices
behaviors   → devices (button.py only: the remote triggers)
devices     → nothing
```

- `devices/` and `behaviors/` import no Home Assistant (a test checks it for `devices/`, so that
  `scripts/check_hue_icon_names.py` can import it alone). Neither imports a module of the other
  parts of the integration, except `behaviors/button.py` which reads the remote triggers from
  `devices/`.
- `runner.py` does not import `backend.py`: the backend is injected, which is what makes the
  execution testable without Home Assistant.
- `backend.py` never calls an API: it talks to the ports; the adapters call the real systems and
  log each call to the oplog. `tests/fakes.py` gives one in-memory fake per port and
  `HABackend.from_ports(...)` runs the real orchestration on them; `tests/test_ports_contract.py`
  holds each fake and its adapter to the same assertions.

Choice: **custom integration + `panel_custom` panel + WebSocket API**.
- An integration runs in the core: it reuses the already authenticated Hue connection
  (`entry.runtime_data.api`, an `aiohue.v2.HueBridgeV2`: no new key, no bridge button press) and sees
  the registries and ZHA. An app (add-on) could not: it is a separate container, it sees neither the
  config entries nor the Python objects of the core, and would have to create its own Hue key and go
  through the WebSocket API.
- A config flow + options is not enough: no reorderable list, no live tracking. The config flow
  only serves to install the integration from the UI (single instance); `hue2zha:` in YAML is
  still accepted.
- The panel is a JavaScript web component with no dependency and no build step: it uses
  `hass.connection` (sendMessagePromise / subscribeMessage) and `hass.fetchWithAuth`. Its page is
  split into native ES modules (one per part of the page, composed as mixins by
  `hue2zha-panel.js`), loaded from one versioned directory: the digest of the whole `frontend/`
  folder (`__init__._digest`) is part of the URL, so a change in any file reaches a browser that
  has the old version. Reserved to administrators (`require_admin`), like every WebSocket command.
- The logic (plan, states, execution) is pure and tested without HA; the effects are isolated in
  an injected backend, itself split into ports and adapters.

## Persisted data

`.storage/hue2zha` (helpers.storage.Store), rewritten after each transition:

```
plan: {version, created_at, backup_id, order: [item_id], acks: {low_battery},
       room_order: [...], warnings: [...], items: {item_id: item}}
run:  {status: idle|running|paused|waiting_user|done|failed, mode: auto|step,
       dry_run: bool, current: item_id|null, log: [...]}
```

Item (a device of a bridge, `item_id = <hue entry_id>:<hue device id>`): bridge, MAC, name, model,
room, role (router / end_device / green_power), category (light, plug, motion_sensor, dimmer,
button, switch, hue_tap, green_power...), battery, HA view (device, name, area, entity_ids, automations/scripts that
use them), `excluded` and `keep_last` flags, warnings, pairing method, explained steps (codes +
parameters, translated by the panel in en/fr), state and history. The MAC of a Green Power device is its
source id, which is also its ZHA address.

### State machine per device

```
pending → backup_done → removing_from_hue → waiting_pairing → joined_zha → configured → restored
   │            │                                  │              │
   └──────── skipped ◄─────────────────────────────┘              │
 any non-terminal state ─────────► failed ──(retry)──► pending
 skipped ──(include again)──► pending
```

Each transition is checked (`TRANSITIONS` table), timestamped and replayable:
- `backup_done`: the backup referenced by the plan exists and contains the device.
- `removing_from_hue`: if the device is no longer on the bridge, the removal is not done again.
  Before the DELETE, in this order: (1) a Hue lamp or plug that the bridge cannot reach
  (`zigbee_connectivity` ≠ `connected`) is **not** deleted (`hue_unreachable`): the bridge resets
  it by talking to it, unreachable it would stay bound to the Hue network; devices to reset by
  hand (remotes, sensors) are not concerned; (2) ZHA pairing is opened (`zha.permit`): if it
  fails, nothing is deleted. The deleted device (or found absent) carries `removed_from_hue`.
- `waiting_pairing` → `joined_zha`: the presence of the IEEE (= Hue MAC) in ZHA is observed; if it is
  already there, we move on without doing anything.
- `configured`: name, area, entity_ids applied (secondary entities renamed after the device), then
  Hue settings written (with read-back).
- `restored`: automations created or postponed, verification done.
When HA restarts, a run in progress goes back to "waiting for your click" (`paused_reason:
restart`): never an automatic resume without the user. The batch in progress is abandoned whatever
the status where it had stopped (waiting, timeout, failure): the next deletion is confirmed again.

"Skipping" a device already deleted from the bridge and not yet seen in ZHA would leave it in
neither network: `run/skip` then requires `confirm_deleted: true` (otherwise `confirm_skip_deleted`),
and the device is marked `orphan`. Including it again (alone or its room) puts it back in the queue:
it is paired again without a new deletion. "Retry" after the pairing does not reopen the network and
does not put the lamp state read before the DELETE back a second time.

At the end of a device, what the resume left to do is computed (`issues.collect`) and stored in
`item.issues`, then in the batch summary (`last_batch.issues`): `entity_ids_manual`,
`entity_id_conflicts`, `name_not_applied`, `area_not_applied`, `light_state_not_restored`,
`settings_failed` (writing a setting failed: the device stays migrated), `settings_mismatch` (value
read back different from the value written), `rules_not_loaded` (automation written then refused
by Home Assistant at reload).

## Default plan (editable)

Strategy ([HA community guide](https://community.home-assistant.io/t/migrating-from-a-philips-hue-bridge-to-the-zha-zigbee-home-automation-integration/620862)):
1. rooms starting from the one of the ZHA coordinator (HA area of the coordinator if known), then
   the rooms with the most routers;
2. in each room: mains-powered routers first, then battery devices of the same room (so as not to
   leave orphan sensors at the end);
3. devices without a room next; "keep last" pushes a device after all the others (router lamps to
   keep on the Hue side for the remaining mesh).

Excluded by default, with the reason shown: devices already in ZHA (`already_in_zha`), Green Power
switches, bridge and non-Zigbee devices (absent from the plan). Green Power, by family (`devices/`):

- Hue Tap (`hue_tap.py`, category `hue_tap`): `hue_tap_opt_in`, the user includes it from its own row
  (room "select all" and "only this room" leave it out, and excluding it again gives back the same
  reason). Pairing `green_power_channel` (a gesture: hold the button of the ZHA channel 10 s). A Tap whose
  source id is outside the range of the zha-quirks Hue Tap quirk (0x00400000-0x004FFFFF) is
  `hue_tap_unrecognized` and cannot be included: ZHA would give it no button entity, and a source id read
  in the wrong byte order lands there too.
- Other Green Power switches (`green_power.py`): `green_power_not_handled`, cannot be included.
- `green_power_unsupported`: the reason of plans stored by 0.9.2 and earlier, still locked out.

The ZHA address of a Tap is its source id as the bridge writes it: zigpy registers a SrcID Green Power
device under `synthetic_ieee(src_id)` (zigpy/zgp/util.py), printed `00:00:00:00:` + the SrcID, most
significant byte first (`devices/profile.py`, `green_power_ieee`). Before deleting a Tap from the bridge,
the run reads the ZHA channel (`ZhaGateway.network_channel`, from the gateway proxy) and refuses
(`zgp_channel_wrong`, `zgp_channel_unknown`) when it is not 11, 15, 20 or 25 or cannot be read; nothing
relies on the deletion resetting the Tap (it does not).

Warnings: low battery (level < 5 %, one threshold for every device type; the Hue state
`low`/`critical` only counts when the level is unknown) — confirmation required before starting;
`connectivity_issue` (any Hue status other than `connected`: `connectivity_issue`, `disconnected`,
`unidirectional_incoming`); device absent from the Hue HA registry (nothing to carry over on the HA
side).

The user can move a device up/down, exclude/include it, mark it "keep last". The order can only be
changed for devices that have not started yet.

## Explanation per device

For each device, the panel lists what will be done:
1. check that it is in the backup;
2. delete it from the bridge `<bridge name>`;
3. open ZHA pairing and put it in pairing mode according to its category:
   - Hue lamps / plugs: deleting from the bridge resets them and they look for a network (community
     hypothesis); otherwise reset with a Hue dimmer (On + Off 10 s against the bulb) or the
     manufacturer method;
   - Hue motion sensor: reset button on the back, 10 s;
   - Hue dimmer / button: reset button (battery compartment), 10 s;
   - other brands: manufacturer method;
4. wait for the MAC to arrive in ZHA;
5. carry over name, area, entity_ids (rule: by domain, if the old and the new device have exactly
   one entity of that domain; otherwise by hand);
6. to recreate: button actions (Hue behavior detailed button by button), motion sensor rules, scenes
   containing its lamps (generated as proposals by the `rules` step, see below), HA
   automations/scripts that used its entities (by hand).

## Execution

Two loops. **Outer**: one device at a time, on the "Migrate this device" click (status `ready`).
**Inner**: the steps `check_backup`, `remove_from_hue`, `permit_join`, `wait_join`, `restore`,
`settings`, `rules`, `verify` chain without a click (`running`). The state of each step (`todo` /
`active` / `done` / `failed` / `timeout` / `skipped`) and the human point it requires are computed by
`runner.progress()` and sent to the panel in the state.

- `wait_join`: detection by events (`EVENT_DEVICE_REGISTRY_UPDATED`, `EVENT_ENTITY_REGISTRY_UPDATED`):
  a ZHA device carrying the MAC + at least one entity, then 3 s (`SETTLE`) to let ZHA create the
  others. Timeout 250 s (`JOIN_TIMEOUT`, never longer than the 254 s ZHA pairing window,
  `PERMIT_DURATION`) → status `timeout` (logged as a *warning*, not an error); "Retry pairing"
  reopens pairing without deleting again; this button (and "Retry" for a failed step) is also on the
  step row, with the gesture of the model.
- `restore` (t480u): the lamp state (on/off, brightness, color: `color_temp_kelvin` or `xy_color`) is
  read from the Hue entity just before the deletion (`light_state`, kept in `item.pre_state`, never
  read again at resume) then put back on the ZHA lamp after pairing (`restore_light`): a lamp that
  was off before the migration does not stay on afterwards. Failure or unknown state → noted in
  `item.light_restore`, the device never fails because of it.
- `rules`: proposals generated from the Hue behaviors. Outside "step by step" (t478u), no review:
  safe default choices (`safe_modes`) — `missing` → created; `identical`, or made by hand on the remote
  with no difference → adopted; `conflict` with a difference, `different` (modified in HA), missing
  helper entries → mode `keep`: nothing written, nothing disabled, reported in `run.last_batch`
  (end-of-batch summary). The helper entries of the batch (`batch/helpers`, names taken from Hue
  only) are created by the panel at the click of the batch. In "step by step": status `review` until
  "Create" or "Later". An automation is proposed only once, at its source device, or at the last of
  its devices to migrate.
- Failure: `failed_step` remembered; "Retry" resumes at that step.
- Progress: bus event `hue2zha_progress` and WebSocket subscription `hue2zha/subscribe`.

Human points of the inner loop (computed by `progress()`: `human` / `auto` / `proof`):
- `remove_from_hue` is **automatic** (DELETE through the bridge API, confirmed by the "Migrate"
  click): "automatic" badge, never "your confirmation";
- `wait_join` of a device with a gesture (remote, sensor, Tap...): blocking call to action ("Action
  required", instructions, automatic detection with spinner, countdown). The step turns green
  **only** on proof: ZHA device + entity in the registries (real, `join_proof: detected`). "I did it —
  open pairing again" restarts `permit_join` but validates nothing. In simulation, the step waits for
  the "Done (simulated)" click (before: automatic green after 3 s) and is displayed "simulated"
  (distinct icon and color);
- `rules`: review of the automations (`review`).

### Confirmation points

1. backup done (required, otherwise refusal to start);
2. confirmation of the low batteries (devices to migrate under 5 %); when "Start" is disabled, the
   exact reason is written next to the button (and in its `title` / `aria-label`): the devices
   concerned with their percentage, checkbox copied next to the button and highlighted in the plan,
   button leading to the fix (backup, plan, checkbox). Same for "no backup" and "nothing left to
   migrate";
3. switching to real mode: `dry_run: false` + `confirm: "MIGRATE"`; otherwise everything is simulated;
4. per **batch**, a single confirmation in real mode: a dialog in the panel (no native `confirm()`,
   which does not follow the theme) lists the N devices and recalls that each one is deleted from the
   bridge (DELETE) before ZHA pairing; it also replaces the former `MIGRATE` typing at start. "Migrate
   the N devices" (`run/migrate batch=all`) or "Only …" (`batch=one`, a batch of 1) send
   `confirm_remove: true` once; then the devices chain without asking again, only the physical
   gestures stop the sequence (the automations are applied with the safe choices, summary at the
   end). "Step by step" option (unchecked by default, `step_by_step`): pause before each device
   ("Migrate this device", without asking again for the deletion already confirmed) and review of the
   automations of each device. "Stop after this device" (`run/batch_stop`) finishes the current
   device then hands back; an HA restart cancels the batch (to be confirmed again). The simulation
   stays device by device, without a dialog;
5. in "step by step" only, the validation of the generated automations. The physical gesture is never
   clicked: it is detected.

## Hue setting → HA/ZHA equivalent

Legend: **covered** (faithfully reproduced), **approximated** (close behavior, stated in the notes
of the proposal), **impossible** (reported, nothing is written).

| Hue setting | HA / ZHA equivalent | Status |
|---|---|---|
| Device name, room | `name_by_user`, HA area (device registry) | covered |
| entity_id of the Hue entities | renaming of the ZHA entities (light, battery, illuminance, temperature) | covered |
| On/off plug or relay (a `light` resource on the bridge, `on` only, no dimming) | ZHA exposes it as `switch.<name>`, not `light.<name>`: the rules use the primary (not configuration) `switch` entity found on the ZHA device when it has no `light`. Switches are driven by `homeassistant.turn_on` / `turn_off` without data (a switch refuses brightness and transition), listed in scenes as `state` only, left out of dimming, fades and the pre-off; a wake-up switches a plug on at its time. Until the device has joined ZHA (or from a backup alone) the Hue entity id stays | covered (Hue id kept, hence wrong, when the device has not joined ZHA yet) |
| Secondary ZHA entities (`*_rssi`, `*_lqi`...) | renamed after the device name | covered |
| Entities specific to Hue (`event.*`, `*_zigbee_connectivity`) | none (listed as "Hue only") | impossible |
| Powerup "safety" | values written as the backup describes them (`on`, brightness, mirek) in the start-up attributes | covered |
| Powerup "powerfail" / last_on_state | `start_up_on_off` = PreviousValue (0xFF), level 0xFF, temperature 0xFFFF (`zha.set_zigbee_cluster_attribute`, ep 11, read back after writing) | covered |
| Powerup custom: on/off, level, temperature | the matching ZCL start-up attributes | covered |
| Powerup custom: xy color | no xy start-up attribute in ZCL: previous color kept (`powerup_color_xy_unsupported`) | impossible |
| Motion sensor sensitivity | ZHA `motion_sensitivity` select (SML001 3 levels, SML002+ 5 levels) | covered |
| Sensor light thresholds (`dark_threshold`) | lux = 10^((v−1)/10000) (13678 ≈ 23.3 lx): `numeric_state` (1 sensor) or template average (several); ≥ 65534 = always dark, no condition | covered |
| Brightness margin (`offset`) | ignored, only the threshold counts (`daylight_offset_ignored`) | approximated |
| Hue scene | HA light scene, light by light: brightness %×2.54, mirek → kelvin, xy, `color_mode` | covered |
| Scene brightness 0 % | floor of the lamp: max(3, min_dim_level×2.54); never level 1 (invisible in ZHA) | covered |
| Same slot on several rooms | one merged HA scene ("hue2zha – Séjour+Cuisine Lecture") | covered |
| Dynamic scene / effects | fixed scene, effects not recreated (`dynamic_scene_static`, `scene_effects_dropped`) | approximated |
| Smart scene recalled (sensor, button `recall_single`) | `choose` on its own slots, sunset included (`sun.sun`, `sunset_needs_sun`) | covered |
| Smart scene: `transition_duration` (e.g. 60 000 ms) | this is the slow passage from one slot of the smart scene to the next **while it is active** (Hue API doc), not a fade at recall. Recreated in the sensor rule: trigger at the start time of each slot (or `sun` sunset), if the lamps were switched on by the sensor and are still on, scene of the new slot with `transition: 60` (ZHA: move_to_level_with_on_off, in tenths of a second) | covered |
| Smart scene in a `time_based` button slot | scene of its first slot (`smart_scene_approx`) | approximated |
| Button: short press `time_based_extended` | scene of the current slot; quick successive presses (shared input_number window, **2 s**) → next slot; `with_off`: a press on lit lamps outside the window switches off, without `with_off` On never switches off; `remote_button_short_press` trigger only | covered (validated on RDM005 + RWL021) |
| Scene index | input_number shared by all the remotes of the same lamps (`hue2zha <rooms> index scene`, max 19, read with `i if 0 <= i < n`) | covered (validated) |
| Button: double press on a scene cycle | ZHA `remote_button_double_press` → two scenes further (like two quick presses). zha-quirks reports two releases within 300 ms as this event alone, on every Philips remote (dimmer, smart button, wall switch module, tap dial buttons) | covered (validated on RWL021; read in the zha-quirks source for the others) |
| Remote helpers | named after the remote (`hue2zha <remote> last short press`…), labels in English whatever the Home Assistant language; two remotes whose names give the same entity id get the first characters of their Hue device id in the name, so they do not share them | covered |
| RWL02x Off `all_off` | everything off, like any `all_off`: pressing Off with everything off does nothing. It was a toggle (off → last scene of the shared index, else `light.turn_on` of the zone; note `rwl_off_toggle`), taken from an observation of the author's own remote that the backup does not show: on a real RWL021 with a zone it switched on every light of the zone | covered |
| RWL02x +/− `on_repeat` `dim_up`/`dim_down` | short press = one 15 % step, hold = repeated steps (long_press repeated by ZHA); up `brightness_step_pct` on the lit lamps (or all); down lamp by lamp, floor 3 | covered (validated) |
| Button: long press `dim_alternate` | dims down first, alternates at each release (input_boolean without `initial`), back to dimming down after a short press or 10 s; floor 3 | covered (validated) |
| Button: `all_off`, `home_off`, `do_nothing` | `light.turn_off` of the lamps of the rule / of every controllable lamp of the home; nothing | covered |
| Button: `recall_single(_extended)` | scene, or `last_on` = `light.turn_on` without data (HA turns on again with the last state); `with_off` = toggle | covered |
| Button: `scene_cycle_extended` | on → next scene of the list, off → starts again at the first (`scene_cycle_restart_approx`). Index of its own to the button (`hue2zha <button> index cycle`) when the list differs from the slots, so as not to shift the shared index of the other remotes | approximated (restart at the first: observed by Thomas on the living-room Tap, not documented by Hue) |
| Tap dial rule ("Tap Switch" script, buttons as keys `button1`..`button4`) | same conversion as a "Hue Accessories" button rule, `buttonN` read as control_id N (ZHA subtype `button_N`) | covered for the buttons (short press of button 2 seen firing `remote_button_short_press` / `button_2` on a real RDM002, 2026-12-21; the rest not run on a device, see "Not validated on hardware") |
| Tap dial: dial (`rotary` key), dial in ZHA | triggers `remote_button_short_press` `dim_up` / `dim_down` (one per dial step). Up: 15 % step on the lit lamps, or `on_dim_on` (`last_on` = `light.turn_on` without data) when all are off. Down: lamp by lamp to floor 3, then `on_dim_off` (`all_off`) when every lit lamp is at the floor. Without `on_dim_on`, up from all off = one step up; without `on_dim_off`, down stays at the floor. Down with nothing lit does nothing. At most 3 runs wait in the queue (one run per dial step), the others are dropped. Fixed 15 % step: the dial's speed (`step_size` of the ZHA event) is not used | approximated (real RDM002, 2026-12-21: the dial's ZHA event seen both ways, a rule on `dim_up` seen running; the rest tested in a test Home Assistant only, see "Not validated on hardware") |
| Tap dial: dial left on the bridge | not converted (`rotary_left_on_bridge`): the Hue integration gives no trigger per dial step | not covered |
| Button left on Hue (Green Power Tap...) | `hue_event` trigger (HA device found by Hue identifier in the registry); only the migrated lamps are driven, the bridge keeps the others | covered |
| Hue Tap migrated to ZHA | `state` trigger on the event entity of the button (zha-quirks unique id suffix `button_1`..`button_4`, control_id N → button_N), `not_from`/`not_to: unavailable`; placeholder `<ZHA event entity: …>` until the Tap has joined (`entity_id_placeholder`); press only: a hold or release of the rule is not recreated (`tap_press_only`); `zha_trigger_to_check` | approximated (read in the quirk, not validated on a real Tap) |
| Sensor rule: slots, off after N min | motion on any sensor (service_group: all its sensors) → scene of the slot; off when every sensor has had no motion for the delay of the current slot (time elapsed since the last change of the sensor that calmed down last), checked at the end of each timer (`no_motion_N`) and at the start of each slot (`slot_start`, when the delays differ): with slots 08:00 (4 min) and 23:00 (2 min), a motion that ended at 22:57 switches off at 23:00, with the off steps of the current slot, only once; mode `queued` | covered |
| Sensor and lamps switched on by hand | input_boolean "switched on by the sensor": the sensor only switches on if no lamp of the rule is on (a lamp cut at the wall, `unavailable`, does not block) and it is dark, only switches off what it switched on; reset when no lamp is on any more (switched off by hand or cut) (`motion_manual_lights`) | approximated (documented Hue behavior, not verified here) |
| Pre-off (warning before switching off) | 30 s before the off (delay > 30 s, off by `light.turn_off`), if the lamps were switched on by the sensor: brightness divided by 2, floor 3 (trigger `pre_off_N` of the delay of the current slot, or slot start; only once, the one of the sensor that calmed down last). A motion during these 30 s recalls the scene of the current slot; outside pre-off, a motion on a lamp already switched on by the sensor changes nothing. Observed under Hue: a lamp update 30 s before each off (t479u); that it is a halving is a hypothesis | approximated |
| Wake-up, disabled on Hue | generated automation `disabled`: time + days, minimum then fade up to `end_brightness` over `fade_in_duration`, off after `turn_lights_off_after`; listed, never created; "sunrise" style without colors (`wake_up_sunrise_approx`) | listed |
| Rules disabled on Hue (all types) | generated with `disabled`, outside the run review, never created (`hue_rule_disabled`) | listed |
| Leaving home (recipe, presence) | not recreated: listed in the bridge leftovers (`leaving_home_unsupported`) | not covered |

### Idempotent and adoptive creation (`audit.py`)

Before writing, each generated automation is compared with what exists in Home Assistant
(`automations.yaml`, `scenes.yaml`, helper states):
- **same id** → identical (nothing to do) or different ("Update", YAML diff shown);
- **another automation triggered by the same remote** (`device` trigger, `zha_event` by `device_id`
  or IEEE, blueprint input = id of the ZHA device; e.g. made by hand `hue2zha_bouton_bureau`,
  blueprint `hue2zha_variateur_bureau`) or, for a sensor, triggered by the same `binary_sensor`
  (`state` trigger, old `trigger:` format included) **and** that drives a lamp of the rule (named
  in its actions or in a scene it recalls; a plain notification is not a conflict) → **conflict**:
  nothing is written without a choice. A disabled automation (switched off, e.g. after "Replace")
  is listed but does not make a conflict, and is never adopted. "Adopt" keeps yours as it is
  (counted as done), "Update" rewrites it under **its** id with **your** helper entries (same role
  recognized by the end of the name: `…_index_scene`, `…_cycle_window`); never a blueprint
  automation (its `use_blueprint` would be lost) nor when two active automations already fire on the
  remote (`update_blocked`: `blueprint` / `several`, only Adopt / Replace remain). "Replace" writes
  the generated one and **disables** (without deleting) the others. Two or more active automations
  on the same remote are reported;
- **helpers of 0.9.3 and earlier**: their labels were partly French (`allumé par le capteur`,
  `dernier appui court`, `fenetre cycle`…), and so were their entity ids. Each generated helper whose name
  changed carries its old entity id (`legacy_entity_id`); when only the old one exists, the audit maps to it
  in every mode (`helpers.legacy`) and the panel does not create the new one, so an automation written by
  0.9.3 stays identical. Covered by tests only (`tests/test_helper_names.py`), not run on an upgraded install;
- **scenes**: the entities added by the user (e.g. corner lamp) are kept by Create / Update;
  "Replace" lists them in the confirmation before removing them. Attribute differences are shown
  (tolerance brightness ±1, kelvin ±10, xy ±0.002).

In the inner loop, a conflict does not block: nothing is written for that automation, the device
ends with `rules.status = conflict`, and the choice is made in "Automations of the migrated
devices". Running again gives the same files (same id, `_write_by_id`). After the reload, only the
automations loaded by Home Assistant (entity present and not `unavailable`) are in `created`; those
it rejected are in `not_loaded`.

### Audit of a backup (even an old one)

Section "Audit: backup vs current Home Assistant": choose a backup from `/config/hue2zha/backups` or
import a JSON file (`backup/import`: validated, keys removed, copied into the folder). `audit/run`
uses **only** the backup (empty or absent bridge possible):
- devices: in ZHA / still on Hue / absent; name and area compared with the HA view of the backup;
  start-up settings and sensitivity compared with the states of the ZHA configuration entities
  (`start_up_on_off`, `start_up_current_level`, `start_up_color_temperature`, `motion_sensitivity`;
  last value read by ZHA, no Zigbee read here);
- automations and scenes that the backup produces for the devices already in ZHA: missing / identical
  / different / conflict, with the same actions (Create / Adopt / Update / Replace, `audit/apply`);
- `hue2zha*` objects present in HA that the backup does not produce.
`plan/generate {backup_id}` builds the plan from the backup alone (`source: backup`).

The helper entries (input_number, input_datetime, input_boolean) are created by the panel through the
standard entries API (like Settings > Helpers), only if they are missing, without an `initial` value;
the server refuses to create the automation as long as they are missing (`helpers_missing`). The Jinja
templates read the input_numbers with `| float(..) | int(..)` (`'4.0' | int(0)` is 0 in HA).
The scenes target the final entity_ids: ZHA entities after renaming, current Hue entities (registry).

### Dry-run (default)

The dry-run backend only reads and logs what it would have done
(`would_delete clip/v2/resource/device/<id>`, `would_permit_join`, `would_rename …`).
The real mutations only exist in the real backend, tested only against mocks (and the in-memory
fakes of the ports).

## Backup

`/config/hue2zha/backups/hue2zha_backup_<timestamp>.json`, downloadable from the panel
(authenticated HTTP view `/api/hue2zha/backups/<id>`, admin):
- per bridge: title, entry_id, every CLIP v2 resource (GET `clip/v2/resource` + behaviors),
  **without the application key** (never exported);
- HA side: for each Hue device, name, area, entities (entity_id, unique_id, name, platform,
  disabled or not) and the automations / scripts that reference them; the list of areas.
It does not replace a full backup of HA (advised before switching to real mode).

## Operation log and diagnostic report

Every operation is logged in `/config/hue2zha/logs/hue2zha.jsonl` (JSON Lines, one object per
line; rotation at 2 MB, 5 files `.1`…`.5` kept). Each line has an ISO timestamp (UTC), the HA
session, a sequence number and, depending on the operation: `run_id`, device, step, input/output,
duration (`duration_ms`), `ok`, the error and its traceback, the mode (`dry_run`). What is logged:
the panel commands (`op: "ws"`), the run events (`run`), each migration step (`backend`), each call
to the Hue bridge (`bridge_api`: method, resource, result), to ZHA (`zha_api`) and to the HA
registries (`ha_api`), the errors seen in the browser (`client`, e.g. timeout), and at startup the
versions (HA, hue2zha, Hue/ZHA integrations, Python, aiohue, zha, zigpy, bellows...). Hue keys,
tokens and passwords are masked before writing.

In the panel, **"Export a diagnostic report"** downloads a zip: logs, plan, state, versions and a
`README.txt`. By default MAC/IEEE addresses, identifiers (Hue, HA) and IP addresses are replaced by
stable tokens (`mac-1`, `uuid-2`, `id-3`, `ip-1` — the same value has the same token in every file);
device and room names are kept.

- **GitHub issue**: open an issue with the "Bug report" template and attach the zip.
- **AI agent**: give it the zip and ask it to read `logs/*.jsonl` starting from the end, to find
  the `"ok": false` / `"level": "error"` lines and to relate them to `plan.json` and `state.json`.

## The `hue2zha.dump` action (read only)

- only does GETs on the bridge (`/clip/v2/resource`, plus
  `behavior_instance`/`behavior_script` if absent);
- reads the HA registries (devices, entities, areas) and ZHA, modifies nothing;
- writes into `/config/hue2zha/`: `hue_dump_raw.json`, `hue_dump.json` (normalized),
  `zha_devices.json`, `report.md`. No key appears in them.

Join: the Hue Zigbee MAC = the ZHA IEEE. In HA, both integrations register it as a
`("zigbee", "00:17:88:…")` connection on the device.

## Rollback and limits

- No automatic return: a device deleted from the bridge is paired again in the Hue app (the backup
  lists its names, rooms, scenes, behaviors to recreate them).
- The deletion of a device by `DELETE clip/v2/resource/device/<id>` is supported by the
  bridge (used for the author's own migration).
- The Hue scenes, behaviors and smart scenes are converted into proposals (see "Hue setting → HA/ZHA
  equivalent"); what cannot be converted (e.g. leaving home) is listed for recreation by hand.
- Green Power: the Hue Tap is excluded by default and migrated on the user's choice (ZHA channel checked
  first); other Green Power switches are not handled. Not validated on a real Tap (see below).
- Multi-bridge: each item carries its bridge; a plan covers every loaded bridge.

### Not validated on hardware

The author's own Hue installation was migrated with this tool, in real mode. The automated tests run real mode
against mocks and fakes only. What has not run on a real device:

- **Hue Tap in ZHA** (`devices/hue_tap.py`): read in zigpy, ZHA and zha-quirks 2.4.x, never run on a real
  Tap. To check: the bridge writes the source id most significant byte first (the ZHA address match), Hue
  control_id N is the quirk's button_N, the channel gesture joins ZHA, the Tap's event entities fire once per
  press, and whether the bridge still reacts to the Tap after the join.
- **Tap dial "Tap Switch" rule** (`behaviors/button.py`): only a short press of button 2 was seen firing
  `remote_button_short_press` / `button_2` on a real RDM002 (2026-12-21). Not run on a device: buttons 1, 3 and 4,
  the long press, a tap dial left on the bridge (`hue_event`), and that the bridge's `buttonN` is control_id N
  (inferred from the order of the buttons).
- **Tap dial's dial** (`behaviors/button.py`, `rotary`): on a real RDM002 (2026-12-21) turning the dial fired
  ZHA `step_with_on_off` both ways and a rule on the `dim_up` trigger ran. Not run on a device: the `dim_down`
  trigger, the generated dial branches (floor then `on_dim_off`, `on_dim_on` with everything off), and how
  many dial steps queue up while the dial is turned fast.
