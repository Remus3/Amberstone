"""
tests/snapshot_panels/test_home_mock_fixture_vocabulary_s144u658.py
The Home ?ui_mock=1 fixture speaks the match store's vocabulary and carries
the RECENT row shape the Home builder really sends (s144 lane uiux,
S144-U-658; the vocabulary half of the S144-U-655 FUTURE row (a), split off
by S144-U-656).

Measured before the fix, web/data/ui_mock/home.json against
dashboard/builders_home.py `_build_home_summary` and the real match store
(data/match_history.db, read-only: modes SR / ARAM / ARENA / TFT, grades one
letter S A B C D F, champion display names such as "Kai'Sa" / "Lee Sin",
the ARAM rows mostly queue 2400 so mode_subtype "Mayhem"):
  - recent and today.modes and this_week / tonight_pick modes said
    "Ranked Solo" / "Arena", which the store never holds (the builder sends
    the stored mode verbatim, so the cards painted a label no live card
    paints);
  - recent grades "A-" / "B+", which the store never holds;
  - recent "RenataGlasc", a Data Dragon id, where the store writes the
    display name "Renata Glasc";
  - five recent rows where the builder sends three (LIMIT 3), so two never
    painted, and each row lacked duration_s / label / cs / cs_per_min /
    mode_subtype / win, so the card meta never showed a length or a CS rate
    and every stripe was the neutral no-result tint;
  - recent[0] (Jinx, ARAM) held two Boots, 3006 Berserker's Greaves and 3158
    Ionian Boots of Lucidity, a build no game allows; the cut to three keeps
    Senna (the ARAM row S144-U-543 re-rooted on recorded builds) instead, and
    today's totals are the sum of the three cards plus one earlier S-graded
    ARAM game (30/18/54, avg 4.67). The old 32/14/47 could not hold the
    three kept cards: their deaths alone sum to 15;
  - streaks.good_grades 3 beside recent cards graded S, A, A-, B+; with the
    three kept cards (A, A, B) the hero would read "3 S/A in a row" over a
    run the cards show as two.

Contract pinned here:
  - every recent row carries exactly the builder's row keys with the store's
    value shapes, at most three, newest-first; cs_per_min is the store's
    cs / minutes to one place; mode_subtype is set only on ARAM rows;
  - today's tallies use the store vocabulary, games equals both tally sums,
    avg_kda is what its total_kda gives, and the recent rows fit inside it;
  - every this_week / tonight_pick mode is a store mode;
  - rendered (headless Chromium, /?ui_mock=1#home): one card per row, each
    painting the stored champion, grade, mode label, length and CS rate, its
    stripe naming the stored result, and its portrait keyed on the DDragon
    file. No page error.
Values are synthetic (no real game id, match id, puuid or Riot ID).
"""
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURE = ROOT / "web" / "data" / "ui_mock" / "home.json"
DD_CURRENT = ROOT / "data" / "meta" / "ddragon_items.json"
DOT = chr(0xB7)  # the card meta separator, U+00B7
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
MODES = ("SR", "ARAM", "ARENA")
GRADES = ("S", "A", "B", "C", "D", "F", "-")

# dashboard/builders_home.py out["recent"].append({...}) keys.
RECENT_KEYS = {
    "timestamp", "mode", "champion", "grade", "kda", "duration_s", "label",
    "cs", "cs_per_min", "items", "mode_subtype", "win",
}
# dashboard/builders_home.py _QUEUE_SUBTYPE values.
SUBTYPES = ("Classic", "Mayhem")


def _body():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _kda(s):
    k, d, a = (int(x) for x in s.split("/"))
    return k, d, a


def test_recent_rows_carry_the_builder_keys_and_store_shapes():
    rows = _body()["recent"]
    assert 1 <= len(rows) <= 3, len(rows)
    for r in rows:
        assert set(r) == RECENT_KEYS, (r.get("champion"),
                                       sorted(set(r) ^ RECENT_KEYS))
        assert r["mode"] in MODES, r["mode"]
        assert r["grade"] in GRADES, r["grade"]
        assert TS_RE.match(r["timestamp"]), r["timestamp"]
        datetime.strptime(r["timestamp"], "%Y-%m-%d %H:%M:%S")
        # A display name, never a Data Dragon id ("RenataGlasc").
        assert not re.search(r"[a-z][A-Z]", r["champion"]), r["champion"]
        _kda(r["kda"])
        assert _is_int(r["duration_s"]) and r["duration_s"] > 0, r
        assert _is_int(r["cs"]) and r["cs"] >= 0, r
        assert isinstance(r["cs_per_min"], float), r
        want = round(r["cs"] / (r["duration_s"] / 60), 1)
        assert abs(r["cs_per_min"] - want) < 0.051, (r["champion"], want)
        assert isinstance(r["label"], str) and r["label"].isascii(), r
        # `_lcu_build_items`: six slot ints (0 = empty) or [] pre-ingest.
        assert isinstance(r["items"], list) and len(r["items"]) in (0, 6), r
        assert all(_is_int(i) and i >= 0 for i in r["items"]), r
        if r["mode"] == "ARAM":
            assert r["mode_subtype"] in SUBTYPES, r
        else:
            assert r["mode_subtype"] is None, r
        assert r["win"] in (True, False, None), r
    stamps = [r["timestamp"] for r in rows]
    assert stamps == sorted(stamps, reverse=True), "rows are newest-first"


