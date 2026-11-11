"""
tests/snapshot_panels/test_champ_select_rune_side_keyboard.py
S144-U-327 (s144 uiux) - the champ select rune SIDE panel is keyboard-usable.

THE DEFECT. Measured headless under /?ui_mock=1 (sr / aram / arena, the
__csvSeedRunePages hook seeding three pages) before the fix: every
.csv-rune-side-opt (web/js/panels/champ_select.js _csvRuneSidePanelHtml) was a
bare <div> with tabIndex -1, no role, no name beyond its text and no key
handler, so picking a rune page - which sets the session override AND pushes
the page to the client (_csvPushFollowedRune, force) - could be done only with
the mouse. A pick (or the "Save as default" button) re-renders the My Pick
body through innerHTML (_csvScheduleRender), which threw a focused control to
<body> (lane doc section 6, trap 2). Every served page string (keystone,
primary / secondary tree, page id) was spliced into the markup unescaped.

CONTRACT PINNED HERE:
- every page option is role=button, tabindex 0, aria-pressed mirroring
  is-selected, named "Use <keystone> runes - <primary> / <secondary>"
  (", recommended" on the starred page); Tab moves from one to the next;
- Enter and Space pick the page like a click (it takes is-selected), a held
  key does not re-fire, and focus survives the re-render on the same page;
- focus on "Save as default" survives its own re-render;
- a re-render never steals focus that was elsewhere;
- a keyboard-focused option draws an inset ring no ancestor clips;
- served page strings render as text, never as markup.
"""

import pytest

from tests.snapshot_panels.test_champ_select_view import _open_champ_select

_OPT = "#view-champ-select .csv-rune-side-opt"
_SAVE = "#view-champ-select .csv-rune-save-default"

_PAGES = [
    {"pageId": "p1", "keystone": "Lethal Tempo", "primary": "Precision", "secondary": "Domination", "perk_ids": []},
    {"pageId": "p2", "keystone": "Fleet Footwork", "primary": "Precision", "secondary": "Resolve", "perk_ids": []},
    {"pageId": "p3", "keystone": "Hail of Blades", "primary": "Domination", "secondary": "Precision", "perk_ids": []},
]

_SEED_JS = """(pages) => {
  const side = document.querySelector('.csv-rune-side');
  const builds = document.querySelector('.csv-builds');
  const mode = builds ? (builds.dataset.mode || 'sr') : 'sr';
  window.__csvSeedRunePages(side.dataset.champion, mode, {
    pages: pages,
    builds: [{buildId: side.dataset.buildId, recommendedPageId: 'p2'}],
  });
  return document.querySelectorAll('.csv-rune-side-opt').length;
}"""

_ACTIVE_JS = """() => {
  const a = document.activeElement;
  if (!a || a === document.body) return null;
  return {
    page: a.dataset ? (a.dataset.pageId || "") : "",
    id: a.id || "",
    opt: a.classList.contains('csv-rune-side-opt'),
    marked: !!a.__s144u327,
  };
}"""


def _seed(page, pages=None) -> None:
    """Seed the rune-page cache. The panel's own POST (the mock server answers
    {} -> zero pages) can land after a seed and empty it again, so re-seed
    until the seeded options hold."""
    pages = pages or _PAGES
    page.wait_for_function(
        "() => { const s = document.querySelector('.csv-rune-side'); return !!(s && s.dataset.buildId); }",
        timeout=10_000,
    )
    for _ in range(10):
        page.evaluate(_SEED_JS, pages)
        page.wait_for_timeout(250)
        n = page.evaluate("(s) => document.querySelectorAll(s).length", _OPT)
        if n == len(pages):
            return
    raise AssertionError(f"rune side never held {len(pages)} seeded pages")


def _mark(page) -> None:
    page.evaluate(
        "(s) => document.querySelectorAll(s).forEach(e => { e.__s144u327 = 1; })",
        _OPT + ", " + _SAVE,
    )


