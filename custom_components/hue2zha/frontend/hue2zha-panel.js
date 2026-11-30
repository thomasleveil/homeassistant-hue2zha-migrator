// hue2zha panel: backup, migration plan (reorder / exclude / keep last), run with live progress.
// Plain web component, no build step. Talks to the hue2zha/* WebSocket commands (admin only).

const I18N = {
  en: {
    title: "Hue → ZHA migration",
    intro: "Back up the Hue configuration, review the plan, adjust the order, then run it in simulation (dry-run) or for real.",
    dry_banner: "Dry-run: nothing is written to the Hue bridge, ZHA or Home Assistant. Actions are only described in the log.",
    real_banner: "REAL MODE: devices will be deleted from the Hue bridge and paired to ZHA.",
    backup: "1. Backup", create_backup: "Create a backup", download: "Download", no_backup: "No backup yet. A backup is required before running.",
    use_backup: "Used by the plan", select: "Use",
    plan: "2. Migration plan", generate: "Generate the plan", regenerate: "Regenerate", no_plan: "No plan yet.",
    rooms: "Room order", ack_low: "I have checked the low batteries (replace them before pairing)",
    col_order: "#", col_name: "Device", col_room: "Room", col_kind: "Type", col_battery: "Battery", col_state: "State",
    col_actions: "Order / options", excluded: "Exclude", keep_last: "Keep last", details: "What will be done",
    up: "Move up", down: "Move down", drag: "Drag to reorder",
    run: "3. Run", mode: "Mode", auto: "Automatic", step: "Step by step", dry_run: "Simulation (dry-run)",
    start: "Start", next: "Next step", pause: "Pause", resume: "Resume", skip: "Skip this device", retry: "Retry",
    confirm_real: "Type MIGRATE to run for real (devices will be removed from the Hue bridge):",
    progress: "Progress", current: "Current device", log: "Log", status: "Status", none: "—",
    action_needed: "Action needed on the device", join_timeout: "The device did not join ZHA in time. Check pairing, then Resume (or skip it).",
    to_migrate: "to migrate", skipped_n: "excluded",
    no_room: "No Hue room", room_all: "Include / exclude every device of this room", only_room: "Migrate only this room",
    only_room_title: "Exclude every other device (started devices and automatic exclusions are left as they are)",
    room_locked: "Nothing to change in this room (devices started or excluded automatically)",
    only_room_done: (r, n) => `Only “${r}”: ${n} device(s) to migrate`,
    diag: "Problem? Diagnostic report", diag_export: "Export a diagnostic report", diag_pseudo: "Pseudonymize MAC/IEEE addresses, identifiers and IP addresses",
    diag_help: "Zip with the operation logs (config/hue2zha/logs), the plan, the state and the versions. Attach it to a GitHub issue or give it to an AI agent. Hue keys and tokens are never included.",
    busy: "Working…", close: "Close", backup_done: (id) => `Backup created: ${id}`,
    errors: { no_hue: "No Philips Hue bridge available", bridge_unreachable: "Hue bridge unreachable", no_zha: "ZHA is not available",
              run_error: "Cannot run", plan_error: "Invalid change", unexpected: "Unexpected server error (see the Home Assistant log)",
              timeout: (s) => `No answer from Home Assistant after ${s} s`, unknown_command: "Home Assistant does not know this command: restart Home Assistant after updating hue2zha",
              unknown_error: "Server error (see the Home Assistant log)", unauthorized: "Administrator rights are required" },
    empty: {
      no_hue: "No Philips Hue integration is configured. This panel reads your Hue bridge through the official Philips Hue integration: add it first (bridge button), then come back here.",
      hue_not_loaded: "The Philips Hue integration is configured but not loaded:", hue_v1_only: "Only an old (API v1) Hue bridge is loaded: a Hue Bridge v2 is required.",
      no_zha: "ZHA (Zigbee Home Automation) is not configured: backup, plan and simulation work, but a real migration is impossible.",
      zha_not_loaded: "ZHA is configured but not loaded: backup, plan and simulation work, a real migration is impossible.",
      add_hue: "Add the Philips Hue integration", open_hue: "Open the Philips Hue integration", add_zha: "Add ZHA", open_zha: "Open ZHA",
    },
    icons_hue: "Hue icons: hass-hue-icons detected.",
    icons_mdi: "Tip: install hass-hue-icons (HACS, optional) to see Hue product icons.",
    states: { pending: "pending", backup_done: "in backup", removing_from_hue: "removed from Hue", waiting_pairing: "waiting for pairing",
              joined_zha: "joined ZHA", restored: "done", failed: "failed", skipped: "skipped" },
    run_status: { idle: "idle", running: "running", paused: "paused", waiting_user: "waiting for you", done: "done", failed: "failed" },
    categories: { light: "light", plug: "plug", motion_sensor: "motion sensor", dimmer: "dimmer", button: "button", switch: "switch",
                  green_power: "Green Power switch", router_other: "mains device", sensor_other: "battery device" },
    roles: { router: "router (mains)", end_device: "battery", green_power: "no battery (Green Power)" },
    warnings: { low_battery: "low battery", connectivity_issue: "unreachable on the Hue network", no_ha_device: "not in Home Assistant (nothing to restore)" },
    reasons: { already_in_zha: "already in ZHA", green_power_unsupported: "Green Power: not supported by ZHA", user: "excluded by you" },
    steps: {
      check_backup: () => "Check that the device is in the backup.",
      remove_from_hue: (p) => `Delete it from the Hue bridge “${p.bridge}”.`,
      pairing: (p) => ({
        hue_delete_resets: "Open ZHA pairing. Deleting it from the bridge resets the light, which then looks for a new network. If it does not join: reset it with a Hue dimmer (On + Off held 10 s next to the bulb) or with the manufacturer's method.",
        reset_button_back: "Open ZHA pairing, then hold the reset button on the back of the sensor for 10 s until the LED blinks.",
        reset_button_battery: "Open ZHA pairing, then hold the reset button (battery compartment) for 10 s until the LED blinks.",
        manufacturer_reset: "Open ZHA pairing, then factory-reset the device with the manufacturer's method.",
        not_supported: "Not supported by ZHA: it stays on the Hue bridge.",
      })[p.method] || p.method,
      wait_join: (p) => `Wait until ${p.mac} appears in ZHA (pair it where it will be used, not next to the coordinator).`,
      restore: (p) => `Restore the name “${p.name}”, the area “${p.area || "—"}” and the entity IDs ${p.entity_ids.join(", ") || "—"}.`,
      recreate_buttons: (p) => `To recreate by hand: the button actions of the Hue behavior “${p.behavior}”: ` +
        p.buttons.map((b) => `button ${b.control_id} → ${b.where.join(", ") || "—"} (${Object.entries(b.events).map(([k, v]) => `${k}: ${v}`).join("; ")})`).join(" · "),
      recreate_motion: (p) => `To recreate by hand: the motion rules ${p.behaviors.join(", ")}.`,
      recreate_scenes: (p) => `To recreate: the scenes using its lights: ${p.scenes.join(", ")}.`,
      review_automations: (p) => `To check: automations/scripts using it: ${[...p.automations, ...p.scripts].join(", ")}.`,
    },
  },
  fr: {
    title: "Migration Hue → ZHA",
    intro: "Sauvegardez la configuration Hue, relisez le plan, ajustez l'ordre, puis lancez-le en simulation (dry-run) ou pour de vrai.",
    dry_banner: "Simulation : rien n'est écrit sur le bridge Hue, ZHA ou Home Assistant. Les actions sont seulement décrites dans le journal.",
    real_banner: "MODE RÉEL : les appareils seront supprimés du bridge Hue et appairés à ZHA.",
    backup: "1. Sauvegarde", create_backup: "Créer une sauvegarde", download: "Télécharger", no_backup: "Aucune sauvegarde. Elle est obligatoire avant de lancer.",
    use_backup: "Utilisée par le plan", select: "Utiliser",
    plan: "2. Plan de migration", generate: "Générer le plan", regenerate: "Régénérer", no_plan: "Pas encore de plan.",
    rooms: "Ordre des pièces", ack_low: "J'ai vérifié les piles faibles (à remplacer avant l'appairage)",
    col_order: "#", col_name: "Appareil", col_room: "Pièce", col_kind: "Type", col_battery: "Pile", col_state: "État",
    col_actions: "Ordre / options", excluded: "Exclure", keep_last: "Garder à la fin", details: "Ce qui sera fait",
    up: "Monter", down: "Descendre", drag: "Glisser pour réordonner",
    run: "3. Exécution", mode: "Mode", auto: "Automatique", step: "Pas à pas", dry_run: "Simulation (dry-run)",
    start: "Lancer", next: "Étape suivante", pause: "Pause", resume: "Reprendre", skip: "Ignorer cet appareil", retry: "Réessayer",
    confirm_real: "Tapez MIGRATE pour lancer pour de vrai (les appareils seront retirés du bridge Hue) :",
    progress: "Progression", current: "Appareil en cours", log: "Journal", status: "Statut", none: "—",
    action_needed: "Action à faire sur l'appareil", join_timeout: "L'appareil n'a pas rejoint ZHA à temps. Vérifiez l'appairage puis Reprendre (ou ignorez-le).",
    to_migrate: "à migrer", skipped_n: "exclus",
    no_room: "Sans pièce Hue", room_all: "Inclure / exclure tous les appareils de cette pièce", only_room: "Migrer seulement cette pièce",
    only_room_title: "Exclut tous les autres appareils (les appareils commencés et les exclusions automatiques ne bougent pas)",
    room_locked: "Rien à modifier dans cette pièce (appareils commencés ou exclus d'office)",
    only_room_done: (r, n) => `Seulement « ${r} » : ${n} appareil(s) à migrer`,
    diag: "Un problème ? Rapport de diagnostic", diag_export: "Exporter un rapport de diagnostic", diag_pseudo: "Pseudonymiser les adresses MAC/IEEE, identifiants et adresses IP",
    diag_help: "Zip avec le journal des opérations (config/hue2zha/logs), le plan, l'état et les versions. Joignez-le à une issue GitHub ou donnez-le à un agent IA. Les clés Hue et jetons n'y figurent jamais.",
    busy: "En cours…", close: "Fermer", backup_done: (id) => `Sauvegarde créée : ${id}`,
    errors: { no_hue: "Aucun bridge Philips Hue disponible", bridge_unreachable: "Bridge Hue injoignable", no_zha: "ZHA n'est pas disponible",
              run_error: "Lancement impossible", plan_error: "Modification refusée", unexpected: "Erreur inattendue du serveur (voir le journal de Home Assistant)",
              timeout: (s) => `Pas de réponse de Home Assistant après ${s} s`, unknown_command: "Home Assistant ne connaît pas cette commande : redémarrez Home Assistant après la mise à jour de hue2zha",
              unknown_error: "Erreur du serveur (voir le journal de Home Assistant)", unauthorized: "Droits administrateur nécessaires" },
    empty: {
      no_hue: "Aucune intégration Philips Hue configurée. Ce panneau lit votre bridge Hue à travers l'intégration Philips Hue officielle : ajoutez-la d'abord (bouton du bridge), puis revenez ici.",
      hue_not_loaded: "L'intégration Philips Hue est configurée mais n'est pas chargée :", hue_v1_only: "Seul un ancien bridge Hue (API v1) est chargé : il faut un Hue Bridge v2.",
      no_zha: "ZHA (Zigbee Home Automation) n'est pas configurée : sauvegarde, plan et simulation fonctionnent, mais la migration réelle est impossible.",
      zha_not_loaded: "ZHA est configurée mais n'est pas chargée : sauvegarde, plan et simulation fonctionnent, la migration réelle est impossible.",
      add_hue: "Ajouter l'intégration Philips Hue", open_hue: "Ouvrir l'intégration Philips Hue", add_zha: "Ajouter ZHA", open_zha: "Ouvrir ZHA",
    },
    icons_hue: "Icônes Hue : hass-hue-icons détecté.",
    icons_mdi: "Astuce : installez hass-hue-icons (HACS, facultatif) pour voir les icônes des produits Hue.",
    states: { pending: "à faire", backup_done: "sauvegardé", removing_from_hue: "retiré de Hue", waiting_pairing: "attente d'appairage",
              joined_zha: "dans ZHA", restored: "terminé", failed: "échec", skipped: "ignoré" },
    run_status: { idle: "inactif", running: "en cours", paused: "en pause", waiting_user: "attend votre action", done: "terminé", failed: "échec" },
    categories: { light: "lampe", plug: "prise", motion_sensor: "capteur de mouvement", dimmer: "variateur", button: "bouton", switch: "interrupteur",
                  green_power: "interrupteur Green Power", router_other: "appareil secteur", sensor_other: "appareil sur pile" },
    roles: { router: "routeur (secteur)", end_device: "sur pile", green_power: "sans pile (Green Power)" },
    warnings: { low_battery: "pile faible", connectivity_issue: "injoignable sur le réseau Hue", no_ha_device: "absent de Home Assistant (rien à reprendre)" },
    reasons: { already_in_zha: "déjà dans ZHA", green_power_unsupported: "Green Power : non géré par ZHA", user: "exclu par vous" },
    steps: {
      check_backup: () => "Vérifier que l'appareil est dans la sauvegarde.",
      remove_from_hue: (p) => `Le supprimer du bridge Hue « ${p.bridge} ».`,
      pairing: (p) => ({
        hue_delete_resets: "Ouvrir l'appairage ZHA. La suppression du bridge remet la lampe en usine et elle cherche un nouveau réseau. Si elle ne rejoint pas : reset avec un dimmer Hue (On + Off 10 s contre l'ampoule) ou méthode du fabricant.",
        reset_button_back: "Ouvrir l'appairage ZHA, puis maintenir 10 s le bouton reset au dos du capteur jusqu'au clignotement de la LED.",
        reset_button_battery: "Ouvrir l'appairage ZHA, puis maintenir 10 s le bouton reset (compartiment pile) jusqu'au clignotement de la LED.",
        manufacturer_reset: "Ouvrir l'appairage ZHA, puis remettre l'appareil en usine selon la méthode du fabricant.",
        not_supported: "Non géré par ZHA : reste sur le bridge Hue.",
      })[p.method] || p.method,
      wait_join: (p) => `Attendre que ${p.mac} apparaisse dans ZHA (appairer sur place, pas à côté du coordinateur).`,
      restore: (p) => `Reprendre le nom « ${p.name} », la zone « ${p.area || "—"} » et les entity_id ${p.entity_ids.join(", ") || "—"}.`,
      recreate_buttons: (p) => `À recréer à la main : les actions des boutons (behavior Hue « ${p.behavior} ») : ` +
        p.buttons.map((b) => `bouton ${b.control_id} → ${b.where.join(", ") || "—"} (${Object.entries(b.events).map(([k, v]) => `${k} : ${v}`).join(" ; ")})`).join(" · "),
      recreate_motion: (p) => `À recréer à la main : les règles de capteur ${p.behaviors.join(", ")}.`,
      recreate_scenes: (p) => `À recréer : les scènes utilisant ses lampes : ${p.scenes.join(", ")}.`,
      review_automations: (p) => `À vérifier : automatisations/scripts qui l'utilisent : ${[...p.automations, ...p.scripts].join(", ")}.`,
    },
  },
};

