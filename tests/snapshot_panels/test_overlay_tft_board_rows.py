"""
tests/snapshot_panels/test_overlay_tft_board_rows.py
S144-U-451 (s144 uiux): the overlay TFT Board widget (#ovt-board, model
web/js/lib/overlay_tft.js tftOverlayModel -> _boardUnits) reads the
structured board one row at a time, as the dashboard board does
(web/js/panels/active_match.js _amTftBoard): a row that is not a unit
object is skipped, never the whole board.

WHY. _boardUnits took a structured board (liveclient.board, then
coach.tft_board; tft/tft_standalone.py _board) only when EVERY row was an
object (b.every). One null / number / string row threw the whole board
away: with a board_str beside it the widget fell back to the flat string
(the structured board no longer won), and with none it painted twelve
BLANK slots under a "9/9" count (taken from board_size), while the
dashboard drew the other eight units from the same rows. An array row
passed the object test and was then skipped only for its missing name.

MEASURED headless on the prior tree (mock server, module import, the real
QA match-3 feed fixture tests/snapshot_panels/fixtures/tft_overlay_feed.json):
  feed board, row 3 null, no board_str:  count "9/9", units []
  feed board, row 0 null, board_str kept: the 9 board_str units
  lc.board all junk, coach.tft_board real: coach board (passes on both)

Fix: a row is read when it is a plain object with a printable name; any
other row is skipped. The first source that yields a unit wins
(liveclient.board, then coach.tft_board), else board_str, as before for
an empty list; so a list of objects none of which carries a name now falls
through too, where it used to return an empty board. Unlike the dashboard
(12 rows, _AM_TFT_MAX_UNITS) there is no row cap: a board past 12 units
keeps its "+N more" slot (S144-U-389,
test_overlay_tft_title_overflow_semantics.py), and junk rows never count
toward it.
"""
import copy

from tests.snapshot_panels.test_overlay_tft_view import _fixture, _open, _wait_tft

_FEED_NAMES = ["Yunara", "Diana", "Ahri", "Fiddlesticks", "Soraka",
               "Aphelios", "Alune", "Taric", "Yorick"]

_MODEL = """async ([lc, c]) => {
  const mod = await import('/js/lib/overlay_tft.js');
  const b = mod.tftOverlayModel({mode_key: 'tft', liveclient: lc, coach: c || {}}).board;
  return {count: b.count, names: b.units.map((u) => u.name),
          stars: b.units.map((u) => u.star), overflow: b.overflow};
}"""


def _feed():
    return _fixture("tft_overlay_feed")


def _no_str(d):
    d = copy.deepcopy(d)
    d["liveclient"].pop("board_str", None)
    d["coach"].pop("board_str", None)
    return d


def _model(page, lc, c=None):
    return page.evaluate(_MODEL, [lc, c or {}])


def _close(ctx, page):
    page.close()
    ctx.close()


def test_one_bad_row_is_skipped_not_the_whole_board(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, _feed())
    try:
        _wait_tft(page)
        base = _no_str(_feed())
        lvl = {"level": 9}
        for junk in (None, 7, "Ahri", True, ["Akali", 2]):
            lc = copy.deepcopy(base["liveclient"])
            lc["board"][3] = junk
            got = _model(page, lc, lvl)
            want = [n for n in _FEED_NAMES if n != "Fiddlesticks"]
            assert got["names"] == want, (junk, got)
            assert got["count"] == "8/9", (junk, got)
        # a junk row on the coach copy is skipped the same way
        c = {"level": 9, "tft_board": copy.deepcopy(base["liveclient"]["board"])}
        c["tft_board"].insert(0, None)
        got = _model(page, {"standing": 1}, c)
        assert got["names"] == _FEED_NAMES and got["count"] == "9/9", got
    finally:
        _close(ctx, page)
    assert not errors, errors[:3]


def test_the_structured_board_still_wins_over_board_str(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, _feed())
    try:
        _wait_tft(page)
        lc = copy.deepcopy(_feed()["liveclient"])
        lc["board"][0] = None
        got = _model(page, lc, {"level": 9})
        assert got["names"] == _FEED_NAMES[1:], got
        assert got["stars"] == [2, 1, 2, 1, 2, 1, 1, 1], got
        assert got["count"] == "8/9", got
    finally:
        _close(ctx, page)
    assert not errors, errors[:3]


def test_a_source_with_no_unit_falls_through(mock_server, pw_browser):
    """A structured list with no readable unit is not a board: the next
    source is read, as for an empty list (unchanged behaviour)."""
    ctx, page, errors = _open(pw_browser, mock_server, _feed())
    try:
        _wait_tft(page)
        real = copy.deepcopy(_feed()["liveclient"]["board"])
        junk = [None, 3, {"name": ""}, {"name": 5}, []]
        got = _model(page, {"standing": 1, "board": junk}, {"level": 9, "tft_board": real})
        assert got["names"] == _FEED_NAMES and got["count"] == "9/9", got
        got = _model(page, {"standing": 1, "board": junk, "board_str": "Ahri*2, Shen*1"},
                     {"level": 9})
        assert got["names"] == ["Ahri", "Shen"] and got["stars"] == [2, 1], got
        got = _model(page, {"standing": 1, "board": []}, {"level": 9, "tft_board": real})
        assert got["names"] == _FEED_NAMES, got
        got = _model(page, {"standing": 1, "board": junk}, {"level": 9})
        assert got["names"] == [] and got["count"] == "0/9", got
    finally:
        _close(ctx, page)
    assert not errors, errors[:3]


def test_junk_rows_do_not_count_toward_the_overflow(mock_server, pw_browser):
    """No row cap (the "+N more" slot of S144-U-389 stays): only readable
    units count, so junk rows never push a board into overflow."""
    ctx, page, errors = _open(pw_browser, mock_server, _feed())
    try:
        _wait_tft(page)
        rows = [{"name": f"Unit{i:02d}", "star": 1} for i in range(12)]
        got = _model(page, {"standing": 1, "board": [None] * 4 + rows}, {"level": 9})
        assert got["count"] == "12/9" and got["overflow"] == 0, got
        assert got["names"] == [f"Unit{i:02d}" for i in range(12)], got
        rows14 = [{"name": f"Unit{i:02d}", "star": 1} for i in range(14)]
        got = _model(page, {"standing": 1, "board": rows14[:5] + [7] + rows14[5:]},
                     {"level": 9})
        assert got["count"] == "14/9" and got["overflow"] == 3, got
        assert got["names"] == [f"Unit{i:02d}" for i in range(11)], got
    finally:
        _close(ctx, page)
    assert not errors, errors[:3]


def test_the_rendered_widget_paints_the_other_units(mock_server, pw_browser):
    """End to end on the live overlay route: one null row, no board_str."""
    data = _no_str(_feed())
    data["liveclient"]["board"][3] = None
    ctx, page, errors = _open(pw_browser, mock_server, data)
    try:
        _wait_tft(page)
        page.wait_for_function(
            "() => document.querySelector('#ovt-board .ovt-unit-name').textContent !== ''",
            timeout=10_000)
        names = page.eval_on_selector_all(
            "#ovt-board .ovt-unit-name", "els => els.map(e => e.textContent)")
        assert names[:8] == [n for n in _FEED_NAMES if n != "Fiddlesticks"], names
        assert names[8:] == [""] * 4, names
        assert page.eval_on_selector("#ovt-board .ovt-head .ovt-time", "e => e.textContent") == "8/9"
    finally:
        _close(ctx, page)
    assert not errors, errors[:3]
