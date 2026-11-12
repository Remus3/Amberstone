// Theme resolution + apply - the single source of truth for the DS2 palette
// swap (web/css/themes.css). Every module that reads or writes the theme goes
// through here; after boot, applyTheme is the only writer of
// document.documentElement.dataset.theme.
//
// KEEP IN SYNC: two inline pre-paint guards stamp data-theme BEFORE this
// module loads, so the first paint is already themed - the <head> script of
// web/index.html and its copy in web/ops.html. Each duplicates THEMES,
// DEFAULT_THEME, THEME_KEY and the precedence below, and reads ?theme= with
// the same `new URLSearchParams(location.search).get("theme")` expression.
// Changing any of those here means changing both guards too (and the <option>
// list in the DISPLAY settings-card). Pinned by web/js/lib/theme.test.mjs (it
// runs both guards against this module on one corpus) and by the drift tests
// in tests/snapshot_panels/test_settings_theme_picker.py and
// tests/snapshot_panels/test_ops_page_state_text_contrast.py.

// hextech FIRST: it is the base palette (base.css :root owns the gold Hextech
// tokens) and is represented by the ABSENCE of the data-theme attribute.
// Frozen: every check below is a membership test against this array, so an
// importer that pushed onto it would silently widen the whitelist.
export const THEMES = ["hextech", "terminal", "ember", "bloodmoon", "moonlit", "arcane"];
Object.freeze(THEMES);

// Operator-chosen default (2026-07-22).
export const DEFAULT_THEME = "arcane";

// kebab-case, matching the rc-view-manual / rc-home-mode-tab / rc-ui-mock
// localStorage convention.
export const THEME_KEY = "rc-theme";

/** Stamp (or clear) <html data-theme>. Non-whitelisted names are ignored. */
export function applyTheme(name) {
  if (!THEMES.includes(name)) return;
  const root = document.documentElement;
  if (name === "hextech") {
    // Base palette: leave the attribute ABSENT so base.css :root wins.
    root.removeAttribute("data-theme");
  } else {
    root.dataset.theme = name;
  }
}

/** Whitelisted theme from localStorage, or null on miss / garbage / throw. */
export function readStoredTheme() {
  let v = null;
  try {
    v = localStorage.getItem(THEME_KEY);
  } catch (_) {
    return null;
  }
  return THEMES.includes(v) ? v : null;
}

/** Persist a whitelisted theme. Storage-disabled browsers degrade silently. */
export function saveTheme(name) {
  if (!THEMES.includes(name)) return;
  try {
    localStorage.setItem(THEME_KEY, name);
  } catch (_) {}
}

/**
 * Whitelisted ?theme= override, or null when absent / not whitelisted.
 *
 * The WHOLE value of the first theme= parameter, percent-decoded, must be a
 * whitelisted name: "?theme=terminal2" or "?theme=ember-old" is null, never
 * the whitelisted prefix (the old letters-only regex read took "terminal" /
 * "ember" out of them, S144-T-1266). A realm with no `location`
 * reads as no override.
 */
export function queryTheme() {
  let v = null;
  try {
    v = new URLSearchParams(location.search).get("theme");
  } catch (_) {
    return null;
  }
  return THEMES.includes(v) ? v : null;
}

/** Precedence: ?theme= (session only) > stored preference > default. */
export function resolveBootTheme() {
  return queryTheme() || readStoredTheme() || DEFAULT_THEME;
}
