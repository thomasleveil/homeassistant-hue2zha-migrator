# TODO

## Before migration
- [x] **Warn about low batteries** before starting the migration: list the battery devices under a threshold (survey of 30/11/2026: kitchen dimmer 2 %, little bedroom Smart button 1 %, bedroom Smart button (2) 1 %) and ask for confirmation / replacement before continuing. Risk (hypothesis): pairing that fails with a battery that is too low.

## Migration order (plan + loop)
Source: [HA community guide](https://community.home-assistant.io/t/migrating-from-a-philips-hue-bridge-to-the-zha-zigbee-home-automation-integration/620862)

- [x] **Room by room, from the ZHA coordinator outwards**, keeping a mains / battery balance on the old and the new network.
- [x] **Routers first**: migrate first most of the mains-powered devices known to be Zigbee routers, starting with those closest to the coordinator, to build the backbone of the new mesh.
  - Are NOT routers (known by the community): Sengled bulbs, dimmers/switches without neutral (2 wires), most Zemismart switches.
- [x] **End devices (battery) next, but not all at the very end**: once every bulb has left Hue, the remaining sensors/buttons become "Not accessible" if no mains-powered device is left within range; they would then have to be paired another way. → interleave the battery devices of a room as soon as its routers (or the neighbouring ones) have moved to the ZHA side, and keep Hue routers within range of those that remain.
- [ ] **Pair in place**: on failure, do NOT move the device closer to the coordinator; pair where it will be used (general good practice).
- [ ] Data needed: position of the rooms relative to the coordinator (to ask the user, or a distance/room order in config), router/end device role (deducible: mains = probable router, battery = end device, Tap = Green Power).

## Pairing methods to offer (prompt to the user)
- [x] Deletion in Hue (API, coded behind real mode; to validate on hardware) → pairing mode.
- [x] **Hue battery devices**: reset button (pin hole) — motion sensor: on the back, at the top; others: in the battery compartment; outdoor sensor: button on the back (take it off the wall). Hold 10 s until green LED then orange/green blinking.
- [x] **Bulbs**: with a Hue dimmer, lamp on, dimmer held against the bulb, hold up + down ~10 s until blinking.

## Still to do (generic tool, after the increment of 30/11/2026)
- [ ] **Validate on hardware, with a single unimportant device**: `DELETE clip/v2/resource/device/<id>`
      (supported? does the bulb reset properly?), `zha.permit`, arrival detection, resume.
      Real mode has only been tested against mocks.
- [x] Replace the ZHA arrival polling by the `zha_event`/registry event (device_registry_updated):
      `ZhaAdapter.wait_ready` listens to `EVENT_DEVICE_REGISTRY_UPDATED` and `EVENT_ENTITY_REGISTRY_UPDATED`,
      no polling (`custom_components/hue2zha/adapters/zha.py:49-60`).
- [ ] entity_id conflicts: the old Hue entity still holds the id → offer to delete it
      (today: reported as "conflicts", to be done by hand).
- [ ] Reorder the rooms directly (today: device by device) and enter the
      distance of the rooms to the coordinator.
- [ ] Options (pairing delay, battery threshold) in an options flow.
- [x] Green Power (Hue Tap): ZHA takes it since Home Assistant 2026.11.0; migrated on the user's choice,
      excluded by default (`custom_components/hue2zha/devices/hue_tap.py`). Other Green Power switches: not handled.
- [x] Assisted conversion of the Hue behaviors (buttons, sensors) and scenes into HA automations /
      blueprints, HA scenes: done as automations and scenes (no blueprint), reviewed in the panel
      (`custom_components/hue2zha/rules.py:35`, `generate`; converters in `custom_components/hue2zha/behaviors/`).
- [ ] Restore from a backup (guided Hue re-pairing).
- [x] Import of a backup: `backup.py:65` (`import_backup`), WebSocket command `backup/import`
      (`custom_components/hue2zha/websocket.py:155`).
- [x] Translate the log events in the panel (`custom_components/hue2zha/frontend/run.js:124`,
      `log_events` in `frontend/i18n/en.js` and `fr.js`); automated frontend tests
      (`tests/test_panel_js.py`, headless Chrome on `tests/frontend/harness.html`).
- [x] Marketplace packaging (`hacs.json`, the README install buttons; the Marketplace replaces HACS since
      Home Assistant 2026.11).
- [ ] A GitHub release, brand assets (`brand/icon.png`), a licence.

## Known debt
What the code comments and the tests say is not validated. Nothing here has been checked on real
hardware unless it says so.
- [ ] **Hue Tap in ZHA** (`custom_components/hue2zha/devices/hue_tap.py`): read in zigpy, ZHA and zha-quirks
      2.4.x, never run on a real Tap. To check: the bridge writes the source id most significant byte first
      (the ZHA address match), Hue control_id N is the quirk's button_N, the channel gesture joins ZHA, the
      Tap's event entities fire once per press, and whether the bridge still reacts to the Tap after the join.
- [ ] **DELETE of a device through CLIP v2**: assumed to be supported by the bridge, tested only
      against fakes and mocks (`custom_components/hue2zha/backend.py:8`, `custom_components/hue2zha/adapters/hue.py:3`).
- [ ] **ZHA attribute read-back on a live device**: after writing the start-up attributes,
      `ZhaAdapter.read_attribute` reads them back bypassing the cache, swallows every exception and returns
      `None` when it cannot read (`custom_components/hue2zha/adapters/zha.py:93`); the read-back is only
      exercised against mocks and fakes.
- [ ] **ZHA triggers of the RWL022**: not validated on a real device (`to_check` in
      `custom_components/hue2zha/devices/dimmer_switch.py:20`). A remote model matched by prefix alone has no known
      trigger subtypes (`zha_trigger_to_check`).
- [ ] **Scene cycle restarting at the first scene**: a hypothesis (`custom_components/hue2zha/behaviors/draft.py:237`), noted as
      `scene_cycle_restart_approx`.
