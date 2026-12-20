"""The augment reco block at large text sizes (RM-2190).

tests/snapshot_panels/test_augment_reco_large_text_rm2190.py

In ARAM and Arena the block (#ib-aug-reco-block) reserves one height, so the
map below it does not move when a reco lands. That height was a fixed 300 px
with the overflow hidden, and the number columns were fixed px too. RC has no
font-size setting and its sizes are px tokens, so text grows past the design
size through the browser's "Minimum font size" setting (24 px at most), a text
size override, or a wider line spacing. Measured 2026-12-18 at 1920x920:
clipping started at a 20 px minimum, and at 24 px the caption line was cut off
whole, 57 px past the slot's edge.

A 1.5x scale of the size tokens puts the rows at 24 px and stands in for the
real 24 px browser setting, which needs the full browser and a profile. It
misses one thing, measured with that profile: a length in em ignores the
minimum font size and a length in lh follows it. So the sizes that must grow
are in lh, and a source check below keeps them there. 2x is WCAG 1.4.4 and the
spacing rule is WCAG 1.4.12.

Each case hides the block, measures, paints and measures again in ONE
synchronous step: the page's own state poll repaints the fixture into the same
mount every 2 s (RM-2193).
"""
import re

import pytest

from tests.snapshot_panels.conftest import _WS_STUB, WEB_DIR

_TOKENS = {"xs": 16, "sm": 18, "md": 22, "stat": 26, "lg": 29, "xl": 37}


def _scaled(k):
    return ":root{" + "".join(
        f"--fs-{n}:{px * k}px !important;" for n, px in _TOKENS.items()) + "}"


_CSS = {
    "design": "",
    "min-font-20": _scaled(1.25),
    "min-font-24": _scaled(1.5),
    "text-200": _scaled(2),
    "spacing": ("*{line-height:1.5 !important;letter-spacing:.12em !important;"
                "word-spacing:.16em !important}"),
}

# Five rows (the cap), each at its widest: a low-sample tag on every row, the
# longest rarity word and two-digit signed synergy.
_PAYLOAD = {
    "aug_reco": [
        {"id": i, "name": "Ultimate Roulette", "rarity": "kPrismatic",
         "score": 0.5714, "conf": 0.1, "n_own": 4, "ext_wr": 0.571,
         "own_wr": 0.583, "syn": -0.125 if i % 2 else 0.125}
        for i in range(1, 6)],
    "aug_reco_top": "Ultimate Roulette", "aug_reco_conf": 0.1,
    "aug_reco_mode": "mayhem", "aug_reco_stage": 2, "aug_reco_n_matches": 40,
    "aug_reco_external": True, "augment_select": True,
}

_PAINT = """async (p) => {
  const mod = await import('/js/panels/augment_reco.js');
  await document.fonts.ready;
  const b = document.querySelector('#ib-aug-reco-block');
  const body = document.querySelector('#am-map-body');
  const snap = () => ({h: b.getBoundingClientRect().height,
                       top: body.getBoundingClientRect().top});
  mod.renderAugmentReco({aug_reco: []});
  const empty = snap();
  mod._resetAugmentRecoSig();
  mod.renderAugmentReco(p);
  const landed = snap();
  const edge = b.getBoundingClientRect().bottom;
  const meta = b.querySelector('#ib-aug-reco-meta').getBoundingClientRect();
  // Text width from a Range: scrollWidth does not report right-aligned text
  // that spills out of its cell's left edge.
  const spill = [];
  for (const c of b.querySelectorAll('.ar-head > span, .ar-row > span')) {
    if (c.classList.contains('ar-name') || !c.textContent) continue;
    const box = c.getBoundingClientRect();
    const walk = document.createTreeWalker(c, NodeFilter.SHOW_TEXT);
    for (let n = walk.nextNode(); n; n = walk.nextNode()) {
      if (n.parentElement.closest('.ar-vh')) continue;  // never painted
      const r = document.createRange(); r.selectNodeContents(n);
      const t = r.getBoundingClientRect();
      const out = Math.max(box.left - t.left, t.right - box.right);
      if (out > 1) spill.push([c.className, n.data, Math.round(out)]);
    }
  }
  const word = b.querySelector('.ar-row .ar-rar-word');
  const name = b.querySelector('.ar-row .ar-name').getBoundingClientRect();
  const w = word && word.getBoundingClientRect();
  return {empty, landed, spill, metaH: meta.height, past: meta.bottom - edge,
          over: b.scrollHeight - b.clientHeight,
          rowFont: parseFloat(getComputedStyle(b.querySelector('.ar-row')).fontSize),
          word: w && {w: w.width, h: w.height, text: word.innerText,
                      full: word.scrollWidth - word.clientWidth <= 1,
                      inside: w.left >= name.left - 1 && w.right <= name.right + 1},
          nameCut: (() => { const e = b.querySelector('.ar-row .ar-name-txt');
            return e.scrollWidth - e.clientWidth; })(),
          nameW: b.querySelector('.ar-row .ar-name-txt').getBoundingClientRect().width};
}"""


