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
    run: "3. Run", dry_run: "Simulation (dry-run)",
    start: "Start", skip: "Skip this device", retry: "Retry",
    progress: "Progress", current: "Current device", log: "Log", status: "Status", none: "—",
    to_migrate: "to migrate", skipped_n: "excluded",
    no_room: "No Hue room", room_all: "Include / exclude every device of this room", only_room: "Migrate only this room",
    only_room_title: "Exclude every other device (started devices and automatic exclusions are left as they are)",
    room_locked: "Nothing to change in this room (devices started or excluded automatically)",
    only_room_done: (r, n) => `Only “${r}”: ${n} device(s) to migrate`,
    only_room_elsewhere: (n, names) => ` (+ ${n} already started outside this room: ${names})`,
    diag: "Problem? Diagnostic report", diag_export: "Export a diagnostic report", diag_pseudo: "Pseudonymize MAC/IEEE addresses, identifiers and IP addresses",
    diag_help: "Zip with the operation logs (config/hue2zha/logs), the plan, the state and the versions. Attach it to a GitHub issue or give it to an AI agent. Hue keys and tokens are never included.",
    busy: "Working…", close: "Close", backup_done: (id) => `Backup created: ${id}`,
    errors: { confirm_skip_deleted: "Skipping needs a confirmation: the device is already deleted from the Hue bridge", no_hue: "No Philips Hue bridge available", bridge_unreachable: "Hue bridge unreachable", no_zha: "ZHA is not available",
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
    colon: ":", bar_details: "Go to Run", run_needs_plan: "Generate the plan (step 2) first: the run follows it.",
    backup_meta: (n, kib) => `${n} resources, ${kib} KB`,
    banner_sim: "SIMULATION — nothing is written to the Hue bridge, ZHA or Home Assistant",
    banner_real: "REAL MODE — devices are deleted from the Hue bridge and paired to ZHA",
    recent: "Last actions", no_current: "No device to process right now.", show_in_plan: "Show in the plan", end_simulation: "End the simulation", reset_plan: "Reset the plan",
    reset_done: "Plan reset. Click “Generate the plan” to start again from the current state.",
    sim_tag: "simulation", sim_prefix: "Simulation (nothing will be done): ",
    confirm_reset: "Reset the plan?\n\nThe plan and the run are forgotten (backups are kept). Nothing is undone on the devices: devices already removed from the Hue bridge stay removed, devices already in ZHA stay there.\n\nThen click “Generate the plan”: it starts from the current state of the bridge and of ZHA.",
    log_events: {
      transition: (e) => `${e.name}: ${I18N.en.states[e.state] || e.state}`,
      would: (e) => `${e.name}: would do`, paused: () => "Paused", done: () => "Finished",
      user_action_required: (e) => `${e.name}: action needed on the device`, join_timeout: (e) => `${e.name}: did not join ZHA in time`,
      blocked_by_failure: (e) => `${e.name}: blocked by a failure`,
    },
    tips: {
      backup: "Read every Hue bridge (GET only) and save its configuration plus the linked Home Assistant names, areas and entities to a file. Nothing is modified.",
      download: "Download this backup file (JSON)", toast_download: "Download the backup that was just created",
      use_backup: "Use this backup for the plan (each device is checked against it before being touched)",
      generate: "Build the migration plan from the bridges and Home Assistant (read only)",
      regenerate: "Rebuild the plan from the current state of the bridges and Home Assistant (your order and exclusions are lost)",
      up: "Move this device one place earlier", down: "Move this device one place later",
      excluded: "Exclude this device: it stays on the Hue bridge", keep_last: "Migrate it at the end (keeps the Hue mesh working longer)",
      details: "Show or hide what will be done for this device",
      ack: "Confirm you checked the low batteries (required before starting)",
      dry: "Simulation: nothing is written, the log describes what would be done. Uncheck it for the real migration.",
      start: "Start the migration of the devices to migrate, in the plan order", start_ends_sim: "Ends the current simulation (its results are discarded) and starts a new run with the options above",
      retry: "Put this failed device back to “pending” and try its migration again", skip: "Leave this device as it is and go on with the next one (to check by hand)",
      end_simulation: "End the simulation: its results are discarded; the real plan was never modified",
      reset_plan: "Forget the plan and the run (backups are kept). Nothing is undone on the devices.",
      goto_current: "Scroll to this device in the plan", goto_run: "Go to section 3 (Run): options, all buttons and the log", close: "Close this message", sim_tag: "State reached in the simulation (the real state is on the left)",
      pseudo: "Replace MAC/IEEE addresses, identifiers and IP addresses by tokens in the report", diagnostics: "Download a zip with the logs, the plan, the state and the versions",
      goto_ack: "Show the low-battery confirmation",
    },
    why: {
      no_hue: "no Philips Hue bridge available (see the message at the top)", no_plan: "generate the plan first", no_gesture: "only while waiting for a gesture on the device",
      not_started: "no run in progress: click Start", not_running: "only while an automatic run is running",
      not_paused: "only after a pause (or a Home Assistant restart)", running: "a run is in progress: click Pause first",
     
      failed_device: "a device failed: Retry or Skip it first", pausing: "pause requested: stops after the current action",
      run_active: "a run is in progress: continue it (Next step / Resume), or Reset the plan", no_backup: "no backup selected: create a backup first",
      low_battery_ack: "check the low batteries and tick the confirmation first", nothing_to_migrate: "nothing left to migrate (done, excluded or skipped)",
      not_current: "only for the device being migrated", mid_step: "it is in the middle of a step: continue to finish it", not_failed: "only for a failed device",
      plan_in_progress: "a real migration has started devices: finish it, or Reset the plan", no_simulation: "no simulation to end",
      not_editable: "this device has started (see its state): it can no longer be changed", run_in_progress_edit: "a run is in progress: pause it to change the plan",
      no_zha_real: "ZHA is not available: only the simulation is possible", run_options: "options are chosen before Start (end or finish the run to change them)",
    },
    err_help: {
      plan_in_progress: "A real migration is in progress. Continue it (Next step / Resume), or reset the plan (nothing is undone on the devices).",
      run_active: "A run is in progress. Continue it, or reset the plan.", no_backup: "Create a backup, then try again.",
      low_battery_ack: "Tick the low-battery confirmation in the plan, then try again.", running: "Click Pause, wait for the current action to finish, then try again.",
      failed_device: "Retry or skip the failed device.",
      not_current: "Only the current device can be skipped.", mid_step: "Continue: the device is in the middle of a step.",
      no_zha: "Set up ZHA (Settings → Devices & services), or keep the simulation.", no_hue: "Add or repair the Philips Hue integration.",
      bridge_unreachable: "Check that the bridge is powered and reachable, then try again.", timeout: "Home Assistant did not answer. If it happens again, export a diagnostic report.",
      unknown_command: "Restart Home Assistant after updating hue2zha.", default: "Export a diagnostic report and attach it to a GitHub issue (or give it to an AI agent).",
    },
    err_actions: { reset_plan: "Reset the plan", backup: "Create a backup", diagnostics: "Export a diagnostic report", goto_current: "Show the device", goto_ack: "Show the confirmation" },
    icons_hue: "Hue icons: hass-hue-icons detected.",
    icons_mdi: "Tip: install hass-hue-icons (HACS, optional) to see Hue product icons.",
    states: { pending: "pending", backup_done: "in backup", removing_from_hue: "removed from Hue", waiting_pairing: "waiting for pairing",
              joined_zha: "joined ZHA", restored: "done", failed: "failed", skipped: "skipped" },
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
    intro: "Sauvegardez la configuration Hue, relisez le plan, ajustez l'ordre, puis lancez-le en simulation (sans rien écrire) ou pour de vrai.",
    dry_banner: "Simulation : rien n'est écrit sur le bridge Hue, ZHA ou Home Assistant. Les actions sont seulement décrites dans le journal.",
    real_banner: "MODE RÉEL : les appareils seront supprimés du bridge Hue et appairés à ZHA.",
    backup: "1. Sauvegarde", create_backup: "Créer une sauvegarde", download: "Télécharger", no_backup: "Aucune sauvegarde. Elle est obligatoire avant de lancer.",
    use_backup: "Utilisée par le plan", select: "Utiliser",
    plan: "2. Plan de migration", generate: "Générer le plan", regenerate: "Régénérer", no_plan: "Pas encore de plan.",
    rooms: "Ordre des pièces", ack_low: "J'ai vérifié les piles faibles (à remplacer avant l'appairage)",
    col_order: "#", col_name: "Appareil", col_room: "Pièce", col_kind: "Type", col_battery: "Pile", col_state: "État",
    col_actions: "Ordre / options", excluded: "Exclure", keep_last: "Garder à la fin", details: "Ce qui sera fait",
    up: "Monter", down: "Descendre", drag: "Glisser pour réordonner",
    run: "3. Exécution", dry_run: "Simulation (aucune écriture)",
    start: "Lancer", skip: "Ignorer cet appareil", retry: "Réessayer",
    progress: "Progression", current: "Appareil en cours", log: "Journal", status: "Statut", none: "—",
    to_migrate: "à migrer", skipped_n: "exclus",
    no_room: "Sans pièce Hue", room_all: "Inclure / exclure tous les appareils de cette pièce", only_room: "Migrer seulement cette pièce",
    only_room_title: "Exclut tous les autres appareils (les appareils commencés et les exclusions automatiques ne bougent pas)",
    room_locked: "Rien à modifier dans cette pièce (appareils commencés ou exclus d'office)",
    only_room_done: (r, n) => `Seulement « ${r} » : ${n} appareil(s) à migrer`,
    only_room_elsewhere: (n, names) => ` (+ ${n} déjà commencé(s) hors de cette pièce : ${names})`,
    diag: "Un problème ? Rapport de diagnostic", diag_export: "Exporter un rapport de diagnostic", diag_pseudo: "Pseudonymiser les adresses MAC/IEEE, identifiants et adresses IP",
    diag_help: "Zip avec le journal des opérations (config/hue2zha/logs), le plan, l'état et les versions. Joignez-le à une issue GitHub ou donnez-le à un agent IA. Les clés Hue et jetons n'y figurent jamais.",
    busy: "En cours…", close: "Fermer", backup_done: (id) => `Sauvegarde créée : ${id}`,
    errors: { confirm_skip_deleted: "Passer demande une confirmation : l'appareil est déjà supprimé du bridge Hue", no_hue: "Aucun bridge Philips Hue disponible", bridge_unreachable: "Bridge Hue injoignable", no_zha: "ZHA n'est pas disponible",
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
    colon: "\u00a0:", bar_details: "Aller à l'exécution", run_needs_plan: "Générez d'abord le plan (étape 2) : l'exécution le suit.",
    backup_meta: (n, kib) => `${n} ressources, ${kib} Ko`,
    banner_sim: "SIMULATION — rien n'est écrit sur le bridge Hue, ZHA ou Home Assistant",
    banner_real: "MODE RÉEL — les appareils sont supprimés du bridge Hue et appairés à ZHA",
    recent: "Dernières actions", no_current: "Aucun appareil à traiter pour l'instant.", show_in_plan: "Voir dans le plan", end_simulation: "Terminer la simulation", reset_plan: "Réinitialiser le plan",
    reset_done: "Plan réinitialisé. Cliquez « Générer le plan » pour repartir de l'état actuel.",
    sim_tag: "simulation", sim_prefix: "Simulation (rien ne sera fait) : ",
    confirm_reset: "Réinitialiser le plan ?\n\nLe plan et l'exécution sont oubliés (les sauvegardes sont gardées). Rien n'est annulé sur les appareils : ceux déjà retirés du bridge Hue le restent, ceux déjà dans ZHA y restent.\n\nCliquez ensuite « Générer le plan » : il repart de l'état actuel du bridge et de ZHA.",
    log_events: {
      transition: (e) => `${e.name} : ${I18N.fr.states[e.state] || e.state}`,
      would: (e) => `${e.name} : serait fait`, paused: () => "En pause", done: () => "Terminé",
      user_action_required: (e) => `${e.name} : action à faire sur l'appareil`, join_timeout: (e) => `${e.name} : n'a pas rejoint ZHA à temps`,
      blocked_by_failure: (e) => `${e.name} : bloqué par un échec`,
    },
    tips: {
      backup: "Lit chaque bridge Hue (GET seulement) et enregistre sa configuration ainsi que les noms, zones et entités Home Assistant liés. Rien n'est modifié.",
      download: "Télécharger ce fichier de sauvegarde (JSON)", toast_download: "Télécharger la sauvegarde qui vient d'être créée",
      use_backup: "Utiliser cette sauvegarde pour le plan (chaque appareil y est vérifié avant d'être touché)",
      generate: "Construire le plan de migration à partir des bridges et de Home Assistant (lecture seule)",
      regenerate: "Reconstruire le plan à partir de l'état actuel des bridges et de Home Assistant (votre ordre et vos exclusions sont perdus)",
      up: "Avancer cet appareil d'une place", down: "Reculer cet appareil d'une place",
      excluded: "Exclure cet appareil : il reste sur le bridge Hue", keep_last: "Le migrer à la fin (garde le maillage Hue plus longtemps)",
      details: "Afficher ou masquer ce qui sera fait pour cet appareil",
      ack: "Confirmer que vous avez vérifié les piles faibles (obligatoire avant de lancer)",
      dry: "Simulation : rien n'est écrit, le journal décrit ce qui serait fait. Décochez pour la migration réelle.",
      start: "Lancer la migration des appareils à migrer, dans l'ordre du plan", start_ends_sim: "Termine la simulation en cours (ses résultats sont abandonnés) et lance une nouvelle exécution avec les options ci-dessus",
      retry: "Remettre cet appareil en échec « à faire » et retenter sa migration", skip: "Laisser cet appareil tel quel et passer au suivant (à vérifier à la main)",
      end_simulation: "Terminer la simulation : ses résultats sont abandonnés ; le plan réel n'a jamais été modifié",
      reset_plan: "Oublier le plan et l'exécution (les sauvegardes sont gardées). Rien n'est annulé sur les appareils.",
      goto_current: "Faire défiler jusqu'à cet appareil dans le plan", goto_run: "Aller à la section 3 (Exécution) : options, tous les boutons et le journal", close: "Fermer ce message", sim_tag: "État atteint dans la simulation (l'état réel est à gauche)",
      pseudo: "Remplacer les adresses MAC/IEEE, identifiants et adresses IP par des jetons dans le rapport", diagnostics: "Télécharger un zip avec les journaux, le plan, l'état et les versions",
      goto_ack: "Afficher la confirmation des piles faibles",
    },
    why: {
      no_hue: "aucun bridge Philips Hue disponible (voir le message en haut)", no_plan: "générez d'abord le plan", no_gesture: "seulement pendant l'attente d'un geste sur l'appareil",
      not_started: "aucune exécution en cours : cliquez Lancer", not_running: "seulement pendant une exécution automatique",
      not_paused: "seulement après une pause (ou un redémarrage de Home Assistant)", running: "une exécution est en cours : cliquez d'abord Pause",
     
      failed_device: "un appareil a échoué : réessayez-le ou ignorez-le d'abord", pausing: "pause demandée : arrêt après l'action en cours",
      run_active: "une exécution est en cours : continuez-la (Étape suivante / Reprendre) ou réinitialisez le plan", no_backup: "aucune sauvegarde choisie : créez d'abord une sauvegarde",
      low_battery_ack: "vérifiez les piles faibles et cochez d'abord la confirmation", nothing_to_migrate: "plus rien à migrer (terminé, exclu ou ignoré)",
      not_current: "seulement pour l'appareil en cours de migration", mid_step: "il est au milieu d'une étape : continuez pour la terminer", not_failed: "seulement pour un appareil en échec",
      plan_in_progress: "une migration réelle a commencé des appareils : terminez-la, ou réinitialisez le plan (Réinitialiser)", no_simulation: "aucune simulation à terminer",
      not_editable: "cet appareil a commencé (voir son état) : il n'est plus modifiable", run_in_progress_edit: "une exécution est en cours : mettez en pause pour modifier le plan",
      no_zha_real: "ZHA n'est pas disponible : seule la simulation est possible", run_options: "les options se choisissent avant Lancer (terminez l'exécution pour les changer)",
    },
    err_help: {
      plan_in_progress: "Une migration réelle est en cours. Continuez-la (Étape suivante / Reprendre), ou réinitialisez le plan (rien n'est annulé sur les appareils).",
      run_active: "Une exécution est en cours. Continuez-la, ou réinitialisez le plan.", no_backup: "Créez une sauvegarde, puis réessayez.",
      low_battery_ack: "Cochez la confirmation des piles faibles dans le plan, puis réessayez.", running: "Cliquez Pause, attendez la fin de l'action en cours, puis réessayez.",
      failed_device: "Réessayez ou ignorez l'appareil en échec.",
      not_current: "Seul l'appareil en cours peut être ignoré.", mid_step: "Continuez : l'appareil est au milieu d'une étape.",
      no_zha: "Configurez ZHA (Paramètres → Appareils et services), ou restez en simulation.", no_hue: "Ajoutez ou réparez l'intégration Philips Hue.",
      bridge_unreachable: "Vérifiez que le bridge est alimenté et joignable, puis réessayez.", timeout: "Home Assistant n'a pas répondu. Si cela se reproduit, exportez un rapport de diagnostic.",
      unknown_command: "Redémarrez Home Assistant après la mise à jour de hue2zha.", default: "Exportez un rapport de diagnostic et joignez-le à une issue GitHub (ou donnez-le à un agent IA).",
    },
    err_actions: { reset_plan: "Réinitialiser le plan", backup: "Créer une sauvegarde", diagnostics: "Exporter un rapport de diagnostic", goto_current: "Voir l'appareil", goto_ack: "Voir la confirmation" },
    icons_hue: "Icônes Hue : hass-hue-icons détecté.",
    icons_mdi: "Astuce : installez hass-hue-icons (HACS, facultatif) pour voir les icônes des produits Hue.",
    states: { pending: "à faire", backup_done: "sauvegardé", removing_from_hue: "retiré de Hue", waiting_pairing: "attente d'appairage",
              joined_zha: "dans ZHA", restored: "terminé", failed: "échec", skipped: "ignoré" },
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

// Section 3 (two loops: one card per device, then a stepper of its steps). Merged into I18N below.
const RUN_I18N = {
  en: {
    start: "Start", skip: "Skip", retry: "Retry",
    start_blocked: (label) => `“${label}” is disabled:`,
    start_why: {
      low_battery_ack: (n, th, list) => `Tick the low-battery check: ${n} device(s) under ${th} %: ${list}. Replace the batteries before pairing if you can.`,
      no_backup: "Create a backup first (section 1), or select one: it is required before starting.",
      nothing_to_migrate: "Nothing left to migrate: every device is done, excluded or skipped. Include a room or a device in the plan (section 2).",
      run_active: "A migration is in progress: finish it (or skip the current device), or reset the plan.",
    },
    start_fix: { low_battery_ack: "Show it in the plan", no_backup: "Create a backup", nothing_to_migrate: "Show the plan", run_active: "Reset the plan" },
    batch_title: (n) => `REAL MODE — migrate ${n} device(s)?`,
    batch_intro: "Each device below is deleted from the Hue bridge (DELETE) before being paired to ZHA. They follow one another without asking again: only a physical gesture (“Action required” block) waits for you. The automations apply by themselves, never replacing yours: new ones created, matching ones adopted, a different one of yours kept as is (recap at the end).",
    batch_step: "Step by step", batch_step_hint: "pause before each device and to validate each device's automations",
    step_paused: "Step by step: check, then “Migrate this device” for the next one.",
    recap_title: (done, n) => `Batch finished: ${done} / ${n} device(s)`, recap_stopped: "stopped on request",
    recap_created: (n) => `Created (${n})`, recap_adopted: (n) => `Adopted (${n})`, recap_left: (n) => `Left as is (${n})`,
    recap_none: "No automation to create for these devices.", recap_existing: "existing",
    recap_reasons: { not_loaded: "written, then refused by Home Assistant when automations were reloaded: see the Home Assistant log",
      conflict: "an automation of yours already uses this remote, and differs: kept, nothing replaced or disabled",
                     different: "the automation already in Home Assistant was changed: kept as is",
                     helpers_missing: "helpers missing: to create from the review" },
    recap_review: "Review the automations",
    batch_stop_hint: "You can stop between two devices with “Stop after this device”.",
    batch_all: (n) => `Migrate the ${n} devices`, batch_one: (name) => `Only “${name}”`, batch_single: "Migrate this device", batch_cancel: "Cancel",
    batch_gesture: "gesture needed", batch_auto: "joins by itself", batch_resume: "continues where it stopped",
    batch_stop: "Stop after this device", batch_stopping: "Stops after this device", batch_progress: (i, n) => `Batch ${i} / ${n}`,
    migrate_this: "Migrate this device", resume_this: "Continue this device", skip_this: "Skip",
    stop_wait: "Stop waiting", wait_again: "Retry pairing", gesture_reminder: "Gesture for this model:", create_rules: "Create these automations", rules_later: "Later",
    device_n: (n, m) => `Device ${n} / ${m}`, pairing_label: "Pairing", queue_done: "Done", queue_next: "Next", more_n: (n) => `+${n}`,
    pairing_short: { hue_delete_resets: "automatic (the light resets itself)", reset_button_back: "reset button on the back (10 s)",
      reset_button_battery: "reset button in the battery compartment (10 s)", manufacturer_reset: "manufacturer's reset", not_supported: "not supported" },
    step_names: { check_backup: "Check the backup", remove_from_hue: "Delete from the Hue bridge", permit_join: "Open ZHA pairing",
      wait_join: "Pairing (detected automatically)", restore: "Name, area, entity IDs", settings: "Hue settings (power-on, sensitivity)",
      rules: "Button and motion automations", verify: "Final check" },
    step_status: { todo: "to do", active: "in progress", done: "done", failed: "failed", timeout: "not detected in time", skipped: "nothing to do / later", simulated: "simulated" },
    human: { confirm: "your confirmation", gesture: "your gesture on the device", review: "your validation" },
    auto: { api: "automatic: Hue bridge API (confirmed by your Migrate click)" },
    cta_title: "Action required", cta_detect: "Detected automatically as soon as ZHA sees the device; this step only turns green then.",
    cta_detect_sim: "Simulation: nothing happens on the device; click below to simulate the join.",
    gesture_done_real: "I did it — open pairing again", gesture_done_sim: "Done (simulated)",
    gesture_reported: "Pairing opened again; still waiting for ZHA to see the device.",
    wait_left: (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")} left`, wait_over: "time is up",
    wait_auto: "Nothing to click: as soon as ZHA sees the device, the next steps run by themselves.",
    gesture_now: "Do this now on the device:",
    timeout_msg: (it) => `“${it.name}” was not seen in ZHA in time. Check the pairing (distance, reset), then Retry pairing: pairing reopens, nothing is deleted again.`,
    stopped_msg: "Waiting stopped. Retry pairing when ready, or Skip the device.",
    failed_msg: (step, err) => `Failed at “${step}”: ${err || "?"}`,
    ready_real: "One click: the deletion from the Hue bridge is confirmed, then everything runs until the pairing, detected automatically.",
    ready_sim: "Simulation: one click runs every step; the pairing is simulated after a few seconds.",
    review_title: (n) => `${n} automation(s) to recreate`, review_intro: "Generated from the Hue rules of this device. Check, then create them (or later: they stay available below).",
    review_zha: "triggered by the ZHA device", review_hue: "the source stays on Hue (hue_event): only the migrated lights are driven",
    review_helpers: (n) => `${n} helper(s) created if missing (cycle index, windows in seconds — adjustable in Settings > Helpers)`,
    review_devices: "Devices", review_scenes: (n) => `${n} scene(s) generated`, review_notes: "To know",
    yaml: "YAML (automation and scenes)",
    notes: { smart_scene_approx: "Hue smart scene: replaced by the scene of the current time slot.", dynamic_scene_static: "Dynamic scene: recreated as a static scene.",
      light_entity_unknown: "A light has no known entity: it is left out.", scene_effects_dropped: "Scene effects (candle, fire…) are not recreated.",
      dim_alternate_approx: "Long press: dims up or down depending on the current brightness (approximation of Hue alternating).",
      scene_cycle_first_only: "Scene cycle: only the first scene is recalled.", zha_trigger_to_check: "Button trigger to check in the automation editor.",
      long_press_repeats_in_zha: "Long press repeats while held, as on Hue.", device_id_placeholder: "A device is not known yet: replace the placeholder before enabling.",
      motion_entity_unknown: "The motion entity is unknown: to fix by hand.", daylight_offset_ignored: "Hue daylight margin (offset) ignored: only the darkness threshold is used.",
      scene_cycle_restart_approx: "Scene cycle: lights on → next scene, lights off → first scene (Hue behaviour assumed, not checked).",
      sunset_needs_sun: "A time slot starts at sunset: needs the Sun integration (sun.sun).",
      smart_scene_weekdays_approx: "Smart scene with per-day schedules: only the first schedule is used.",
      wake_up_sunrise_approx: "Sunrise wake-up: brightness fade only, without the sunrise colours.",
      hue_rule_disabled: "Disabled in the Hue app: listed only, never created.",
      motion_manual_lights: "Lights already on (switched on by hand) are neither changed nor switched off by the sensor, as on Hue (assumed).",
      illuminance_entity_unknown: "Light level entity unknown: the darkness condition is left out.",
      rwl_off_toggle: "Off: switches off, or back on with the last scene (as observed on the real remote).",
      powerup_color_xy_unsupported: "Power-on colour (xy) cannot be set in ZHA: the previous colour is kept." },
    note_unsupported: (code) => `Not reproduced: ${code}`,
    done_real: "Every device of the plan is processed.", done_sim: "Simulation finished: nothing was changed.",
    leftovers_title: "Left on the Hue bridge", leftovers_help: "Hue rooms/zones without devices and scenes of those groups: delete them in the Hue app when you no longer need them.",
    empty_groups: "Empty rooms / zones", orphan_scenes: "Orphan scenes",
    migrated_title: "Devices already migrated", reapply_settings: "Re-apply the Hue settings", rules_list: "Automations of the migrated devices",
    rules_created: "created", rules_disabled: "disabled on Hue", rules_create_one: "Create",
    behaviors_unsupported: "Hue automations not recreated", behavior_reasons: { leaving_home_unsupported: "leaving home: needs presence detection, to redo by hand", behavior_unsupported: "kind not supported" }, rules_none: "No Hue rule to recreate.",
    confirm_reapply: "Write the Hue settings from the backup (power-on behaviour, motion sensitivity) on every migrated device?",
    confirm_rules: (names) => `Create these automations and scenes in Home Assistant?\n\n${names.join("\n")}\n\nAn automation with the same id is replaced.`,
    reapplied: (n) => `Settings written on ${n} device(s)`, rules_done: (n) => `${n} automation(s) created`,
    log_events: {
      start: (e) => `Run started (${e.detail && e.detail.dry_run ? "simulation" : "REAL"})`, device_start: (e) => `${e.name}: started`,
      joined: (e) => `${e.name}: detected in ZHA`, join_timeout: (e) => `${e.name}: not seen in ZHA in time`, wait_stopped: (e) => `${e.name}: waiting stopped`,
      rules_review: (e) => `${e.name}: automations to validate`, rules_created: (e) => `${e.name}: automations created`, rules_later: (e) => `${e.name}: automations for later`,
      device_done: (e) => `${e.name}: done`, done: () => "Finished",
    },
    run_status: { idle: "idle", ready: "waiting for your click", running: "running", timeout: "pairing not detected", review: "automations to validate",
      failed: "failed", done: "done" },
    run_help: {
      idle: "Nothing has started. Check the plan, then Start (a simulation first is recommended).",
      ready: "Click “Migrate this device” (or Skip it).", running: "Running: the next steps chain by themselves.",
      timeout: "Pairing not detected: Retry pairing (or Skip the device).", review: "Check the automations, then Create them (or Later).",
      failed: "A step failed: Retry (it resumes at that step) or Skip the device.", done: "Finished.",
      done_sim: "Simulation finished: nothing was changed. End the simulation, or uncheck Simulation and Start the real migration.",
      restart: "Home Assistant restarted: nothing continues without you. Click to continue this device.",
    },
    tips: { goto_plan: "Scroll to the plan (section 2)", goto_backup: "Scroll to the backups (section 1)", batch_stop: "Finish the current device, then stop the batch (never in the middle of a device)",
      batch_all: "Confirm once: every listed device is deleted from the bridge then paired, one after the other", batch_one: "Only the first device (a batch of one)", batch_cancel: "Close, nothing is done",
      migrate: "Run every step of this device; only the pairing gesture (if any) needs you", migrate_resume: "Continue this device from its current step",
      wait_again: "Retry pairing: reopen ZHA pairing and wait again (nothing is deleted again)", stop: "Stop waiting for the pairing", gesture_done: "Say the gesture is done: in simulation it stands for the join; for real it reopens pairing, the step ends only when ZHA sees the device", skip_current: "Leave this device as it is and go to the next one",
      create_rules: "Create the scenes and the automation(s) shown above in Home Assistant", rules_later: "Do not create them now (they stay available in “Automations of the migrated devices”)",
      reapply: "Write the settings saved in the backup again on the migrated devices", rules_list: "Show the automations generated for the devices migrated so far" },
    why: { no_batch: "no batch in progress", batch_stopping: "already stops after this device", not_running: "only while a device is being migrated",
      not_waiting: "only while waiting for the pairing", no_review: "no automation to validate", review: "validate the automations first (Create or Later)",
      confirm_remove_required: "the deletion from the Hue bridge must be confirmed", running: "a device is being migrated: wait for it",
      helpers_missing: "the helpers of the automation are missing", not_started: "click Start first", failed_device: "a device failed: Retry or Skip it first" },
    err_help: { confirm_skip_deleted: "This device is already deleted from the Hue bridge: use the Skip button again and confirm.", helpers_missing: "Click Create again: the panel creates the missing helpers first.", confirm_remove_required: "Click “Migrate this device” and confirm the deletion.", running: "Wait for the current device.", review: "Create the automations or click Later." },
    states: { configured: "settings restored" },
    skip_title: (name) => `“${name}” is already off the Hue bridge`,
    skip_deleted_msg: (name) => `“${name}” is already deleted from the Hue bridge. If you skip it, it will be in neither network (Hue or ZHA) until you pair it to ZHA by hand.`,
    skip_anyway: "Skip anyway", skip_cancel: "Cancel",
    orphan: "deleted from Hue, not in ZHA", requeue: "Put back in the queue",
    issues_title: (n) => `To check (${n})`, issues_short: "to check", issues_recap: (n) => `Devices to check (${n})`,
    issues: {
      entity_ids_manual: (i) => `Entity IDs to rename by hand: ${(i.ids || []).join(", ")}`,
      entity_id_conflicts: (i) => `Entity ID not restored, already used: ${(i.pairs || []).map((x) => `${x.from} → ${x.to}`).join(", ")}`,
      name_not_applied: (i) => `Name not applied: expected “${i.expected}”`,
      area_not_applied: (i) => `Area not applied: expected “${i.expected}”`,
      settings_failed: (i) => `Hue settings not written: ${i.error}`,
      settings_mismatch: (i) => `Settings read back different from the backup: ${(i.names || []).join(", ")}`,
      light_state_not_restored: (i) => `Light state not restored: ${i.error}`,
      rules_not_loaded: (i) => `Automations not loaded: ${(i.ids || []).join(", ")}`,
    },
    where_hue: "The device is still on the Hue bridge: nothing was deleted. Retry, or Skip to leave it on Hue.",
    where_removed: "The device is already deleted from the Hue bridge and not in ZHA yet. Retry to continue its pairing; if you skip it, it will be in neither network.",
    done_n: (n) => `${n} done`, all_done: (n, m) => `${n} / ${m} done`,
    tips_more: { skip_ok: "Skip this device: it stays deleted from the Hue bridge and is not paired to ZHA", skip_cancel: "Close, the device stays in the queue",
      requeue: "Put this device back in the migration queue: it resumes where it stopped" },
  },
  fr: {
    start: "Lancer", skip: "Passer", retry: "Réessayer",
    start_blocked: (label) => `« ${label} » est désactivé :`,
    start_why: {
      low_battery_ack: (n, th, list) => `Cochez la vérification des piles faibles : ${n} appareil(s) sous ${th} % : ${list}. Remplacez les piles avant l'appairage si possible.`,
      no_backup: "Créez d'abord une sauvegarde (section 1) ou choisissez-en une : elle est obligatoire avant de lancer.",
      nothing_to_migrate: "Plus rien à migrer : tous les appareils sont terminés, exclus ou passés. Incluez une pièce ou un appareil dans le plan (section 2).",
      run_active: "Une migration est en cours : terminez-la (ou passez l'appareil en cours), ou réinitialisez le plan.",
    },
    start_fix: { low_battery_ack: "Voir dans le plan", no_backup: "Créer une sauvegarde", nothing_to_migrate: "Voir le plan", run_active: "Réinitialiser le plan" },
    batch_title: (n) => `MODE RÉEL — migrer ${n} appareil(s) ?`,
    batch_intro: "Chaque appareil ci-dessous est supprimé du bridge Hue (DELETE) avant d'être appairé à ZHA. Ils s'enchaînent sans redemander : seul un geste physique (bloc « Action requise ») vous attend. Les automatisations s'appliquent seules, sans jamais remplacer les vôtres : nouvelles créées, identiques adoptées, une des vôtres différente gardée telle quelle (récapitulatif à la fin).",
    batch_step: "Pas à pas", batch_step_hint: "pause avant chaque appareil et pour valider les automatisations de chaque appareil",
    step_paused: "Pas à pas : vérifiez, puis « Migrer cet appareil » pour le suivant.",
    recap_title: (done, n) => `Lot terminé : ${done} / ${n} appareil(s)`, recap_stopped: "arrêté à votre demande",
    recap_created: (n) => `Créées (${n})`, recap_adopted: (n) => `Adoptées (${n})`, recap_left: (n) => `Laissées telles quelles (${n})`,
    recap_none: "Aucune automatisation à créer pour ces appareils.", recap_existing: "existante",
    recap_reasons: { not_loaded: "écrite, puis refusée par Home Assistant au rechargement des automatisations : voir le journal de Home Assistant",
      conflict: "une de vos automatisations utilise déjà cette télécommande, et diffère : gardée, rien remplacé ni désactivé",
                     different: "l'automatisation déjà dans Home Assistant a été modifiée : gardée telle quelle",
                     helpers_missing: "entrées d'aide manquantes : à créer depuis la révision" },
    recap_review: "Réviser les automatisations",
    batch_stop_hint: "Vous pouvez arrêter entre deux appareils avec « Arrêter après cet appareil ».",
    batch_all: (n) => `Migrer les ${n} appareils`, batch_one: (name) => `Seulement « ${name} »`, batch_single: "Migrer cet appareil", batch_cancel: "Annuler",
    batch_gesture: "geste requis", batch_auto: "rejoint seul", batch_resume: "reprend où il s'était arrêté",
    batch_stop: "Arrêter après cet appareil", batch_stopping: "S'arrête après cet appareil", batch_progress: (i, n) => `Lot ${i} / ${n}`,
    migrate_this: "Migrer cet appareil", resume_this: "Continuer cet appareil", skip_this: "Passer",
    stop_wait: "Arrêter d'attendre", wait_again: "Relancer l'appairage", gesture_reminder: "Geste pour ce modèle :", create_rules: "Créer ces automatisations", rules_later: "Plus tard",
    device_n: (n, m) => `Appareil ${n} / ${m}`, pairing_label: "Appairage", queue_done: "Faits", queue_next: "Ensuite", more_n: (n) => `+${n}`,
    pairing_short: { hue_delete_resets: "automatique (la lampe se réinitialise)", reset_button_back: "bouton reset au dos (10 s)",
      reset_button_battery: "bouton reset sous la pile (10 s)", manufacturer_reset: "reset du fabricant", not_supported: "non géré" },
    step_names: { check_backup: "Vérifier la sauvegarde", remove_from_hue: "Supprimer du bridge Hue", permit_join: "Ouvrir l'appairage ZHA",
      wait_join: "Appairage (détecté automatiquement)", restore: "Nom, pièce, entity_id", settings: "Réglages Hue (rallumage, sensibilité)",
      rules: "Automatisations boutons et capteur", verify: "Vérification finale" },
    step_status: { todo: "à faire", active: "en cours", done: "fait", failed: "échec", timeout: "pas détecté à temps", skipped: "rien à faire / plus tard", simulated: "simulé" },
    human: { confirm: "votre confirmation", gesture: "votre geste sur l'appareil", review: "votre validation" },
    auto: { api: "automatique : API du bridge Hue (confirmée par votre clic Migrer)" },
    cta_title: "Action requise", cta_detect: "Détecté automatiquement dès que ZHA voit l'appareil ; l'étape ne passe au vert qu'à ce moment.",
    cta_detect_sim: "Simulation : rien ne se passe sur l'appareil ; cliquez ci-dessous pour simuler l'appairage.",
    gesture_done_real: "C'est fait — rouvrir l'appairage", gesture_done_sim: "C'est fait (simulé)",
    gesture_reported: "Appairage rouvert ; toujours en attente que ZHA voie l'appareil.",
    wait_left: (s) => `encore ${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`, wait_over: "délai écoulé",
    wait_auto: "Rien à cliquer : dès que ZHA voit l'appareil, la suite s'enchaîne toute seule.",
    gesture_now: "Faites maintenant sur l'appareil :",
    timeout_msg: (it) => `« ${it.name} » n'a pas été vu dans ZHA à temps. Vérifiez l'appairage (distance, reset), puis « Relancer l'appairage » : l'appairage est rouvert, rien n'est supprimé une deuxième fois.`,
    stopped_msg: "Attente arrêtée. « Relancer l'appairage » quand vous êtes prêt, ou passez l'appareil.",
    failed_msg: (step, err) => `Échec à l'étape « ${step} » : ${err || "?"}`,
    ready_real: "Un seul clic : la suppression du bridge Hue est confirmée, puis tout s'enchaîne jusqu'à l'appairage, détecté automatiquement.",
    ready_sim: "Simulation : un clic enchaîne toutes les étapes ; l'appairage est simulé après quelques secondes.",
    review_title: (n) => `${n} automatisation(s) à recréer`, review_intro: "Générées depuis les règles Hue de cet appareil. Vérifiez, puis créez-les (ou plus tard : elles restent disponibles plus bas).",
    review_zha: "déclenchée par l'appareil ZHA", review_hue: "la source reste sur Hue (hue_event) : seules les lampes migrées sont pilotées",
    review_helpers: (n) => `${n} entrée(s) d'aide créée(s) si absentes (index du cycle, fenêtres en secondes — réglables dans Paramètres > Entrées)`,
    review_devices: "Appareils", review_scenes: (n) => `${n} scène(s) générée(s)`, review_notes: "À savoir",
    yaml: "YAML (automatisation et scènes)",
    notes: { smart_scene_approx: "Scène intelligente Hue : remplacée par la scène de la plage horaire en cours.", dynamic_scene_static: "Scène dynamique : recréée en scène fixe.",
      light_entity_unknown: "Une lampe n'a pas d'entité connue : elle est laissée de côté.", scene_effects_dropped: "Les effets de scène (bougie, feu…) ne sont pas recréés.",
      dim_alternate_approx: "Appui long : monte ou baisse selon la luminosité actuelle (approximation de l'alternance Hue).",
      scene_cycle_first_only: "Cycle de scènes : seule la première scène est rappelée.", zha_trigger_to_check: "Déclencheur du bouton à vérifier dans l'éditeur d'automatisations.",
      long_press_repeats_in_zha: "L'appui long se répète tant qu'on maintient, comme sur Hue.", device_id_placeholder: "Un appareil n'est pas encore connu : remplacez l'emplacement réservé avant d'activer.",
      motion_entity_unknown: "Entité de mouvement inconnue : à corriger à la main.", daylight_offset_ignored: "Marge de luminosité Hue (offset) ignorée : seul le seuil d'obscurité est utilisé.",
      scene_cycle_restart_approx: "Cycle de scènes : lampes allumées → scène suivante, éteintes → première scène (comportement Hue supposé, non vérifié).",
      sunset_needs_sun: "Une plage commence au coucher du soleil : nécessite l'intégration Soleil (sun.sun).",
      smart_scene_weekdays_approx: "Scène intelligente avec horaires par jour : seul le premier horaire est utilisé.",
      wake_up_sunrise_approx: "Réveil « lever de soleil » : montée de luminosité seulement, sans les couleurs.",
      hue_rule_disabled: "Désactivée dans l'app Hue : listée seulement, jamais créée.",
      motion_manual_lights: "Lampes déjà allumées (à la main) : le capteur ne les change pas et ne les éteint pas, comme sur Hue (supposé).",
      illuminance_entity_unknown: "Entité de luminosité inconnue : la condition d'obscurité est omise.",
      rwl_off_toggle: "Off : éteint, ou rallume la dernière scène (constaté sur la vraie télécommande).",
      powerup_color_xy_unsupported: "Couleur au rallumage (xy) impossible dans ZHA : la couleur précédente est gardée." },
    note_unsupported: (code) => `Non reproduit : ${code}`,
    done_real: "Tous les appareils du plan sont traités.", done_sim: "Simulation terminée : rien n'a été modifié.",
    leftovers_title: "Restes sur le bridge Hue", leftovers_help: "Pièces/zones Hue sans appareil et scènes de ces groupes : supprimez-les dans l'app Hue quand vous n'en avez plus besoin.",
    empty_groups: "Pièces / zones vides", orphan_scenes: "Scènes orphelines",
    migrated_title: "Appareils déjà migrés", reapply_settings: "Réappliquer les réglages Hue", rules_list: "Automatisations des appareils migrés",
    rules_created: "créée", rules_disabled: "désactivée sur Hue", rules_create_one: "Créer",
    behaviors_unsupported: "Automatisations Hue non recréées", behavior_reasons: { leaving_home_unsupported: "départ du domicile : demande une détection de présence, à refaire à la main", behavior_unsupported: "type non pris en charge" }, rules_none: "Aucune règle Hue à recréer.",
    confirm_reapply: "Écrire les réglages Hue de la sauvegarde (comportement au rallumage, sensibilité) sur tous les appareils migrés ?",
    confirm_rules: (names) => `Créer ces automatisations et scènes dans Home Assistant ?\n\n${names.join("\n")}\n\nUne automatisation de même id est remplacée.`,
    reapplied: (n) => `Réglages écrits sur ${n} appareil(s)`, rules_done: (n) => `${n} automatisation(s) créée(s)`,
    log_events: {
      start: (e) => `Exécution lancée (${e.detail && e.detail.dry_run ? "simulation" : "RÉEL"})`, device_start: (e) => `${e.name} : démarré`,
      joined: (e) => `${e.name} : détecté dans ZHA`, join_timeout: (e) => `${e.name} : pas vu dans ZHA à temps`, wait_stopped: (e) => `${e.name} : attente arrêtée`,
      rules_review: (e) => `${e.name} : automatisations à valider`, rules_created: (e) => `${e.name} : automatisations créées`, rules_later: (e) => `${e.name} : automatisations pour plus tard`,
      device_done: (e) => `${e.name} : terminé`, done: () => "Terminé",
    },
    run_status: { idle: "inactif", ready: "attend votre clic", running: "en cours", timeout: "appairage non détecté", review: "automatisations à valider",
      failed: "échec", done: "terminé" },
    run_help: {
      idle: "Rien n'a commencé. Vérifiez le plan, puis Lancer (une simulation d'abord est conseillée).",
      ready: "Cliquez « Migrer cet appareil » (ou passez-le).", running: "En cours : les étapes suivantes s'enchaînent seules.",
      timeout: "Appairage non détecté : « Relancer l'appairage » (ou passez l'appareil).", review: "Vérifiez les automatisations, puis Créer (ou Plus tard).",
      failed: "Une étape a échoué : Réessayer (reprend à cette étape) ou passez l'appareil.", done: "Terminé.",
      done_sim: "Simulation terminée : rien n'a été modifié. Terminez la simulation, ou décochez Simulation et lancez la vraie migration.",
      restart: "Home Assistant a redémarré : rien ne continue sans vous. Cliquez pour continuer cet appareil.",
    },
    tips: { goto_plan: "Aller au plan (section 2)", goto_backup: "Aller aux sauvegardes (section 1)", batch_stop: "Termine l'appareil en cours, puis arrête le lot (jamais au milieu d'un appareil)",
      batch_all: "Une seule confirmation : chaque appareil listé est supprimé du bridge puis appairé, l'un après l'autre", batch_one: "Seulement le premier appareil (un lot de 1)", batch_cancel: "Fermer, rien n'est fait",
      migrate: "Enchaîne toutes les étapes de cet appareil ; seul le geste d'appairage (s'il y en a un) vous attend", migrate_resume: "Continue cet appareil à partir de son étape actuelle",
      wait_again: "Relancer l'appairage : rouvre l'appairage ZHA et attend encore (rien n'est supprimé une deuxième fois)", stop: "Arrêter d'attendre l'appairage", gesture_done: "Signaler le geste fait : en simulation il tient lieu d'appairage ; en réel il rouvre l'appairage, l'étape ne finit que quand ZHA voit l'appareil", skip_current: "Laisser cet appareil tel quel et passer au suivant",
      create_rules: "Crée dans Home Assistant les scènes et automatisation(s) affichées ci-dessus", rules_later: "Ne pas les créer maintenant (elles restent dans « Automatisations des appareils migrés »)",
      reapply: "Réécrit sur les appareils migrés les réglages enregistrés dans la sauvegarde", rules_list: "Affiche les automatisations générées pour les appareils déjà migrés" },
    why: { no_batch: "aucun lot en cours", batch_stopping: "s'arrête déjà après cet appareil", not_running: "seulement pendant la migration d'un appareil",
      not_waiting: "seulement pendant l'attente de l'appairage", no_review: "aucune automatisation à valider", review: "validez d'abord les automatisations (Créer ou Plus tard)",
      confirm_remove_required: "la suppression du bridge Hue doit être confirmée", running: "un appareil est en cours de migration : attendez-le",
      helpers_missing: "les entrées d'aide de l'automatisation manquent", not_started: "cliquez d'abord Lancer", failed_device: "un appareil a échoué : réessayez-le ou passez-le" },
    err_help: { confirm_skip_deleted: "Cet appareil est déjà supprimé du bridge Hue : cliquez à nouveau Passer et confirmez.", helpers_missing: "Cliquez à nouveau Créer : le panneau crée d'abord les entrées d'aide manquantes.", confirm_remove_required: "Cliquez « Migrer cet appareil » et confirmez la suppression.", running: "Attendez la fin de l'appareil en cours.", review: "Créez les automatisations ou cliquez Plus tard." },
    states: { configured: "réglages repris" },
    skip_title: (name) => `« ${name} » n'est déjà plus sur le bridge Hue`,
    skip_deleted_msg: (name) => `« ${name} » est déjà supprimé du bridge Hue. Si vous le passez, il ne sera dans aucun des deux réseaux (Hue ou ZHA) tant que vous ne l'aurez pas appairé à ZHA à la main.`,
    skip_anyway: "Passer quand même", skip_cancel: "Annuler",
    orphan: "supprimé de Hue, pas dans ZHA", requeue: "Remettre dans la file",
    issues_title: (n) => `À vérifier (${n})`, issues_short: "à vérifier", issues_recap: (n) => `Appareils à vérifier (${n})`,
    issues: {
      entity_ids_manual: (i) => `Entity ID à renommer à la main : ${(i.ids || []).join(", ")}`,
      entity_id_conflicts: (i) => `Entity ID non repris, déjà utilisé : ${(i.pairs || []).map((x) => `${x.from} → ${x.to}`).join(", ")}`,
      name_not_applied: (i) => `Nom non appliqué : « ${i.expected} » attendu`,
      area_not_applied: (i) => `Pièce non appliquée : « ${i.expected} » attendue`,
      settings_failed: (i) => `Réglages Hue non écrits : ${i.error}`,
      settings_mismatch: (i) => `Réglages relus différents de la sauvegarde : ${(i.names || []).join(", ")}`,
      light_state_not_restored: (i) => `État de la lampe non rétabli : ${i.error}`,
      rules_not_loaded: (i) => `Automatisations non chargées : ${(i.ids || []).join(", ")}`,
    },
    where_hue: "L'appareil est toujours sur le bridge Hue : rien n'a été supprimé. Réessayez, ou passez-le pour le laisser sur Hue.",
    where_removed: "L'appareil est déjà supprimé du bridge Hue et pas encore dans ZHA. Réessayez pour reprendre son appairage ; si vous le passez, il ne sera dans aucun des deux réseaux.",
    done_n: (n) => `${n} fait(s)`, all_done: (n, m) => `${n} / ${m} fait(s)`,
    tips_more: { skip_ok: "Passer cet appareil : il reste supprimé du bridge Hue et n'est pas appairé à ZHA", skip_cancel: "Fermer, l'appareil reste dans la file",
      requeue: "Remettre cet appareil dans la file de migration : il reprend là où il s'était arrêté" },
  },
};
// Audit of a backup vs current Home Assistant, and the idempotent actions (never a second automation on a remote).
const AUDIT_I18N = {
  en: {
    audit_title: "Audit: backup vs current Home Assistant",
    audit_intro: "Compares a backup (an old one too) with what exists now in Home Assistant: devices, settings, automations, scenes. Works even if the Hue bridge is empty or gone: the backup is the only source. Nothing is written until you click an action.",
    audit_pick: "Backup", audit_import: "Import a backup file (JSON)", audit_run: "Run the audit", audit_plan: "Generate the plan from this backup",
    audit_devices: "Devices", audit_rules: "Automations and scenes", audit_extra: "hue2zha objects in Home Assistant that the backup does not produce",
    audit_cols: { device: "Device", where: "Now", name: "Name", area: "Area", settings: "Settings" },
    audit_where: { zha: "in ZHA", hue: "still on Hue", missing: "missing" },
    audit_status: { identical: "identical", different: "different", missing: "missing", conflict: "already exists (another automation)", disabled: "disabled on Hue", not_checked: "not read" },
    audit_none: "Nothing.", audit_imported: (id) => `Backup imported: ${id}`, audit_no_backup: "No backup yet: create one or import a file.",
    audit_summary: (s) => Object.entries(s).map(([k, n]) => `${n} ${I18N.en.audit_status[k] || k}`).join(", "),
    audit_on_remote: "Already fired by this remote", audit_by_id: "same id", audit_hand_made: "made by hand / blueprint",
    audit_duplicate: (n) => `${n} automations fire on this remote: they all run. Keep only one (Adopt, Update or Replace).`,
    audit_helpers_mapped: "Your helpers reused", audit_helpers_missing: "Helpers to create",
    audit_user_added: "added by you (kept)", audit_changed: "changed", audit_removed: "missing in Home Assistant", audit_diff: "Differences (YAML, Home Assistant → generated)",
    audit_settings_ok: (n) => `${n} identical`, audit_already: "already in place",
    rule_modes: { create: "Create", adopt: "Adopt", update: "Update", replace: "Replace" },
    confirm_mode: {
      create: (a) => `Create “${a}”, its scenes and helpers in Home Assistant?\n\nAn existing scene keeps the entities you added.`,
      adopt: (a, own) => `Adopt “${own}” for “${a}”?\n\nNothing is written: your automation stays as it is.`,
      update: (a, own, kept) => `Update “${own}”?\n\nRewritten from the backup (“${a}”) under its own id, with your helpers.${kept.length ? `\nKept in the scenes (added by you): ${kept.join(", ")}` : ""}`,
      replace: (a, others, removed) => `Replace with “${a}”?\n\nDisabled (not deleted): ${others.join(", ") || "—"}${removed.length ? `\nRemoved from the scenes (added by you): ${removed.join(", ")}` : ""}`,
    },
    mode_done: (r) => `${(r.created || []).length} written, ${Object.keys(r.adopted || {}).length} adopted, ${(r.disabled || []).length} disabled${(r.conflicts || []).length ? `, ${r.conflicts.length} left (another automation on the remote: choose)` : ""}`,
    review_conflict: "Another automation already fires on this remote: “Create these automations” writes nothing for this one. Then choose Adopt / Update / Replace in “Automations of the migrated devices”.",
    tips: { audit_run: "Compare the selected backup with Home Assistant now (read only, the bridge is not read)",
      audit_plan: "Plan from the backup alone (useful when the bridge is already empty)", audit_import: "Copy a hue2zha backup file into the backups folder",
      rule_modes: { create: "Create the automation, its scenes and helpers (an existing scene keeps the entities you added)",
        adopt: "Keep your automation as it is: nothing is written, it counts as done",
        update: "Rewrite your automation under its own id with your helpers; scenes keep the entities you added (diff below)",
        replace: "Write the generated automation and disable the others on this remote; scenes as in the backup (the entities you added are listed before)" } },
  },
  fr: {
    audit_title: "Audit : sauvegarde vs Home Assistant actuel",
    audit_intro: "Compare une sauvegarde (même ancienne) avec ce qui existe maintenant dans Home Assistant : appareils, réglages, automatisations, scènes. Fonctionne même si le pont Hue est vide ou absent : la sauvegarde est la seule source. Rien n'est écrit tant que vous ne cliquez pas une action.",
    audit_pick: "Sauvegarde", audit_import: "Importer un fichier de sauvegarde (JSON)", audit_run: "Lancer l'audit", audit_plan: "Générer le plan depuis cette sauvegarde",
    audit_devices: "Appareils", audit_rules: "Automatisations et scènes", audit_extra: "Objets hue2zha présents dans Home Assistant que la sauvegarde ne produit pas",
    audit_cols: { device: "Appareil", where: "Maintenant", name: "Nom", area: "Pièce", settings: "Réglages" },
    audit_where: { zha: "dans ZHA", hue: "encore sur Hue", missing: "absent" },
    audit_status: { identical: "identique", different: "différent", missing: "manquant", conflict: "existe déjà (autre automatisation)", disabled: "désactivée sur Hue", not_checked: "non lu" },
    audit_none: "Rien.", audit_imported: (id) => `Sauvegarde importée : ${id}`, audit_no_backup: "Aucune sauvegarde : créez-en une ou importez un fichier.",
    audit_summary: (s) => Object.entries(s).map(([k, n]) => `${n} ${I18N.fr.audit_status[k] || k}`).join(", "),
    audit_on_remote: "Déjà déclenchée par cette télécommande", audit_by_id: "même id", audit_hand_made: "faite à la main / blueprint",
    audit_duplicate: (n) => `${n} automatisations se déclenchent sur cette télécommande : elles s'exécutent toutes. N'en gardez qu'une (Adopter, Mettre à jour ou Remplacer).`,
    audit_helpers_mapped: "Vos aides réutilisées", audit_helpers_missing: "Aides à créer",
    audit_user_added: "ajoutées par vous (conservées)", audit_changed: "modifiées", audit_removed: "absentes de Home Assistant", audit_diff: "Différences (YAML, Home Assistant → généré)",
    audit_settings_ok: (n) => `${n} identique(s)`, audit_already: "déjà en place",
    rule_modes: { create: "Créer", adopt: "Adopter", update: "Mettre à jour", replace: "Remplacer" },
    confirm_mode: {
      create: (a) => `Créer « ${a} », ses scènes et ses aides dans Home Assistant ?\n\nUne scène existante garde les entités que vous y avez ajoutées.`,
      adopt: (a, own) => `Adopter « ${own} » pour « ${a} » ?\n\nRien n'est écrit : votre automatisation reste telle quelle.`,
      update: (a, own, kept) => `Mettre à jour « ${own} » ?\n\nRéécrite depuis la sauvegarde (« ${a} ») sous son propre id, avec vos aides.${kept.length ? `\nConservées dans les scènes (ajoutées par vous) : ${kept.join(", ")}` : ""}`,
      replace: (a, others, removed) => `Remplacer par « ${a} » ?\n\nDésactivées (pas supprimées) : ${others.join(", ") || "—"}${removed.length ? `\nRetirées des scènes (ajoutées par vous) : ${removed.join(", ")}` : ""}`,
    },
    mode_done: (r) => `${(r.created || []).length} écrite(s), ${Object.keys(r.adopted || {}).length} adoptée(s), ${(r.disabled || []).length} désactivée(s)${(r.conflicts || []).length ? `, ${r.conflicts.length} en attente (autre automatisation sur la télécommande : à choisir)` : ""}`,
    review_conflict: "Une autre automatisation se déclenche déjà sur cette télécommande : « Créer ces automatisations » n'écrit rien pour celle-ci. Choisissez ensuite Adopter / Mettre à jour / Remplacer dans « Automatisations des appareils migrés ».",
    tips: { audit_run: "Compare la sauvegarde choisie avec Home Assistant maintenant (lecture seule, le pont n'est pas lu)",
      audit_plan: "Plan depuis la sauvegarde seule (utile quand le pont est déjà vide)", audit_import: "Copie un fichier de sauvegarde hue2zha dans le dossier des sauvegardes",
      rule_modes: { create: "Crée l'automatisation, ses scènes et ses aides (une scène existante garde les entités que vous y avez ajoutées)",
        adopt: "Garde votre automatisation telle quelle : rien n'est écrit, elle compte comme faite",
        update: "Réécrit votre automatisation sous son propre id avec vos aides ; les scènes gardent les entités ajoutées par vous (diff ci-dessous)",
        replace: "Écrit l'automatisation générée et désactive les autres sur cette télécommande ; scènes comme dans la sauvegarde (les entités ajoutées par vous sont listées avant)" } },
  },
};
const STEP_ICONS = { check_backup: "mdi:archive-check-outline", remove_from_hue: "mdi:delete-outline", permit_join: "mdi:access-point",
  wait_join: "mdi:gesture-tap-button", restore: "mdi:rename-box", settings: "mdi:tune-variant", rules: "mdi:robot-outline", verify: "mdi:check-decagram-outline" };
for (const extra of [RUN_I18N, AUDIT_I18N]) for (const lang of Object.keys(extra)) {
  for (const [k, v] of Object.entries(extra[lang])) {
    const base = I18N[lang][k];
    I18N[lang][k] = base && typeof base === "object" && typeof v === "object" && !Array.isArray(v) ? { ...base, ...v } : v;
  }
}

for (const lang of Object.keys(I18N)) { Object.assign(I18N[lang].tips, I18N[lang].tips_more); delete I18N[lang].tips_more; }

// Optional iconset hass-hue-icons (https://github.com/arallsopp/hass-hue-icons, CC BY-NC-SA 4.0,
// installed separately by the user, never shipped here): use `hue:` icons when it is registered.
const hueIconsLoaded = () => Boolean(window.customIcons && window.customIcons.hue);
const iconOf = (it) => (it.icon && it.icon.hue && hueIconsLoaded() ? it.icon.hue : (it.icon && it.icon.mdi) || "mdi:help-circle-outline");

const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

// Long operations (bridge GET, backup file) get a longer client-side timeout.
const ERR_ACTIONS = { plan_in_progress: "reset_plan", run_active: "reset_plan", no_backup: "backup", low_battery_ack: "goto_ack",
  failed_device: "goto_current", not_current: "goto_current", mid_step: "goto_current", running: "goto_run",
  review: "goto_run", confirm_remove_required: "goto_run", confirm_skip_deleted: "goto_current" };
const LONG = new Set(["backup/create", "backup/import", "audit/run", "audit/apply", "plan/generate", "run/start", "run/migrate", "run/rules_apply", "rules/list", "rules/create", "device/settings"]);

class Hue2ZhaPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._state = null;
    this._toasts = [];
    this._busy = new Set();
    this._open = new Set();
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
    root.addEventListener("keydown", (e) => this._onKey(e));
    // the layout follows the panel's own width (the sidebar takes room too), not the window's
    if (typeof ResizeObserver !== "undefined") this._ro = new ResizeObserver(() => this._fit());
    root.addEventListener("drop", (e) => this._onDrop(e));
  }

  connectedCallback() { if (this._ro) this._ro.observe(this); }

  // Phone layout under 640 px of panel width: stacked table rows, 44 px targets (attribute `compact`).
  _fit() { this.toggleAttribute("compact", this.clientWidth > 0 && this.clientWidth < 640); }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) this._init();
  }

  set narrow(_v) {}
  set panel(_v) {}

  get _lang() {
    return this._hass?.language || "en";
  }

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
    if (this._ro) this._ro.disconnect();
    if (this._unsub) this._unsub();
    clearInterval(this._timer);
    this._timer = null;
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
      if (!quiet) this._toast("error", this._errorText(e), this._errorExtra(e));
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
      this._toast("error", this._errorText(e), `<div class="help">${esc(this.t.err_help.default)}</div>`);
    } finally {
      this._busy.delete(key); this._render();
    }
  }

  // Never a dead end: every error says what to do and offers the matching button.
  _errorExtra(e) {
    const t = this.t, code = e && e.code;
    const act = ERR_ACTIONS[code] || "diagnostics";
    return `<div class="help">${esc(t.err_help[code] || t.err_help.default)}</div>`
      + this._btn(act, t.err_actions[act], { tip: t.tips[act] || t.err_actions[act] });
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
    this._toast("success", this.t.backup_done(meta.id), ` ${this._btn("download", this.t.download, { id: meta.id, tip: this.t.tips.toast_download })}`);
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
      this._toast("error", this._errorText(e), this._errorExtra(e));
    }
  }

  _roomInfo(key) {
    return (this._state?.rooms || []).find((r) => (r.room ?? "") === key);
  }

  async _onlyRoom(room, key) {
    const res = await this._call("plan/only_room", { room }, { busy: `only_room:room:${key}` });
    if (!res) return;
    // exactly the devices of this room still to migrate; started devices of other rooms are mentioned apart
    const ids = res.to_migrate || res.execution_order, items = res.plan.items;
    const inRoom = ids.filter((id) => (items[id].room ?? "") === key), elsewhere = ids.filter((id) => (items[id].room ?? "") !== key);
    this._toast("success", esc(this.t.only_room_done(room ?? this.t.no_room, inRoom.length))
      + (elsewhere.length ? esc(this.t.only_room_elsewhere(elsewhere.length, elsewhere.map((id) => items[id].name).join(", "))) : ""));
  }

  async _start(opener) {
    if (!this._dry) { this._openBatch(true, opener); return; }  // real: the batch dialog is the only confirmation
    await this._call("run/start", { dry_run: true }, { busy: "start" });
  }

  // Real mode: ONE in-panel dialog per batch (Thomas: a native confirm per device, with 50 devices, is a
  // pain; and it does not follow the theme). It lists the devices; then they chain without asking again.
  // Focus goes to Cancel, never to a button that deletes (a stray Enter must not migrate the batch). From
  // "Migrate this device" (start = false) the one-device choice is the primary one.
  _openBatch(start, opener) {
    const st = this._state, ids = st.to_migrate || st.execution_order || [];
    if (!ids.length) return;
    this._batchDlg = { start, ids, step: false };
    this._openModal(opener, "batch_cancel");
  }

  _closeBatch() { this._batchDlg = null; this._skipDlg = null; this._render(); this._focusOpener(); }

  // --- modal dialogs: focus on open, trap, Escape, focus back to the opener ---------------------------
  _ref(el) {
    const q = (v) => String(v).replace(/["\\]/g, "\\$&");
    const sel = `${el.tagName.toLowerCase()}[data-act="${q(el.dataset.act)}"]${el.dataset.id ? `[data-id="${q(el.dataset.id)}"]` : ""}`;
    return { sel, idx: [...this.shadowRoot.querySelectorAll(sel)].indexOf(el) };
  }

  _byRef(r) { return r && r.idx >= 0 ? this.shadowRoot.querySelectorAll(r.sel)[r.idx] : null; }

  _openModal(opener, focusAct) {
    this._openerRef = opener && opener.dataset && opener.dataset.act ? this._ref(opener) : null;
    this._render();
    const first = this.shadowRoot.querySelector(`.modal [data-act="${focusAct}"]`);
    if (first) first.focus();
  }

  _focusOpener() {
    const r = this._openerRef; this._openerRef = null;
    if (!r) return;
    let el = this._byRef(r);
    if (!el || el.disabled) {  // the opener is gone (the device moved on): land on the run section
      el = this.shadowRoot.getElementById("run");
      if (el) el.setAttribute("tabindex", "-1");
    }
    if (el) el.focus({ preventScroll: true });
  }

  _onKey(e) {
    const m = this.shadowRoot.querySelector(".modal");
    if (!m) return;
    if (e.key === "Escape") { e.preventDefault(); this._closeBatch(); return; }
    if (e.key !== "Tab") return;
    const f = [...m.querySelectorAll('button, input, select, a[href]')].filter((x) => !x.disabled && x.getClientRects().length);
    if (!f.length) return;
    const cur = this.shadowRoot.activeElement, i = f.indexOf(cur);
    if (e.shiftKey ? i <= 0 : i === f.length - 1 || i < 0) { e.preventDefault(); (e.shiftKey ? f[f.length - 1] : f[0]).focus(); }
  }

  _skip(id, opener) {
    if (!this._itemCtl(id, "skip").deleted) return this._call("run/skip", { item_id: id }, { busy: `skip:${id}` });
    this._skipDlg = { id };  // already off Hue: skipping leaves the device in neither network, so it is confirmed
    this._openModal(opener, "skip_cancel");
    return undefined;
  }

  async _skipOk() {
    const d = this._skipDlg;
    if (!d) return;
    this._closeBatch();
    await this._call("run/skip", { item_id: d.id, confirm_deleted: true }, { busy: `skip:${d.id}` });
  }

  _skipDialog() {
    const d = this._skipDlg;
    if (!d) return "";
    const t = this.t, it = this._item(d.id);
    if (!it) return "";
    return `<div class="modal-backdrop" data-act="skip_cancel"><div class="modal" role="dialog" aria-modal="true" aria-labelledby="skip-title" aria-describedby="skip-msg">
      <h2 id="skip-title">${esc(t.skip_title(it.name))}</h2><p id="skip-msg">${esc(t.skip_deleted_msg(it.name))}</p>
      <div class="buttons">${this._btn("skip_cancel", t.skip_cancel, { tip: t.tips.skip_cancel, cls: "primary" })}${this._btn("skip_ok", t.skip_anyway, { id: d.id, tip: t.tips.skip_ok })}</div></div></div>`;
  }

  async _batchOk(mode) {
    const dlg = this._batchDlg;
    if (!dlg) return;
    this._closeBatch();
    if (dlg.start && !(await this._call("run/start", { dry_run: false, confirm: "MIGRATE" }, { busy: "start" }))) return;
    // the helpers of the batch's automations, created now (standard API, only the missing ones): the
    // automations then apply without a review (t478u)
    if (!dlg.step) {
      let helpers = [];
      try { helpers = (await this._withTimeout(this._hass.connection.sendMessagePromise({ type: "hue2zha/batch/helpers" }), this.timeouts.default)).helpers || []; }
      catch (e) { this._report("batch/helpers", e); }
      if (helpers.length && !(await this._withHelpers([{ helpers }], "migrate"))) return;
    }
    await this._call("run/migrate", { confirm_remove: true, batch: mode, step_by_step: Boolean(dlg.step) }, { busy: "migrate" });
  }

  _batchDialog() {
    const dlg = this._batchDlg;
    if (!dlg) return "";
    const t = this.t, items = this._state.plan.items, first = items[dlg.ids[0]];
    const rows = dlg.ids.map((id) => { const it = items[id];
      return `<li class="batch-item"><ha-icon icon="${esc(iconOf(it))}"></ha-icon> <b>${esc(it.name)}</b> <small>${esc([it.room, it.model_id].filter(Boolean).join(" · "))}</small>
        <span class="tag ${it.needs_user_action ? "human" : ""}">${esc(!["pending", "backup_done"].includes(it.state) ? t.batch_resume : it.needs_user_action ? t.batch_gesture : t.batch_auto)}</span></li>`; }).join("");
    const n = dlg.ids.length;
    const all = this._btn("batch_ok", t.batch_all(n), { id: "all", tip: t.tips.batch_all, cls: dlg.start ? "primary danger" : "" });
    const one = this._btn("batch_ok", t.batch_one(first.name), { id: "one", tip: t.tips.batch_one, cls: dlg.start ? "" : "primary danger" });
    const buttons = n > 1 ? (dlg.start ? all + one : one + all)
      : this._btn("batch_ok", t.batch_single, { id: "one", tip: t.tips.batch_all, cls: "primary danger" });
    return `<div class="modal-backdrop" data-act="batch_cancel"><div class="modal" role="dialog" aria-modal="true" aria-labelledby="batch-title">
      <h2 id="batch-title">${esc(t.batch_title(n))}</h2><p>${esc(t.batch_intro)}</p>
      <ol class="batch-list">${rows}</ol><p class="hint">${esc(t.batch_stop_hint)}</p>
      <label class="batch-step"><input type="checkbox" data-act="batch_step" ${dlg.step ? "checked" : ""}> <b>${esc(t.batch_step)}</b> <small>— ${esc(t.batch_step_hint)}</small></label>
      <div class="buttons">${buttons}${this._btn("batch_cancel", t.batch_cancel, { tip: t.tips.batch_cancel })}</div></div></div>`;
  }

  // --- events ---------------------------------------------------------------------------------
  _onClick(ev) {
    const el = ev.target.closest && ev.target.closest("[data-act]");
    if (!el || el.disabled || el.tagName === "INPUT" || el.tagName === "SELECT" || el.tagName === "A") return;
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
      start: () => this._start(el),
      migrate: () => this._migrate(el),
      stop: () => this._call("run/stop", {}, { busy: "stop" }),
      batch_ok: () => this._batchOk(id),
      batch_cancel: () => { if (!el.classList.contains("modal-backdrop") || ev.target === el) this._closeBatch(); },
      skip_cancel: () => { if (!el.classList.contains("modal-backdrop") || ev.target === el) this._closeBatch(); },
      skip_ok: () => this._skipOk(),
      requeue: () => this._call("plan/flags", { item_id: id, excluded: false }, { busy: `requeue:${id}` }),
      batch_stop: () => this._call("run/batch_stop", {}, { busy: "batch_stop" }),
      gesture_done: () => this._call("run/gesture_done", {}, { busy: "gesture_done" }),
      rules_apply: () => this._applyRules(),
      rules_later: () => this._call("run/rules_later", {}, { busy: "rules_later" }),
      rules_list: () => this._loadRules(),
      rules_create: () => this._createRules([id]),
      rule_mode: () => this._ruleMode(id),
      audit_run: () => this._runAudit(),
      audit_plan: () => this._call("plan/generate", { backup_id: this._auditId() }, { busy: "audit_plan" }),
      reapply: () => this._reapply(),
      skip: () => this._skip(id, el),
      retry: () => this._call("run/retry", { item_id: id }, { busy: `retry:${id}` }),
      end_simulation: () => this._call("run/end_simulation", {}, { busy: "end_simulation" }),
      reset_plan: () => this._resetPlan(),
      goto_current: () => this._scrollTo(this._state?.run?.current, true),
      goto_run: () => { const r = this.shadowRoot.getElementById("run"); if (r) r.scrollIntoView({ behavior: "smooth", block: "start" }); },
      goto_ack: () => { const b = this.shadowRoot.querySelector('section:not(#run) [data-act="ack"]') || this.shadowRoot.querySelector('[data-act="ack"]'); if (b) { b.scrollIntoView({ block: "center" }); b.focus(); } },
      goto_plan: () => { const s = this.shadowRoot.getElementById("plan"); if (s) s.scrollIntoView({ behavior: "smooth", block: "start" }); },
      goto_backup: () => { const s = this.shadowRoot.getElementById("backup"); if (s) s.scrollIntoView({ behavior: "smooth", block: "start" }); },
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
    else if (act === "batch_step" && this._batchDlg) this._batchDlg.step = el.checked;
    else if (act === "dry") { this._dry = el.checked; this._render(); }
    else if (act === "pseudo") { this._pseudo = el.checked; }
    else if (act === "audit_backup") { this._auditBackup = el.value; this._audit = null; this._render(); }
    else if (act === "audit_import") this._importBackup(el);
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

  // Real mode: the single click on "Migrate this device" is the confirmation of the deletion from the
  // bridge (checked again by the server). The pairing gesture needs no click: it is detected.
  async _migrate(opener) {
    const v = this._runView(), mig = v.c("migrate");
    if (!v.dry && v.run.status === "ready" && !v.run.batch) { this._openBatch(false, opener); return; }  // real: one dialog for the batch
    await this._call("run/migrate", { confirm_remove: Boolean(mig.confirm_remove) }, { busy: "migrate" });  // wait again, simulation
  }

  // Helpers (input_number / input_datetime / input_boolean) used by the automations: created with the
  // standard helper API (as in Settings > Helpers), only when missing, never with an initial value.
  async _ensureHelpers(props) {
    const states = this._hass.states || {};
    const todo = [...new Map(props.flatMap((p) => p.helpers || []).map((h) => [h.entity_id, h])).values()].filter((h) => !states[h.entity_id]);
    for (const h of todo) {
      await this._withTimeout(this._hass.connection.sendMessagePromise({ type: `${h.domain}/create`, name: h.name, ...h.config }), this.timeouts.default);
      if (h.value !== null && h.value !== undefined && this._hass.callService) await this._hass.callService(h.domain, "set_value", { entity_id: h.entity_id, value: h.value });
    }
    return todo.length;
  }

  async _withHelpers(props, busy) {
    if (this._state?.run?.dry_run && busy === "rules_apply") return true;
    this._busy.add(busy); this._render();
    try { await this._ensureHelpers(props); return true; } catch (e) {
      this._report("helpers/create", e); this._toast("error", this._errorText(e), this._errorExtra(e)); return false;
    } finally { this._busy.delete(busy); this._render(); }
  }

  async _applyRules() {
    if (!(await this._withHelpers(this._state?.run?.review || [], "rules_apply"))) return;
    await this._call("run/rules_apply", {}, { busy: "rules_apply" });
  }

  async _reapply() {
    if (!confirm(this.t.confirm_reapply)) return;
    const res = await this._call("device/settings", {}, { busy: "reapply" });
    if (res) this._toast("success", esc(this.t.reapplied(Object.keys(res.result || {}).length)));
  }

  async _loadRules() {
    const res = await this._call("rules/list", {}, { busy: "rules_list" });
    if (res) { this._rulesList = res.rules; this._render(); }
  }

  async _createRules(ids) {
    const names = (this._rulesList || []).filter((p) => ids.includes(p.id)).map((p) => p.config.alias);
    if (!confirm(this.t.confirm_rules(names))) return;
    if (!(await this._withHelpers((this._rulesList || []).filter((p) => ids.includes(p.id)), `rules_create:${ids[0]}`))) return;
    const res = await this._call("rules/create", { ids }, { busy: `rules_create:${ids[0]}` });
    if (res) { this._toast("success", esc(this.t.rules_done(ids.length))); await this._loadRules(); }
  }

  // --- audit of a backup, idempotent creation ---------------------------------------------------
  _auditId() {
    const ids = (this._state?.backups || []).map((b) => b.id);
    return ids.includes(this._auditBackup) ? this._auditBackup : (this._state?.plan?.backup_id && ids.includes(this._state.plan.backup_id) ? this._state.plan.backup_id : ids[0]);
  }

  async _runAudit() {
    const res = await this._call("audit/run", { backup_id: this._auditId() }, { busy: "audit_run" });
    if (res) { this._audit = res; this._render(); }
  }

  async _importBackup(input) {
    const file = input.files && input.files[0];
    if (!file) return;
    const content = await file.text();
    const res = await this._call("backup/import", { content, filename: file.name }, { busy: "audit_import" });
    input.value = "";
    if (res) { this._auditBackup = res.id; this._audit = null; this._toast("success", esc(this.t.audit_imported(res.id))); await this._call("state"); }
  }

  // id = "<scope>|<proposal id>|<mode>", scope: rules (migrated devices of the plan) or audit (a backup)
  async _ruleMode(key) {
    const [scope, pid, mode] = key.split("|");
    const t = this.t, list = scope === "audit" ? (this._audit?.rules || []) : (this._rulesList || []);
    const p = list.find((x) => x.id === pid);
    if (!p) return;
    const a = p.audit || { automations: [], scenes: [], helpers: { mapped: {} } };
    const foreign = a.automations.filter((m) => !m.same_id);
    const own = (foreign[0] || a.automations[0] || {}).alias || (foreign[0] || {}).id || p.config.alias;
    const userAdded = a.scenes.flatMap((sc) => sc.added_by_user || []);
    const text = mode === "adopt" ? t.confirm_mode.adopt(p.config.alias, own)
      : mode === "update" ? t.confirm_mode.update(p.config.alias, own, userAdded)
      : mode === "replace" ? t.confirm_mode.replace(p.config.alias, foreign.map((m) => m.alias || m.id), userAdded)
      : t.confirm_mode.create(p.config.alias);
    if (!confirm(text)) return;
    const busy = `rule_mode:${key}`;
    if (mode !== "adopt") {
      const mapped = a.helpers.mapped || {};
      const helpers = (p.helpers || []).filter((h) => mode === "replace" || !mapped[h.entity_id]);
      if (!(await this._withHelpers([{ helpers }], busy))) return;
    }
    const modes = mode === "create" ? {} : { [pid]: mode };
    const res = scope === "audit"
      ? await this._call("audit/apply", { backup_id: this._audit.backup_id, ids: [pid], modes }, { busy })
      : await this._call("rules/create", { ids: [pid], modes }, { busy });
    if (!res) return;
    this._toast("success", esc(t.mode_done(res.result || {})));
    if (scope === "audit") { this._audit = res.audit; this._render(); } else await this._loadRules();
  }

  _auditTag(status) {
    const cls = { identical: "ok", different: "warn", missing: "warn", conflict: "err" }[status] || "";
    return `<span class="tag ${cls}">${esc(this.t.audit_status[status] || status)}</span>`;
  }

  // What exists already in Home Assistant for one generated automation, and what each action would do.
  _auditBlock(a) {
    if (!a) return "";
    const t = this.t, out = [];
    const others = a.automations.filter((m) => !m.same_id);
    if (others.length) out.push(`<div><small>${t.audit_on_remote}${t.colon} ${others.map((m) => `<b>${esc(m.alias || m.id)}</b> <code>${esc(m.entity_id || m.id)}</code>`).join(", ")} — ${t.audit_hand_made}</small></div>`);
    if (a.duplicate) out.push(`<div class="warn" role="alert">⚠ ${esc(t.audit_duplicate(a.automations.length))}</div>`);
    const mapped = Object.entries(a.helpers.mapped || {});
    if (mapped.length) out.push(`<div><small>${t.audit_helpers_mapped}${t.colon} ${mapped.map(([g, h]) => `<code>${esc(h)}</code>`).join(", ")}</small></div>`);
    if ((a.helpers.missing || []).length && a.status !== "disabled") out.push(`<div><small>${t.audit_helpers_missing}${t.colon} ${a.helpers.missing.map((h) => `<code>${esc(h)}</code>`).join(", ")}</small></div>`);
    for (const sc of a.scenes.filter((x) => x.status !== "identical")) {
      const bits = [];
      if (sc.added_by_user.length) bits.push(`${t.audit_user_added}${t.colon} ${sc.added_by_user.map(esc).join(", ")}`);
      if (Object.keys(sc.changed).length) bits.push(`${t.audit_changed}${t.colon} ${Object.entries(sc.changed).map(([e, d]) => `${esc(e)} (${Object.keys(d.backup).map((k) => `${esc(k)} ${esc(JSON.stringify(d.ha[k]))} → ${esc(JSON.stringify(d.backup[k]))}`).join(", ")})`).join("; ")}`);
      if (sc.removed.length) bits.push(`${t.audit_removed}${t.colon} ${sc.removed.map(esc).join(", ")}`);
      out.push(`<div><small>${esc(sc.name || sc.id)} ${this._auditTag(sc.status)} ${bits.join(" · ")}</small></div>`);
    }
    if ((a.config_diff || []).length) out.push(`<details><summary>${t.audit_diff}</summary><pre>${esc(a.config_diff.join("\n"))}</pre></details>`);
    return out.join("");
  }

  _ruleActions(p, scope, off) {
    const t = this.t, a = p.audit;
    if (!a) return p.disabled ? "" : this._btn("rules_create", t.rules_create_one, { id: p.id, disabled: off, tip: t.tips.create_rules, why: this._why("running") });
    if (p.adopted) return `<span class="tag ok">${esc(t.audit_already)}</span>`;
    return a.actions.map((m) => this._btn("rule_mode", t.rule_modes[m], { id: `${scope}|${p.id}|${m}`, disabled: off, tip: t.tips.rule_modes[m], why: this._why("running"),
      cls: m === "create" || (m === "adopt" && a.status === "conflict") ? "primary" : "" })).join(" ")
      || (a.status === "identical" ? `<span class="tag ok">${esc(t.audit_already)}</span>` : "");
  }

  _ruleItem(p, scope, off) {
    const t = this.t;
    return `<li><b>${esc(p.config.alias)}</b> ${p.audit ? this._auditTag(p.audit.status) : ""}${!p.audit && p.created ? `<span class="tag ok">${t.rules_created}</span>` : ""}${!p.audit && p.disabled ? `<span class="tag">${t.rules_disabled}</span>` : ""}
      ${(p.notes || []).length ? `<small>${esc(p.notes.map((n) => this._noteText(n)).join(" "))}</small>` : ""}
      <div class="audit">${this._auditBlock(p.audit)}</div>
      <div class="buttons">${this._ruleActions(p, scope, off)}</div>
      <details><summary>${t.yaml}</summary><pre>${esc(p.yaml)}</pre></details></li>`;
  }

  _auditField(f) {
    if (!f || f.status === "identical") return esc(f && f.ha);
    return `${esc(f.ha ?? "—")} ${this._auditTag(f.status)}<br><small>${esc(this.t.audit_pick)}${this.t.colon} ${esc(f.backup ?? "—")}</small>`;
  }

  _auditSection() {
    const t = this.t, st = this._state, backups = st.backups || [], cur = this._auditId(), a = this._audit;
    const off = st.run?.status === "running";
    const options = backups.map((b) => `<option value="${esc(b.id)}" ${b.id === cur ? "selected" : ""}>${esc(b.id)} — ${esc(new Date(b.created_at).toLocaleString(this._lang))}${b.imported ? " (import)" : ""}</option>`).join("");
    const head = `<div class="buttons">
        ${backups.length ? `<label>${t.audit_pick}${t.colon} <select data-act="audit_backup" title="${esc(t.audit_pick)}" aria-label="${esc(t.audit_pick)}">${options}</select></label>` : `<span class="hint">${t.audit_no_backup}</span>`}
        <label class="file">${t.audit_import}${t.colon} <input type="file" accept=".json,application/json" data-act="audit_import" title="${esc(t.tips.audit_import)}" aria-label="${esc(t.audit_import)}"></label>
        ${this._btn("audit_run", t.audit_run, { disabled: !backups.length, tip: t.tips.audit_run, cls: "primary" })}
        ${this._btn("audit_plan", t.audit_plan, { disabled: !backups.length || off, tip: t.tips.audit_plan, why: this._why("running") })}</div>`;
    let body = "";
    if (a && a.backup_id === cur) {
      const rows = a.devices.map((d) => {
        const diff = d.settings.filter((x) => x.status !== "identical"), same = d.settings.length - diff.length;
        return `<tr><td><ha-icon icon="${esc(iconOf(d))}"></ha-icon> ${esc(d.name.backup)} ${this._auditTag(d.status)}<br><small>${esc(d.hue_name)}${d.room ? ` · ${esc(d.room)}` : ""}</small></td>
          <td data-label="${esc(t.audit_cols.where)}">${esc(t.audit_where[d.where] || d.where)}${d.still_on_hue && d.where === "zha" ? ` <span class="tag warn">${esc(t.audit_where.hue)}</span>` : ""}</td>
          <td data-label="${esc(t.audit_cols.name)}">${this._auditField(d.name)}</td><td data-label="${esc(t.audit_cols.area)}">${this._auditField(d.area)}</td>
          <td data-label="${esc(t.audit_cols.settings)}">${same ? `<small>${esc(t.audit_settings_ok(same))}</small>` : ""}${diff.map((x) => `<div><small>${esc(x.name)}${t.colon} ${esc(x.ha ?? "—")} → ${esc(x.backup)}</small> ${this._auditTag(x.status)}</div>`).join("")}</td></tr>`;
      }).join("");
      const extra = [...a.extra.automations.map((x) => `automation ${x}`), ...a.extra.scenes.map((x) => `scene ${x}`)];
      body = `<p>${esc(t.audit_devices)}${t.colon} ${esc(t.audit_summary(a.summary.devices))}${Object.keys(a.summary.rules).length ? ` · ${esc(t.audit_rules)}${t.colon} ${esc(t.audit_summary(a.summary.rules))}` : ""}</p>
        <h3>${t.audit_devices}</h3><table class="audit-devices"><thead><tr><th>${t.audit_cols.device}</th><th>${t.audit_cols.where}</th><th>${t.audit_cols.name}</th><th>${t.audit_cols.area}</th><th>${t.audit_cols.settings}</th></tr></thead><tbody>${rows}</tbody></table>
        <h3>${t.audit_rules}</h3>${a.rules.length ? `<ul class="rules-list">${a.rules.map((p) => this._ruleItem(p, "audit", off)).join("")}</ul>` : `<p class="hint">${t.rules_none}</p>`}
        <h3>${t.audit_extra}</h3>${extra.length ? `<ul>${extra.map((x) => `<li><code>${esc(x)}</code></li>`).join("")}</ul>` : `<p class="hint">${t.audit_none}</p>`}`;
    }
    return `<section id="audit"><h2>${t.audit_title}</h2><p class="hint">${t.audit_intro}</p>${head}${body}</section>`;
  }

  async _resetPlan() {
    if (!confirm(this.t.confirm_reset)) return;
    const res = await this._call("plan/reset", { confirm: true }, { busy: "reset_plan" });
    if (res) this._toast("success", this.t.reset_done);
  }

  _current() {
    const st = this._state;
    if (!st || !st.plan || !st.run.current) return null;
    const it = st.plan.items[st.run.current];
    if (!it) return null;
    const sim = st.simulation && st.simulation.items[it.id];
    return sim ? { ...it, ...sim } : it;
  }

  _scrollTo(id, force = false) {
    if (!id || (!force && this._lastScrolled === id)) return;
    const row = this.shadowRoot.querySelector(`tr[data-id="${CSS.escape(id)}"]`);
    if (!row) return;
    this._lastScrolled = id;
    this.dataset.scrolled = id;
    row.scrollIntoView({ block: "center", behavior: force ? "smooth" : "auto" });
  }

  // --- rendering ------------------------------------------------------------------------------
  // Every control gets a tooltip (title) and an accessible name (aria-label): what it does and,
  // when disabled, why (" — reason").
  _tipText(tip, disabled, why) {
    return disabled && why ? `${tip} — ${why}` : tip;
  }

  _btn(act, label, { id = null, room = undefined, disabled = false, tip = "", why = "", cls = "" } = {}) {
    const key = id ? `${act}:${id}` : room !== undefined ? `${act}:room:${room}` : act;
    const busy = this._busy.has(key);
    const title = busy ? `${tip} — ${this.t.busy}` : this._tipText(tip, disabled, why);
    const name = String(label).replace(/<[^>]*>/g, "");
    return `<button data-act="${act}" ${cls ? `class="${cls}"` : ""} ${id ? `data-id="${esc(id)}"` : ""} ${room !== undefined ? `data-room="${esc(room)}"` : ""}
      title="${esc(title)}" aria-label="${esc(`${name}: ${title}`)}"
      ${disabled || busy ? "disabled" : ""} ${busy ? 'aria-busy="true"' : ""}>${busy ? '<span class="spinner"></span>' : ""}${label}</button>`;
  }

  _box(act, label, { checked = false, disabled = false, tip = "", why = "", attrs = "", extra = "" } = {}) {
    const title = this._tipText(tip, disabled, why);
    const name = String(label).replace(/<[^>]*>/g, "");
    return `<label title="${esc(title)}"><input type="checkbox" data-act="${act}" ${attrs} title="${esc(title)}"
      aria-label="${esc(`${name}: ${title}`)}" ${checked ? "checked" : ""} ${disabled ? "disabled" : ""}>${extra}${label}</label>`;
  }

  get _env() {
    return this._state?.environment || { problems: [], can_backup: true, can_run: true, hue: { loaded: [], not_loaded: [] }, zha: {} };
  }

  _ctl(name) {
    const c = this._state?.controls;
    return (c && c[name]) || { enabled: false, reason: "no_plan" };
  }

  // Why Start is disabled, in words, with the devices concerned (t474u: a low battery in the room, the
  // checkbox in another section and the reason only in the tooltip of a disabled button).
  _startWhy(start) {
    const t = this.t, w = t.start_why[start.reason];
    if (!w) return "";
    if (start.reason !== "low_battery_ack") return w;
    const items = (start.items || []).map((id) => this._item(id)).filter(Boolean);
    return w(items.length, start.threshold ?? 5, items.map((it) => `${it.name} (${it.battery ?? "?"} %)`).join(", "));
  }

  _startBlocked(start) {
    const t = this.t, text = this._startWhy(start) || this._why(start.reason);
    if (!text) return "";
    const plan = this._state.plan;
    const fix = { low_battery_ack: "goto_ack", no_backup: this._env.can_backup ? "backup" : "goto_backup", nothing_to_migrate: "goto_plan", run_active: "reset_plan" }[start.reason];
    const label = { goto_backup: t.start_fix.no_backup }[fix] || t.start_fix[start.reason];
    return `<div class="why-start" id="why-start" role="status" aria-live="polite"><b>${esc(t.start_blocked(t.start))}</b> ${esc(text)}
      ${start.reason === "low_battery_ack" ? `<div class="ack-inline">${this._box("ack", ` ${t.ack_low}`, { checked: plan.acks.low_battery, tip: t.tips.ack })}</div>` : ""}
      ${fix ? this._btn(fix, label, { tip: t.tips[fix] || label }) : ""}</div>`;
  }

  _why(reason) {
    return this.t.why[reason] || reason || "";
  }

  get _runActive() {
    return this._state?.run?.status === "running";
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

  _issueText(i) {
    const f = this.t.issues[i.code];
    try { return f ? f(i) : String(i.code); } catch (_e) { return String(i.code); }
  }

  // What the restore left undone, in plain words (text and icon, never colour alone).
  _issues(it) {
    const list = it.issues || [];
    if (!list.length) return "";
    return `<div class="issues"><b><ha-icon icon="mdi:alert-circle-outline"></ha-icon> ${esc(this.t.issues_title(list.length))}</b>
      <ul>${list.map((i) => `<li>${esc(this._issueText(i))}</li>`).join("")}</ul></div>`;
  }

  // Where the failed device is: nothing was deleted yet (still on Hue), or it is already off the bridge.
  _where(it) {
    const t = this.t, step = ["check_backup", "remove_from_hue", "permit_join", "wait_join", "restore", "settings", "rules", "verify"].indexOf(it.failed_step);
    if (it.removed_from_hue || step > 1) return t.where_removed;
    return step >= 0 ? t.where_hue : "";
  }

  _steps(item) {
    const t = this.t;
    return item.steps.map((s) => `<li>${esc((t.steps[s.code] || (() => s.code))(s.params))}</li>`).join("");
  }

  _backupSection() {
    const t = this.t, st = this._state;
    const rows = (st.backups || []).map((b) => `
      <li><b>${esc(b.id)}</b> — ${esc(new Date(b.created_at).toLocaleString(this._lang))}, ${esc(b.bridges.join(", "))},
        ${esc(t.backup_meta(b.resources, (b.size / 1024).toFixed(0)))}
        ${this._btn("download", t.download, { id: b.id, tip: t.tips.download })}
        ${st.plan && st.plan.backup_id === b.id ? `<span class="tag ok">${t.use_backup}</span>`
          : st.plan ? this._btn("use_backup", t.select, { id: b.id, tip: t.tips.use_backup, disabled: this._runActive, why: this._why("run_in_progress_edit") }) : ""}
      </li>`).join("");
    return `<section id="backup"><h2>${t.backup}</h2>
      ${this._btn("backup", t.create_backup, { disabled: !this._env.can_backup, tip: t.tips.backup, why: this._why("no_hue") })}
      ${rows ? `<ul>${rows}</ul>` : `<p class="warn">${t.no_backup}</p>`}</section>`;
  }

  _generateBtn(label, tip) {
    const env = this._env, ctl = this._state.plan ? this._ctl("generate") : { enabled: true };
    const disabled = !env.can_backup || !ctl.enabled;
    return this._btn("generate", label, { disabled, tip, why: !env.can_backup ? this._why("no_hue") : this._why(ctl.reason) });
  }

  _planSection() {
    const t = this.t, st = this._state, plan = st.plan;
    if (!plan) return `<section id="plan"><h2>${t.plan}</h2><p>${t.no_plan}</p>${this._generateBtn(t.generate, t.tips.generate)}</section>`;
    const exec = new Set(st.execution_order);
    const pos = Object.fromEntries(st.execution_order.map((id, i) => [id, i + 1]));
    const locked = this._runActive;
    const itemCtl = (st.controls && st.controls.items) || {};
    const started = !["idle", "done"].includes(st.run.status);
    let lastRoom;
    const rows = plan.order.map((id) => {
      const it = plan.items[id];
      const head = it.room !== lastRoom ? this._roomHeader(it.room) : "";
      lastRoom = it.room;
      const editable = it.state === "pending" || it.state === "skipped";
      const can = editable && !locked;
      const why = !editable ? this._why("not_editable") : this._why("run_in_progress_edit");
      const warn = it.warnings.map((w) => `<span class="tag warn">${esc(t.warnings[w] || w)}</span>`).join(" ");
      const reason = it.exclusion_reason ? `<span class="tag">${esc(t.reasons[it.exclusion_reason] || it.exclusion_reason)}</span>` : "";
      const battery = it.battery != null ? `${it.battery}\u00a0%` : t.none;
      const sim = st.simulation && st.simulation.items[id];
      const timeout = st.run.status === "timeout" && st.run.current === id && it.state === "waiting_pairing";  // the row follows the run status
      const stateLabel = timeout ? t.run_status.timeout : t.states[it.state] || it.state;
      const orphan = it.orphan ? `<br><span class="tag orphan"><ha-icon icon="mdi:alert-octagon-outline"></ha-icon> ${esc(t.orphan)}</span>` : "";
      const nIssues = (it.issues || []).length;
      const issueTag = nIssues ? `<br><span class="tag issue"><ha-icon icon="mdi:alert-circle-outline"></ha-icon> ${esc(t.issues_title(nIssues))}</span>` : "";
      const simTag = sim && sim.state !== it.state ? ` <span class="tag sim" title="${esc(t.tips.sim_tag)}">${t.sim_tag}${t.colon} ${esc(t.states[sim.state] || sim.state)}</span>` : "";
      const ic = itemCtl[id];
      const requeue = it.orphan ? this._btn("requeue", t.requeue, { id, disabled: locked, tip: t.tips.requeue, why: this._why("run_in_progress_edit") }) : "";
      const runBtns = ic && (started || it.state === "failed") ? `
          ${it.state === "failed" ? this._btn("retry", t.retry, { id, disabled: !ic.retry.enabled, tip: t.tips.retry, why: this._why(ic.retry.reason) }) : ""}
          ${this._btn("skip", t.skip, { id, disabled: !ic.skip.enabled, tip: t.tips.skip, why: this._why(ic.skip.reason) })}` : "";
      return `${head}<tr data-id="${esc(id)}" draggable="${can}" class="${exec.has(id) ? "" : "dim"} ${st.run.current === id ? "current" : ""}">
        <td title="${esc(can ? t.drag : why)}">${can ? "☰ " : ""}${pos[id] || t.none}</td>
        <td><ha-icon class="dev" icon="${esc(iconOf(it))}"></ha-icon> <b>${esc(it.name)}</b><br><small>${esc(it.model_id)} · ${esc(it.bridge_title)}</small> ${warn} ${reason}${this._issues(it)}</td>
        <td data-label="${esc(t.col_room)}">${esc(it.room || t.none)}</td>
        <td data-label="${esc(t.col_kind)}">${esc(t.categories[it.category] || it.category)}<br><small>${esc(t.roles[it.role] || it.role)}</small></td>
        <td data-label="${esc(t.col_battery)}">${battery}</td>
        <td data-label="${esc(t.col_state)}"><span class="state ${esc(it.state)}${timeout ? " timeout" : ""}">${esc(stateLabel)}</span>${orphan}${issueTag}${simTag}${it.error ? `<br><small class="err">${esc(it.error)}</small>` : ""}</td>
        <td class="actions">
          ${this._btn("up", "▲", { id, disabled: !can, tip: t.tips.up, why })}
          ${this._btn("down", "▼", { id, disabled: !can, tip: t.tips.down, why })}
          ${this._box("excluded", t.excluded, { checked: it.excluded, disabled: !can, tip: t.tips.excluded, why, attrs: `data-id="${esc(id)}"` })}
          ${this._box("keep_last", t.keep_last, { checked: it.keep_last, disabled: !can, tip: t.tips.keep_last, why, attrs: `data-id="${esc(id)}"` })}
          ${this._btn("details", t.details, { id, tip: t.tips.details })}
          ${runBtns}${requeue}
        </td></tr>
        ${this._open.has(id) ? `<tr class="details"><td></td><td colspan="6"><ol>${this._steps(it)}</ol></td></tr>` : ""}`;
    }).join("");
    const excluded = plan.order.length - st.execution_order.length;
    return `<section id="plan"><h2>${t.plan}</h2>
      <p>${st.execution_order.length} ${t.to_migrate}, ${excluded} ${t.skipped_n}. ${t.rooms}${t.colon} ${plan.room_order.map((r) => esc(r ?? t.none)).join(" → ")}</p>
      ${st.requires_low_battery_ack ? `<p class="warn ${plan.acks.low_battery ? "" : "ack-needed"}">${this._box("ack", ` ${t.ack_low}`, { checked: plan.acks.low_battery, disabled: locked, tip: t.tips.ack, why: this._why("run_in_progress_edit") })}</p>` : ""}
      ${this._generateBtn(t.regenerate, t.tips.regenerate)}
      <table><thead><tr><th>${t.col_order}</th><th>${t.col_name}</th><th>${t.col_room}</th><th>${t.col_kind}</th>
        <th>${t.col_battery}</th><th>${t.col_state}</th><th>${t.col_actions}</th></tr></thead><tbody>${rows}</tbody></table></section>`;
  }

  // Header row above the devices of a room (consecutive in the plan order): select-all box (tri-state),
  // counter and "migrate only this room". Counters cover the whole room.
  _roomHeader(room) {
    const t = this.t, key = room ?? "", info = this._roomInfo(key);
    if (!info) return "";
    const locked = info.selection === "locked", busy = this._busy.has(`room:room:${key}`), active = this._runActive;
    const why = locked ? t.room_locked : this._why("run_in_progress_edit");
    return `<tr class="room" data-room="${esc(key)}"><td colspan="7">
      ${this._box("room", `<b>${esc(room ?? t.no_room)}</b>`, { checked: info.selection === "all", disabled: locked || busy || active, tip: t.room_all, why,
        attrs: `data-room="${esc(key)}" ${info.selection === "mixed" ? "data-indeterminate" : ""}` })} ${busy ? '<span class="spinner"></span>' : ""}
      <span class="tag">${info.included}/${info.total} ${t.to_migrate}</span>
      ${this._btn("only_room", t.only_room, { room: key, disabled: locked || active, tip: t.only_room_title, why })}
    </td></tr>`;
  }

  _diagSection() {
    const t = this.t;
    return `<section class="diag"><h2>${t.diag}</h2><p class="hint">${t.diag_help}</p>
      ${this._box("pseudo", ` ${t.diag_pseudo}`, { checked: this._pseudo, tip: t.tips.pseudo })}<br>
      ${this._btn("diagnostics", t.diag_export, { tip: t.tips.diagnostics })}</section>`;
  }

  _logLine(e) {
    const t = this.t;
    const what = t.log_events[e.event] ? t.log_events[e.event](e) : e.event;
    const detail = typeof e.detail === "string" ? e.detail : "";
    return `<li><small>${esc(new Date(e.at).toLocaleTimeString(this._lang))}</small> ${esc(what)}${detail && e.event !== "transition" ? ` — ${esc(detail)}` : ""}</li>`;
  }

  _runView() {
    const t = this.t, st = this._state, plan = st.plan, run = st.run;
    const idle = ["idle", "done"].includes(run.status);
    const dry = idle && !st.simulation ? this._dry : run.dry_run;
    const pr = st.progress || { steps: [], done: [], next: [], total: st.execution_order.length };
    const helpKey = run.status === "ready" && run.paused_reason === "restart" ? "restart"
      : run.status === "done" && run.dry_run && st.simulation ? "done_sim" : run.status;
    return { t, st, plan, run, pr, idle, dry, helpKey, cur: this._current(), c: (n) => this._ctl(n) };
  }

  _item(id) {
    const st = this._state, it = st.plan.items[id];
    const sim = st.simulation && st.simulation.items[id];
    return it && sim ? { ...it, ...sim } : it;
  }

  _itemCtl(id, name) {
    const c = this._state?.controls?.items?.[id];
    return (c && c[name]) || { enabled: false, reason: "not_current" };
  }

  _hasRun() {
    const st = this._state;
    return Boolean(st && st.plan && (st.run.status !== "idle" || st.simulation));
  }

  _left(run) {
    if (!run.wait || !run.wait.deadline) return null;
    return Math.max(0, Math.round((Date.parse(run.wait.deadline) - Date.now()) / 1000));
  }

  _countdown(run) {
    const left = this._left(run);
    if (left === null) return "";
    return `<span class="countdown" data-deadline="${esc(run.wait.deadline)}">${esc(left ? this.t.wait_left(left) : this.t.wait_over)}</span>`;
  }

  // Ticks the countdowns only (no full render, so nothing under the pointer moves).
  _tick() {
    const els = this.shadowRoot.querySelectorAll("[data-deadline]");
    if (!els.length) { clearInterval(this._timer); this._timer = null; return; }
    els.forEach((el) => {
      const left = Math.max(0, Math.round((Date.parse(el.dataset.deadline) - Date.now()) / 1000));
      el.textContent = left ? this.t.wait_left(left) : this.t.wait_over;
    });
  }

  // The buttons of the current point of the outer loop (same set in the status bar and in section 3).
  _actions(v, { compact = false } = {}) {
    const t = this.t, st = v.run.status, id = v.pr.item, out = [];
    const mig = v.c("migrate");
    if (st === "ready" && id) {
      const resume = mig.resume;
      out.push(this._btn("migrate", `<ha-icon icon="mdi:play"></ha-icon> ${resume ? t.resume_this : t.migrate_this}`,
        { disabled: !mig.enabled, tip: resume ? t.tips.migrate_resume : t.tips.migrate, why: this._why(mig.reason), cls: "primary" }));
    }
    if (st === "timeout") out.push(this._btn("migrate", `<ha-icon icon="mdi:timer-refresh-outline"></ha-icon> ${t.wait_again}`,
      { disabled: !mig.enabled, tip: t.tips.wait_again, why: this._why(mig.reason), cls: "primary" }));
    if (st === "running" && v.c("stop").enabled) out.push(this._btn("stop", t.stop_wait, { tip: t.tips.stop }));
    if (["running", "review"].includes(st) && v.run.batch) {
      const b = v.c("batch_stop");
      out.push(this._btn("batch_stop", `<ha-icon icon="mdi:stop-circle-outline"></ha-icon> ${v.run.batch.stop ? t.batch_stopping : t.batch_stop}`,
        { disabled: !b.enabled, tip: t.tips.batch_stop, why: this._why(b.reason) }));
    }
    if (st === "failed" && id) {
      const r = this._itemCtl(id, "retry");
      out.push(this._btn("retry", `<ha-icon icon="mdi:refresh"></ha-icon> ${t.retry}`, { id, disabled: !r.enabled, tip: t.tips.retry, why: this._why(r.reason), cls: "primary" }));
    }
    if (st === "review") {
      const r = v.c("rules");
      out.push(this._btn("rules_apply", `<ha-icon icon="mdi:robot-outline"></ha-icon> ${t.create_rules}`, { disabled: !r.enabled, tip: t.tips.create_rules, why: this._why(r.reason), cls: "primary" }));
      out.push(this._btn("rules_later", t.rules_later, { disabled: !r.enabled, tip: t.tips.rules_later, why: this._why(r.reason) }));
    }
    if (["ready", "timeout", "failed"].includes(st) && id) {
      const s = this._itemCtl(id, "skip");
      if (s.enabled || !compact) out.push(this._btn("skip", t.skip_this, { id, disabled: !s.enabled, tip: t.tips.skip_current, why: this._why(s.reason) }));
    }
    return out.join("");
  }

  // On the row of a failed / timed-out step: the same retry as the top of the card (t477u: the top
  // one was not seen), and for the pairing, the gesture of this model as a reminder.
  _rowRetry(v, cur, s) {
    const t = this.t, out = [];
    const pairing = ["wait_join", "pairing"].includes(s.code) && cur.pairing && cur.pairing.method !== "not_supported";
    if (pairing) out.push(`<div class="gesture-reminder"><b>${esc(t.gesture_reminder)}</b> ${esc(t.steps.pairing(cur.pairing))}</div>`);
    if (s.status === "timeout" && v.run.status === "timeout") {
      const mig = v.c("migrate");
      out.push(this._btn("migrate", `<ha-icon icon="mdi:timer-refresh-outline"></ha-icon> ${t.wait_again}`,
        { disabled: !mig.enabled, tip: t.tips.wait_again, why: this._why(mig.reason), cls: "primary" }));
    } else if (s.status === "failed") {
      const r = this._itemCtl(cur.id, "retry");
      if (r) out.push(this._btn("retry", `<ha-icon icon="mdi:refresh"></ha-icon> ${pairing ? t.wait_again : t.retry}`,
        { id: cur.id, disabled: !r.enabled, tip: t.tips.retry, why: this._why(r.reason), cls: "primary" }));
    }
    return out.length ? `<div class="row-retry">${out.join("")}</div>` : "";
  }

  _stepLabel(code) {
    return this.t.step_names[code] || code;
  }

  _stepIcon(s, sim = false) {
    if (s.status === "active") return '<span class="spinner big" role="img"></span>';
    if (sim && s.status === "done") return '<ha-icon icon="mdi:check-circle-outline"></ha-icon>';
    const icon = { done: "mdi:check-circle", failed: "mdi:close-circle", timeout: "mdi:timer-alert-outline", skipped: "mdi:minus-circle-outline" }[s.status]
      || STEP_ICONS[s.code] || "mdi:circle-outline";
    return `<ha-icon icon="${icon}"></ha-icon>`;
  }

  // Inner loop: one row per step (to do / in progress / done / failed), the human points marked.
  _stepper(v, cur) {
    const t = this.t;
    const rows = v.pr.steps.map((s) => {
      let detail = "";
      if (s.code === "wait_join" && (s.status === "active" || s.status === "timeout") && cur) {
        const w = v.run.wait || {};
        const g = v.c("gesture_done");
        // a gesture is needed: stop with a call to action; green only when ZHA sees the device (real)
        const cta = cur.needs_user_action ? `<div class="cta" role="alert"><b>${t.cta_title}</b>${t.colon} ${esc(t.steps.pairing(cur.pairing))}
            <div><span class="spinner"></span> ${v.dry ? t.cta_detect_sim : t.cta_detect} ${this._countdown(v.run)}</div>
            ${w.gesture_reported ? `<div class="hint">${t.gesture_reported}</div>` : ""}
            ${this._btn("gesture_done", v.dry ? t.gesture_done_sim : t.gesture_done_real, { disabled: !g.enabled, tip: t.tips.gesture_done, why: this._why(g.reason), cls: "primary" })}</div>`
          : `<div>${esc(t.steps.pairing(cur.pairing))}</div><div class="hint">${t.wait_auto} ${this._countdown(v.run)}</div>`;
        detail = s.status === "active"
          ? cta
          : `<div class="warn">${esc(v.run.wait && v.run.wait.stopped ? t.stopped_msg : t.timeout_msg(cur))}</div>${this._rowRetry(v, cur, s)}`;
      } else if (s.status === "failed" && cur) {
        const where = this._where(cur);
        detail = `<div class="err">${esc(t.failed_msg(this._stepLabel(s.code), cur.error))}</div>${where ? `<div class="where"><ha-icon icon="mdi:map-marker-outline"></ha-icon> ${esc(where)}</div>` : ""}${this._rowRetry(v, cur, s)}`;
      }
      const human = s.human ? `<span class="tag human">${esc(t.human[s.human])}</span>` : "";
      const auto = s.auto ? `<span class="tag auto">${esc(t.auto[s.auto] || s.auto)}</span>` : "";
      const sim = v.dry && s.status === "done";
      return `<li class="step ${s.status}${sim ? " sim" : ""}" data-step="${s.code}" data-status="${s.status}">
        <span class="dot">${this._stepIcon(s, sim)}</span>
        <div class="body"><span class="name">${esc(this._stepLabel(s.code))}</span> ${human}${auto}
          <small class="st">${esc(sim ? t.step_status.simulated : t.step_status[s.status] || s.status)}</small>${detail}</div></li>`;
    }).join("");
    return `<ol class="stepper">${rows}</ol>`;
  }

  // Outer loop: the device being migrated (N/M), its actions, then the queue.
  _deviceCard(v) {
    const t = this.t, cur = v.pr.item ? this._item(v.pr.item) : null;
    if (!cur) return "";
    const kind = t.categories[cur.category] || cur.category || "";
    const method = t.pairing_short[cur.pairing && cur.pairing.method] || (cur.pairing && cur.pairing.method) || "";
    const paused = v.run.status === "ready" && v.run.batch && v.run.batch.step;
    const intro = v.run.status === "ready" ? `<p class="hint">${paused ? esc(t.step_paused) : v.dry ? t.ready_sim : t.ready_real}</p>` : "";
    return `<div class="device-card" data-item="${esc(cur.id)}">
      <div class="dc-head"><span class="dc-n">${esc(t.device_n(v.pr.index || "?", v.pr.total))}</span>
        <ha-icon class="dc-icon" icon="${esc(iconOf(cur))}"></ha-icon>
        <div><div class="dc-name">${esc(cur.name)}</div>
          <small>${esc(cur.room || t.no_room)} · ${esc(kind)} · ${esc(cur.model_id || "")} · ${t.pairing_label}${t.colon} ${esc(method)}</small></div>
        ${this._btn("goto_current", `<ha-icon icon="mdi:table-search"></ha-icon>`, { tip: t.tips.goto_current })}</div>
      ${intro}${this._issues(cur)}
      ${v.run.status === "review" ? "" : `<div class="buttons">${this._actions(v)}</div>`}
      ${this._stepper(v, cur)}
      ${v.run.status === "review" ? this._review(v) : ""}
    </div>`;
  }

  _queue(v) {
    const t = this.t;
    const chip = (id, cls) => {
      const it = this._item(id);
      if (!it) return "";
      const mark = cls === "done" ? (it.state === "skipped" ? "mdi:debug-step-over" : "mdi:check") : "";
      const bad = cls === "done" && (it.issues || []).length, orphan = cls === "done" && it.orphan;
      const note = orphan ? t.orphan : bad ? t.issues_short : "";
      return `<span class="chip ${cls} ${esc(it.state)}${bad ? " has-issues" : ""}${orphan ? " orphan" : ""}" title="${esc(`${it.name} — ${t.states[it.state] || it.state}${note ? `, ${note}` : ""}`)}">
        ${mark ? `<ha-icon icon="${mark}"></ha-icon>` : ""}<ha-icon class="dev" icon="${esc(iconOf(it))}"></ha-icon>${esc(it.name)}
        ${note ? `<small class="chip-note"><ha-icon class="issue-icon" icon="${orphan ? "mdi:alert-octagon-outline" : "mdi:alert-circle-outline"}"></ha-icon> ${esc(note)}</small>` : ""}</span>`;
    };
    const next = v.pr.next.slice(0, 8).map((id) => chip(id, "next")).join("") + (v.pr.next.length > 8 ? `<span class="chip">${t.more_n(v.pr.next.length - 8)}</span>` : "");
    const done = v.pr.done.slice(-8).map((id) => chip(id, "done")).join("");
    if (!next && !done) return "";
    return `<div class="queue">${done ? `<div><b>${t.queue_done}</b> ${done}</div>` : ""}${next ? `<div><b>${t.queue_next}</b> ${next}</div>` : ""}</div>`;
  }

  _noteText(code) {
    const t = this.t;
    return t.notes[code] || t.note_unsupported(code);
  }

  _review(v) {
    const t = this.t, props = v.run.review || [];
    const names = Object.fromEntries(Object.values(v.plan.items).map((it) => [it.hue_device_id, it.name]));
    const cards = props.map((p) => `<div class="proposal">
        <b>${esc(p.config.alias)}</b> — <small>${esc(p.source_on_hue ? t.review_hue : t.review_zha)}</small>
        <div><small>${t.review_devices}${t.colon} ${esc(p.devices.map((d) => names[d] || d).join(", "))}
          · ${esc(t.review_scenes(p.scenes.length))}${p.scenes.length ? `${this.t.colon} ${esc(p.scenes.map((s) => s.name).join(", "))}` : ""}</small></div>
        ${(p.helpers || []).length ? `<div><small>${esc(t.review_helpers((p.helpers || []).length))}</small></div>` : ""}
        ${p.notes.length ? `<ul class="notes">${p.notes.map((n) => `<li>${esc(this._noteText(n))}</li>`).join("")}</ul>` : ""}
        ${p.audit ? `<div class="audit">${this._auditTag(p.audit.status)}${p.audit.status === "conflict" ? `<div class="warn" role="alert">${esc(t.review_conflict)}</div>` : ""}${this._auditBlock(p.audit)}</div>` : ""}
        <details><summary>${t.yaml}</summary><pre>${esc(p.yaml)}</pre></details></div>`).join("");
    return `<div class="review"><h3>${esc(t.review_title(props.length))}</h3><p class="hint">${t.review_intro}</p>${cards}
      <div class="buttons">${this._actions(v)}</div></div>`;
  }

  _leftoversBlock() {
    const t = this.t, lo = this._state.leftovers;
    const beh = (lo && lo.behaviors) || [];
    if (!lo || (!lo.empty_groups.length && !lo.orphan_scenes.length && !beh.length)) return "";
    return `<details class="leftovers"><summary>${t.leftovers_title} (${lo.empty_groups.length + lo.orphan_scenes.length + beh.length})</summary>
      <p class="hint">${t.leftovers_help}</p>
      ${lo.empty_groups.length ? `<p><b>${t.empty_groups}</b>${t.colon} ${esc(lo.empty_groups.map((g) => g.name).join(", "))}</p>` : ""}
      ${lo.orphan_scenes.length ? `<p><b>${t.orphan_scenes}</b>${t.colon} ${esc(lo.orphan_scenes.map((s) => `${s.group} / ${s.name}`).join(", "))}</p>` : ""}
      ${beh.length ? `<p><b>${t.behaviors_unsupported}</b>${t.colon} ${esc(beh.map((b) => `${b.name} (${t.behavior_reasons[b.reason] || b.reason}${b.enabled ? "" : `, ${t.rules_disabled}`})`).join(", "))}</p>` : ""}
    </details>`;
  }

  // Already migrated devices (real plan): settings again, automations created later or again.
  // End of a batch (t478u): what the safe defaults did with the automations, to review later.
  _batchRecap(b) {
    const t = this.t, r = b.rules || { created: [], adopted: [], left: [] };
    const row = (x, why) => `<li><b>${esc(x.device)}</b> — ${esc(x.alias || x.id)}${x.existing ? ` <small>(${esc(t.recap_existing)}${t.colon} <code>${esc(x.existing)}</code>)</small>` : ""}${why ? `<div><small>${esc(why)}</small></div>` : ""}</li>`;
    const group = (title, list, cls, why) => list.length ? `<div class="recap-group ${cls}"><h4>${esc(title)}</h4><ul>${list.map((x) => row(x, why && why(x))).join("")}</ul></div>` : "";
    const any = r.created.length + r.adopted.length + r.left.length, iss = b.issues || [];
    const issues = iss.length ? `<div class="recap-group issues"><h4><ha-icon icon="mdi:alert-circle-outline"></ha-icon> ${esc(t.issues_recap(iss.length))}</h4>
      <ul>${iss.map((d) => `<li><b>${esc(d.device)}</b><ul>${(d.issues || []).map((i) => `<li>${esc(this._issueText(i))}</li>`).join("")}</ul></li>`).join("")}</ul></div>` : "";
    return `<div class="batch-recap" role="status"><h3>${esc(t.recap_title(b.done, b.total))}${b.stopped ? ` <small>— ${esc(t.recap_stopped)}</small>` : ""}</h3>
      ${issues}
      ${any ? group(t.recap_left(r.left.length), r.left, "left", (x) => t.recap_reasons[x.reason] || x.reason)
        + group(t.recap_created(r.created.length), r.created, "created") + group(t.recap_adopted(r.adopted.length), r.adopted, "adopted")
        : `<p class="hint">${esc(t.recap_none)}</p>`}
      ${any ? `<div class="buttons">${this._btn("rules_list", `<ha-icon icon="mdi:robot-outline"></ha-icon> ${t.recap_review}`, { tip: t.tips.rules_list })}</div>` : ""}</div>`;
  }

  _migratedBlock() {
    const t = this.t, st = this._state;
    const migrated = Object.values(st.plan.items).filter((it) => ["configured", "restored"].includes(it.state));
    if (!migrated.length) return "";
    const off = st.run.status === "running";
    const list = this._rulesList ? (this._rulesList.length ? `<ul class="rules-list">${this._rulesList.map((p) => this._ruleItem(p, "rules", off)).join("")}</ul>`
      : `<p class="hint">${t.rules_none}</p>`) : "";
    return `<div class="migrated"><h3>${t.migrated_title} (${migrated.length})</h3>
      ${this._btn("reapply", t.reapply_settings, { disabled: off, tip: t.tips.reapply, why: this._why("running") })}
      ${this._btn("rules_list", t.rules_list, { tip: t.tips.rules_list })}${list}</div>`;
  }

  // Compact sticky status bar (not a numbered section): mode, device N/M, a mini stepper, the countdown, the actions.
  _runBar() {
    if (!this._hasRun()) return "";
    const v = this._runView(), t = v.t, cur = v.pr.item ? this._item(v.pr.item) : null;
    const active = v.pr.steps.find((s) => ["active", "failed", "timeout"].includes(s.status));
    const mini = v.pr.steps.map((s) => `<span class="mini ${s.status}" title="${esc(`${this._stepLabel(s.code)} — ${t.step_status[s.status]}`)}">${this._stepIcon(s)}</span>`).join("");
    const done = v.pr.done.length;
    return `<div class="run-bar ${v.dry ? "sim" : "real"}" role="status">
      <div class="mode-banner ${v.dry ? "sim" : "real"}">${v.dry ? t.banner_sim : t.banner_real}</div>
      <div class="bar-line"><b>${esc(t.run_status[v.run.status] || v.run.status)}</b>
        <progress max="${v.pr.total || 1}" value="${done}" aria-label="${esc(t.all_done(done, v.pr.total))}"></progress>
        ${cur && v.run.status !== "done" ? `${esc(t.device_n(v.pr.index || "?", v.pr.total))} · ${esc(t.done_n(done))}` : esc(t.all_done(done, v.pr.total))}
        ${v.run.batch ? `<span class="tag">${esc(t.batch_progress(Math.min(v.run.batch.total, v.run.batch.ids.filter((i) => ["restored", "skipped"].includes((this._item(i) || {}).state)).length + 1), v.run.batch.total))}</span>` : ""}
        ${cur && v.run.status !== "done" ? `· <ha-icon class="dev" icon="${esc(iconOf(cur))}"></ha-icon> <b>${esc(cur.name)}</b> <span class="minis">${mini}</span>
          ${active ? `<small>${esc(this._stepLabel(active.code))}</small>` : ""} ${v.run.status === "running" ? this._countdown(v.run) : ""}` : ""}
        <span class="bar-actions">${this._actions(v, { compact: true })}${this._btn("goto_run", t.bar_details, { tip: t.tips.goto_run })}</span></div>
      <div class="bar-line"><span class="run-help">${esc(t.run_help[v.helpKey] || "")}</span></div>
    </div>`;
  }

  // 3. Run: options before Start; then the outer loop (device card, queue) with the inner stepper; the log.
  _runSection() {
    const t = this.t, st = this._state;
    if (!st.plan) return `<section class="run none"><h2>${t.run}</h2><p class="hint">${t.run_needs_plan}</p></section>`;
    if (!this._env.can_run) this._dry = true;
    const v = this._runView();
    const start = v.c("start");
    const options = v.idle ? `<div class="options">
        ${this._box("dry", ` ${t.dry_run}`, { checked: v.dry, disabled: !this._env.can_run, tip: t.tips.dry, why: this._why("no_zha_real") })}
        ${this._btn("start", `<ha-icon icon="mdi:play"></ha-icon> ${t.start}`, { disabled: !start.enabled, tip: start.note === "ends_simulation" ? t.tips.start_ends_sim : t.tips.start, why: this._startWhy(start) || this._why(start.reason), cls: "primary" })}
      </div>${start.enabled ? "" : this._startBlocked(start)}` : "";
    const done = v.run.status === "done" ? `<p class="ok-msg">${v.run.dry_run ? t.done_sim : t.done_real}</p>` : "";
    const recent = (v.run.log || []).slice(-5).reverse().map((e) => this._logLine(e)).join("");
    const full = (v.run.log || []).slice(-40).reverse().map((e) => this._logLine(e)).join("");
    const extra = [
      v.c("simulation") === true ? this._btn("end_simulation", t.end_simulation, { disabled: !v.c("end_simulation").enabled, tip: t.tips.end_simulation, why: this._why(v.c("end_simulation").reason) }) : "",
      !v.idle || v.c("generate").reason === "plan_in_progress" ? this._btn("reset_plan", t.reset_plan, { disabled: !v.c("reset_plan").enabled, tip: t.tips.reset_plan, why: this._why(v.c("reset_plan").reason) }) : "",
    ].join("");
    return `<section class="run ${v.dry ? "sim" : "real"}" id="run">
      <h2>${t.run}</h2>
      <div class="mode-banner ${v.dry ? "sim" : "real"}">${v.dry ? t.banner_sim : t.banner_real}</div>
      ${options}
      <p>${t.status}${t.colon} <b>${esc(t.run_status[v.run.status] || v.run.status)}</b> — <span class="run-help">${esc(t.run_help[v.helpKey] || "")}</span></p>
      ${done}
      ${v.run.status !== "running" && v.run.last_batch ? this._batchRecap(v.run.last_batch) : ""}
      ${!v.idle ? this._deviceCard(v) : ""}
      ${this._queue(v)}
      ${extra ? `<div class="buttons">${extra}</div>` : ""}
      ${!v.dry || !st.simulation ? this._migratedBlock() : ""}
      ${this._leftoversBlock()}
      ${recent ? `<h3>${t.recent}</h3><ul class="log recent">${recent}</ul>
        <details><summary>${t.log}</summary><ul class="log">${full}</ul></details>` : ""}
    </section>`;
  }

  _render() {
    if (!this._hass) return;
    const t = this.t;
    this._fit();
    const ae = this.shadowRoot.activeElement;
    const keep = ae && ae.closest && ae.closest(".modal") && ae.dataset.act ? this._ref(ae) : null;  // a state push must not drop focus out of an open dialog
    const body = this._state
      ? this._emptySection() + this._runBar() + this._backupSection() + this._planSection() + this._runSection() + this._auditSection() + this._diagSection() + this._batchDialog() + this._skipDialog()
      : `<p><span class="spinner"></span> ${t.busy}</p>`;
    const toasts = this._toasts.map((x) => `<div class="toast ${x.kind}" role="${x.kind === "error" ? "alert" : "status"}">
      <span>${x.html}</span><button class="x" data-act="close_toast" data-id="${x.id}" title="${esc(t.tips.close)}" aria-label="${esc(t.tips.close)}">×</button></div>`).join("");
    this.shadowRoot.innerHTML = `<style>
      /* Colours come from the Home Assistant theme (light and dark): tinted backgrounds are mixed into the card
         colour and carry the theme text colour, so the contrast stays readable (WCAG AA) in both. */
      :host { --h2z-text: var(--primary-text-color, #212121); --h2z-card: var(--card-background-color, #fff);
        --h2z-bg2: var(--secondary-background-color, color-mix(in srgb, var(--h2z-text) 6%, var(--h2z-card)));
        --h2z-ok: var(--success-color, #43a047); --h2z-warn: var(--warning-color, #ffa600); --h2z-err: var(--error-color, #db4437);
        --h2z-info: var(--info-color, #039be5); --h2z-primary: var(--primary-color, #03a9f4); --h2z-sim: #1565c0; --h2z-real: #c62828;
        display: block; padding: 16px; font-family: var(--paper-font-body1_-_font-family, sans-serif); color: var(--h2z-text);
        background: var(--primary-background-color, var(--h2z-card)); min-height: 100%; box-sizing: border-box; }
      section { background: var(--h2z-card); border-radius: 12px; padding: 12px 16px; margin: 12px 0; box-shadow: var(--ha-card-box-shadow, 0 1px 3px rgba(0,0,0,.2)); }
      section.empty { border-left: 6px solid var(--h2z-err); } section.empty.soft { border-left-color: var(--h2z-warn); }
      a.cta, button.primary { background: color-mix(in srgb, var(--h2z-primary) 70%, #000); color: #fff; }
      a.cta { display: inline-block; margin: 0 0 8px; padding: 6px 12px; border-radius: 8px; text-decoration: none; }
      button { color: var(--h2z-text); background: var(--h2z-bg2); border: 1px solid color-mix(in srgb, var(--h2z-text) 30%, transparent); border-radius: 6px; }
      table { border-collapse: collapse; width: 100%; } th, td { text-align: left; padding: 6px; border-bottom: 1px solid var(--divider-color, color-mix(in srgb, var(--h2z-text) 15%, transparent)); vertical-align: top; }
      tr.room td { background: var(--h2z-bg2); padding-top: 10px; } tr.room label { font-size: 15px; margin-right: 8px; }
      .run-bar { position: sticky; top: 0; z-index: 5; margin: 0 0 12px; border-radius: 12px; overflow: hidden; background: var(--h2z-card);
        box-shadow: 0 2px 8px rgba(0,0,0,.25); border: 2px solid var(--h2z-sim); } .run-bar.real { border-color: var(--h2z-real); }
      .run-bar .mode-banner { margin: 0; border-radius: 0; padding: 4px 12px; font-size: 13px; }
      .bar-line { padding: 4px 12px; display: flex; flex-wrap: wrap; align-items: center; gap: 6px; } .bar-line progress { width: 120px; }
      .bar-actions { margin-left: auto; } .bar-line .next-step { margin: 0; font-size: 14px; }
      section.run { border-top: 4px solid var(--h2z-sim); } section.run.none { border-top: 0; } td { white-space: normal; } section.run.real { border-top-color: var(--h2z-real); }
      .mode-banner { margin: 0 0 8px; padding: 6px 12px; font-weight: bold; color: #fff; background: var(--h2z-sim); border-radius: 8px; }
      .mode-banner.real { background: var(--h2z-real); }
      .current-dev { padding: 8px; border-radius: 8px; background: var(--h2z-bg2); }
      .next-step { margin: 6px 0 0; font-size: 15px; } .batch-step { display: block; margin: 8px 0; }
      .batch-recap { border: 1px solid var(--h2z-border, color-mix(in srgb, var(--h2z-text) 20%, transparent)); border-left: 4px solid var(--h2z-ok); border-radius: 8px; padding: 8px 12px; margin: 8px 0; }
      .batch-recap h3 { margin: 0 0 4px; } .batch-recap h4 { margin: 6px 0 2px; } .batch-recap ul { margin: 0; padding-left: 20px; }
      .batch-recap .recap-group.left h4 { color: color-mix(in srgb, var(--h2z-warn) 55%, var(--h2z-text)); } .row-retry { margin-top: 6px; display: flex; flex-wrap: wrap; gap: 6px; align-items: center; } .row-retry .gesture-reminder { flex-basis: 100%; } .gesture { font-size: 15px; } .buttons button { font-size: 14px; padding: 4px 10px; }
      .toast .help { flex-basis: 100%; font-size: 13px; } .toast { flex-wrap: wrap; }
      .tag { font-size: 11px; padding: 1px 6px; border-radius: 8px; color: var(--h2z-text); background: var(--h2z-bg2); border: 1px solid transparent; }
      .tag.sim { background: color-mix(in srgb, var(--h2z-sim) 22%, var(--h2z-card)); border-color: var(--h2z-sim); }
      .tag.warn, .tag.human { background: color-mix(in srgb, var(--h2z-warn) 22%, var(--h2z-card)); border-color: var(--h2z-warn); }
      .tag.ok { background: color-mix(in srgb, var(--h2z-ok) 22%, var(--h2z-card)); border-color: var(--h2z-ok); }
      .why-start { margin: 8px 0; padding: 8px 12px; border-radius: 8px; border-left: 5px solid var(--h2z-warn);
        background: color-mix(in srgb, var(--h2z-warn) 14%, var(--h2z-card)); color: var(--h2z-text); }
      .why-start .ack-inline, p.ack-needed { margin: 6px 0; padding: 4px 8px; border-radius: 6px; outline: 2px solid var(--h2z-warn); font-weight: bold; color: var(--h2z-text); }
      .modal-backdrop { position: fixed; inset: 0; z-index: 20; background: rgba(0, 0, 0, .55); display: flex; align-items: center; justify-content: center; }
      .modal { background: var(--h2z-card); color: var(--h2z-text); width: min(640px, calc(100% - 32px)); max-height: 85vh; overflow: auto; border-radius: 12px;
        padding: 12px 20px 16px; border-top: 6px solid var(--h2z-real); box-shadow: 0 8px 32px rgba(0, 0, 0, .5); }
      .modal h2 { margin: 6px 0; font-size: 20px; } ol.batch-list { padding-left: 24px; margin: 8px 0; } li.batch-item { margin: 4px 0; } li.batch-item ha-icon { --mdc-icon-size: 18px; }
      button.primary.danger { background: color-mix(in srgb, var(--h2z-real) 85%, #000); }
      .tag.err { background: color-mix(in srgb, var(--h2z-err) 20%, var(--h2z-card)); border-color: var(--h2z-err); }
      .audit > div { margin: 3px 0; } .audit code, .audit-devices code { font-size: 12px; } label.file input { color: var(--h2z-text); }
      table.audit-devices td { font-size: 13px; } .rules-list > li { margin: 8px 0; padding: 6px 0; border-bottom: 1px solid var(--divider-color, color-mix(in srgb, var(--h2z-text) 15%, transparent)); }
      .tag.auto { background: color-mix(in srgb, var(--h2z-info) 18%, var(--h2z-card)); border-color: var(--h2z-info); }
      tr.current td { background: color-mix(in srgb, var(--h2z-warn) 14%, var(--h2z-card)); } ul.log.recent { max-height: none; }
      tr.dim td { color: color-mix(in srgb, var(--h2z-text) 82%, var(--h2z-card)); } tr.current { outline: 2px solid var(--h2z-primary); } tr.details td { background: var(--h2z-bg2); }
      .warn { color: color-mix(in srgb, var(--h2z-warn) 40%, var(--h2z-text)); } .err { color: color-mix(in srgb, var(--h2z-err) 55%, var(--h2z-text)); }
      .info, .danger { padding: 6px 10px; border-radius: 8px; color: var(--h2z-text); }
      .info { background: color-mix(in srgb, var(--h2z-info) 16%, var(--h2z-card)); border-left: 4px solid var(--h2z-info); }
      .danger { background: color-mix(in srgb, var(--h2z-err) 16%, var(--h2z-card)); border-left: 4px solid var(--h2z-err); font-weight: bold; }
      .state.restored { color: color-mix(in srgb, var(--h2z-ok) 55%, var(--h2z-text)); } .state.failed { color: color-mix(in srgb, var(--h2z-err) 55%, var(--h2z-text)); } .state.skipped { font-style: italic; }
      .actions label { display: inline-block; margin-right: 6px; } button { margin: 2px; cursor: pointer; } button[disabled] { cursor: default; } progress { width: 60%; }
      .spinner { display: inline-block; width: 12px; height: 12px; margin-right: 6px; border: 2px solid currentColor; border-right-color: transparent; border-radius: 50%; animation: spin .8s linear infinite; vertical-align: -2px; }
      @keyframes spin { to { transform: rotate(360deg); } }
      .toasts { position: fixed; right: 16px; bottom: 16px; display: flex; flex-direction: column; gap: 8px; max-width: 520px; z-index: 10; }
      .toast { display: flex; gap: 8px; align-items: center; padding: 10px 12px; border-radius: 8px; box-shadow: 0 2px 8px rgba(0,0,0,.3); color: var(--h2z-text); background: var(--h2z-card); }
      .toast.success { background: color-mix(in srgb, var(--h2z-ok) 18%, var(--h2z-card)); border-left: 4px solid var(--h2z-ok); }
      .toast.error { background: color-mix(in srgb, var(--h2z-err) 18%, var(--h2z-card)); border-left: 4px solid var(--h2z-err); } .toast .x { margin-left: auto; }
      ha-icon.dev { --mdc-icon-size: 20px; vertical-align: middle; } .hint { font-size: 12px; color: color-mix(in srgb, var(--h2z-text) 78%, var(--h2z-card)); }
      ul.log { max-height: 240px; overflow: auto; font-family: monospace; font-size: 12px; }
      button.primary { border: 0; font-weight: bold; }
      button.primary[disabled] { opacity: .5; } button ha-icon { --mdc-icon-size: 18px; vertical-align: -4px; }
      .device-card { padding: 12px; border-radius: 12px; background: var(--h2z-bg2); margin: 8px 0; }
      .dc-head { display: flex; align-items: center; gap: 10px; } .dc-head > div { flex: 1; } .dc-n { font-weight: bold; white-space: nowrap; }
      .dc-icon { --mdc-icon-size: 40px; } .dc-name { font-size: 18px; font-weight: bold; }
      ol.stepper { list-style: none; padding: 0; margin: 10px 0 0; } .step { display: flex; gap: 10px; padding: 4px 0; position: relative; }
      .step .dot { width: 28px; text-align: center; flex: none; } .step .dot ha-icon { --mdc-icon-size: 24px; color: color-mix(in srgb, var(--h2z-text) 50%, var(--h2z-card)); }
      .step:not(:last-child)::after { content: ""; position: absolute; left: 13px; top: 30px; bottom: -4px; border-left: 2px solid var(--divider-color, #888); }
      .step.done .dot ha-icon { color: var(--h2z-ok); } .step.done:not(:last-child)::after { border-left-color: var(--h2z-ok); }
      .step.done.sim .dot ha-icon { color: var(--h2z-sim); } .step.done.sim:not(:last-child)::after { border-left-color: var(--h2z-sim); border-left-style: dashed; }
      .step.failed .dot ha-icon { color: var(--h2z-err); } .step.timeout .dot ha-icon { color: var(--h2z-warn); }
      .step.active .name { font-weight: bold; } .step.todo .name { opacity: .85; } .step .st { margin-left: 4px; color: color-mix(in srgb, var(--h2z-text) 78%, var(--h2z-card)); } .step .body { flex: 1; }
      .spinner.big { width: 18px; height: 18px; margin: 2px 0 0; border-width: 3px; color: var(--h2z-primary); }
      div.cta { margin: 6px 0; padding: 8px 10px; border-radius: 8px; font-size: 15px; background: color-mix(in srgb, var(--h2z-warn) 16%, var(--h2z-card)); border-left: 5px solid var(--h2z-warn); }
      div.cta > div { margin: 4px 0; } .countdown { font-weight: bold; font-variant-numeric: tabular-nums; }
      .queue div { margin: 4px 0; } .chip { display: inline-flex; align-items: center; gap: 2px; margin: 2px; padding: 1px 8px; border-radius: 12px; font-size: 12px; background: var(--h2z-bg2); color: var(--h2z-text); }
      .chip.done { background: color-mix(in srgb, var(--h2z-ok) 18%, var(--h2z-card)); } .chip ha-icon { --mdc-icon-size: 14px; }
      .review { margin-top: 10px; padding: 8px 12px; border-left: 4px solid var(--h2z-warn); background: var(--h2z-card); border-radius: 8px; }
      .proposal { margin: 8px 0; } .proposal pre, .rules-list pre, .audit pre { max-height: 300px; overflow: auto; font-size: 12px; background: var(--h2z-bg2); color: var(--h2z-text); padding: 6px; }
      ul.notes { margin: 4px 0; font-size: 13px; } .ok-msg { color: color-mix(in srgb, var(--h2z-ok) 55%, var(--h2z-text)); font-weight: bold; }
      .minis .mini ha-icon { --mdc-icon-size: 16px; color: color-mix(in srgb, var(--h2z-text) 50%, var(--h2z-card)); } .minis .mini.done ha-icon { color: var(--h2z-ok); } .minis .mini.failed ha-icon { color: var(--h2z-err); }
      .minis .mini.timeout ha-icon { color: var(--h2z-warn); } .minis .spinner.big { width: 10px; height: 10px; border-width: 2px; }
      /* touch targets: 24 px at least (WCAG 2.2 SC 2.5.8), 44 px on a phone */
      button { min-height: 24px; min-width: 24px; } input[type=checkbox] { width: 24px; height: 24px; margin: 0 4px 0 0; vertical-align: middle; }
      /* what the restore left undone, where the device is, deleted-but-not-paired devices: text and icon, never colour alone */
      .tag.orphan, .tag.issue { font-size: 13px; line-height: 1.5; display: inline-block; margin-top: 2px; }
      .tag.orphan { background: color-mix(in srgb, var(--h2z-err) 20%, var(--h2z-card)); border-color: var(--h2z-err); font-weight: bold; }
      .tag.issue { background: color-mix(in srgb, var(--h2z-warn) 22%, var(--h2z-card)); border-color: var(--h2z-warn); }
      .tag ha-icon { --mdc-icon-size: 14px; vertical-align: -3px; }
      .issues, .where { margin: 6px 0; padding: 6px 10px; border-radius: 6px; font-size: 14px; color: var(--h2z-text); font-weight: normal; }
      .issues { border-left: 4px solid var(--h2z-warn); background: color-mix(in srgb, var(--h2z-warn) 14%, var(--h2z-card)); }
      .where { border-left: 4px solid var(--h2z-info); background: color-mix(in srgb, var(--h2z-info) 16%, var(--h2z-card)); }
      .issues ul { margin: 4px 0 0; padding-left: 20px; } .issues ha-icon, .where ha-icon { --mdc-icon-size: 18px; vertical-align: -4px; }
      .chip.has-issues, .chip.orphan { border: 1px solid var(--h2z-warn); } .chip.orphan { border-color: var(--h2z-err); }
      .chip-note { font-size: 12px; margin-left: 4px; } .chip-note ha-icon { --mdc-icon-size: 14px; }
      .recap-group.issues { margin-bottom: 6px; } .recap-group.issues ul ul { margin: 2px 0; }
      section#run:focus { outline: none; }
      /* phone: panel narrower than 640 px (the attribute is set from the panel's own width) */
      :host([compact]) { padding: 8px; overflow-wrap: anywhere; } :host([compact]) section { padding: 8px 10px; }
      :host([compact]) table, :host([compact]) thead, :host([compact]) tbody, :host([compact]) tr, :host([compact]) td { display: block; }
      :host([compact]) thead { display: none; } :host([compact]) tr { padding: 6px 0; border-bottom: 1px solid var(--divider-color, color-mix(in srgb, var(--h2z-text) 15%, transparent)); }
      :host([compact]) td { border-bottom: 0; padding: 2px 6px; } :host([compact]) td[data-label]::before { content: attr(data-label) " : "; font-weight: bold; }
      :host([compact]) button { min-height: 44px; min-width: 44px; }
      :host([compact]) .run-bar .bar-actions button:not([data-act="goto_run"]) { display: none; } :host([compact]) .bar-line progress { width: 80px; }
      :host([compact]) .toasts { left: 8px; right: 8px; max-width: none; } :host([compact]) .modal { width: calc(100% - 16px); max-height: 92vh; }
      :host([compact]) .buttons > label { flex: 1 1 100%; min-width: 0; } :host([compact]) select, :host([compact]) label.file input { width: 100%; max-width: 100%; box-sizing: border-box; } :host([compact]) .dc-head { flex-wrap: wrap; } :host([compact]) .buttons { display: flex; flex-wrap: wrap; gap: 4px; }
    </style>
    <h1>${t.title}</h1><p>${t.intro}</p>
    <p class="hint">${hueIconsLoaded() ? t.icons_hue : t.icons_mdi}</p>
    ${body}
    <div class="toasts">${toasts}</div>`;
    // `indeterminate` is a property only (no HTML attribute).
    this.shadowRoot.querySelectorAll("input[data-indeterminate]").forEach((b) => { b.indeterminate = true; });
    if (keep) { const el = this._byRef(keep) || this.shadowRoot.querySelector('.modal [data-act$="_cancel"]'); if (el) el.focus({ preventScroll: true }); }
    // Follow the device being processed: scroll once each time it changes, to the instruction block when a
    // gesture is needed (the row of the table is far from it), else to its row.
    const run = this._state?.run;
    if (run && run.current && !["idle", "done"].includes(run.status)) {
      const cta = this.shadowRoot.querySelector("section#run .cta");
      if (cta && !keep) {
        if (this._lastCta !== run.current) { this._lastCta = this._lastScrolled = run.current; this.dataset.scrolledTo = "cta"; cta.scrollIntoView({ block: "center" }); }
      } else if (!cta) this._scrollTo(run.current);
    }
    if (this.shadowRoot.querySelector("[data-deadline]") && !this._timer) this._timer = setInterval(() => this._tick(), 1000);
  }
}

customElements.define("hue2zha-panel", Hue2ZhaPanel);
