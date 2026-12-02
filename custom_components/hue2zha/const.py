"""Constants."""

DOMAIN = "hue2zha"
BACKUP_DIR = "backups"
STORAGE_KEY = DOMAIN
STORAGE_VERSION = 1
EVENT_PROGRESS = f"{DOMAIN}_progress"
PANEL_URL = DOMAIN
STATIC_URL = f"/{DOMAIN}_static"
# ZHA closes the pairing after PERMIT_DURATION seconds (254 is the Zigbee maximum for one request). The
# runner never waits longer than that: a wait outliving the window would count down over a closed network.
PERMIT_DURATION = 254
JOIN_TIMEOUT = 250
