"""
tests/snapshot_panels/test_champ_select_question_mark_tone_s144u705.py
S144-U-705 (s144 uiux): every champ select "?" portrait placeholder takes
ONE tone, the --text-dim empty-slot tone (S144-U-271 / RM-1197), and a
v2.1-scale size fitted to its box, and clears AA on its resolved surface
on every theme. Rendered by web/js/panels/champ_select.js into five boxes
(web/css/panels/champ_select_view.css): My Pick (`.csv-mypick-icon`), the
ARAM bench (`.csv-bench-cell-icon`), the Arena duo and enemy cells
(`.csv-duo-cell-icon`, `.csv-arena-cell-icon`) and the Pick & Ban grid
(`.csv-pb168-icon`). A box draws "?" for a missing portrait URL and, since
S144-U-704, for a portrait that fails to load.

MEASURED headless before the fix (/?ui_mock=1&mode=<sr|aram|arena>
#champ-select, 1920x920, every /img/champion/ request page-routed to 404),
filed as the S144-U-704 FUTURE:
- the Pick & Ban "?" and a hovering / locked My Pick "?" inherited the
  column's 27 px near-white (not a v2.1 size; 27 px in My Pick's 84 px
  content box is a third of it);
- a filled Arena cell's "?" was 18 px near-white;
- the duo "?" and the no-pick My Pick "?" were --text-faint at 29 px and
  an off-scale 49 px;
- only the bench (S144-U-703) and the empty Arena slot (S144-U-700) drew
  the --text-dim empty-slot tone.
So the same "no portrait" state read as an empty slot in two boxes and as
a bright glyph in the others.

RULING: every "?" box sets color --text-dim and line-height 1, at the v2.1
token about half its content box: My Pick --fs-display (46 px in 84),
the duo --fs-lg (29 in 62), the bench and Pick & Ban --fs-md (22 in 46 /
44), the Arena cell --fs-sm (18 in 30, the S144-U-700 size). The pair, not
the token: each "?" is measured over its own resolved surface.

Fixtures: the served ui_mock champ select files, unchanged; the only route
is the 404 on champion portraits, so every portrait box draws "?". The
no-pick My Pick state is reached by giving the rendered box its own
`empty` class and "?" text (the template's no-pick output). No game data.
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_champ_select_champ_icon_served_strings import (
    _NO_MOTION,
)
from tests.snapshot_panels.test_ds_cards_muted_text_contrast import _HELPERS
from tests.snapshot_panels.test_ds_matchup_text_contrast import _ratio

_MODES = ["sr", "aram", "arena"]
_THEMES = ["hextech", "terminal", "ember", "bloodmoon", "moonlit", "arcane"]
_BOXES = (".csv-mypick-icon, .csv-bench-cell-icon, .csv-duo-cell-icon,"
          " .csv-arena-cell-icon, .csv-pb168-icon")
# docs/UI_SCALE_SPEC_V2.md v2.1, web/css/tokens.css --fs-xs .. --fs-display.
_SCALE = {16, 18, 22, 26, 29, 37, 46}
# Every box each mode must draw a "?" in once portraits 404 (an anchor: a
# render with no "?" box would pass every check below vacuously).
_EXPECT = {
    "sr": {"csv-mypick-icon", "csv-pb168-icon"},
    "aram": {"csv-mypick-icon", "csv-bench-cell-icon"},
    "arena": {"csv-duo-cell-icon", "csv-arena-cell-icon"},
}
# The Arena pane draws no My Pick box (its duo row stands in for it).
_HAS_MYPICK = {"sr", "aram"}

_READY = """() => {
  if (!document.querySelector('#view-champ-select :is(""" + _BOXES + """)'))
    return false;
  return [...document.querySelectorAll('#view-champ-select img')]
    .filter((i) => (i.getAttribute('src') || '').includes('/img/champion/'))
    .every((i) => i.complete
                  && (i.naturalWidth > 0 || i.style.display === 'none'));
}"""

_READ = """async () => {
  await document.fonts.ready;
""" + _HELPERS + """
  const probe = document.createElement('div');
  probe.style.color = 'var(--text-dim)';
  document.body.appendChild(probe);
  const dim = getComputedStyle(probe).color;
  probe.remove();
  const one = (box, state) => {
    const txt = [...box.childNodes].filter(
      (n) => n.nodeType === 3 && n.textContent.trim());
    if (!txt.length || box.textContent.trim() !== '?') return null;
    // A box inside a collapsed container paints nothing (and has no box).
    if (!box.checkVisibility()) return null;
    const r = box.getBoundingClientRect();
    const b = {l: r.left + box.clientLeft, t: r.top + box.clientTop,
               w: box.clientWidth, h: box.clientHeight};
    const rng = document.createRange();
    rng.selectNodeContents(txt[0]);
    const g = rng.getBoundingClientRect();
    const cs = getComputedStyle(box);
    const s = surface(box);
    return {state, cls: [...box.classList].find((c) => c.endsWith('-icon')),
            all: box.className, box: b,
            glyph: {l: g.left, t: g.top, w: g.width, h: g.height},
            fs: parseFloat(cs.fontSize), lh: cs.lineHeight,
            color: cs.color, dim,
            fg: s ? over(rgba(cs.color), s) : null, bg: s};
  };
  const out = [];
  document.querySelectorAll('#view-champ-select :is(""" + _BOXES + """)')
    .forEach((box) => { const r = one(box, 'rendered'); if (r) out.push(r); });
  // The no-pick My Pick: the template writes class "empty" and text "?".
  const mp = document.querySelector('#view-champ-select .csv-mypick-icon');
  if (mp) {
    mp.classList.remove('locked', 'hovering');
    mp.classList.add('empty');
    mp.textContent = '?';
    const r = one(mp, 'no-pick');
    if (r) out.push(r);
  }
  return {theme: document.documentElement.dataset.theme || 'hextech', out};
}"""


@pytest.fixture(scope="module")
def renders():
    return {}


def _render(renders, mock_server, pw_browser, mode, theme):
    key = (mode, theme)
    if key in renders:
        return renders[key]
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_NO_MOTION)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/img/champion/**",
               lambda r: r.fulfill(status=404, body=""))
    try:
        page.goto(
            mock_server.url
            + f"/?ui_mock=1&mode={mode}&theme={theme}#champ-select",
            wait_until="domcontentloaded", timeout=15_000,
        )
        page.wait_for_function(_READY, timeout=10_000)
        page.wait_for_timeout(300)
        page.wait_for_function(_READY, timeout=10_000)
        got = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert got["theme"] == theme, f"booted on {got['theme']}, not {theme}"
    renders[key] = got["out"]
    return got["out"]


@pytest.mark.parametrize("mode", _MODES)
def test_every_question_mark_box_is_drawn(renders, mock_server, pw_browser,
                                          mode):
    marks = _render(renders, mock_server, pw_browser, mode, "hextech")
    drawn = {m["cls"] for m in marks if m["state"] == "rendered"}
    assert _EXPECT[mode] <= drawn, (mode, sorted(drawn))
    no_pick = any(m["state"] == "no-pick" for m in marks)
    assert no_pick == (mode in _HAS_MYPICK), (mode, marks)


@pytest.mark.parametrize("mode", _MODES)
def test_every_question_mark_takes_the_empty_slot_tone(
        renders, mock_server, pw_browser, mode):
    marks = _render(renders, mock_server, pw_browser, mode, "hextech")
    assert marks
    for m in marks:
        assert m["color"] == m["dim"], (mode, m["state"], m["all"],
                                        m["color"], m["dim"])


@pytest.mark.parametrize("mode", _MODES)
def test_every_question_mark_is_on_the_scale_and_fitted_to_its_box(
        renders, mock_server, pw_browser, mode):
    marks = _render(renders, mock_server, pw_browser, mode, "hextech")
    assert marks
    for m in marks:
        side = min(m["box"]["w"], m["box"]["h"])
        # A v2.1 token, about half the content box, line-height 1.
        assert m["fs"] in _SCALE, (mode, m["state"], m["all"], m["fs"])
        assert 0.4 <= m["fs"] / side <= 0.62, (mode, m["state"], m["all"],
                                               m["fs"], side)
        assert m["lh"] == f"{m['fs']:g}px", (mode, m["all"], m["lh"])
        box, g = m["box"], m["glyph"]
        dx = (g["l"] + g["w"] / 2) - (box["l"] + box["w"] / 2)
        dy = (g["t"] + g["h"] / 2) - (box["t"] + box["h"] / 2)
        assert abs(dx) <= 1 and abs(dy) <= 1, (mode, m["all"], dx, dy)
        assert g["t"] >= box["t"] - 0.5, (mode, m["all"])
        assert g["t"] + g["h"] <= box["t"] + box["h"] + 0.5, (mode, m["all"])


@pytest.mark.parametrize("theme", _THEMES)
@pytest.mark.parametrize("mode", _MODES)
def test_every_question_mark_reaches_aa_on_its_surface(
        renders, mock_server, pw_browser, mode, theme):
    marks = _render(renders, mock_server, pw_browser, mode, theme)
    assert marks
    for m in marks:
        assert m["color"] == m["dim"], (mode, theme, m["all"], m["color"])
        assert m["fg"] and m["bg"], (mode, theme, m["all"])
        r = _ratio(m["fg"], m["bg"])
        # WCAG 1.4.3: 3:1 for large text (24 px and up), 4.5:1 otherwise.
        need = 3.0 if m["fs"] >= 24 else 4.5
        assert r >= need, (mode, theme, m["state"], m["all"], round(r, 2),
                           m["fs"])
