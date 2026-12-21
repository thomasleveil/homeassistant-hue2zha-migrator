# The "Hue → ZHA" panel

What the panel shows and does. Installing it: [README](../README.md#installation).

A generic tool: everything is deduced from the CLIP v2 dump of each loaded bridge and from the
HA registries, with no assumption about the devices. How it is built: [design.md](design.md).

1. **Backup** (required before running): every CLIP v2 resource of each bridge (without the
   application key) + the linked names, areas, entities, automations and scripts.
   File `/config/hue2zha/backups/hue2zha_backup_<date>.json`, downloadable from the panel.
2. **Plan**: rooms starting from the one of the ZHA coordinator, mains-powered routers first, then
   battery devices of the same room. For each device: what will be done (removal from the bridge,
   pairing method by device type, name/area/entity_id carried over, buttons, sensor rules, scenes and
   automations to recreate). Move up/down or drag and drop, exclude, "keep last" (router lamps to
   keep on the Hue side for the mesh). Excluded by default: devices already in ZHA, Green Power
   switches. The Hue Tap is one you may include yourself (see "Hue Tap" below); the other Green Power
   switches are not handled and stay on the bridge. Low batteries: confirmation required.
3. **Run**, in two loops:
   - **per device**: a "Device N / M" card (icon, name, room, type, pairing method) with
     "Migrate this device" / "Skip", and the queue (done ✓ / next);
   - **per step**: a stepper (check the backup → remove from the Hue bridge → open pairing →
     pairing detected → name/area/entity_id → Hue settings → automations → verification), one icon
     per step: to do, in progress (spinner), done (green check), failed (red cross + Retry/Skip).

   The automatic steps chain by themselves. There are only two human points: the "Migrate this
   device" click (for real it confirms the removal: DELETE on the Hue bridge, after which the
   Philips Hue integration removes the HA device and its entities by itself) and the physical gesture
   (resetting a sensor...), which is **detected automatically**: the pairing is seen through the
   registry events (ZHA device + first entity, then 3 s), with a countdown (250 s, the time ZHA keeps
   pairing open).
   Time exceeded: "Retry pairing" (reopens pairing, deletes nothing a second time) or Skip; the button
   is at the top of the card and on the step row, with the gesture of the model recalled.
   The generated automations (buttons, sensors, scenes) are applied by themselves during a batch,
   without ever replacing yours: new ones created, identical ones adopted, a different (or
   modified) one of yours kept as it is and reported; summary at the end of the batch with "Review
   the automations". With the "Step by step" option of the batch dialog: pause before each device
   and a review per device (summary + YAML): "Create these automations" or "Later".
   **Simulation (dry-run) by default**: nothing is written, pairing is simulated in a few seconds.
   Real mode requires unchecking the simulation and typing `MIGRATE`.

**Status bar.** Stuck at the top as soon as a run exists (not numbered): SIMULATION (blue) / REAL
MODE (red) banner, status, progress x/N, current device with a mini-stepper, countdown and the
buttons that are useful now.

Each button is active only in the state where it makes sense, and its tooltip says what it does
and, when greyed out, why:

| Status | Active | Explanation |
|---|---|---|
| idle / finished | Start | nothing is running |
| waiting for your click | Migrate this device, Skip | after Start, after each device, after an HA restart |
| running | Stop waiting (during pairing only) | the steps chain by themselves |
| pairing not detected | Retry pairing (top of the card or step row), Skip | nothing is deleted a second time; Skip asks for a confirmation: the device is no longer on Hue and not yet in ZHA |
| automations to validate (step by step only) | Create these automations, Later | one validation per device |
| failed | Retry (resumes at the failed step), Skip | |

**Already migrated devices.** "Re-apply the Hue settings" rewrites the settings of the backup
(power-on behavior, sensor sensitivity); "Automations of the migrated devices" lists and
(re)creates the generated automations. Emptied Hue rooms/zones, orphan Hue scenes and Hue
automations that were not recreated (e.g. "Leaving home") are listed.