def _wait_rebuilt(page) -> None:
    page.wait_for_function(
        "(s) => { const e = document.querySelector(s); return !!e && !e.__s144u327; }",
        arg=_OPT,
        timeout=10_000,
    )


def _focus_page(page, pid: str) -> None:
    page.evaluate(
        "([s, p]) => Array.from(document.querySelectorAll(s)).find(o => o.dataset.pageId === p).focus()",
        [_OPT, pid],
    )


@pytest.mark.parametrize("mode", ["sr", "aram", "arena"])
def test_every_page_option_is_a_named_keyboard_button(mode, mock_server, pw_browser):
    ctx, page, errors = _open_champ_select(pw_browser, mock_server, mode)
    try:
        _seed(page)
        opts = page.evaluate(
            "(s) => Array.from(document.querySelectorAll(s)).map(o => ({"
            " page: o.dataset.pageId, tab: o.tabIndex,"
            " role: o.getAttribute('role'),"
            " pressed: o.getAttribute('aria-pressed'),"
            " label: o.getAttribute('aria-label'),"
            " sel: o.classList.contains('is-selected') }))",
            _OPT,
        )
        assert [o["page"] for o in opts] == ["p1", "p2", "p3"], (mode, opts)
        for o in opts:
            assert o["tab"] == 0, (mode, o)
            assert o["role"] == "button", (mode, o)
            assert o["pressed"] == ("true" if o["sel"] else "false"), (mode, o)
        assert [o["label"] for o in opts] == [
            "Use Lethal Tempo runes - Precision / Domination",
            "Use Fleet Footwork runes - Precision / Resolve, recommended",
            "Use Hail of Blades runes - Domination / Precision",
        ], (mode, opts)
        # Tab order: p1 -> p2 -> p3.
        _focus_page(page, "p1")
        page.keyboard.press("Tab")
        assert (page.evaluate(_ACTIVE_JS) or {}).get("page") == "p2", mode
        page.keyboard.press("Tab")
        assert (page.evaluate(_ACTIVE_JS) or {}).get("page") == "p3", mode
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [{mode}]: {errors[:3]}"


@pytest.mark.parametrize("mode,key", [("sr", "Enter"), ("aram", " "), ("arena", "Enter")])
def test_a_key_picks_the_page_and_focus_survives_the_rerender(mode, key, mock_server, pw_browser):
    ctx, page, errors = _open_champ_select(pw_browser, mock_server, mode)
    try:
        _seed(page)
        # p2 is selected (recommended, no default / override); pick p3.
        _focus_page(page, "p3")
        _mark(page)
        page.keyboard.press(key)
        _wait_rebuilt(page)
        page.wait_for_function(
            "(s) => { const o = Array.from(document.querySelectorAll(s))"
            ".find(e => e.dataset.pageId === 'p3');"
            " return !!o && o.classList.contains('is-selected'); }",
            arg=_OPT,
            timeout=10_000,
        )
        state = page.evaluate(
            "(s) => Array.from(document.querySelectorAll(s)).map(o =>"
            " [o.dataset.pageId, o.classList.contains('is-selected'),"
            " o.getAttribute('aria-pressed')])",
            _OPT,
        )
        assert state == [
            ["p1", False, "false"],
            ["p2", False, "false"],
            ["p3", True, "true"],
        ], (mode, state)
        got = page.evaluate(_ACTIVE_JS)
        assert got and got["opt"] and got["page"] == "p3" and not got["marked"], (mode, got)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [{mode}]: {errors[:3]}"


def test_a_held_key_does_not_refire(mock_server, pw_browser):
    ctx, page, errors = _open_champ_select(pw_browser, mock_server, "sr")
    try:
        _seed(page)
        fired = page.evaluate(
            "(s) => { const o = Array.from(document.querySelectorAll(s))"
            ".find(e => e.dataset.pageId === 'p1'); let n = 0;"
            " o.addEventListener('click', () => { n += 1; });"
            " o.dispatchEvent(new KeyboardEvent('keydown',"
            " {key: 'Enter', repeat: true, bubbles: true, cancelable: true}));"
            " return n; }",
            _OPT,
        )
        assert fired == 0, fired
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [sr]: {errors[:3]}"