// Optional iconset hass-hue-icons (https://github.com/arallsopp/hass-hue-icons, CC BY-NC-SA 4.0,
// installed separately by the user, never shipped here): use `hue:` icons when it is registered.
const hueIconsLoaded = () => Boolean(window.customIcons && window.customIcons.hue);
const iconOf = (it) => (it.icon && it.icon.hue && hueIconsLoaded() ? it.icon.hue : (it.icon && it.icon.mdi) || "mdi:help-circle-outline");

const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

// Long operations (bridge GET, backup file) get a longer client-side timeout.
const LONG = new Set(["backup/create", "plan/generate", "run/start", "run/next", "run/resume"]);

class Hue2ZhaPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._state = null;
    this._toasts = [];
    this._busy = new Set();
    this._open = new Set();
    this._mode = "step";
    this._dry = true;
    this._pseudo = true;
    this._seq = 0;
    this.timeouts = { default: 30000, long: 180000 };
    // Listeners on the shadow root are attached once. (Assigning root.onclick does nothing:
    // ShadowRoot has no on* event handler properties, which made every button inert.)
    const root = this.shadowRoot;
    root.addEventListener("click", (e) => this._onClick(e));
    root.addEventListener("change", (e) => this._onChange(e));
    root.addEventListener("dragstart", (e) => {
      const r = e.target.closest && e.target.closest("tr[data-id]");
      if (r) e.dataTransfer.setData("text/plain", r.dataset.id);
    });
    root.addEventListener("dragover", (e) => e.preventDefault());
    root.addEventListener("drop", (e) => this._onDrop(e));
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) this._init();
  }

  set narrow(_v) {}
  set panel(_v) {}

  get t() {
    return (this._hass?.language || "en").startsWith("fr") ? I18N.fr : I18N.en;
  }

  async _init() {
    this._render();
    await this._call("state");
    try {
      this._unsub = await this._hass.connection.subscribeMessage(() => this._call("state", {}, { quiet: true }), { type: "hue2zha/subscribe" });
    } catch (e) {
      this._toast("error", this._errorText(e));
    }
  }

  disconnectedCallback() {
    if (this._unsub) this._unsub();
  }

  // --- server calls ---------------------------------------------------------------------------
  _withTimeout(promise, ms) {
    let timer;
    const timeout = new Promise((_, reject) => { timer = setTimeout(() => reject({ code: "timeout", seconds: Math.round(ms / 1000) }), ms); });
    return Promise.race([promise, timeout]).finally(() => clearTimeout(timer));
  }

  async _call(type, data = {}, { busy = null, quiet = false } = {}) {
    if (busy) { if (this._busy.has(busy)) return undefined; this._busy.add(busy); this._render(); }
    try {
      const ms = LONG.has(type) ? this.timeouts.long : this.timeouts.default;
      const res = await this._withTimeout(this._hass.connection.sendMessagePromise({ type: `hue2zha/${type}`, ...data }), ms);
      if (res && res.plan !== undefined) this._state = res;
      return res;
    } catch (e) {
      console.error(`hue2zha/${type} failed`, e);
      this._report(type, e);
      if (!quiet) this._toast("error", this._errorText(e));
      return undefined;
    } finally {
      if (busy) this._busy.delete(busy);
      this._render();
    }
  }

  // Client-side failures (timeouts, refused commands) also go to the server operation log.
  _report(type, e) {
    if (type === "client/log" || !this._hass) return;
    const context = { command: type, code: (e && e.code) || null, seconds: (e && e.seconds) || undefined };
    try {
      this._hass.connection.sendMessagePromise({ type: "hue2zha/client/log", level: "error", message: this._errorText(e), context })
        .catch(() => {});
    } catch (_err) { /* never fail on logging */ }
  }

  async _diagnostics() {
    const key = "diagnostics";
    if (this._busy.has(key)) return;
    this._busy.add(key); this._render();
    try {
      const resp = await this._hass.fetchWithAuth(`/api/hue2zha/diagnostics?pseudonymize=${this._pseudo ? 1 : 0}`);
      if (!resp.ok) throw { code: "unknown_error", message: `HTTP ${resp.status}` };
      const url = URL.createObjectURL(await resp.blob());
      const a = document.createElement("a");
      a.href = url; a.download = `hue2zha_diagnostics_${new Date().toISOString().replace(/[:.]/g, "-")}.zip`; a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) {
      this._report("diagnostics", e);
      this._toast("error", this._errorText(e));
    } finally {
      this._busy.delete(key); this._render();
    }
  }

  _errorText(e) {
    const errs = this.t.errors;
    const code = e && e.code;
    if (code === "timeout") return errs.timeout(e.seconds);
    const title = errs[code] || errs.unknown_error;
    const detail = e && e.message ? ` — ${e.message}` : (typeof e === "string" ? ` — ${e}` : "");
    return `${title}${detail}`;
  }

  _toast(kind, html, extra = "") {
    const id = ++this._seq;
    this._toasts = [...this._toasts.slice(-3), { id, kind, html: `${esc(html)}${extra}` }];
    if (kind === "success") setTimeout(() => { this._toasts = this._toasts.filter((x) => x.id !== id); this._render(); }, 15000);
    this._render();
  }

  async _backup() {
    const meta = await this._call("backup/create", {}, { busy: "backup" });
    if (!meta) return;
    this._toast("success", this.t.backup_done(meta.id), ` <button data-act="download" data-id="${esc(meta.id)}">${this.t.download}</button>`);
    await this._call("state", {}, { quiet: true });
  }

  async _download(id) {
    try {
      const resp = await this._hass.fetchWithAuth(`/api/hue2zha/backups/${encodeURIComponent(id)}`);
      if (!resp.ok) throw { code: "unknown_error", message: `HTTP ${resp.status}` };
      const url = URL.createObjectURL(await resp.blob());
      const a = document.createElement("a");
      a.href = url; a.download = `${id}.json`; a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) {
      this._toast("error", this._errorText(e));
    }
  }

  _roomInfo(key) {
    return (this._state?.rooms || []).find((r) => (r.room ?? "") === key);
  }

  async _onlyRoom(room, key) {
    const res = await this._call("plan/only_room", { room }, { busy: `only_room:room:${key}` });
    if (!res) return;
    this._toast("success", this.t.only_room_done(room ?? this.t.no_room, res.execution_order.length));
  }

  async _start() {
    const data = { mode: this._mode, dry_run: this._dry };
    if (!this._dry) {
      const answer = prompt(this.t.confirm_real);
      if (answer !== "MIGRATE") return;
      data.confirm = answer;
    }
    await this._call("run/start", data, { busy: "start" });
  }

  // --- events ---------------------------------------------------------------------------------
  _onClick(ev) {
    const el = ev.target.closest && ev.target.closest("[data-act]");
    if (!el || el.disabled || el.tagName === "INPUT" || el.tagName === "SELECT") return;
    const { act, id } = el.dataset;
    const room = el.dataset.room === "" ? null : el.dataset.room;
    const actions = {
      only_room: () => this._onlyRoom(room, el.dataset.room),
      diagnostics: () => this._diagnostics(),
      backup: () => this._backup(),
      download: () => this._download(id),
      close_toast: () => { this._toasts = this._toasts.filter((x) => String(x.id) !== id); this._render(); },
      use_backup: () => this._call("plan/backup", { backup_id: id }, { busy: `use_backup:${id}` }),
      generate: () => this._call("plan/generate", {}, { busy: "generate" }),
      up: () => this._call("plan/move", { item_id: id, delta: -1 }, { busy: `up:${id}` }),
      down: () => this._call("plan/move", { item_id: id, delta: 1 }, { busy: `down:${id}` }),
      details: () => { this._open.has(id) ? this._open.delete(id) : this._open.add(id); this._render(); },
      start: () => this._start(),
      next: () => this._call("run/next", {}, { busy: "next" }),
      pause: () => this._call("run/pause", {}, { busy: "pause" }),
      resume: () => this._call("run/resume", {}, { busy: "resume" }),
      skip: () => this._call("run/skip", { item_id: id }, { busy: `skip:${id}` }),
      retry: () => this._call("run/retry", { item_id: id }, { busy: `retry:${id}` }),
    };
    actions[act]?.();
  }

  _onChange(ev) {
    const el = ev.target;
    const { act, id } = el.dataset;
    if (act === "room") {
      const key = el.dataset.room, info = this._roomInfo(key);
      // Mixed or empty selection -> include everything; fully selected -> exclude everything.
      this._call("plan/room", { room: key === "" ? null : key, included: !info || info.selection !== "all" }, { busy: `room:room:${key}` });
    } else if (act === "excluded" || act === "keep_last") this._call("plan/flags", { item_id: id, [act]: el.checked });
    else if (act === "ack") this._call("plan/ack", { low_battery: el.checked });
    else if (act === "mode") { this._mode = el.value; this._render(); }
    else if (act === "dry") { this._dry = el.checked; this._render(); }
    else if (act === "pseudo") { this._pseudo = el.checked; }
  }

  _onDrop(ev) {
    ev.preventDefault();
    const row = ev.target.closest && ev.target.closest("tr[data-id]");
    const src = ev.dataTransfer.getData("text/plain");
    if (!row || !src || row.dataset.id === src || !this._state?.plan) return;
    const order = [...this._state.plan.order];
    order.splice(order.indexOf(src), 1);
    order.splice(order.indexOf(row.dataset.id), 0, src);
    this._call("plan/reorder", { order });
  }

  // --- rendering ------------------------------------------------------------------------------
  _btn(act, label, { id = null, room = undefined, disabled = false, title = "" } = {}) {
    const key = id ? `${act}:${id}` : room !== undefined ? `${act}:room:${room}` : act;
    const busy = this._busy.has(key);
    return `<button data-act="${act}" ${id ? `data-id="${esc(id)}"` : ""} ${room !== undefined ? `data-room="${esc(room)}"` : ""} ${title ? `title="${esc(title)}"` : ""}
      ${disabled || busy ? "disabled" : ""} ${busy ? 'aria-busy="true"' : ""}>${busy ? '<span class="spinner"></span>' : ""}${label}</button>`;
  }

  get _env() {
    return this._state?.environment || { problems: [], can_backup: true, can_run: true, hue: { loaded: [], not_loaded: [] }, zha: {} };
  }

  _emptySection() {
    const t = this.t, env = this._env;
    if (!env.problems.length) return "";
    const lines = env.problems.map((p) => {
      if (p === "no_hue") return `<p>${t.empty.no_hue}</p><a class="cta" href="/_my_redirect/config_flow_start?domain=hue">${t.empty.add_hue}</a>`;
      if (p === "hue_not_loaded") return `<p>${t.empty.hue_not_loaded} ${env.hue.not_loaded.map((e) => `<b>${esc(e.title)}</b> (${esc(e.state)})`).join(", ")}</p>
        <a class="cta" href="/config/integrations/integration/hue">${t.empty.open_hue}</a>`;
      if (p === "hue_v1_only") return `<p>${t.empty.hue_v1_only}</p><a class="cta" href="/config/integrations/integration/hue">${t.empty.open_hue}</a>`;
      if (p === "no_zha") return `<p>${t.empty.no_zha}</p><a class="cta" href="/_my_redirect/config_flow_start?domain=zha">${t.empty.add_zha}</a>`;
      if (p === "zha_not_loaded") return `<p>${t.empty.zha_not_loaded}</p><a class="cta" href="/config/integrations/integration/zha">${t.empty.open_zha}</a>`;
      return `<p>${esc(p)}</p>`;
    }).join("");
    return `<section class="empty ${env.can_backup ? "soft" : ""}">${lines}</section>`;
  }

  _steps(item) {
    const t = this.t;
    return item.steps.map((s) => `<li>${esc((t.steps[s.code] || (() => s.code))(s.params))}</li>`).join("");
  }

  _backupSection() {
    const t = this.t, st = this._state;
    const rows = (st.backups || []).map((b) => `
      <li><b>${esc(b.id)}</b> — ${esc(new Date(b.created_at).toLocaleString())}, ${esc(b.bridges.join(", "))},
        ${b.resources} res., ${(b.size / 1024).toFixed(0)} KiB
        ${this._btn("download", t.download, { id: b.id })}
        ${st.plan && st.plan.backup_id === b.id ? `<span class="tag ok">${t.use_backup}</span>`
          : st.plan ? this._btn("use_backup", t.select, { id: b.id }) : ""}
      </li>`).join("");
    return `<section><h2>${t.backup}</h2>
      ${this._btn("backup", t.create_backup, { disabled: !this._env.can_backup })}
      ${rows ? `<ul>${rows}</ul>` : `<p class="warn">${t.no_backup}</p>`}</section>`;
  }

  _planSection() {
    const t = this.t, st = this._state, plan = st.plan;
    const canGen = this._env.can_backup;
    if (!plan) return `<section><h2>${t.plan}</h2><p>${t.no_plan}</p>${this._btn("generate", t.generate, { disabled: !canGen })}</section>`;
    const exec = new Set(st.execution_order);
    const pos = Object.fromEntries(st.execution_order.map((id, i) => [id, i + 1]));
    let lastRoom;
    const rows = plan.order.map((id) => {
      const it = plan.items[id];
      const head = it.room !== lastRoom ? this._roomHeader(it.room) : "";
      lastRoom = it.room;
      const editable = it.state === "pending" || it.state === "skipped";
      const warn = it.warnings.map((w) => `<span class="tag warn">${esc(t.warnings[w] || w)}</span>`).join(" ");
      const reason = it.exclusion_reason ? `<span class="tag">${esc(t.reasons[it.exclusion_reason] || it.exclusion_reason)}</span>` : "";
      const battery = it.battery != null ? `${it.battery} %` : t.none;
      return `${head}<tr data-id="${esc(id)}" draggable="${editable}" class="${exec.has(id) ? "" : "dim"} ${st.run.current === id ? "current" : ""}">
        <td title="${t.drag}">${editable ? "☰ " : ""}${pos[id] || t.none}</td>
        <td><ha-icon class="dev" icon="${esc(iconOf(it))}"></ha-icon> <b>${esc(it.name)}</b><br><small>${esc(it.model_id)} · ${esc(it.bridge_title)}</small> ${warn} ${reason}</td>
        <td>${esc(it.room || t.none)}</td>
        <td>${esc(t.categories[it.category] || it.category)}<br><small>${esc(t.roles[it.role] || it.role)}</small></td>
        <td>${battery}</td>
        <td><span class="state ${esc(it.state)}">${esc(t.states[it.state] || it.state)}</span>${it.error ? `<br><small class="err">${esc(it.error)}</small>` : ""}</td>
        <td class="actions">
          ${this._btn("up", "▲", { id, disabled: !editable, title: t.up })}
          ${this._btn("down", "▼", { id, disabled: !editable, title: t.down })}
          <label><input type="checkbox" data-act="excluded" data-id="${esc(id)}" ${it.excluded ? "checked" : ""} ${editable ? "" : "disabled"}>${t.excluded}</label>
          <label><input type="checkbox" data-act="keep_last" data-id="${esc(id)}" ${it.keep_last ? "checked" : ""} ${editable ? "" : "disabled"}>${t.keep_last}</label>
          ${this._btn("details", t.details, { id })}
          ${it.state === "failed" ? this._btn("retry", t.retry, { id }) : ""}
          ${["pending", "backup_done", "waiting_pairing"].includes(it.state) && !["running", "idle"].includes(st.run.status)
            ? this._btn("skip", t.skip, { id }) : ""}
        </td></tr>
        ${this._open.has(id) ? `<tr class="details"><td></td><td colspan="6"><ol>${this._steps(it)}</ol></td></tr>` : ""}`;
    }).join("");
    const excluded = plan.order.length - st.execution_order.length;
    return `<section><h2>${t.plan}</h2>
      <p>${st.execution_order.length} ${t.to_migrate}, ${excluded} ${t.skipped_n}. ${t.rooms} : ${plan.room_order.map((r) => esc(r ?? t.none)).join(" → ")}</p>
      ${st.requires_low_battery_ack ? `<p class="warn"><label><input type="checkbox" data-act="ack" ${plan.acks.low_battery ? "checked" : ""}> ${t.ack_low}</label></p>` : ""}
      ${this._btn("generate", t.regenerate, { disabled: !canGen })}
      <table><thead><tr><th>${t.col_order}</th><th>${t.col_name}</th><th>${t.col_room}</th><th>${t.col_kind}</th>
        <th>${t.col_battery}</th><th>${t.col_state}</th><th>${t.col_actions}</th></tr></thead><tbody>${rows}</tbody></table></section>`;
  }

  // Header row above the devices of a room (consecutive in the plan order): select-all box (tri-state),
  // counter and "migrate only this room". Counters cover the whole room.
  _roomHeader(room) {
    const t = this.t, key = room ?? "", info = this._roomInfo(key);
    if (!info) return "";
    const locked = info.selection === "locked", busy = this._busy.has(`room:room:${key}`);
    return `<tr class="room" data-room="${esc(key)}"><td colspan="7">
      <label title="${esc(locked ? t.room_locked : t.room_all)}"><input type="checkbox" data-act="room" data-room="${esc(key)}"
        ${info.selection === "all" ? "checked" : ""} ${info.selection === "mixed" ? "data-indeterminate" : ""} ${locked || busy ? "disabled" : ""}>
        <b>${esc(room ?? t.no_room)}</b></label> ${busy ? '<span class="spinner"></span>' : ""}
      <span class="tag">${info.included}/${info.total} ${t.to_migrate}</span>
      ${this._btn("only_room", t.only_room, { room: key, disabled: locked, title: locked ? t.room_locked : t.only_room_title })}
    </td></tr>`;
  }

  _diagSection() {
    const t = this.t;
    return `<section class="diag"><h2>${t.diag}</h2><p class="hint">${t.diag_help}</p>
      <label><input type="checkbox" data-act="pseudo" ${this._pseudo ? "checked" : ""}> ${t.diag_pseudo}</label><br>
      ${this._btn("diagnostics", t.diag_export)}</section>`;
  }

  _runSection() {
    const t = this.t, st = this._state, plan = st.plan, run = st.run;
    if (!plan) return "";
    if (!this._env.can_run) this._dry = true;
    const total = st.execution_order.length;
    const done = st.execution_order.filter((id) => ["restored", "skipped"].includes(plan.items[id].state)).length;
    const cur = run.current && plan.items[run.current];
    const last = (run.log || []).slice(-1)[0];
    let prompt = "";
    if (run.status === "waiting_user" && cur) {
      prompt = last && last.event === "join_timeout" ? `<p class="warn">${t.join_timeout}</p>`
        : `<p class="warn"><b>${t.action_needed} — ${esc(cur.name)}</b><br>${esc(t.steps.pairing(cur.pairing))}</p>`;
    }
    const idle = ["idle", "done"].includes(run.status);
    const stopped = ["paused", "waiting_user", "failed"].includes(run.status);
    const log = (run.log || []).slice(-40).reverse().map((e) =>
      `<li><small>${esc(new Date(e.at).toLocaleTimeString())}</small> ${esc(e.event)} ${esc(e.name || "")} ${esc(e.state ? t.states[e.state] || e.state : "")} ${esc(typeof e.detail === "string" ? e.detail : e.detail ? JSON.stringify(e.detail) : "")}</li>`).join("");
    const dry = idle ? this._dry : run.dry_run;
    return `<section><h2>${t.run}</h2>
      <p class="${dry ? "info" : "danger"}">${dry ? t.dry_banner : t.real_banner}</p>
      <label>${t.mode} <select data-act="mode" ${idle ? "" : "disabled"}>
        <option value="step" ${this._mode === "step" ? "selected" : ""}>${t.step}</option>
        <option value="auto" ${this._mode === "auto" ? "selected" : ""}>${t.auto}</option></select></label>
      <label><input type="checkbox" data-act="dry" ${this._dry ? "checked" : ""} ${idle && this._env.can_run ? "" : "disabled"}> ${t.dry_run}</label>
      ${this._btn("start", t.start, { disabled: !idle })}
      ${this._btn("next", t.next, { disabled: !stopped })}
      ${this._btn("pause", t.pause, { disabled: run.status !== "running" })}
      ${this._btn("resume", t.resume, { disabled: !stopped })}
      <p>${t.status} : <b>${esc(t.run_status[run.status] || run.status)}</b> · ${t.current} : ${esc(cur ? cur.name : t.none)}</p>
      <progress max="${total || 1}" value="${done}"></progress> ${done}/${total}
      ${prompt}
      <h3>${t.log}</h3><ul class="log">${log}</ul></section>`;
  }

  _render() {
    if (!this._hass) return;
    const t = this.t;
    const body = this._state
      ? this._emptySection() + this._backupSection() + this._planSection() + this._runSection() + this._diagSection()
      : `<p><span class="spinner"></span> ${t.busy}</p>`;
    const toasts = this._toasts.map((x) => `<div class="toast ${x.kind}" role="${x.kind === "error" ? "alert" : "status"}">
      <span>${x.html}</span><button class="x" data-act="close_toast" data-id="${x.id}" title="${t.close}">×</button></div>`).join("");
    this.shadowRoot.innerHTML = `<style>
      :host { display: block; padding: 16px; font-family: var(--paper-font-body1_-_font-family, sans-serif); color: var(--primary-text-color); background: var(--primary-background-color); min-height: 100%; box-sizing: border-box; }
      section { background: var(--card-background-color, #fff); border-radius: 12px; padding: 12px 16px; margin: 12px 0; box-shadow: var(--ha-card-box-shadow, 0 1px 3px rgba(0,0,0,.2)); }
      section.empty { border-left: 6px solid var(--error-color, #b00020); } section.empty.soft { border-left-color: var(--warning-color, #b26a00); }
      a.cta { display: inline-block; margin: 0 0 8px; padding: 6px 12px; border-radius: 8px; background: var(--primary-color, #03a9f4); color: var(--text-primary-color, #fff); text-decoration: none; }
      table { border-collapse: collapse; width: 100%; } th, td { text-align: left; padding: 6px; border-bottom: 1px solid var(--divider-color, #ddd); vertical-align: top; }
      tr.room td { background: var(--secondary-background-color, #f2f2f2); padding-top: 10px; } tr.room label { font-size: 15px; margin-right: 8px; }
      tr.dim { opacity: .55; } tr.current { outline: 2px solid var(--primary-color); } tr.details td { background: var(--secondary-background-color); }
      .tag { font-size: 11px; padding: 1px 6px; border-radius: 8px; background: var(--secondary-background-color); } .tag.warn { background: #ffe0b2; color: #6d4c00; } .tag.ok { background: #c8e6c9; color: #1b5e20; }
      .warn { color: var(--warning-color, #b26a00); } .err { color: var(--error-color, #b00020); }
      .info { background: #e3f2fd; color: #0d47a1; padding: 6px 10px; border-radius: 8px; } .danger { background: #ffebee; color: #b00020; padding: 6px 10px; border-radius: 8px; font-weight: bold; }
      .state.restored { color: #2e7d32; } .state.failed { color: #b00020; } .state.skipped { opacity: .7; }
      .actions label { display: inline-block; margin-right: 6px; } button { margin: 2px; cursor: pointer; } button[disabled] { cursor: default; } progress { width: 60%; }
      .spinner { display: inline-block; width: 12px; height: 12px; margin-right: 6px; border: 2px solid currentColor; border-right-color: transparent; border-radius: 50%; animation: spin .8s linear infinite; vertical-align: -2px; }
      @keyframes spin { to { transform: rotate(360deg); } }
      .toasts { position: fixed; right: 16px; bottom: 16px; display: flex; flex-direction: column; gap: 8px; max-width: 520px; z-index: 10; }
      .toast { display: flex; gap: 8px; align-items: center; padding: 10px 12px; border-radius: 8px; box-shadow: 0 2px 8px rgba(0,0,0,.3); }
      .toast.success { background: #e8f5e9; color: #1b5e20; } .toast.error { background: #ffebee; color: #b00020; } .toast .x { margin-left: auto; }
      ha-icon.dev { --mdc-icon-size: 20px; vertical-align: middle; } .hint { font-size: 12px; opacity: .7; }
      ul.log { max-height: 240px; overflow: auto; font-family: monospace; font-size: 12px; }
    </style>
    <h1>${t.title}</h1><p>${t.intro}</p>
    <p class="hint">${hueIconsLoaded() ? t.icons_hue : t.icons_mdi}</p>
    ${body}
    <div class="toasts">${toasts}</div>`;
    // `indeterminate` is a property only (no HTML attribute).
    this.shadowRoot.querySelectorAll("input[data-indeterminate]").forEach((b) => { b.indeterminate = true; });
  }
}

customElements.define("hue2zha-panel", Hue2ZhaPanel);