def test_recent_rows_hold_at_most_one_boots():
    tags = json.loads(DD_CURRENT.read_text(encoding="utf-8"))["data"]
    for r in _body()["recent"]:
        boots = [i for i in r["items"]
                 if "Boots" in (tags.get(str(i)) or {}).get("tags", [])]
        assert len(boots) <= 1, (r["champion"], boots)


def test_today_tallies_use_the_store_vocabulary_and_hold_the_recent_rows():
    body = _body()
    today = body["today"]
    assert set(today["modes"]) <= set(MODES), today["modes"]
    assert set(today["grades"]) <= set(GRADES), today["grades"]
    assert sum(today["modes"].values()) == today["games"], today
    assert sum(today["grades"].values()) == today["games"], today
    k, d, a = _kda(today["total_kda"])
    assert today["avg_kda"] == round((k + a) / max(d, 1), 2), today
    rows = body["recent"]
    assert len(rows) <= today["games"], (len(rows), today["games"])
    rm = Counter(r["mode"] for r in rows)
    rg = Counter(r["grade"] for r in rows)
    assert all(today["modes"].get(m, 0) >= n for m, n in rm.items()), rm
    assert all(today["grades"].get(g, 0) >= n for g, n in rg.items()), rg
    sums = [sum(x) for x in zip(*(_kda(r["kda"]) for r in rows))]
    assert all(s <= t for s, t in zip(sums, (k, d, a))), (sums, (k, d, a))


def test_good_grade_streak_is_the_run_the_recent_cards_show():
    # `_home_streaks` counts the newest-first S/A run. The fixture holds no
    # TFT row (the one mode the streak reads that RECENT hides), so when a
    # recent card breaks the run, the hero's "N S/A in a row" is that run.
    body = _body()
    rows = body["recent"]
    run = 0
    for r in rows:
        if r["grade"] not in ("S", "A"):
            break
        run += 1
    assert run < len(rows), "premise: a recent card breaks the run"
    assert body["streaks"]["good_grades"] == run, (body["streaks"], run)


def test_week_and_pick_modes_are_store_modes():
    body = _body()
    for w in body["this_week"]:
        assert set(w["modes"]) <= set(MODES), (w["champion"], w["modes"])
    assert set(body["tonight_pick"]["modes"]) <= set(MODES), body["tonight_pick"]


_CARDS_JS = """() => Array.from(document.querySelectorAll(
    '#home-recent-list .home-recent-card')).map((c) => ({
  champ: c.querySelector('.home-recent-champ').textContent,
  meta: c.querySelector('.home-recent-meta').textContent,
  kda: c.querySelector('.home-recent-kda').textContent,
  grade: c.querySelector('.home-recent-grade-badge').textContent,
  stripe: Array.from(c.querySelector('.home-recent-stripe').classList),
  img: c.querySelector('.home-recent-img').getAttribute('src'),
}))"""


def _meta(r):
    mode = " ".join(x for x in (r["mode"], r["mode_subtype"] or "") if x)
    parts = [mode, f"{r['duration_s'] // 60}m"]
    if r["cs"] > 0 and r["cs_per_min"] > 0:
        parts.append(f"{r['cs_per_min']:.1f}/min")
    return f" {DOT} ".join(parts)


def test_rendered_recent_cards_paint_the_stored_row(mock_server, pw_browser):
    from tests.snapshot_panels.test_home_view import _open_home

    rows = _body()["recent"]
    ctx, page, errors = _open_home(pw_browser, mock_server)
    try:
        page.wait_for_function(
            "document.querySelectorAll('#home-recent-list .home-recent-card')"
            ".length > 0", timeout=10_000)
        got = page.evaluate(_CARDS_JS)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert len(got) == len(rows), got
    want_file = {"Renata Glasc": "Renata", "Kai'Sa": "Kaisa"}
    for card, r in zip(got, rows):
        assert card["champ"] == r["champion"], (card, r["champion"])
        assert card["grade"] == r["grade"], card
        assert card["kda"] == r["kda"], card
        assert card["meta"] == _meta(r), (card["meta"], _meta(r))
        tint = {True: "win", False: "loss"}.get(r["win"], "neutral")
        assert tint in card["stripe"], (card["stripe"], r["win"])
        stem = want_file.get(r["champion"], r["champion"])
        assert card["img"].endswith(f"/img/champion/{stem}.png"), card["img"]
