// Icons: the icon of a device, and the icon of each step of the migration.
export const STEP_ICONS = { check_backup: "mdi:archive-check-outline", remove_from_hue: "mdi:delete-outline", permit_join: "mdi:access-point",
  wait_join: "mdi:gesture-tap-button", restore: "mdi:rename-box", settings: "mdi:tune-variant", rules: "mdi:robot-outline", verify: "mdi:check-decagram-outline" };

// Optional iconset hass-hue-icons (https://github.com/arallsopp/hass-hue-icons, CC BY-NC-SA 4.0,
// installed separately by the user, never shipped here): use `hue:` icons when it is registered.
export const hueIconsLoaded = () => Boolean(window.customIcons && window.customIcons.hue);
export const iconOf = (it) => (it.icon && it.icon.hue && hueIconsLoaded() ? it.icon.hue : (it.icon && it.icon.mdi) || "mdi:help-circle-outline");
