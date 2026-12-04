"""
tests/snapshot_panels/test_home_mock_fixture_week_pick_s144u656.py
The Home ?ui_mock=1 fixture's THIS WEEK rows and Tonight's Pick carry the
numbers the Home builder computes from their own totals (s144 lane uiux,
S144-U-656; the numbers half of the S144-U-655 FUTURE row (a)).

Measured before the fix, web/data/ui_mock/home.json against
dashboard/builders_home.py (`_build_home_summary` week rows, `_home_tonight_pick`,
`_home_pick_tips`):
  - THIS WEEK rows painted an average their own totals do not give: Jinx
    "9.2  55/22/48" ((55 + 48) / 22 = 4.68), Tristana "5.3  28/9/19" (5.22),
    Senna 3.4 over 12/8/27 (4.88);
  - five week rows where the builder sends three (`week_rows[:3]`), so two
    rows never painted;
  - Tonight's Pick said "2.0 deaths per game" for a row with 22 deaths over 6
    games (3.7), lacked the builder's avg_kda / games keys, and listed its
    modes in an order the builder never sends (it sends the row's sorted set).

Contract pinned here:
  - every THIS WEEK row carries the builder's row keys, its avg_kda is
    round((k + a) / max(d, 1), 2), the rows are at most three and ordered by
    games (most first);
  - tonight_pick is exactly `_home_tonight_pick(this_week)` (champion, avg,
    games, grade, modes, reason and the three tips);
  - rendered (headless Chromium, /?ui_mock=1#home): one row per week row, each
    row's bold average is its own raw k/d/a to one place, and the pick card
    paints the builder's reason and tips. No page error.
Values are synthetic (no real game id, match id, puuid or Riot ID).
"""
import json
from pathlib import Path

from dashboard.builders_home import _home_tonight_pick

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURE = ROOT / "web" / "data" / "ui_mock" / "home.json"

# dashboard/builders_home.py week_rows.append({...}) keys.
WEEK_KEYS = {
    "champion", "games", "avg_kda", "kills", "deaths", "assists",
    "cs_total", "cs_per_min", "best_grade", "modes",
}


def _body():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_week_rows_carry_builder_keys_and_own_average():
    week = _body()["this_week"]
    assert week, "fixture has no THIS WEEK rows"
    for r in week:
        assert WEEK_KEYS <= set(r), (r.get("champion"), WEEK_KEYS - set(r))
        want = round((r["kills"] + r["assists"]) / max(r["deaths"], 1), 2)
        assert r["avg_kda"] == want, (r["champion"], r["avg_kda"], want)
        assert isinstance(r["modes"], list) and r["modes"] == sorted(r["modes"]), r


def test_week_rows_are_the_builders_top_three_by_games():
    week = _body()["this_week"]
    assert 1 <= len(week) <= 3, len(week)
    games = [r["games"] for r in week]
    assert games == sorted(games, reverse=True), games


def test_tonight_pick_is_what_the_builder_derives():
    body = _body()
    want = _home_tonight_pick(body["this_week"])
    assert body["tonight_pick"] == want, (body["tonight_pick"], want)


_HOME_JS = """() => {
  const rows = Array.from(document.querySelectorAll(
      '#home-week-list .home-week-bar-row')).map(r => ({
    name: r.querySelector('.home-week-bar-name').textContent,
    avg: (r.querySelector('.home-week-bar-kda b') || {}).textContent || '',
    raw: (r.querySelector('.home-week-bar-kda-raw') || {}).textContent || '',
  }));
  const t = id => (document.getElementById(id) || {}).textContent || '';
  return {rows, reason: t('home-coach-pick-reason'),
          good: t('home-pick-good'), bad: t('home-pick-bad'),
          ugly: t('home-pick-ugly')};
}"""


def test_rendered_week_and_pick_agree_with_their_totals(mock_server, pw_browser):
    from tests.snapshot_panels.test_home_view import _open_home

    body = _body()
    ctx, page, errors = _open_home(pw_browser, mock_server)
    try:
        page.wait_for_function(
            "document.querySelectorAll('#home-week-list .home-week-bar-row')"
            ".length > 0", timeout=10_000)
        got = page.evaluate(_HOME_JS)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    rows = got["rows"]
    assert [r["name"] for r in rows] == [w["champion"] for w in body["this_week"]], rows
    for r in rows:
        k, d, a = (int(x) for x in r["raw"].split("/"))
        assert r["avg"] == f"{(k + a) / max(d, 1):.1f}", r
    pick = body["tonight_pick"]
    assert got["reason"].startswith(pick["reason"]), got["reason"]
    for key in ("good", "bad", "ugly"):
        assert got[key] == pick["tips"][key], (key, got[key])
