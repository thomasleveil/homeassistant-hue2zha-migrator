// Merges the parts of one language into the object the panel reads.
// A key found in several parts: two objects are merged one level deep, anything else (a string, a function,
// an array) is replaced by the later part. `tips_more` (tooltips added by a later part) is folded into `tips`.
export function merge(first, ...extras) {
  const out = { ...first };
  for (const extra of extras) {
    for (const [k, v] of Object.entries(extra)) {
      const base = out[k];
      out[k] = base && typeof base === "object" && typeof v === "object" && !Array.isArray(v) ? { ...base, ...v } : v;
    }
  }
  out.tips = { ...out.tips, ...out.tips_more };
  delete out.tips_more;
  return out;
}
