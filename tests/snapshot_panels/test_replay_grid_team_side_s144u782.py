"""Pin the Replay scoreboard team cells as a named side, never a guessed one.

tests/snapshot_panels/test_replay_grid_team_side_s144u782.py
S144-U-782 (s144 uiux), the cycle 723 FUTURE row "the B / R team cells
are one letter each".
Measured on the parent (headless Chromium, CDP Accessibility, 1920x920,
/?ui_mock=1#replay, the SR draft win picked):
  - every td.replay-col-team was role "cell" named "B" or "R": a screen
    reader moving down the Team column heard a bare letter, and nothing on
    the page says what B or R stands for (the head reads "T"); a mouse
    user got no title either (WCAG 1.3.1, 3.1.4);
  - the cell was painted by `p.team_id === 200 ? "R" : "B"` over a
    participant looked up by id with `|| {}` as the fallback, so a frame
    entry whose participant row is absent (a partly stored match) read
    "B" - a Blue side the store never recorded - and sorted FIRST, above
    the real Blue rows (team 0 sorts before 100).
The rewind store's team_id is 100 or 200 for every queue it holds
(read-only survey of participants.team_id grouped by queue_id; Arena 1700
included), so the unknown side only comes from a missing participant row.

Ruling pinned here:
  - the visible letter stays ("B" / "R", the 32 px column is unchanged),
    aria-hidden, with a hover title "Blue side" / "Red side";
  - beside it a visually hidden word ("Blue" / "Red") is the cell's
    accessible name, so the column reads "Blue" / "Red" under its "Team"
    head;
  - an entry with no known side paints the "-" no-data sentinel, title
    "Side unknown", accessible name "Unknown", and sorts after both teams;
  - 5-phase audit pins: no page or grid horizontal overflow, the team
    column keeps its width, the letter keeps its size, zero page errors.
Synthetic fixture rows only (RM-906).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_replay_list_table_names_s144u776 import (
    _DRAFT, _DRAFT_EVENTS, VIEWPORT, _open, _pick)
from tests.snapshot_panels.test_replay_map_figure_name_s144u781 import _ax

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = _ROOT / "web" / "data" / "ui_mock" / "replay.json"
_DRAFT_ID = "MOCK_NORMAL_DRAFT_WIN"

_READ = """() => {
  const cells = [...document.querySelectorAll(
    '#replay-grid-body td.replay-col-team')];
  const grid = document.querySelector('.replay-grid');
  return {
    cells: cells.map((td) => {
      const letter = td.querySelector('.replay-team-letter');
      const word = td.querySelector('.replay-team-name');
      const wr = word ? word.getBoundingClientRect() : null;
      const ws = word ? getComputedStyle(word) : null;
      return {
        // innerText counts a clipped word, so "shown" is the letter plus
        // a word that paints at most one clipped pixel.
        kids: td.children.length,
        shown: letter ? letter.textContent : null,
        word: word ? word.textContent : null,
        wordBox: wr ? [wr.width, wr.height] : null,
        wordClip: ws ? ws.clipPath : null,
        letter: letter ? letter.textContent : null,
        hidden: letter ? letter.getAttribute('aria-hidden') : null,
        title: letter ? letter.title : null,
        font: letter ? parseFloat(getComputedStyle(letter).fontSize) : 0,
        width: td.getBoundingClientRect().width,
        cls: td.parentElement.className,
        champ: (td.parentElement.querySelector('td.replay-col-champ span')
                || {}).textContent || '',
      };
    }),
    page: document.documentElement.scrollWidth
      - document.documentElement.clientWidth,
    gridOver: grid ? grid.scrollWidth - grid.clientWidth : 0,
  };
}"""


def _cell_expr(i):
    return ("document.querySelectorAll("
            f"'#replay-grid-body td.replay-col-team')[{i}]")


def _without_participant(pid):
    """The committed fixture with one participant row dropped from the
    draft match, its frame entries kept (a partly stored match)."""
    data = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    for m in data["matches"]:
        if m["match_id"] == _DRAFT_ID:
            parts = m["participants"]
            gone = [p for p in parts if p["participant_id"] == pid]
            assert gone, f"fixture has no participant {pid}"
            m["participants"] = [p for p in parts
                                 if p["participant_id"] != pid]
            return data, gone[0]
    raise AssertionError(f"fixture has no {_DRAFT_ID}")


def _assert_paints_only_the_letter(c):
    """The cell holds the letter and the side word, and the word paints at
    most one clipped pixel, so the letter is all a sighted user sees."""
    assert c["kids"] == 2, c
    assert c["wordBox"] is not None, c
    assert c["wordBox"][0] <= 1 and c["wordBox"][1] <= 1, c
    assert c["wordClip"] == "inset(50%)", c


@pytest.fixture
def draft(pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server)
    _pick(page, _DRAFT, _DRAFT_EVENTS)
    yield ctx, page
    ctx.close()
    assert not errors, f"page errors: {errors}"


def test_team_cells_show_the_letter_and_name_the_side(draft):
    ctx, page = draft
    r = page.evaluate(_READ)
    assert len(r["cells"]) == 10, r
    letters = [c["letter"] for c in r["cells"]]
    assert letters == ["B"] * 5 + ["R"] * 5, letters
    for c in r["cells"]:
        _assert_paints_only_the_letter(c)
        assert c["hidden"] == "true", c
        want = "Blue side" if c["letter"] == "B" else "Red side"
        assert c["title"] == want, c
        assert c["word"] == ("Blue" if c["letter"] == "B" else "Red"), c
    for i, letter in enumerate(letters):
        got = _ax(ctx, page, _cell_expr(i))
        assert got is not None, f"team cell {i} ignored"
        assert got[0] == "cell", got
        assert got[1] == ("Blue" if letter == "B" else "Red"), (i, got)


def test_team_cells_keep_their_column_and_size(draft):
    _ctx, page = draft
    r = page.evaluate(_READ)
    assert r["page"] <= 0, r["page"]
    assert r["gridOver"] <= 0, r["gridOver"]
    widths = {round(c["width"]) for c in r["cells"]}
    assert len(widths) == 1, widths
    assert max(widths) <= 40, widths
    for c in r["cells"]:
        assert c["font"] >= 16, c


def test_a_missing_participant_reads_unknown_and_sorts_last(
        pw_browser, mock_server):
    data, gone = _without_participant(10)
    assert gone["team_id"] == 200
    body = json.dumps(data)
    mock_server._store["data"] = {}
    errors: list[str] = []
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport=VIEWPORT)
    try:
        page = ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.route("**/data/ui_mock/replay.json*",
                   lambda route: route.fulfill(
                       status=200, body=body,
                       headers={"Content-Type": "application/json"}))
        page.goto(mock_server.url + "/?ui_mock=1#replay",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector("#replay-match-list .replay-match-row",
                               timeout=10_000)
        _pick(page, _DRAFT, _DRAFT_EVENTS)
        r = page.evaluate(_READ)
        cells = r["cells"]
        assert len(cells) == 10, r
        assert [c["letter"] for c in cells] == ["B"] * 5 + ["R"] * 4 + ["-"]
        last = cells[-1]
        _assert_paints_only_the_letter(last)
        assert last["word"] == "Unknown", last
        assert last["title"] == "Side unknown", last
        assert last["hidden"] == "true", last
        assert "won" not in last["cls"].split(), last
        assert "lost" not in last["cls"].split(), last
        got = _ax(ctx, page, _cell_expr(9))
        assert got is not None and got[1] == "Unknown", got
        # The nine known rows keep their side and their won / lost tint.
        assert all("won" in c["cls"].split() for c in cells[:5]), cells
        assert all("lost" in c["cls"].split() for c in cells[5:9]), cells
        assert r["page"] <= 0 and r["gridOver"] <= 0, r
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors}"
