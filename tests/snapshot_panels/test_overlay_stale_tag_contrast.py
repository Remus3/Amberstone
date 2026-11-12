"""The overlay STALE tag reaches WCAG AA on every widget that carries it, live and idle.

tests/snapshot_panels/test_overlay_stale_tag_contrast.py

S144-U-304 (s144 uiux cycle 296): the overlay STALE tag (overlay.css section
6b, s136-T12) reaches the WCAG 1.4.3 AA text floor (4.5:1) on every widget
that carries it - w-lead, w-choices and w-callouts, the three #right-now
mounts - in all six themes, at both stale stages (gold at stale, warn amber at
severe), live and in the idle recede, over any game pixel.

WHY. s136-T12 replaced the overlay's stale DIM with this tag, so in-game the
tag is the ONLY stale cue (the panel head carrying the dashboard's age badge
is hidden on the overlay). The League overlay sweeps (S144-U-299 / U-302 /
U-303) read text nodes only, never a ::after, so nothing measured it.

THE DEFECT. The tag is a ::after of the widget box, so on w-choices and
w-callouts (whose chips / rows carry the nested backing but whose frame is
the bare rgba(--ovx-bg, 0.58)) it painted straight on the see-through frame:
over a white game pixel the gold read 1.74:1 live and 1.55:1 idle, the warn
amber 1.90 / 1.65 - every theme, both stages, under even the 3:1 graphics
floor. On w-lead (nested 0.9 frame) the gold read 4.27:1 idle. The tag says
"this coaching is out of date"; at 1.6:1 over a bright game frame it is
effectively not there.

THE FIX. The tag carries its own inset backing, rgba(--ovx-bg-nested, 0.9) -
the inset-row / chip backing every other in-widget label already sits on
(S144-U-301 moved the objective chips onto it) - with a small pad and the
chip radius. The frame itself is unchanged: its 0.58 see-through is the
operator-gated DS3 question. Inks unchanged (gold 0.90 / warn), so the
s136-T12 colour pins and the never-red rule hold. After: see the QA ledger,
S144-U-304.

Contrast pair (the S144-U-275 / U-299 method, tests/snapshot_panels/
test_overlay_hotkey_hint_contrast._worst): the ::after ink over the ::after
backing over the widget backing, then the widget opacity, over a game pixel
G in {0, 64, 128, 192, 255}, against the same chain without the ink. The tag
is 11 px (--fs-ov-head), far under 18.66 px, so 4.5:1 binds.
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_ds_cards_muted_text_contrast import _HELPERS
from tests.snapshot_panels.test_overlay_hotkey_hint_contrast import _worst

_THEMES = ["hextech", "terminal", "ember", "bloodmoon", "moonlit", "arcane"]
_STAGES = (("stale", 5), ("severe", 13))
_TAGGED = {"w-lead", "w-choices", "w-callouts"}
_AA = 4.5
_LARGE = 18.66
_SHEET = "*, *::before, *::after { transition: none !important; }"

# The real renderer markup: callouts.js _leadHtml / _calloutRowHtml (hand
# stamped, as test_stale_fade_view_t12 does, because those helpers are not
# exported) and coach_choices.js _chipHtml through its test seam. Re-stamped
# before every read so a mock state tick cannot leave a mount empty.
_STAMP = """
  const ch = await import('/js/panels/coach_choices.js');
  const lead = document.getElementById('rn-lead');
  lead.hidden = false; lead.classList.add('rc-lead', 'rc-lead-even');
  lead.innerHTML = '<span class="rc-lead-line">Push mid wave then reset</span>'
    + '<span class="rc-lead-tag">EVEN</span>';
  const co = document.getElementById('rn-callouts');
  co.hidden = false;
  co.innerHTML = '<div class="rc-co-row" data-kind="objective">'
    + '<span class="rc-co-line">Drake in 45s - ward river</span>'
    + '<span class="rc-co-eta">0:45</span></div>';
  const cc = document.getElementById('rn-choices');
  if (cc.hidden || !cc.querySelector('.rc-chip')) {
    cc.hidden = false;
    cc.innerHTML = ch._internals._chipHtml({key: 'A', label: 'Take drake'});
  }
