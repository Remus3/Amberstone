"""S144-U-1096: RECENT 3 and THIS WEEK keep the room of three rows.

Both lists read "loading..." on one line until /api/home/summary answered, so
on every load they grew when the rows landed and the launcher tiles dropped
(80 px at 1920x920). At 923 px RECENT 3 pushed THIS WEEK down too.

THE FIX (web/css/panels/home.css): each list has the room of three rows, with
or without rows in it, and the lines of a row have a fixed height, so that
room is the same in every font. Only a store with no games at all gives the
room back (web/js/main.js, data-none on .home-body).

Determinism: the S144-U-1093 init script holds the first answer until the test
lets it go, so the waiting state is chosen, never raced.
"""
import pytest

from tests.snapshot_panels.test_home_hero_line_waits_for_first_answer_s144u1094 import (
    _empty,
    _First,
)
from tests.snapshot_panels.test_home_tab_waits_for_its_summary_s144u1093 import (
    _summary,
)

# Measured from the top of the two lists; what is above them has guards of
# its own (S144-U-1094, S144-U-1095).
_READ = """() => {
  const body = document.querySelector("#home-overlay .home-body");
  const top = body.getBoundingClientRect().top;
  const box = (el) => {
    const r = el.getBoundingClientRect();
    return [r.x, r.y - top, r.width, r.height];
  };
  const all = (sel) => [...document.querySelectorAll(sel)].map(box);
  return {
    place: ["recent", "week"].map((n) => box(body.querySelector(".home-card-" + n)))
      .concat(all("#home-overlay .home-actions")),
    recentRows: all("#home-recent-list .home-recent-card"),
    weekRows: all("#home-week-list .home-week-bar-row"),
    notes: [...body.querySelectorAll(".home-empty")].map((el) => el.innerText),
    noteBoxes: all("#home-overlay .home-body .home-empty"),
  };
}"""
# At 860 px a RECENT 3 card takes two lines.
_SIZES = [(1920, 920), (923, 1280), (860, 900)]
_LOADING = ["loading...", "loading..."]


def _cut(recent, week, mode="ALL"):
    """The mock summary with only so many games and week rows."""
    out = _summary(mode)
    return {**out, "recent": out["recent"][:recent],
            "this_week": out["this_week"][:week]}


def _assert_same_place(after, before):
    for now, was in zip(after["place"], before["place"], strict=True):
        assert now == pytest.approx(was, abs=0.49)


@pytest.mark.parametrize(("width", "height"), _SIZES)
@pytest.mark.parametrize(("recent", "week"), [(3, 3), (3, 1), (1, 1), (2, 0)])
def test_nothing_moves_when_the_rows_land(
        mock_server, pw_browser, width, height, recent, week):
    with _First(mock_server, pw_browser, _cut(recent, week), width,
                height) as view:
        before = view.page.evaluate(_READ)
        assert before["notes"] == _LOADING
        assert len(before["place"]) == 3
        view.release()
        after = view.page.evaluate(_READ)
        assert len(after["recentRows"]) == recent
        assert len(after["weekRows"]) == week
        _assert_same_place(after, before)


@pytest.mark.parametrize(("width", "height"), _SIZES)
def test_fewer_rows_start_at_the_top_at_their_own_height(
        mock_server, pw_browser, width, height):
    with _First(mock_server, pw_browser, _cut(3, 3), width, height) as view:
        view.release()
        full = view.page.evaluate(_READ)
    with _First(mock_server, pw_browser, _cut(1, 2), width, height) as view:
        view.release()
        few = view.page.evaluate(_READ)
    assert len(few["recentRows"]) == 1
    assert few["recentRows"][0] == pytest.approx(full["recentRows"][0], abs=0.49)
    assert len(few["weekRows"]) == 2
    # y and height of the first row; the widths follow the longest row.
    assert few["weekRows"][0][1::2] == pytest.approx(
        full["weekRows"][0][1::2], abs=0.49)


def test_the_two_notes_stand_on_one_line_side_by_side(mock_server, pw_browser):
    with _First(mock_server, pw_browser, _summary("ALL")) as view:
        recent, week = view.page.evaluate(_READ)["noteBoxes"]
        assert recent[1::2] == pytest.approx(week[1::2], abs=0.49)


@pytest.mark.parametrize(("width", "height"), _SIZES)
def test_a_mode_with_no_games_keeps_the_room(
        mock_server, pw_browser, width, height):
    with _First(mock_server, pw_browser, _cut(0, 0, "ARENA"), width, height,
                tab="ARENA") as view:
        before = view.page.evaluate(_READ)
        view.release()
        after = view.page.evaluate(_READ)
        assert after["notes"] == ["no matches yet", "no games this week"]
        _assert_same_place(after, before)


@pytest.mark.parametrize(("width", "height"), _SIZES)
def test_a_first_answer_that_fails_keeps_the_room(
        mock_server, pw_browser, width, height):
    with _First(mock_server, pw_browser, {"ok": False}, width, height,
                status=500) as view:
        before = view.page.evaluate(_READ)
        view.release()
        after = view.page.evaluate(_READ)
        assert after["notes"] == ["matches did not load - retrying",
                                  "week did not load - retrying"]
        _assert_same_place(after, before)


def test_a_store_with_no_games_at_all_gives_the_room_back(
        mock_server, pw_browser):
    with _First(mock_server, pw_browser, _empty()) as view:
        before = view.page.evaluate(_READ)
        view.release()
        after = view.page.evaluate(_READ)
        assert after["notes"] == ["no matches yet", "no games this week"]
        assert after["place"][0][3] < before["place"][0][3] - 40
        # A mode tab of that store has no games either: nothing moves.
        view.page.click(".home-mode-tab[data-hmode='ARAM']")
        view.page.wait_for_function("() => window.__held() >= 1",
                                    timeout=10_000)
        _assert_same_place(view.page.evaluate(_READ), after)
        view.release()
        _assert_same_place(view.page.evaluate(_READ), after)


def test_the_first_game_of_a_store_brings_the_room_back(
        mock_server, pw_browser):
    with _First(mock_server, pw_browser, _cut(1, 1, "ARAM")) as view:
        before = view.page.evaluate(_READ)
        view.page.evaluate(
            "document.querySelector('#home-overlay .home-body').dataset.none = ''")
        assert (view.page.evaluate(_READ)["place"][0][3]
                < before["place"][0][3] - 40)
        view.release()
        _assert_same_place(view.page.evaluate(_READ), before)
