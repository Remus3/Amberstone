"""S144-U-1012: the augment pick card's text reaches WCAG AA in every state.

tests/snapshot_panels/test_augment_reco_text_contrast_s144u1012.py

#ib-aug-reco-block (web/css/panels/augment_reco.css) turns on an --info-soft
tint while the in-game augment panel is open, the moment its words are read.
The tint is translucent over the MAP pane, so a check of --text-faint on
--surface never saw the pair. Measured headless before the fix, 1920x920, the
card active: the label, the column headers, the ranks and the caption read 3.11
(arcane) to 3.63 (terminal), and a negative synergy 2.76 to 3.62. They are 16 px,
so the floor is 4.5:1.

Every text run in the card is measured on its resolved surface: ancestor fills
and opacity folded, oklch resolved by the browser. The render and the read are
one browser call, so no state tick lands between them.

Synthetic values only (RM-906).
"""

from __future__ import annotations

import copy
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB, FIXTURE_DIR

_THEMES = ("hextech", "terminal", "ember", "bloodmoon", "moonlit", "arcane")
_AA = 4.5
_SHEET = "*, *::before, *::after { transition: none !important; animation: none !important; }"

_MEASURE = """async (payload) => {
  const mod = await import('/js/panels/augment_reco.js');
  const cv = document.createElement('canvas'); cv.width = cv.height = 1;
  const cx = cv.getContext('2d', { willReadFrequently: true });
  const rgba = (c) => {
    cx.clearRect(0, 0, 1, 1); cx.fillStyle = '#000'; cx.fillStyle = c;
    cx.fillRect(0, 0, 1, 1);
    const d = cx.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2], d[3] / 255];
  };
  const over = (a, b) => [0, 1, 2].map((i) => a[i] * a[3] + b[i] * (1 - a[3]));
  const lum = (c) => {
    const f = c.map((v) => { v /= 255;
      return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
    return 0.2126 * f[0] + 0.7152 * f[1] + 0.0722 * f[2];
  };
  const block = document.getElementById('ib-aug-reco-block');
  mod.renderAugmentReco(payload);
  const rows = [];
  for (const e of block.querySelectorAll('*')) {
    const text = [...e.childNodes].filter((n) => n.nodeType === 3)
      .map((n) => n.textContent).join('').trim();
    if (!text || e.closest('.ar-vh') || !e.checkVisibility()) continue;
    const fills = [];
    let alpha = 1;
    for (let n = e; n; n = n.parentElement) {
      const cs = getComputedStyle(n);
      alpha *= parseFloat(cs.opacity);
      const b = rgba(cs.backgroundColor);
      if (b[3] > 0) fills.push(b);
      if (b[3] === 1) break;
    }
    if (!fills.length || fills.at(-1)[3] !== 1) return { error: 'no opaque surface', text };
    let bg = fills.pop().slice(0, 3);
    while (fills.length) bg = over(fills.pop(), bg);
    const cs = getComputedStyle(e);
    const ink = rgba(cs.color);
    const fg = over([ink[0], ink[1], ink[2], ink[3] * alpha], bg);
    const [hi, lo] = [lum(fg), lum(bg)].sort((a, b) => b - a);
    rows.push({ cls: e.className, text, px: parseFloat(cs.fontSize),
                ratio: (hi + 0.05) / (lo + 0.05), ink: ink.slice(0, 3) });
  }
  return { theme: document.documentElement.dataset.theme || 'hextech',
           active: block.classList.contains('is-active'), rows };
}"""


def _coach(*, select: bool) -> dict:
    """Return the ARAM fixture's card payload with both synergy signs on a top and a plain row."""
    data = json.loads((FIXTURE_DIR / "aram.json").read_text(encoding="utf-8"))
    coach = copy.deepcopy(data["coach"])
    rows = coach["aug_reco"]
    assert len(rows) >= 4, "fixture lost its aug_reco rows"
    for row, syn in zip(rows, (-0.008, 0.014, -0.012, 0.006), strict=False):
        row["syn"] = syn
    coach["augment_select"] = select
    return coach


def _states() -> dict[str, dict]:
    return {"active": _coach(select=True), "idle": _coach(select=False), "empty": {"aug_reco": []}}


def _measure(mock_server, pw_browser, theme):
    """Return the card's text rows in each state."""
    mock_server.set_fixture("aram")
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(
            mock_server.url + f"/?theme={theme}#active-match",
            wait_until="domcontentloaded",
            timeout=15_000,
        )
        page.wait_for_function(
            "!document.querySelector('#ib-aug-reco-block')?.hidden && document.body.dataset.mode === 'aram'",
            timeout=15_000,
        )
        # The tint fades in over 160 ms; read the end colour, not a frame of it.
        page.add_style_tag(content=_SHEET)
        got = {name: page.evaluate(_MEASURE, payload) for name, payload in _states().items()}
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    return got


@pytest.mark.parametrize("theme", _THEMES)
def test_every_word_on_the_card_reaches_aa(theme, mock_server, pw_browser):
    got = _measure(mock_server, pw_browser, theme)
    for name, m in got.items():
        assert "error" not in m, (name, m)
        assert m["theme"] == theme, (name, m["theme"])
        assert m["active"] is (name == "active"), (name, "wrong card state")

    # Anchors: a card that drew nothing would pass the ratio check.
    for name in ("active", "idle"):
        classes = " ".join(r["cls"] for r in got[name]["rows"])
        for want in (
            "ar-rank",
            "ar-wr",
            "ar-sep",
            "ar-n",
            "ar-syn neg",
            "ar-syn pos",
            "ar-low",
            "ar-top-cue",
            "ar-meta",
        ):
            assert want in classes, f"{name}: no {want} text was measured"
    assert any("ar-empty" in r["cls"] for r in got["empty"]["rows"]), got["empty"]

    low = [
        f"{name} .{r['cls'] or 'label'} {r['text'][:24]!r} {r['ratio']:.2f}"
        for name, m in got.items()
        for r in m["rows"]
        if r["ratio"] < _AA
    ]
    assert not low, f"{theme}: below {_AA}:1: {low}"

    # The sign still reads by hue: a loss leads in red, a gain does not.
    for r in got["active"]["rows"]:
        red, green, blue = r["ink"]
        if "ar-syn neg" in r["cls"]:
            assert red - max(green, blue) >= 40, (theme, "negative synergy lost its red", r)
        if "ar-syn pos" in r["cls"]:
            assert green > red, (theme, "positive synergy lost its green", r)
