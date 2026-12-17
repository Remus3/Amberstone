"""
tests/snapshot_panels/test_tft_compbook_words_s144u834.py
S144-U-834 (s144 uiux): the dashboard TFT Comp Book card says games and
unit cost in words, so one card never uses "g" for two things.

THE DEFECT. MEASURED headless on the prior tree (?ui_mock=1&mode=tft /
tft_live / tft_round #active-match, 1920x920, the card reading
web/data/ui_mock/tft_compbook.json). web/js/panels/tft_comps.js painted:
  - each row's sample line as "6g avg 3.2 - top4 83%": "6g" meant six GAMES,
    "avg 3.2" an average PLACE the line never named, "top4" a code word;
  - each carry as "Ahri (4g)" and each collapsed row's snippet as
    "Carry: Kaisa (3g)": here "g" meant GOLD (the unit's shop cost).
  So "6g" and "(4g)" sat a line apart in one row and meant different things.
  The overlay twin (web/js/lib/overlay_tft_comps.js) already names the cost
  "4-cost"; the Post Game Review board says "5 cost".
  The model also turned a missing top-4 rate into a bare "-" segment
  ("6g avg 3.2 - -").

THE FIX. _sampleText and _rowModel (tft_comps.js): "6 games, average place
3.2 - top 4 rate 83%" (one game reads "1 game"; a missing average or rate
adds no segment), and the carry reads "Ahri (4-cost)".

WHAT IS MEASURED (headless Chromium, the painted card text):
  - no painted sample, carry value or carry snippet carries a "<n>g" token,
    "avg" or "top4";
  - each measured sample line has the worded shape, and the fixture's first
    measured row reads exactly "6 games, average place 3.2 - top 4 rate 83%";
  - each carry names its cost as "(<n>-cost)";
  - 5-phase reads: the sample line is >= 16 px and inside its row, a plain
    sample is one line (the low-sample line may wrap once, at a word, in the
    418 px two-column card), and the page has no horizontal overflow at
    1920x920.
"""
import re

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_CARD = "#view-active-match section.tft-compbook"
_MODES = ("tft", "tft_live", "tft_round")

# Anchor: an empty mode list would make every check below vacuous.
assert len(_MODES) == 3

_GOLD_OR_GAMES = re.compile(r"\b\d+g\b")
_SAMPLE = re.compile(
    r"^\d+ games?(, average place \d+\.\d)?( - top 4 rate \d+%)?"
    r"( - insufficient sample)?$")
_CARRY = re.compile(r"^.+ \(\d-cost\)$")

_READ = """async () => {
  await document.fonts.ready;
  const card = document.querySelector("__CARD__");
  const rows = [...card.querySelectorAll('.tcb-row')];
  const out = {samples: [], carries: [], snips: [], fit: [],
               overflowX: document.documentElement.scrollWidth > innerWidth};
  for (const r of rows) {
    const s = r.querySelector('.tcb-sample');
    out.samples.push(s.textContent);
    const sr = s.getBoundingClientRect(), rr = r.getBoundingClientRect();
    const cs = getComputedStyle(s);
    out.fit.push({text: s.textContent, fs: parseFloat(cs.fontSize),
                  lines: Math.round(sr.height / parseFloat(cs.lineHeight)),
                  inside: sr.left >= rr.left - 0.5 && sr.right <= rr.right + 0.5});
    const v = r.querySelector('.tcb-carry .tcb-v');
    if (v) out.carries.push(v.textContent);
    const sn = r.querySelector('.tcb-snip');
    if (sn && !sn.hidden) out.snips.push(sn.textContent);
  }
  return out;
}""".replace("__CARD__", _CARD)


@pytest.fixture(scope="module")
def painted(mock_server, pw_browser):
    got = {}
    errors: list[str] = []
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    try:
        for mode in _MODES:
            page = ctx.new_page()
            page.add_init_script(_WS_STUB)
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#active-match",
                      wait_until="domcontentloaded", timeout=15_000)
            page.wait_for_function(
                f"[...document.querySelectorAll('{_CARD} .tcb-sample')]"
                ".some(e => /\\d/.test(e.textContent))", timeout=10_000)
            got[mode] = page.evaluate(_READ)
            page.close()
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    return got


@pytest.mark.parametrize("mode", _MODES)
def test_no_g_shorthand_for_games_or_gold(painted, mode):
    got = painted[mode]
    texts = got["samples"] + got["carries"] + got["snips"]
    assert len(got["samples"]) >= 4, got
    assert got["snips"], got
    for t in texts:
        assert not _GOLD_OR_GAMES.search(t), t
        assert "avg" not in t and "top4" not in t, t


@pytest.mark.parametrize("mode", _MODES)
def test_sample_line_names_games_place_and_rate(painted, mode):
    samples = painted[mode]["samples"]
    measured = [s for s in samples if s != "UNTESTED"]
    assert len(measured) >= 3, samples
    for s in measured:
        assert _SAMPLE.match(s), s
        assert " - -" not in s and not s.endswith(" -"), s
    assert "6 games, average place 3.2 - top 4 rate 83%" in measured, samples
    assert ("2 games, average place 4.5 - top 4 rate 50% - insufficient sample"
            in measured), samples


@pytest.mark.parametrize("mode", _MODES)
def test_carry_names_its_cost(painted, mode):
    got = painted[mode]
    assert got["carries"], got
    for c in got["carries"]:
        assert _CARRY.match(c), c
    assert "Ahri (4-cost)" in got["carries"], got["carries"]
    for s in got["snips"]:
        assert s.startswith("Carry: ") and _CARRY.match(s[len("Carry: "):]), s


@pytest.mark.parametrize("mode", _MODES)
def test_sample_line_reads_and_fits(painted, mode):
    got = painted[mode]
    assert not got["overflowX"], got
    assert got["fit"], got
    for f in got["fit"]:
        assert f["fs"] >= 16, f
        # A plain sample line stays on one line. The low-sample line (66
        # chars, about 590 px at 18 px) cannot fit the 418 px two-column card
        # at 1920, so it may wrap once, at a word, inside its row.
        cap = 2 if f["text"].endswith("insufficient sample") else 1
        assert 1 <= f["lines"] <= cap, f
        assert f["inside"], f
