// The languages of the panel. Adding one: a file next to this one (copy en.js), one line here.
import en from "./en.js";
import fr from "./fr.js";

export const I18N = { en, fr };

// The strings for a Home Assistant language code ("fr", "fr-CA", ...): the first language whose code it
// starts with, English otherwise.
export function stringsFor(language) {
  const code = Object.keys(I18N).find((c) => language.startsWith(c));
  return I18N[code || "en"];
}
