"""
tests/snapshot_panels/test_overlay_aram_balance_contrast.py
S144-U-303 (s144 uiux): the in-game ARAM balance widget (w-arambalance,
#aram-balance-panel on ?overlay=1&mode=aram) paints only the overlay palette
(doctrine section 5, "no colour literal outside this table reaches a
widget"), paints no red on its AMBIENT tier (rule 4 and section 5: lethal
red is the ONE emergency pop-out), and every line of its balance rows
reaches the WCAG 1.4.3 AA text floor on its own backing in all six themes,
over any game pixel, both live and in the idle recede.

WHY. S144-U-299 swept every League overlay widget ?ui_mock=1 paints, and
S144-U-302 the three coach widgets; w-arambalance was the last League
widget unswept (FUTURE (p)). The ui_mock route serves no balance map, so
the grid never painted in either sweep. This module serves the real
16.12.1 map test_aram_balance_view.py carries (route-stubbed, as there).

THE DEFECTS (measured on HEAD, headless Chromium, before the fix). The
panel rode its dashboard sheet (panels/aram_balance.css) into the overlay
untouched:
- dashboard inks, so every line changed with the theme (the YOU tag read
  --gold: gold in hextech, (171, 158, 188) lilac in arcane; the head, chip
  labels and the "no ARAM changes" line read the theme's --text-faint);
- three reds on an ambient widget: the ENEMY tag and every nerf value
  painted --ovx-red itself (232, 64, 87 through the --signal-bad
  re-point; the theme's --bad on the value), and every enemy row a 0.18
  red tint, five rows of it;
- every row line sat on a 0.03 white wash, a 0.18 green (YOU) or a 0.18
  red (ENEMY) tint over the bare 0.58 widget frame: over a white game
  pixel each theme's worst line read 1.00:1 to 1.02:1 live and 1.00:1 to
  1.01:1 idle (s144 cycle 295 re-measure on the s159 main: 53 low lines
  per theme, all in the loaded grid; the unavailable state already passed
  on the s159 head / empty rule).

THE FIX (web/css/overlay.css, overlay-scoped; the dashboard is untouched).
Each balance row is an inset row on rgba(--ovx-bg-nested, 0.9), the
doctrine section 5 "inset rows / chips inside a widget at 0.9 alpha"
backing (the S144-U-301 / U-302 precedent); the chips drop their white
wash (their hairline border is the chip). YOU keeps the gold inset edge.
Inks re-point to the table: the name --ovx-text, the YOU tag --ovx-gold,
ALLY --ovx-cyan, ENEMY neutral rgba(--ovx-text, 0.70) (the B-OVL-4
neutral re-map), chip labels and "no ARAM changes" the 0.70 reminder ink,
a buff --ovx-good, a nerf --ovx-warn (section 5: "ambient bad news, never
red"). The signed +/- text still carries direction (WCAG 1.4.1), so the
hue is a redundant cue.

THE HEAD AND THE EMPTY LINE: the s159 landing (main 7cba5420d) already put
the head caption and the empty / loading / failure line on the same 0.9
inset backing under rgba(--ovx-text, 0.75). This module keeps that rule
(the U-303 sheet adds no head / empty rule of its own) and pins it in the
loaded grid too, so no line of the widget sits on the bare 0.58 frame.

Contrast pair: the S144-U-299 method (_READ reads each line with
getComputedStyle; _worst composes the ink over every backing of the line
and its ancestors up to the widget, then the widget opacity, over a game
pixel G in {0, 64, 128, 192, 255}). Large text (24 px, or 18.66 px at
weight 700 or more; WCAG 1.4.3) is held at 3:1, everything else at 4.5:1.
"""
import json

import pytest

from tests.snapshot_panels._mock_mode import mode_state, wait_for_mode
from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_aram_balance_view import _BALANCE_MAP
from tests.snapshot_panels.test_overlay_hotkey_hint_contrast import _worst
from tests.snapshot_panels.test_overlay_league_text_contrast import (
    _READ,
    _SHEET,
    _THEMES,
)

_AA = 4.5
_LARGE_FLOOR = 3.0
_WID = "w-arambalance"
_STATES = ("loaded", "unavailable")
_NESTED = [10, 14, 20]
_FRAME = [22, 32, 46]
# The --ovx-* table (web/css/overlay.css section 0) as rgb triples.
_GOLD = [200, 170, 110]
_CYAN = [10, 200, 185]
_GOOD = [55, 208, 138]
_WARN = [232, 163, 61]
_TEXT = [255, 255, 255]
_RED = [232, 64, 87]
# One read of the chip borders and the YOU edge (not text, so _READ skips
# them): the palette law covers every colour the widget paints.
_EDGES = """() => {
  const w = document.querySelector('.ovx-widget[data-ovx-id="w-arambalance"]');
  const out = {chips: [], self: '', rows: []};
  if (!w) return out;
  for (const c of w.querySelectorAll('.ab-chip')) {
    out.chips.push({cls: c.className,
                    border: getComputedStyle(c).borderTopColor,
                    bg: getComputedStyle(c).backgroundColor});
  }
  const s = w.querySelector('.ab-row-self');
  if (s) out.self = getComputedStyle(s).boxShadow;
  for (const r of w.querySelectorAll('.ab-row')) {
    out.rows.push({cls: r.className, bg: getComputedStyle(r).backgroundColor});
  }
  return out;
}"""