def _measure(mock_server, pw_browser, fixture, css, width=1920, height=920):
    mock_server.set_fixture(fixture)
    ctx = pw_browser.new_context(viewport={"width": width, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/minimap-crop*", lambda r: r.fulfill(status=404, body=""))
    page.route("**/api/vision-state*", lambda r: r.fulfill(
        status=503, content_type="application/json", body="{}"))
    try:
        page.goto(mock_server.url + "/#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "document.body.dataset.view === 'active-match'"
            f" && document.body.dataset.mode === '{fixture}'", timeout=10_000)
        if css:
            page.add_style_tag(content=css)
        m = page.evaluate(_PAINT, _PAYLOAD)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return m


@pytest.mark.parametrize("fixture", ["aram", "arena"])
@pytest.mark.parametrize("text", list(_CSS))
def test_the_full_block_fits_its_slot_at_every_text_size(text, fixture, mock_server,
                                                         pw_browser):
    m = _measure(mock_server, pw_browser, fixture, _CSS[text])
    assert m["metaH"] > 0, m
    assert m["past"] <= 0 and m["over"] <= 0, ("the slot clips the block", m)
    # No reflow when the reco lands, at this text size too.
    assert m["empty"] == m["landed"], m
    assert m["spill"] == [], ("text runs out of its column", m)
    # The pane has room for the whole rarity word at every size here but 200 %.
    if text != "text-200":
        assert m["word"] and m["word"]["full"] and m["nameCut"] <= 1, m


def test_the_design_size_keeps_the_300px_slot(mock_server, pw_browser):
    m = _measure(mock_server, pw_browser, "aram", "")
    assert m["rowFont"] == 16, m
    assert m["landed"]["h"] == 300, m


def test_the_rarity_word_shows_in_full_beside_the_name(mock_server, pw_browser):
    m = _measure(mock_server, pw_browser, "aram", "")
    w = m["word"]
    assert w and w["text"] == "Prismatic", m
    assert w["h"] >= 14 and w["full"] and w["inside"], m


def test_a_narrow_pane_keeps_the_name_and_the_rarity_initial(mock_server, pw_browser):
    # 960 px wide is 1920 at 200 % page zoom: the name column is about 50 px.
    # The word gives way first but never below its initial, which is distinct
    # for every tier, so rarity still does not rest on colour.
    m = _measure(mock_server, pw_browser, "aram", "", width=960, height=460)
    w = m["word"]
    assert w and w["w"] >= 10 and w["inside"], m
    assert m["nameW"] > 0, m


def test_the_sizes_that_grow_with_text_are_in_lh_not_em():
    css = (WEB_DIR / "css" / "panels" / "augment_reco.css").read_text(encoding="utf-8")
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    cols = re.findall(r"--ar-cols:([^;]+);", css)
    word = re.findall(r"\.ar-rar-word\s*\{[^}]*?min-width:([^;]+);", css)
    slot = re.findall(r"min-height:([^;]+);", css)
    assert len(cols) == len(word) == len(slot) == 1, (cols, word, slot)
    # Five sized columns; the name column takes the rest.
    assert len(re.findall(r"[\d.]+lh\b", cols[0])) == 5, cols
    cap = re.findall(r"max-width:([^;]+);", css)
    assert len(cap) == 1, cap
    for value in (*cols, *word, *slot, *cap):
        assert re.search(r"[\d.]+lh\b", value), value
        assert not re.search(r"[\d.]+r?em\b", value), value
