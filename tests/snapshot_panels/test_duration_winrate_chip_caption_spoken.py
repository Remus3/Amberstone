"""
tests/snapshot_panels/test_duration_winrate_chip_caption_spoken.py
S144-U-401 (s144 uiux): the Build Insights Game Length tendency chip says
what it is and what its word means, the caption's "(n=2044)" is spoken
"(2044 games)", and the champion filter's ALL button says what it does.

WHY. web/js/panels/duration_winrate.js _chip painted the lean as a bare
word ("flat", "late-leaning", "early-leaning") with its meaning only in
title=. MEASURED on the prior tree (Playwright aria snapshot,
/?ui_mock=1#build-insights, Game Length tab, 1920x920, the stock fixture):
the chip reached the tree as `- text: flat` - no subject, no meaning, the
title dropped. The caption read "over your own ARAM games (n=2044)."
("n equals 2044"), and the ALL button was `- button "ALL"`, its "Clear
champion filter" only in title=.

Fix: the chip's painted word stays, aria-hidden, beside ONE visually
hidden run "Game length tendency: flat, your win % holds level as games
run longer" (late-leaning: "rises in longer games"; early-leaning: "falls
in longer games"). One run, because Chromium pads an absolute box with
spaces. The caption's "(n=2044)." stays painted and aria-hidden beside a
hidden "(2044 games)." (the U-400 Game Flow caption pattern). The ALL
button is named "ALL champions, clear the champion filter" (its visible
word first, WCAG 2.5.3). Paint is unchanged.

Drive path: /?ui_mock=1#build-insights, Game Length opened through its
real tab button (the recipe of test_duration_winrate_row_spoken).
"""
import pytest

from tests.snapshot_panels.test_duration_winrate_row_spoken import (
    _THIN,
    _lines,
    _open,
)

_VIEWPORTS = [(1920, 920), (923, 1280)]
_IDS = [f"{w}x{h}" for w, h in _VIEWPORTS]


def _body(rates, n_each=100):
    """Four whole-minute buckets with the given win rates, n_each games each."""
    bounds = [(0, 900, "<15m"), (900, 1200, "15-20m"),
              (1200, 1500, "20-25m"), (1500, None, "25m+")]
    buckets = []
    for (lo, hi, label), wr in zip(bounds, rates, strict=True):
        buckets.append({"label": label, "lo_s": lo, "hi_s": hi,
                        "wins": round(wr * n_each / 100), "games": n_each,
                        "winrate": wr})
    return {"ok": True, "mode": "aram", "champion": None,
            "n": n_each * len(rates), "min_bucket_n": 5, "buckets": buckets}


_READ = """() => {
  const host = document.getElementById('bi-duration-mount');
  const head = host.querySelector('.dw-head');
  const chip = host.querySelector('.dw-chip');
  const vis = (el) => {
    const c = el.cloneNode(true);
    c.querySelectorAll('.dw-sr').forEach((n) => n.remove());
    return c.textContent.replace(/\\s+/g, ' ').trim();
  };
  let chipOut = null;
  if (chip) {
    const b = chip.getBoundingClientRect();
    // A reference chip holding ONLY the painted word: the hidden run must
    // add no width and no height.
    const ref = document.createElement('span');
    ref.className = chip.className;
    ref.textContent = vis(chip);
    chip.parentElement.appendChild(ref);
    const rb = ref.getBoundingClientRect();
    ref.remove();
    chipOut = {
      painted: vis(chip),
      title: chip.getAttribute('title'),
      hidden: [...chip.querySelectorAll('[aria-hidden="true"]')]
        .map((n) => n.textContent),
      sr: [...chip.querySelectorAll('.dw-sr')].map((n) => {
        const s = n.getBoundingClientRect();
        return {text: n.textContent, w: s.width, h: s.height,
                pos: getComputedStyle(n).position};
      }),
      box: [b.width, b.height], refBox: [rb.width, rb.height],
      top: b.top - head.getBoundingClientRect().top,
    };
  }
  const cap = host.querySelector('.dw-caption');
  const clear = host.querySelector('.dw-champ-clear');
  return {
    chip: chipOut,
    headH: head.getBoundingClientRect().height,
    caption: cap ? vis(cap) : null,
    capSr: cap ? [...cap.querySelectorAll('.dw-sr')].map((n) => n.textContent)
      : [],
    clear: clear ? {text: clear.textContent, label: clear.getAttribute('aria-label'),
                    title: clear.getAttribute('title')} : null,
    overflow: document.documentElement.scrollWidth
              - document.documentElement.clientWidth,
  };
}"""


def _read(mock_server, pw_browser, body=None, width=1920, height=920,
          ready=".dw-row"):
    ctx, page, errors = _open(mock_server, pw_browser, body=body,
                              width=width, height=height)
    try:
        page.wait_for_selector(f"#bi-duration-mount {ready}", timeout=10_000)
        r = page.evaluate(_READ)
        snap = page.locator("#bi-duration-mount").aria_snapshot()
    finally:
        page.close()
        ctx.close()
    return r, snap, errors