**Recreated Hue rules** (detail and covered/approximated status in [design.md](design.md#hue-setting--hazha-equivalent)): buttons
(time slots, cycle by quick successive presses within a 2 s window and by double press, scene index
shared by the remotes of the same lamps), RWL02x dimmers (On = slot/cycle, Off = off only, +/− = 15 % step
and hold, floor 3), Green Power Tap left on Hue (`hue_event`) or migrated (its ZHA event entities,
press only), `last_on`, `home_off`, scene cycle,
motion sensors (brightness threshold, scene per slot including smart scenes with sunset, off delay
per slot, lamps switched on by hand left alone, sensor groups). Rules disabled on Hue (wake-ups...)
are listed as "disabled on Hue" and are never created.

**No duplicates, audit of a backup.** Before creating an automation, the panel looks at what
already exists: an automation made by hand (or a blueprint) on the same remote is never doubled;
you choose "Adopt" (keep yours), "Update" (rewritten under its id, with your helper entries, diff
shown) or "Replace" (the generated one, the others disabled). Entities added to a scene (e.g. an
extra lamp) are kept, except for "Replace" which lists them beforehand. The "Audit" section compares
a backup, even an old or imported one (JSON file), with the current Home Assistant (devices, name,
area, settings, automations, scenes), without reading the bridge: useful when the bridge is already
empty. It can also generate the plan from that backup.

**Dark theme.** Every color comes from the Home Assistant theme (light and dark); a headless test
checks the WCAG AA contrast of each text in both themes.

**Separate simulation.** A simulation works on a copy of the plan: the real plan is never marked
"started". "End the simulation" abandons it; unchecking Simulation then Start ends it and starts the
real migration; Regenerate remains possible. Only a real run that has started blocks Regenerate:
"Reset the plan" (with confirmation) forgets the plan and the run without undoing anything on the
devices, then you regenerate from the real state. Each error message says what to do and offers the
matching button.

**Migrate a single room.** The plan table is grouped by room (in plan order). Each room header has
a counter (`3/5 to migrate`), an "include / exclude all" checkbox (three states: checked, unchecked,
or mixed when the room is partially selected) and a "Migrate only this room" button that excludes
every other device. These shortcuts never touch devices that have already started nor those
excluded by default (Green Power, already in ZHA): a Hue Tap is included only from its own row; the
selection is saved in the plan (`.storage/hue2zha`) and survives a restart.

## Hue Tap (Green Power)

ZHA takes Green Power devices since Home Assistant 2026.11.0, and zha-quirks ships a Hue Tap quirk (four
event entities, one per button, that report a press only). hue2zha can migrate a Tap, **on your choice
only**: it is excluded by default and stays out of "select the whole room". Not tested on a real Tap.

- The Tap joins only a ZHA network on **channel 11, 15, 20 or 25**: hue2zha reads the ZHA channel before
  deleting the Tap from the bridge and refuses on any other channel, or when it cannot read it.
- ZHA hears it only if the coordinator radio receives Green Power directly (ezsp, deconz or ziggurat) or
  a router that forwards Green Power is in range (Home Assistant ZHA documentation).
- Deleting it from the bridge does not reset it. To pair it, hold the button of the ZHA channel for
  10 s: button 1 (one dot) for 11, 2 for 15, 3 for 20, 4 for 25 (zigbee2mqtt device page).
- In ZHA it is found under the address built from its Green Power source id (zigpy's synthetic IEEE:
  `00:00:00:00` then the source id), the same string the bridge shows as its source id.
- Its automations fire on its event entities; a hold or a release in its Hue rule has no ZHA
  equivalent and is listed in the notes. A Tap whose source id is outside the quirk's range
  (0x00400000-0x004FFFFF) is kept out ("not recognized"); other Green Power switches are "not handled".

## Hue icons (optional)

If [hass-hue-icons](https://github.com/arallsopp/hass-hue-icons) is installed (HACS, frontend
resource), the panel shows the Hue product icons (`hue:bulb-sultan`, `hue:dimmer-switch`,
`hue:motion-sensor`, `hue:tap`...); otherwise it falls back to standard `mdi:` icons. Detection
happens in the browser (`window.customIcons.hue`).

hass-hue-icons is licensed **CC BY-NC-SA 4.0**: this repository ships neither its SVGs nor its JS,
it only references icon names. The names are declared by the device families
(`custom_components/hue2zha/devices/`, one module per family, read by `icons.py`); the lookup goes by
exact model_id, then product_archetype, then model prefix, then the category icon.
`scripts/check_hue_icon_names.py` re-checks these names against the published version
(downloaded into memory, never saved).