_READ_W = _READ.replace(
    "size: parseFloat(cs.fontSize)}",
    "size: parseFloat(cs.fontSize), weight: parseFloat(cs.fontWeight)}")
assert _READ_W != _READ, "the weight read did not splice into _READ"


def _route(state):
    if state == "loaded":
        body, status = json.dumps(_BALANCE_MAP), 200
    else:
        # The S144-T-755 route's failure reply: a 503 the panel shows as
        # "ARAM balance unavailable".
        body = json.dumps({"ok": False,
                           "error": "aram-balance unavailable - see logs"})
        status = 503

    def handler(route):
        route.fulfill(status=status, content_type="application/json",
                      body=body)
    return handler


@pytest.fixture(scope="module")
def measured():
    return {}


def _measure(mock_server, pw_browser, theme, state, overlay=True):
    mock_server._store["data"] = mode_state("aram")
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.route("**/api/aram-balance", _route(state))
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    want = ".ab-chip" if state == "loaded" else ".ab-empty"
    try:
        if overlay:
            page.goto(mock_server.url
                      + f"/?ui_mock=1&mode=aram&overlay=1&theme={theme}",
                      wait_until="domcontentloaded", timeout=15_000)
            page.wait_for_function(
                "() => document.body.dataset.shell === 'overlay'",
                timeout=10_000)
            page.wait_for_selector(
                f'.ovx-widget[data-ovx-id="{_WID}"] {want}',
                state="visible", timeout=10_000)
        else:
            page.goto(mock_server.url
                      + f"/?ui_mock=1&mode=aram&theme={theme}#active-match",
                      wait_until="domcontentloaded", timeout=15_000)
            page.wait_for_selector(f"#aram-balance-panel {want}",
                                   state="visible", timeout=10_000)
        wait_for_mode(page, "aram")
        page.add_style_tag(content=_SHEET)
        if overlay:
            got = {"live": page.evaluate(_READ_W, 0),
                   "idle": page.evaluate(_READ_W, 1),
                   "edges": page.evaluate(_EDGES)}
        else:
            got = {"dash": page.evaluate(
                "() => { const q = (s) => document.querySelector("
                "'#aram-balance-panel ' + s);"
                " const p = document.createElement('span');"
                " p.style.color = 'var(--signal-bad)';"
                " document.body.appendChild(p);"
                " const bad = getComputedStyle(p).color; p.remove();"
                " return {enemy: getComputedStyle(q('.ab-kind-enemy')).color,"
                " bad: bad}; }")}
        got["theme"] = page.evaluate(
            "() => document.documentElement.dataset.theme || 'hextech'")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert got["theme"] == theme, f"booted on {got['theme']}, not {theme}"
    return got


def _get(measured, mock_server, pw_browser, theme, state):
    key = (theme, state)
    if key not in measured:
        measured[key] = _measure(mock_server, pw_browser, theme, state)
    return measured[key]


def _floor(ln):
    large = ln["size"] >= 24 or (ln["size"] >= 18.66 and ln["weight"] >= 700)
    return _LARGE_FLOOR if large else _AA


def _near(rgb, want, tol=1):
    # The 0.58 frame reads back (22, 33, 47): Chromium stores the alpha in
    # 8 bits and serializes the un-premultiplied parts, so each part may
    # drift by one.
    return all(abs(a - b) <= tol for a, b in zip(rgb[:3], want))


def _first(cls):
    return cls.split()[0] if cls else ""


def _rgba(css):
    nums = css[css.index("(") + 1:css.index(")")].replace(",", " ").split()
    vals = [float(n) for n in nums if n != "/"]
    return [round(v) for v in vals[:3]] + [vals[3] if len(vals) > 3 else 1.0]


