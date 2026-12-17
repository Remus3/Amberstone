"""
tests/snapshot_panels/test_tft_compbook_sample_wrap_s144u839.py
S144-U-839 (s144 uiux): a dashboard TFT Comp Book sample line wraps only
between its parts, never inside one, so "insufficient sample" stays whole.

THE DEFECT. MEASURED headless on the prior tree (?ui_mock=1&mode=tft /
tft_live / tft_round #active-match, the card reading
web/data/ui_mock/tft_compbook.json). web/js/panels/tft_comps.js painted each
row's sample line as one text run, "2 games, average place 4.5 - top 4 rate
50% - insufficient sample" (66 chars, about 575 px at 18 px). No row width
the card takes below about 600 px holds it, so the browser broke it at the
last space that fit. At 1280x800 (a 564 px row) and 920x1280 (a 372 px
companion row) that left "... - insufficient" on one line and a lone
"sample" on the next, splitting the one warning the line exists to give
(6 of 9 cases failed test_no_part_of_a_sample_line_splits). At 1920x920
(a 447 px two-column row) the break happened to fall between parts, which is
why S144-U-834, measuring only there, pinned "wraps at most once, at a word"
and never WHICH word.

THE FIX. _paintRow paints the line as one span per part ("2 games, average
place 4.5 -", "top 4 rate 50% -", "insufficient sample"), joined by plain
spaces, so the text reads exactly as before. Each part is an inline-block
(tft_comps.css .tcb-seg), so a line breaks only between parts while a part
that fits stays whole; max-width keeps a part wider than its row inside the
row. The separator dash ends the part before it, so a wrapped line starts
with a word, never with "- ".

WHAT IS MEASURED (headless Chromium, per-character line boxes):
  - every part of every sample line sits on ONE line (no part splits);
  - no wrapped line starts with "-";
  - the low-sample line still wraps at most once and stays inside its row;
  - the painted text is unchanged ("... - top 4 rate 50% - insufficient
    sample"), and the page has no horizontal overflow, at 1920x920 (the
    design baseline, two-column card), at 1280x800 (a narrower desktop) and
    at 920x1280 (the companion width, a 372 px row).
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_CARD = "#view-active-match section.tft-compbook"
_MODES = ("tft", "tft_live", "tft_round")
_VIEWPORTS = ((1920, 920), (1280, 800), (920, 1280))
_LOW = "2 games, average place 4.5 - top 4 rate 50% - insufficient sample"

# Anchors: an empty mode or viewport list would make every check vacuous.
assert len(_MODES) == 3 and len(_VIEWPORTS) == 3

_READ = """async () => {
  await document.fonts.ready;
  const card = document.querySelector("__CARD__");
  const out = {rows: [],
               overflowX: document.documentElement.scrollWidth > innerWidth};
  for (const row of card.querySelectorAll('.tcb-row')) {
    const s = row.querySelector('.tcb-sample');
    const chars = [];
    const walk = document.createTreeWalker(s, NodeFilter.SHOW_TEXT);
    for (let n = walk.nextNode(); n; n = walk.nextNode()) {
      for (let i = 0; i < n.data.length; i += 1) {
        const ch = n.data[i];
        if (/\\s/.test(ch)) { chars.push({ch, top: null}); continue; }
        const r = document.createRange();
        r.setStart(n, i); r.setEnd(n, i + 1);
        const rect = r.getClientRects()[0];
        chars.push({ch, top: rect ? Math.round(rect.top + rect.height / 2) : null});
      }
    }
    const sr = s.getBoundingClientRect(), rr = row.getBoundingClientRect();
    const cs = getComputedStyle(s);
    out.rows.push({
      text: s.textContent, chars,
      fs: parseFloat(cs.fontSize),
      lines: Math.round(sr.height / parseFloat(cs.lineHeight)),
      inside: sr.left >= rr.left - 0.5 && sr.right <= rr.right + 0.5,
    });
  }
  return out;
}""".replace("__CARD__", _CARD)


def _lines(chars):
    """Group the painted characters into lines by line-box centre."""
    tops = sorted({c["top"] for c in chars if c["top"] is not None})
    # Characters of one line share a centre within a few px; a new line is
    # at least one line-height (about 25 px) lower.
    groups: list[list[int]] = []
    for t in tops:
        if groups and t - groups[-1][-1] < 8:
            groups[-1].append(t)
        else:
            groups.append([t])
    index = {t: i for i, g in enumerate(groups) for t in g}
    return [index.get(c["top"]) for c in chars]


def _parts(text, line_of):
    """Yield (part text, set of lines its non-space chars sit on)."""
    start = 0
    for part in text.split(" - "):
        seen = {line_of[i] for i in range(start, start + len(part))
                if not text[i].isspace()}
        yield part, seen
        start += len(part) + len(" - ")


@pytest.fixture(scope="module")
def painted(mock_server, pw_browser):
    got = {}
    errors: list[str] = []
    mock_server._store["data"] = {}
    for w, h in _VIEWPORTS:
        ctx = pw_browser.new_context(viewport={"width": w, "height": h})
        try:
            for mode in _MODES:
                page = ctx.new_page()
                page.add_init_script(_WS_STUB)
                page.on("pageerror", lambda err: errors.append(str(err)))
                page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#active-match",
                          wait_until="domcontentloaded", timeout=15_000)
                page.wait_for_function(
                    f"[...document.querySelectorAll('{_CARD} .tcb-sample')]"
                    ".some(e => /insufficient/.test(e.textContent))",
                    timeout=10_000)
                got[(w, mode)] = page.evaluate(_READ)
                page.close()
        finally:
            ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    return got


_CASES = [(w, m) for (w, _h) in _VIEWPORTS for m in _MODES]


@pytest.mark.parametrize(("width", "mode"), _CASES)
def test_text_unchanged_and_low_sample_present(painted, width, mode):
    got = painted[(width, mode)]
    texts = [r["text"] for r in got["rows"]]
    assert len(texts) >= 4, texts
    assert _LOW in texts, texts
    assert "6 games, average place 3.2 - top 4 rate 83%" in texts, texts


@pytest.mark.parametrize(("width", "mode"), _CASES)
def test_no_part_of_a_sample_line_splits(painted, width, mode):
    for r in painted[(width, mode)]["rows"]:
        line_of = _lines(r["chars"])
        assert len(line_of) == len(r["text"]), r["text"]
        for part, seen in _parts(r["text"], line_of):
            assert None not in seen, (r["text"], part)
            assert len(seen) == 1, (r["text"], part, sorted(seen))


@pytest.mark.parametrize(("width", "mode"), _CASES)
def test_a_wrapped_line_starts_with_a_word(painted, width, mode):
    for r in painted[(width, mode)]["rows"]:
        line_of = _lines(r["chars"])
        prev = line_of[0]
        for i, ln in enumerate(line_of):
            if ln is None:
                continue
            if ln != prev:
                assert r["text"][i] != "-", (r["text"], i)
                prev = ln


@pytest.mark.parametrize(("width", "mode"), _CASES)
def test_low_sample_line_fits(painted, width, mode):
    got = painted[(width, mode)]
    assert not got["overflowX"], got["overflowX"]
    low = [r for r in got["rows"] if r["text"] == _LOW]
    assert len(low) == 1, [r["text"] for r in got["rows"]]
    for r in got["rows"]:
        assert r["fs"] >= 16, r["fs"]
        assert r["inside"], r["text"]
        # The 372 px companion row wraps every measured line once, between
        # its parts; at the desktop widths only the low-sample line wraps.
        cap = 2 if r["text"] == _LOW or width < 1000 else 1
        assert 1 <= r["lines"] <= cap, (r["text"], r["lines"])
