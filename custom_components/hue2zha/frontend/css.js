// Stylesheet of the panel, injected into its shadow root by render.js (kept verbatim: the render loop rebuilds
// the shadow DOM, style included, on every state change).
// Named PANEL_CSS, not CSS: the global `CSS` (CSS.escape) is used by the panel.
export const PANEL_CSS = `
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
    `;
