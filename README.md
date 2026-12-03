# hue2zha – Philips Hue → ZHA migration

A Home Assistant custom integration that moves your Philips Hue devices from a Hue bridge to ZHA,
Home Assistant's own Zigbee integration, from a panel in the sidebar.

Leaving a Hue bridge by hand means removing each lamp, remote and sensor from the bridge, pairing it
again, naming it again, then rebuilding everything the bridge was doing for you: what each button
does, when a motion sensor switches the light on, the scenes. hue2zha does it with you, one device at
a time:

- **Backup first.** Everything the bridge knows (devices, rooms, scenes, button and sensor rules) is
  saved to a file before anything changes.
- **A plan you can edit.** Room by room, mains-powered devices first so that the new Zigbee mesh builds
  up, battery devices next. Reorder it, exclude devices, or migrate a single room.
- **A guided run.** For each device: removal from the bridge, pairing in ZHA (detected by itself),
  then the name, the area and the entity id carried over, and the Hue settings written again (power-on
  behavior, sensor sensitivity).
- **Your Hue rules recreated.** Buttons, dimmers, motion sensors and scenes become Home Assistant
  automations and scenes, shown for review, and never replace one of yours.
- **Simulation by default.** Nothing is written until you turn the simulation off and type `MIGRATE`.

It reuses the bridge already connected by the Philips Hue integration: no new key, no bridge button
press. The panel is in English and French.

> **Not validated on real hardware yet.** Real mode has only run against mocks and fakes
> ([what that covers](docs/design.md#not-validated-on-hardware)), and there is no automatic way back: a
> device removed from the bridge is paired again in the Hue app. Run the simulation first, then try one
> device you can afford to pair again.

## Installation

Home Assistant 2026.11 or later (tested on 2026.11.3).

### From the Marketplace

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=thomasleveil&repository=homeassistant-hue2zha-migrator&category=integration)

1. Select the button above. hue2zha is not in the Marketplace catalog, it is a custom repository: if the
   Marketplace does not show it, go to Settings → Marketplace → **Add from link** and enter
   `thomasleveil/homeassistant-hue2zha-migrator`. Custom repositories need the Marketplace's GitHub
   connection; it asks for it the first time.
2. Install it from its Marketplace page, then restart HA (new dependencies, new panel: a reload is not
   enough).
3. Add the integration:

   [![Open your Home Assistant instance and start setting up hue2zha.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=hue2zha)

   or Settings → Devices & services → Add integration → "Hue → ZHA migrator".
4. The "Hue → ZHA" panel appears in the sidebar (administrators only).

### By hand

1. Copy `custom_components/hue2zha` into `/config/custom_components/` (replace the old folder).
2. Either keep/add `hue2zha:` in `configuration.yaml`, or Settings → Devices & services → Add
   integration → "Hue → ZHA migrator".
3. Restart HA (new dependencies, new panel: a reload is not enough).
4. The "Hue → ZHA" panel appears in the sidebar (administrators only).

What the panel then shows and does, screen by screen: [docs/panel.md](docs/panel.md).

## Contributing

- **Report a problem.** In the panel, "Export a diagnostic report" downloads a zip (logs, plan, state,
  versions; addresses and identifiers replaced by tokens). Open an
  [issue](https://github.com/thomasleveil/homeassistant-hue2zha-migrator/issues) with the "Bug report"
  template and attach it.
- **Tell what works on your hardware.** Nothing has been validated on a real device yet: a report on a
  model you migrated, working or not, is the most useful contribution today.
- **Change the code.** [CONTRIBUTING.md](CONTRIBUTING.md) is enough to set up, run the tests (no
  hardware, no network) and add a device family, a Hue behavior or a panel language.

Technical documentation:

- [docs/design.md](docs/design.md): architecture, state machine, plan and execution, Hue setting →
  HA/ZHA equivalents, backup, operation log, limits.
- [docs/panel.md](docs/panel.md): the panel in detail, the Hue Tap, the Hue icons.
