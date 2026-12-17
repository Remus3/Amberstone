"""
tests/snapshot_panels/test_coaching_grid_class_key_s144u785.py
S144-U-785 slice (a) (s144 uiux) - the top-level "Coaching panels" element is
styled by a CLASS, `.coaching-grid`, never by the `main` type selector.

Why: the dashboard should expose ONE main landmark per view, and today the
top-level <main> (web/index.html) is display:none in every VIEW_ID while
#view-content holds every view outside any main. Slice (b) will rename that
element to a div and make #view-content the main; this slice re-keys the
stylesheets first so the rename cannot change a computed style. The five
re-keyed sites were web/css/panels/grid.css (the grid), header.css (the
per-view hide rules), input_activity.css (two narrow-width media rules),
map_state.css (the zen grid) and web/css/overlay.css (the overlay shell).

Acceptance of slice (a): NO computed-style change. MEASURED this cycle with a
scratch capture of the element and its direct children (27 properties) over
3 widths x 2 shells x 2 zen states x 13 view states (12 VIEW_IDS + none),
transitions and animations frozen, parent tree against this one: 16848
values in 156 states, 0 differ. (Unfrozen, #right-now box-shadow is read
mid-transition after a shell flip and differs run to run on either tree.) The guards below pin the parts of that
capture that each re-keyed site owns, plus a source pin that no stylesheet
keys on `main` again.
"""
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
CSS_DIR = ROOT / "web" / "css"
INDEX = ROOT / "web" / "index.html"
CLASS = "coaching-grid"


def _view_ids():
    text = (ROOT / "web" / "js" / "lib" / "state.js").read_text(encoding="utf-8")
    m = re.search(r"export const VIEW_IDS = \[(.*?)\];", text, re.S)
    assert m, "VIEW_IDS not found in web/js/lib/state.js"
    return re.findall(r'"([a-z0-9-]+)"', m.group(1))


_VIEW_IDS = _view_ids()


def _selectors(css: str):
    """Every selector list in a stylesheet: comments and strings stripped,
    at-rule preludes (@media ...) and declaration blocks skipped."""
    css = re.sub(r"/\*.*?\*/", " ", css, flags=re.S)
    css = re.sub(r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'', '""', css)
    out = []
    for m in re.finditer(r"([^{};]*)\{", css):
        pre = m.group(1).strip()
        if pre and not pre.startswith("@"):
            out.append(pre)
    return out


_MAIN_TYPE = re.compile(r"(?<![\w.#\-\[=\"'])main(?![\w\-])")


def test_selector_reader_sees_a_main_type_selector():
    # Anchor: the reader flags the forms the five sites used, and not a
    # class, an id or an attribute value that merely contains the word.
    flagged = [
        "main {", 'body[data-view="home"] main,\nx {',
        'body[data-shell="overlay"] main > .panel {',
        "@media (max-width: 1280px) {\n  main {",
    ]
    for css in flagged:
        assert any(_MAIN_TYPE.search(s) for s in _selectors(css)), css
    clean = [
        ".replay-main-pane {", "#main-x {", '[data-x="main"] {',
        "/* main { */ .a {", '.a { content: "main {"; }',
    ]
    for css in clean:
        assert not any(_MAIN_TYPE.search(s) for s in _selectors(css)), css


def test_no_stylesheet_keys_on_the_main_type_selector():
    files = sorted(CSS_DIR.rglob("*.css"))
    assert len(files) >= 20, f"only {len(files)} stylesheets found"
    hits = []
    for f in files:
        for sel in _selectors(f.read_text(encoding="utf-8")):
            if _MAIN_TYPE.search(sel):
                hits.append(f"{f.relative_to(ROOT).as_posix()}: {sel[:80]}")
    assert not hits, (
        "a stylesheet keys on the `main` type selector; use "
        f".{CLASS} (S144-U-785):\n" + "\n".join(hits))


def test_the_class_keyed_rules_exist_at_every_site():
    # The re-key landed at each of the five sites, so a deleted rule cannot
    # pass the source pin above by absence.
    want = {
        "panels/grid.css": [f".{CLASS} {{"],
        "panels/header.css": [
            f'body[data-view="{v}"] .{CLASS}' for v in _VIEW_IDS],
        "panels/input_activity.css": [f".{CLASS}"],
        "panels/map_state.css": [f'body[data-zen="1"] .{CLASS} {{'],
        "overlay.css": [
            f'body[data-shell="overlay"] .{CLASS},',
            f'body[data-shell="overlay"] .{CLASS} > #right-now,',
            f'body[data-shell="overlay"] .{CLASS} > .panel {{',
        ],
    }
    for rel, needles in want.items():
        text = (CSS_DIR / rel).read_text(encoding="utf-8")
        for n in needles:
            assert n in text, f"{rel} lacks {n!r}"
    narrow = (CSS_DIR / "panels" / "input_activity.css").read_text(
        encoding="utf-8")
    assert narrow.count(f".{CLASS}") >= 2, "both narrow-width rules re-keyed"