"""

# Age #right-now into the wanted stage through the page's own web/js/lib/state.js
# (main.js applyStaleness stamps the class; nothing is hand-stamped on the
# panel root), set the idle recede, then read every tagged widget.
_READ = """async ([age, klass, idle]) => {
""" + _HELPERS + _STAMP + """
  const m = await import('/js/lib/state.js');
  const root = document.getElementById('right-now');
  for (let i = 0; i < 60 && !root.classList.contains(klass); i++) {
    m.state.lastTouch.right_now = Date.now() / 1000 - age;
    await new Promise((r) => setTimeout(r, 100));
  }
  m.state.lastTouch.right_now = Date.now() / 1000 - age;
  document.body.setAttribute('data-rc-idle', idle ? '1' : '0');
  await new Promise((r) => requestAnimationFrame(() => r()));
  const out = {cls: root.className, tags: {}};
  for (const w of root.querySelectorAll('.ovx-widget')) {
    if (!w.checkVisibility()) continue;
    const a = getComputedStyle(w, '::after');
    let wop = 1;
    for (let n = w; n; n = n.parentElement)
      wop *= parseFloat(getComputedStyle(n).opacity);
    const wb = rgba(getComputedStyle(w).backgroundColor);
    const ab = rgba(a.backgroundColor);
    out.tags[w.dataset.ovxId || w.id] = {content: a.content,
      display: a.display, color: rgba(a.color),
      layers: [ab, wb].filter((c) => c[3] > 0), tagBg: ab,
      size: parseFloat(a.fontSize), wop: wop, pe: a.pointerEvents,
      overY: w.scrollHeight - w.clientHeight,
      overX: w.scrollWidth - w.clientWidth};
  }
  return out;
}"""


def _measure(mock_server, pw_browser, theme):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    got = {}
    try:
        page.goto(mock_server.url
                  + f"/?ui_mock=1&mode=sr&overlay=1&theme={theme}",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "document.body && document.body.dataset.shell === 'overlay'"
            " && document.getElementById('rn-lead').classList"
            ".contains('ovx-widget')", timeout=10_000)
        page.add_style_tag(content=_SHEET)
        for klass, age in _STAGES:
            for idle in (0, 1):
                got[(klass, idle)] = page.evaluate(_READ, [age, klass, idle])
        got["theme"] = page.evaluate(
            "() => document.documentElement.dataset.theme || 'hextech'")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert got["theme"] == theme, f"booted on {got['theme']}, not {theme}"
    return got


@pytest.fixture(scope="module")
def measured():
    return {}


def _get(measured, mock_server, pw_browser, theme):
    if theme not in measured:
        measured[theme] = _measure(mock_server, pw_browser, theme)
    return measured[theme]


@pytest.mark.parametrize("theme", _THEMES)
def test_the_stale_tag_reaches_aa_on_every_tagged_widget(
        theme, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, theme)
    low = []
    for klass, _age in _STAGES:
        for idle in (0, 1):
            read = got[(klass, idle)]
            assert klass in read["cls"].split(), read["cls"]
            tags = read["tags"]
            # Anchor: a tagged widget that failed to show would pass the loop.
            assert set(tags) >= _TAGGED, (klass, idle, sorted(tags))
            for wid in _TAGGED:
                t = tags[wid]
                assert t["content"] == '"stale"', (wid, t)
                assert t["display"] == "block", (wid, t)
                assert t["size"] < _LARGE, (wid, t["size"])
                assert t["layers"], (wid, t)
                # STRUCTURE: the backed tag fits its widget (no scroll, no
                # clip) and is never a hit target.
                assert t["overY"] <= 0 and t["overX"] <= 0, (wid, t)
                assert t["pe"] == "none", (wid, t)
                if idle:
                    assert 0 < t["wop"] < 1.0, (wid, t["wop"])
                else:
                    assert t["wop"] == 1.0, (wid, t["wop"])
                ln = {"color": t["color"], "inner": 1,
                      "layers": t["layers"], "wop": t["wop"]}
                ratio = _worst(ln)
                if ratio < _AA:
                    low.append((klass, "idle" if idle else "live", wid,
                                round(ratio, 2)))
    assert not low, f"{theme}: {low}"


@pytest.mark.parametrize("theme", ["hextech", "arcane"])
def test_the_tag_backing_is_the_overlay_nested_inset(
        theme, measured, mock_server, pw_browser):
    # Palette law (doctrine section 5): the tag backs on the --ovx-bg-nested
    # inset tier at 0.9, the same backing as the chips and callout rows, and
    # the inks stay gold at stale and warn amber (never red) at severe.
    got = _get(measured, mock_server, pw_browser, theme)
    for klass, _age in _STAGES:
        for wid in _TAGGED:
            t = got[(klass, 0)]["tags"][wid]
            assert t["tagBg"][:3] == [10, 14, 20], (klass, wid, t["tagBg"])
            assert t["tagBg"][3] == pytest.approx(0.9, abs=0.01), t["tagBg"]
            if klass == "stale":
                assert t["color"][:3] == [200, 170, 110], t["color"]
            else:
                assert t["color"] == [232, 163, 61, 1], t["color"]
