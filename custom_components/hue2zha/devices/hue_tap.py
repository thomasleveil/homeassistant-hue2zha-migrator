"""Philips Hue Tap (ZGPSWITCH): a Zigbee Green Power switch, four buttons, no battery.

ZHA takes Green Power devices since Home Assistant 2026.11.0 (documentation, "Adding Green Power devices"),
and zha-quirks 2.4.1 ships a Hue Tap quirk (philips/hue_tap.py): source ids 0x00400000 to 0x004FFFFF, four
EVENT entities whose unique ids end in button_1 to button_4, one event type (press_start), nothing on release
or hold, no device automation trigger. The quirk maps the Tap's GP commands Toggle (0x22), RecallScene0
(0x10), RecallScene1 (0x11), RecallScene2 (0x12) to button_1..button_4; the Hue v1 API numbers the Tap's
buttons 1..4 with the same values 34, 16, 17, 18 (aiohue v1 ZGP_SWITCH_BUTTON_*), hence control_id N ->
button_N. That the bridge's v2 control_id N is v1 button N is assumed: to check on a real Tap.

The Tap joins only a network on channel 11, 15, 20 or 25: the user holds the button of the channel for 10 s
(zigbee2mqtt, device 8718696743133). Deleting it from the bridge does not reset it. Not validated on a real
Tap: the plan excludes it by default, the user includes it.
"""

from __future__ import annotations

from .profile import GreenPowerSwitch, Icons, Pairing, Profile

CHANNEL_BUTTON = Pairing("green_power_channel")

PROFILE = Profile(
    name="hue_tap",
    kind="green_power",
    category="hue_tap",
    models=frozenset({"ZGPSWITCH"}),
    pairing=CHANNEL_BUTTON,
    foreign_pairing=CHANNEL_BUTTON,
    icons=Icons(hue="tap", mdi="mdi:light-switch", models={"ZGPSWITCH": "tap"}),
    green_power=GreenPowerSwitch(
        source_ids=(0x00400000, 0x004FFFFF),
        channels=frozenset({11, 15, 20, 25}),
        entities={1: "button_1", 2: "button_2", 3: "button_3", 4: "button_4"},
        event_type="press_start",
    ),
)