@pytest.mark.parametrize("state", _STATES)
@pytest.mark.parametrize("theme", _THEMES)
def test_every_balance_row_line_reaches_aa_live_and_idle(
        theme, state, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, theme, state)
    low = []
    for phase in ("live", "idle"):
        lines = got[phase].get(_WID)
        # Anchor: a widget that failed to paint would pass the loop.
        assert lines, f"{phase}: {_WID} read no text ({sorted(got[phase])})"
        texts = [ln["text"] for ln in lines]
        if state == "loaded":
            for want in ("YOU", "ALLY", "ENEMY", "no ARAM changes",
                         "+5%", "-5%", "DMG dealt"):
                assert want in texts, (phase, want, texts)
        else:
            assert "ARAM balance unavailable" in texts, texts
        if phase == "idle":
            assert all(0 < ln["wop"] < 1.0 for ln in lines), phase
        framed = set()
        for ln in lines:
            assert not ln["aria"], ln
            own = ln["layers"][0] if ln["layers"] else None
            if own is not None and _near(own, _FRAME):
                framed.add(_first(ln["cls"]))
                continue
            ratio = _worst(ln)
            if ratio < _floor(ln):
                low.append((phase, ln["cls"], ln["text"], round(ratio, 2),
                            ln["color"], ln["layers"][:2]))
        # No line of the widget sits on the bare frame (the head and the
        # empty line ride the s159 inset backing too).
        assert not framed, (phase, framed)
    assert not low, f"{theme} {state}: {low}"


_INK = {
    "ab-head": (_TEXT, 0.75),
    "ab-empty": (_TEXT, 0.75),
    "ab-kind ab-kind-self": (_GOLD, 1.0),
    "ab-kind ab-kind-ally": (_CYAN, 1.0),
    "ab-kind ab-kind-enemy": (_TEXT, 0.70),
    "ab-name": (_TEXT, 1.0),
    "ab-chip-label": (_TEXT, 0.70),
    "ab-neutral": (_TEXT, 0.70),
    # S144-U-748: the chip's spoken ", buff" / ", nerf" suffix, a 1px
    # clipped box that paints nothing, still read by every text sweep.
    "ab-sr": (_TEXT, 1.0),
}


@pytest.mark.parametrize("state", _STATES)
@pytest.mark.parametrize("theme", _THEMES)
def test_the_widget_paints_only_the_overlay_palette_and_no_red(
        theme, state, measured, mock_server, pw_browser):
    # Palette law (doctrine section 5): every ink and backing is an --ovx-*
    # part, the same in every theme, and no red reaches the ambient widget.
    got = _get(measured, mock_server, pw_browser, theme, state)
    lines = got["live"][_WID]
    seen = set()
    for ln in lines:
        cls = ln["cls"]
        rgb, alpha = ln["color"][:3], ln["color"][3]
        assert not _near(rgb, _RED, 8), ln
        for layer in ln["layers"]:
            assert not _near(layer, _RED, 8), ln
            assert _near(layer, _NESTED) or _near(layer, _FRAME), ln
        if cls in _INK:
            want, a = _INK[cls]
            assert _near(rgb, want) and abs(alpha - a) < 0.01, ln
            seen.add(cls)
        elif cls == "ab-chip-val":
            assert any(_near(rgb, h) for h in (_GOOD, _WARN, _TEXT)), ln
            assert alpha == 1.0, ln
            seen.add(cls)
        else:
            raise AssertionError(f"unpinned line {cls!r}: {ln}")
        assert ln["layers"] and _near(ln["layers"][0], _NESTED), ln
        assert abs(ln["layers"][0][3] - 0.9) < 0.01, ln
    if state == "unavailable":
        assert seen == {"ab-head", "ab-empty"}, seen
        return
    assert seen >= set(_INK) - {"ab-empty"} | {"ab-chip-val"}, seen
    edges = got["edges"]
    vals = {}
    for c in edges["chips"]:
        border = _rgba(c["border"])
        assert _rgba(c["bg"])[3] == 0, c
        if "ab-good" in c["cls"]:
            vals["good"] = border
            assert _near(border, _GOOD) and abs(border[3] - 0.45) < 0.01, c
        elif "ab-bad" in c["cls"]:
            vals["bad"] = border
            assert _near(border, _WARN) and abs(border[3] - 0.45) < 0.01, c
        else:
            assert _near(border, _GOLD), c
    assert set(vals) == {"good", "bad"}, edges["chips"]
    for row in edges["rows"]:
        bg = _rgba(row["bg"])
        assert _near(bg, _NESTED) and abs(bg[3] - 0.9) < 0.01, row
    assert "200, 170, 110" in edges["self"], edges["self"]


def test_the_dashboard_panel_keeps_its_own_palette(mock_server, pw_browser):
    # Overlay-scoped: the dashboard grid still paints the ENEMY tag in the
    # theme's --signal-bad (it is not a HUD and has no emergency tier).
    got = _measure(mock_server, pw_browser, "hextech", "loaded",
                   overlay=False)
    assert got["dash"]["enemy"] == got["dash"]["bad"], got["dash"]
    assert _rgba(got["dash"]["enemy"])[:3] != _TEXT, got["dash"]
