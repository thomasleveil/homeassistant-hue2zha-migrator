// Escapes a value for an HTML text or attribute. Every user-supplied string (device names, errors, YAML,
// file names) goes through it before it is put in a template.
export const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