def test_focus_on_save_as_default_survives_its_rerender(mock_server, pw_browser):
    ctx, page, errors = _open_champ_select(pw_browser, mock_server, "sr")
    try:
        _seed(page)
        page.evaluate("(s) => document.querySelector(s).focus()", _SAVE)
        _mark(page)
        page.keyboard.press("Enter")
        _wait_rebuilt(page)
        got = page.evaluate(_ACTIVE_JS)
        assert got and got["id"] == "csv-rune-save-default" and not got["marked"], got
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [sr]: {errors[:3]}"


def test_a_rerender_never_steals_focus(mock_server, pw_browser):
    ctx, page, errors = _open_champ_select(pw_browser, mock_server, "sr")
    try:
        _seed(page)
        page.evaluate("() => { if (document.activeElement) document.activeElement.blur(); }")
        _mark(page)
        page.evaluate(_SEED_JS, _PAGES)
        _wait_rebuilt(page)
        assert page.evaluate(_ACTIVE_JS) is None
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [sr]: {errors[:3]}"


_RING_JS = r"""(el) => {
  const bs = getComputedStyle(el).boxShadow || "none";
  if (bs === "none") return {ring: false, bs};
  const r = el.getBoundingClientRect();
  const cuts = [];
  for (let a = el.parentElement; a; a = a.parentElement) {
    const s = getComputedStyle(a);
    const ar = a.getBoundingClientRect();
    const cl = ar.left + a.clientLeft, ct = ar.top + a.clientTop;
    const cr = cl + a.clientWidth, cb = ct + a.clientHeight;
    if (s.overflowX !== "visible" && (r.left < cl - 0.5 || r.right > cr + 0.5)) {
      cuts.push(["x", a.className]);
    }
    if (s.overflowY !== "visible" && (r.top < ct - 0.5 || r.bottom > cb + 0.5)) {
      cuts.push(["y", a.className]);
    }
  }
  return {ring: true, inset: /\binset\b/.test(bs), cuts, bs,
          fv: el.matches(":focus-visible")};
}"""


@pytest.mark.parametrize("mode", ["sr", "aram", "arena"])
def test_a_focused_option_draws_an_unclipped_inset_ring(mode, mock_server, pw_browser):
    ctx, page, errors = _open_champ_select(pw_browser, mock_server, mode)
    try:
        _seed(page)
        for pid in ("p1", "p2", "p3"):
            _focus_page(page, pid)
            page.keyboard.press("Shift")
            ring = page.evaluate("(s) => (" + _RING_JS + ")(document.activeElement)", _OPT)
            assert ring["ring"] and ring["inset"] and ring["fv"], (mode, pid, ring)
            assert not ring["cuts"], (mode, pid, ring)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [{mode}]: {errors[:3]}"


def test_served_page_strings_render_as_text(mock_server, pw_browser):
    ctx, page, errors = _open_champ_select(pw_browser, mock_server, "sr")
    hostile = [
        {
            "pageId": 'q"1',
            "keystone": "<b>Conqueror</b>",
            "primary": "<i>Precision</i>",
            "secondary": "Resolve",
            "perk_ids": [],
        },
        {"pageId": "p2", "keystone": "Fleet Footwork", "primary": "Precision", "secondary": "Resolve", "perk_ids": []},
    ]
    try:
        _seed(page, hostile)
        res = page.evaluate(
            "(s) => { const o = document.querySelector(s); return {"
            " page: o.dataset.pageId,"
            " tags: o.querySelectorAll('b, i').length,"
            " name: o.querySelector('.csv-rune-side-name').textContent,"
            " label: o.getAttribute('aria-label') }; }",
            _OPT,
        )
        assert res["page"] == 'q"1', res
        assert res["tags"] == 0, res
        assert "<b>Conqueror</b>" in res["name"], res
        assert res["label"] == "Use <b>Conqueror</b> runes - <i>Precision</i> / Resolve", res
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [sr]: {errors[:3]}"