_SAID = {
    "flat": "Game length tendency: flat, your win % holds level as games "
            "run longer",
    "late-leaning": "Game length tendency: late-leaning, your win % rises "
                    "in longer games",
    "early-leaning": "Game length tendency: early-leaning, your win % falls "
                     "in longer games",
}
_TITLE = ("n-weighted win% lean, longer-game buckets vs shorter - a "
          "tendency label, not a win probability")


@pytest.mark.parametrize(("body", "word"), [
    (None, "flat"),
    (_body([45.0, 46.0, 55.0, 56.0]), "late-leaning"),
    (_body([56.0, 55.0, 46.0, 45.0]), "early-leaning"),
], ids=["stock-flat", "late", "early"])
def test_the_chip_says_what_its_word_means(mock_server, pw_browser, body, word):
    r, snap, errors = _read(mock_server, pw_browser, body=body)
    chip = r["chip"]
    assert chip is not None, r
    assert chip["painted"] == word, chip
    assert chip["hidden"] == [word], chip
    assert [s["text"] for s in chip["sr"]] == [_SAID[word]], chip
    # The snapshot quotes a text line that holds a colon.
    assert f'- text: "{_SAID[word]}"' in _lines(snap), snap
    # The bare word no longer reaches the tree on its own.
    assert f"- text: {word}" not in _lines(snap), snap
    # The hover title stays for the mouse.
    assert chip["title"] == _TITLE, chip
    assert not errors, errors[:3]


def test_a_payload_too_short_for_a_lean_paints_no_chip(mock_server, pw_browser):
    r, snap, errors = _read(mock_server, pw_browser, body=_THIN)
    assert r["chip"] is None, r
    assert "tendency:" not in snap, snap
    # The thin payload is not the stock one: it still has a caption.
    assert r["capSr"] == ["(1431 games).", "not available"], r["capSr"]
    assert not errors, errors[:3]


def test_the_caption_speaks_its_game_count(mock_server, pw_browser):
    r, snap, errors = _read(mock_server, pw_browser)
    assert "over your own ARAM games (n=2044). The tendency chip" \
        in r["caption"], r["caption"]
    assert "(2044 games)." in r["capSr"], r["capSr"]
    flat = " ".join(_lines(snap))
    assert "over your own ARAM games (2044 games). The tendency chip" \
        in flat, snap
    assert "n=" not in flat, snap
    assert not errors, errors[:3]


def test_a_one_game_caption_says_one_game(mock_server, pw_browser):
    body = dict(_THIN, n=1, buckets=[
        {"label": "<15m", "lo_s": 0, "hi_s": 900, "wins": 1, "games": 1,
         "winrate": None}])
    r, snap, errors = _read(mock_server, pw_browser, body=body)
    assert "(n=1)." in r["caption"], r["caption"]
    assert "(1 game)." in r["capSr"], r["capSr"]
    assert "ARAM games (1 game). The" in " ".join(_lines(snap)), snap
    assert not errors, errors[:3]


def test_the_all_button_says_what_it_does(mock_server, pw_browser):
    r, snap, errors = _read(mock_server, pw_browser)
    assert r["clear"]["text"] == "ALL", r["clear"]
    assert r["clear"]["label"] == "ALL champions, clear the champion filter", \
        r["clear"]
    assert r["clear"]["title"] == "Clear champion filter", r["clear"]
    assert '- button "ALL champions, clear the champion filter": ALL' \
        in _lines(snap), snap
    assert not errors, errors[:3]


def test_the_empty_state_head_names_its_all_button_and_has_no_chip(
        mock_server, pw_browser):
    body = dict(_THIN, n=0, buckets=[])
    r, snap, errors = _read(mock_server, pw_browser, body=body,
                            ready=".dw-empty")
    assert r["chip"] is None and r["capSr"] == [], r
    assert '- button "ALL champions, clear the champion filter": ALL' \
        in _lines(snap), snap
    assert not errors, errors[:3]


@pytest.mark.parametrize(("width", "height"), _VIEWPORTS, ids=_IDS)
def test_the_chip_paints_as_before(mock_server, pw_browser, width, height):
    r, _, errors = _read(mock_server, pw_browser, width=width, height=height)
    chip = r["chip"]
    # The hidden run is a 1px clipped absolute box: the chip is exactly as
    # wide and tall as a chip holding only its word.
    for s in chip["sr"]:
        assert s["w"] <= 1 and s["h"] <= 1 and s["pos"] == "absolute", chip
    assert abs(chip["box"][0] - chip["refBox"][0]) <= 0.5, chip
    assert abs(chip["box"][1] - chip["refBox"][1]) <= 0.5, chip
    assert chip["top"] >= 0 and chip["box"][1] <= r["headH"], (chip, r["headH"])
    assert r["overflow"] <= 0, r["overflow"]
    assert not errors, errors[:3]