def test_the_index_element_carries_the_class():
    html = re.sub(r"<!--.*?-->", " ", INDEX.read_text(encoding="utf-8"),
                  flags=re.S)
    # S144-U-785 (b): the element is a div now (main#view-content is the
    # one main); test_one_main_landmark_s144u785b.py pins the landmarks.
    tags = re.findall(rf'<(\w+)\b[^>]*class="[^"]*\b{CLASS}\b[^"]*"', html)
    assert tags == ["div"], tags


_READ = """() => {
  const el = document.querySelector('.__CLASS__');
  if (!el) return null;
  const pick = (e) => { const cs = getComputedStyle(e); return {
    display: cs.display, cols: cs.gridTemplateColumns.split(' ').length,
    rows: cs.gridTemplateRows.split(' ').length, gap: cs.rowGap,
    colGap: cs.columnGap, pad: [cs.paddingTop, cs.paddingRight,
      cs.paddingBottom, cs.paddingLeft].join(' '),
    grow: cs.flexGrow, minH: cs.minHeight }; };
  const kids = {};
  for (const c of el.children) if (c.id) kids[c.id] = getComputedStyle(c).display;
  return {el: pick(el), kids};
}""".replace("__CLASS__", CLASS)


@pytest.fixture(scope="module")
def page(mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    pg = ctx.new_page()
    pg.add_init_script(_WS_STUB)
    errors: list[str] = []
    pg.on("pageerror", lambda err: errors.append(str(err)))
    pg.goto(mock_server.url + "/?ui_mock=1", wait_until="load",
            timeout=15_000)
    pg.wait_for_function("!!document.body.dataset.view", timeout=10_000)
    yield pg
    pg.close()
    ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def _state(pg, width, shell_attr="", zen="", view=""):
    pg.set_viewport_size({"width": width, "height": 920})
    pg.evaluate("""([s, z, v]) => { const d = document.body.dataset;
      if (s) d.shell = s; else delete d.shell;
      if (z) d.zen = z; else delete d.zen;
      if (v) d.view = v; else delete d.view; }""", [shell_attr, zen, view])
    got = pg.evaluate(_READ)
    assert got is not None, "no .coaching-grid element"
    return got


def test_grid_css_owns_the_default_grid(page):
    got = _state(page, 1920)["el"]
    assert got == {"display": "grid", "cols": 3, "rows": 2, "gap": "18px",
                   "colGap": "18px", "pad": "6px 18px 14px 18px",
                   "grow": "1", "minH": "0px"}, got


@pytest.mark.parametrize("view", _VIEW_IDS)
def test_header_css_hides_the_grid_in_every_view(page, view):
    assert _state(page, 1920, view=view)["el"]["display"] == "none", view


def test_input_activity_css_owns_both_narrow_widths(page):
    mid = _state(page, 1500)["el"]
    assert (mid["cols"], mid["gap"], mid["pad"]) == (
        3, "14px", "4px 14px 12px 14px"), mid
    narrow = _state(page, 1200)["el"]
    assert (narrow["cols"], narrow["rows"], narrow["gap"]) == (
        2, 3, "14px"), narrow


def test_map_state_css_owns_the_zen_grid(page):
    got = _state(page, 1920, zen="1")
    assert (got["el"]["display"], got["el"]["cols"]) == ("grid", 2), got
    # Zen also hides the adaptation panel, so the zen rule really applied.
    assert got["kids"].get("adaptation") == "none", got


def test_overlay_css_collapses_the_wrapper(page):
    got = _state(page, 1920, shell_attr="overlay", view="active-match")
    assert (got["el"]["display"], got["el"]["pad"], got["el"]["gap"]) == (
        "block", "0px 0px 0px 0px", "0px"), got
    assert got["kids"].get("right-now") == "block", got
    for pid in ("adaptation", "item-build"):
        assert got["kids"].get(pid) == "none", (pid, got)
