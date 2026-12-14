"""
tests/snapshot_panels/test_ui_mock_arena_last_match_shape.py
The Arena Post Game Review ui_mock fixture is what /api/last-match really
sends (session 144, lane uiux, S144-U-499; the Arena half of S144-U-492,
after S144-U-491 (SR) and S144-U-496 (ARAM)).

THE DEFECT. /api/last-match is dashboard/builders_last_match.py
_build_last_match(): one match_history.db row (mode / grade / label / kp /
cs / gold per minute as performance_tracker.save_rating stores them), the
shares core.carry_share computes over the enriched roster, the OQ12
carry_normalized benchmark block and _compute_quick_review over the row and
the 20 games before it. But web/data/ui_mock/last_match_arena.json (the
?ui_mock=1&mode=arena audit fixture) was hand-written: an ISO "T"
timestamp (the store writes "YYYY-MM-DD HH:MM:SS"), grade "S" where
calculate_arena_rating grades 18/6/4 B, a free-text label (the store writes
performance_tracker.GRADE_LABEL), a null KP (save_rating always stores a
rounded whole number; the 25 non-zero ARENA rows read 10..67), 24 CS at
1.57 per minute (all 28 ARENA rows in match_history.db store cs 0 and
cs_per_min 0.0: the Live Client creep score stays 0 in Arena), total gold
14800 and 965.2 gold per minute (the store holds the unspent end-of-game
gold and a whole gold per minute from it), history_count before match, no
dmg_share_pct and no carry_normalized, and a Quick Review no builder can
emit ("Solid grade tier (S)", a wrong_team line with a hand-written why:
_compute_wrong_team_from_enriched returns NO line for an Arena game, so a
real Arena PGR's team column is empty). So the audit page hid the KP /
Gold% / Damage benchmark sub-lines a real Arena game shows, and painted a
grade, a CS line, a gold-per-minute scale and Quick Review lines a real
game never shows.

THE FIX. The fixture's top-level match row and quick_review are exactly
what _build_last_match() returns for the store below: the fixture's own
game (Jinx 18/6/4, 15:20, a queue-1750 CHERRY game on map 30, its enriched
block, coach action and ingest stamp) stored the way save_rating stores it
- cs 0 (every ARENA row), gold 390 (the median_low of the 26 non-zero
ARENA golds), gold per minute from it, KP 29 (the median_low of the 25
non-zero ARENA KPs; the Live Client ally grouping save_rating divides by
is unrecorded for Arena, S144-U-490, so the ally kill total is the one
that gives the store's own median) and the grade / label from
calculate_arena_rating - and, as the Quick Review baseline, one real run
of 20 non-TFT games from match_history.db (mode, grade, K / D / A, CS,
CS/min only; no id, timestamp or name copied, RM-906). The enriched block
is untouched (it is the producer's input here; _enrich_from_lcu and the
timeline attach are stubbed to hand it back).

Pinned here:
  - the fixture equals the producer's payload for that store, key order
    included;
  - every match scalar carries the store's value shape, the enriched
    queue / map / game_mode is the one a recorded Arena LCU detail carries,
    and the bench key is a CHERRY one;
  - under ?ui_mock=1&mode=arena#last-match the KP / Gold% / Damage
    benchmark sub-lines are shown with the producer's band and p50, the
    hero reads the store's mode, grade, KP and CS/min, and the three Quick
    Review columns carry the producer's text, at 1920x1080 and 1920x920.

S144-U-501 (session 144, lane uiux). _compute_wrong_team_from_enriched
returned NO line for an Arena game, before its own "No team-level red
flags" fallback, so every Arena PGR's team column read the view's bare
"no signal" and nothing said why. It also ran the Arena test only after
the ally / enemy team lookup, so a real Arena detail whose operator team
id is not in enriched.teams (the recorded queue-1750 detail sends teams
[100, 0] with players on teamId 100 / 200) returned before reaching it.
The Arena test now runs first and the builder sends one line in Arena
terms (ARENA_TEAM_ROW), and the PGR takeaway headline skips that line like
the other placeholder rows, so it never reads "This game: Team checks do
not apply in Arena". Pinned below:
  - the builder's Arena line for queue 1700 / 1710 / 1750 and a CHERRY
    game mode, with or without the operator's team in enriched.teams, and
    the SR heuristics still firing on the same team block (control);
  - the fixture's team column is that line, and the page shows its text
    (not "no signal") with its why as the hover tooltip;
  - with no chronic or positive line, the takeaway headline stays hidden
    instead of lifting the Arena line.
"""
import copy
import json
import re
import sqlite3
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURE = ROOT / "web" / "data" / "ui_mock" / "last_match_arena.json"

# match_history.db ARENA rows, measured s144 (28 rows): cs and cs_per_min
# are 0 on every row; STORE_GOLD is the median_low of the 26 non-zero
# golds; STORE_KP the median_low of the 25 non-zero KPs. ALLY_KILLS is the
# Live Client ally kill total that, with this line's 18 + 4, gives it.
STORE_CS = 0
STORE_GOLD = 390
STORE_KP = 29
ALLY_KILLS = 76

# One real run of 20 non-TFT games from match_history.db, newest first
# (mode, grade, kills, deaths, assists, cs, cs_per_min) - the columns the
# Quick Review baseline query reads, nothing else.
HISTORY = [
    ["ARENA", "D", 7, 10, 7, 0, 0.0],
    ["ARENA", "B", 7, 6, 14, 0, 0.0],
    ["ARENA", "B", 11, 7, 15, 0, 0.0],
    ["ARAM", "B", 21, 11, 23, 80, 4.6],
    ["ARAM", "D", 17, 13, 17, 80, 4.3],
    ["ARAM", "D", 17, 15, 25, 60, 3.4],
    ["ARAM", "C", 15, 14, 16, 70, 3.7],
    ["ARAM", "B", 10, 9, 34, 30, 1.8],
    ["ARAM", "B", 17, 10, 22, 90, 5.0],
    ["ARAM", "C", 15, 10, 18, 40, 2.5],
    ["ARAM", "C", 14, 8, 15, 30, 1.7],
    ["ARAM", "B", 10, 9, 23, 50, 3.3],
    ["ARAM", "D", 8, 17, 30, 50, 2.3],
    ["ARAM", "D", 11, 12, 16, 30, 1.7],
    ["ARAM", "D", 9, 12, 19, 30, 1.9],
    ["ARAM", "B", 17, 10, 18, 40, 2.1],
    ["ARAM", "B", 15, 13, 28, 120, 5.8],
    ["ARAM", "D", 14, 14, 16, 70, 3.7],
    ["ARAM", "D", 3, 12, 30, 30, 1.8],
    ["ARAM", "D", 9, 13, 11, 60, 4.3],
]

# The LCU match detail the row carries: a queue-1750 CHERRY game on map
# 30 (the one recorded Arena LCU detail in match_history.db carries these
# three). Arena has no lane roles, so _bench_role never reads a timeline.
# Synthetic ids only.
TRACKED = "synthetic-tracked-player"

_SCHEMA = (
    "CREATE TABLE matches (id INTEGER PRIMARY KEY, timestamp TEXT, "
    "mode TEXT, champion TEXT, grade TEXT, kda_str TEXT, game_time_s REAL, "
    "kills INTEGER, deaths INTEGER, assists INTEGER, cs INTEGER, "
    "cs_per_min REAL, gold INTEGER, gold_per_min REAL, kp_pct REAL, "
    "label TEXT, raw_data TEXT)"
)


def _fixture():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _store_row(fx):
    """The match_history.db row save_rating would write for the fixture's
    game (performance_tracker.save_rating's own derivation, ARENA branch)."""
    import performance_tracker as pt

    m = fx["match"]
    e = m["enriched"]
    me = next(r for r in e["roster"] if r.get("is_me"))
    game_secs = float(e["game_duration_s"])
    game_mins = max(1.0, game_secs / 60)
    gpm = round(STORE_GOLD / game_mins)
    stats = {"cs_per_min": float(STORE_CS), "deaths": me["deaths"],
             "kills": me["kills"], "assists": me["assists"],
             "game_mins": game_mins, "ally_kills_total": ALLY_KILLS,
             "gold_per_min": gpm}
    grade, _notes = pt.calculate_arena_rating(stats)
    kp = round((stats["kills"] + stats["assists"])
               / max(1, ALLY_KILLS) * 100)
    assert kp == STORE_KP
    # S144-U-724: platform + gameId, as every LCU detail carries, so the
    # producer's rewind key (S144-U-688) is the fixture's "MOCK_<game_id>".
    lcu_detail = {"gameMode": "CHERRY", "queueId": 1750, "mapId": 30,
                  "platformId": "MOCK", "gameId": e["game_id"],
                  "participants": [{"participantId": me["participant_id"]}]}
    raw = {"coach_action": m["coach_action"],
           "game_mode": "CHERRY",
           "lcu_match_detail": lcu_detail,
           "tracked_puuid": TRACKED,
           "lcu_ingested_at": m["lcu_ingested_at"]}
    return {
        "id": m["id"], "timestamp": m["timestamp"], "mode": "ARENA",
        "champion": m["champion"], "grade": grade,
        "kda_str": f"{me['kills']}/{me['deaths']}/{me['assists']}",
        "game_time_s": game_secs, "kills": me["kills"],
        "deaths": me["deaths"], "assists": me["assists"], "cs": STORE_CS,
        "cs_per_min": stats["cs_per_min"], "gold": STORE_GOLD,
        "gold_per_min": gpm, "kp_pct": kp,
        "label": pt.GRADE_LABEL[grade], "raw_data": json.dumps(raw),
    }, lcu_detail


def _producer(fx, tmp_path, monkeypatch):
    from dashboard import builders_last_match as blm

    row, lcu_detail = _store_row(fx)
    db = tmp_path / "data" / "match_history.db"
    db.parent.mkdir(parents=True)
    conn = sqlite3.connect(db)
    conn.execute(_SCHEMA)
    cols = ("id, timestamp, mode, champion, grade, kda_str, game_time_s, "
            "kills, deaths, assists, cs, cs_per_min, gold, gold_per_min, "
            "kp_pct, label, raw_data")
    conn.execute(f"INSERT INTO matches ({cols}) VALUES "
                 f"({', '.join('?' * 17)})",
                 tuple(row[c.strip()] for c in cols.split(",")))
    for i, (mode, grade, k, d, a, cs, cspm) in enumerate(HISTORY):
        conn.execute(
            "INSERT INTO matches (id, timestamp, mode, champion, grade, "
            "kills, deaths, assists, cs, cs_per_min) VALUES "
            "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (row["id"] - 1 - i, f"2026-05-{24 - i // 6:02d} "
             f"{20 - (i % 6) * 3:02d}:00:00", mode, "Synthetic", grade,
             k, d, a, cs, cspm))
    conn.commit()
    conn.close()

    seen = {}

    def _enrich(detail, puuid):
        seen["detail"], seen["puuid"] = detail, puuid
        return copy.deepcopy(fx["match"]["enriched"])

    monkeypatch.setattr(blm, "_APP_DIR", tmp_path)
    monkeypatch.setattr(blm, "_latest_tft_record", lambda: None)
    monkeypatch.setattr(blm, "_enrich_from_lcu", _enrich)
    monkeypatch.setattr(blm, "_attach_match_timeline", lambda *a, **k: None)
    try:
        out = blm._build_last_match(20)
    finally:
        cached = getattr(blm._DB_CONN_LOCAL, "conns", {}).pop(str(db), None)
        if cached is not None:
            cached.close()
    assert seen == {"detail": lcu_detail, "puuid": TRACKED}
    return out


def test_the_fixture_is_the_producer_payload(tmp_path, monkeypatch):
    fx = _fixture()
    out = _producer(fx, tmp_path, monkeypatch)
    want = {k: v for k, v in fx.items() if k not in ("mock", "note")}
    assert list(want) == list(out), (list(want), list(out))
    assert list(want["match"]) == list(out["match"])
    assert want["match"] == out["match"]
    assert want["quick_review"] == out["quick_review"]
    assert want == out


def test_the_match_scalars_carry_the_store_value_shapes():
    m = _fixture()["match"]
    assert m["mode"] == "ARENA"
    assert m["grade"] in ("S", "A", "B", "C", "D", "F")
    assert re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", m["timestamp"])
    assert m["kp_pct"] == int(m["kp_pct"])
    assert m["gold_per_min"] == int(m["gold_per_min"])
    assert (m["cs"], m["cs_per_min"]) == (0, 0.0)
    assert m["kda_str"] == f"{m['kills']}/{m['deaths']}/{m['assists']}"
    e = m["enriched"]
    assert (e["queue_id"], e["map_id"], e["game_mode"]) == (1750, 30,
                                                            "CHERRY")
    cn = m["carry_normalized"]
    assert cn["bench_key"] and cn["bench_key"].startswith("CHERRY|")
    for metric in ("kp_pct", "gold_share_pct", "dmg_share_pct"):
        assert cn[metric]["value"] == m[metric]
        assert cn[metric]["p50"] is not None and cn[metric]["band"]
    # An Arena game gets the builder's one Arena line (S144-U-501).
    from dashboard.builders_last_match import ARENA_TEAM_ROW
    assert _fixture()["quick_review"]["wrong_team"] == [ARENA_TEAM_ROW]


_READ = """() => {
  const txt = (id) => {
    const el = document.getElementById(id);
    return el ? el.textContent.trim() : null;
  };
  const qr = (id) => Array.from(document.querySelectorAll("#" + id + " > li"))
    .map((li) => li.textContent.trim());
  const bench = (id) => {
    const el = document.getElementById(id);
    return el ? {hidden: el.hidden, text: el.textContent.trim(),
                 display: getComputedStyle(el).display} : null;
  };
  return {
    tag: txt("lm-mode-tag"),
    grade: txt("lm-grade-badge"),
    kp: txt("lm-kp"),
    cspm: txt("lm-cs-per-min"),
    kpBench: bench("lm-kp-bench"),
    goldBench: bench("lm-gold-share-bench"),
    dmgBench: bench("lm-dmg-bench"),
    qrRight: qr("lm-qr-right"),
    qrWrong: qr("lm-qr-wrong"),
    qrWrongTip: Array.from(document.querySelectorAll("#lm-qr-wrong > li"))
      .map((li) => li.getAttribute("data-tt-html")),
    takeaway: (() => {
      const w = document.getElementById("lm-takeaway");
      return w ? {hidden: w.hidden, label: txt("lm-takeaway-label"),
                  text: txt("lm-takeaway-text")} : null;
    })(),
    qrChronic: qr("lm-qr-chronic"),
    pageOverflow: document.documentElement.scrollWidth - window.innerWidth,
  };
}"""


def _bench_text(metric, share=False):
    band = metric["band"] if metric["band"] in ("high", "low") else "avg"
    p50 = int(metric["p50"] + 0.5)
    if share:
        # S144-U-824: the Damage cell paints raw damage, so its line names
        # the share of team damage it rates, and the unit.
        return (f"{band.upper()} - {int(metric['value'] + 0.5)}% share, "
                f"p50 {p50}%")
    return f"{band.upper()} - p50 {p50}"


@pytest.mark.parametrize("height", [1080, 920])
def test_the_arena_mock_shows_the_benchmarks_and_producer_text(
        mock_server, pw_browser, height):
    fx = _fixture()
    m = fx["match"]
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=arena#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(() => { const t = document.getElementById('lm-mode-tag');"
            " const v = t ? t.textContent.trim() : '';"
            " return v !== '' && v !== '-'; })()",
            timeout=10_000,
        )
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert r["tag"] == "ARENA", r
    assert r["grade"] == m["grade"], r
    assert r["kp"] == f"{int(m['kp_pct'])}%", r
    assert r["cspm"] == f"{m['cs_per_min']:.1f}", r
    cn = m["carry_normalized"]
    for key, metric in (("kpBench", "kp_pct"), ("goldBench", "gold_share_pct"),
                        ("dmgBench", "dmg_share_pct")):
        assert r[key]["hidden"] is False, (key, r[key])
        assert r[key]["display"] != "none", (key, r[key])
        assert r[key]["text"] == _bench_text(
            cn[metric], share=metric == "dmg_share_pct"), (key, r[key])
    qr = fx["quick_review"]
    assert r["qrRight"] == [i["text"] for i in qr["right"]], r
    assert r["qrWrong"] == [i["text"] for i in qr["wrong_team"]], r
    assert r["qrWrong"] == ["Team checks do not apply in Arena"], r
    assert r["qrWrongTip"] == [i["why"] for i in qr["wrong_team"]], r
    assert r["qrChronic"] == [i["text"] for i in qr["my_chronic"]], r
    assert r["pageOverflow"] <= 0, r


# -- S144-U-501: the Arena team column says why it is empty ------------------

def _arena_enriched(queue_id=1750, game_mode="CHERRY", team_id=300,
                    team_ids=(100, 200, 300, 400, 500, 600)):
    teams = [{"team_id": t, "win": False, "first_blood": t == 100,
              "first_tower": t == 100, "tower_kills": 9 if t == 100 else 0,
              "dragon_kills": 4 if t == 100 else 0,
              "baron_kills": 1 if t == 100 else 0}
             for t in team_ids]
    return {"queue_id": queue_id, "game_mode": game_mode,
            "team_id": team_id, "teams": teams, "roster": []}


@pytest.mark.parametrize("queue_id,game_mode", [
    (1750, "CHERRY"), (1700, "CHERRY"), (1710, "CHERRY"), (1750, ""),
    (0, "CHERRY"), (0, "cherry")])
def test_the_builder_sends_one_arena_line(queue_id, game_mode):
    from dashboard.builders_last_match import (
        ARENA_TEAM_ROW, _compute_wrong_team_from_enriched)

    out = _compute_wrong_team_from_enriched(
        _arena_enriched(queue_id, game_mode), 18, 12, 4)
    assert out == [ARENA_TEAM_ROW], out
    assert ARENA_TEAM_ROW["text"] == "Team checks do not apply in Arena"
    why = ARENA_TEAM_ROW["why"]
    assert "two-player team" in why, why
    assert "Summoner's Rift and ARAM" in why, why
    assert why.isascii() and ARENA_TEAM_ROW["text"].isascii()


def test_the_arena_line_comes_before_the_team_lookup():
    """The recorded queue-1750 LCU detail sends teams [100, 0] with players
    on teamId 100 / 200, so the operator's team can be absent from
    enriched.teams; the Arena line must not depend on finding it."""
    from dashboard.builders_last_match import (
        ARENA_TEAM_ROW, _compute_wrong_team_from_enriched)

    for team_id in (200, None):
        out = _compute_wrong_team_from_enriched(
            _arena_enriched(team_id=team_id, team_ids=(100, 0)), 2, 9, 3)
        assert out == [ARENA_TEAM_ROW], (team_id, out)


def test_the_arena_line_is_a_fresh_copy():
    from dashboard.builders_last_match import (
        ARENA_TEAM_ROW, _compute_wrong_team_from_enriched)

    out = _compute_wrong_team_from_enriched(_arena_enriched(), 1, 1, 1)
    out[0]["text"] = "mutated"
    assert ARENA_TEAM_ROW["text"] == "Team checks do not apply in Arena"


def test_non_arena_games_keep_their_team_heuristics():
    """Positive control: the same team block on an SR game still trips the
    SR heuristics, so the Arena branch is what changes the output."""
    from dashboard.builders_last_match import (
        ARENA_TEAM_ROW, _compute_wrong_team_from_enriched)

    out = _compute_wrong_team_from_enriched(
        _arena_enriched(420, "CLASSIC", team_id=200, team_ids=(100, 200)),
        2, 9, 3)
    texts = [r["text"] for r in out]
    assert ARENA_TEAM_ROW not in out
    assert "Lost first blood" in texts and "Lost first tower" in texts, texts


def test_the_takeaway_never_lifts_the_arena_line(mock_server, pw_browser):
    """With no chronic and no positive line, the takeaway headline would
    otherwise read "This game: Team checks do not apply in Arena"."""
    fx = _fixture()
    fx["quick_review"]["right"] = []
    fx["quick_review"]["my_chronic"] = []
    body = json.dumps(fx)
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.route("**/data/ui_mock/last_match_arena.json*",
               lambda route: route.fulfill(
                   status=200, content_type="application/json", body=body))
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=arena#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(() => { const t = document.getElementById('lm-mode-tag');"
            " const v = t ? t.textContent.trim() : '';"
            " return v !== '' && v !== '-'; })()",
            timeout=10_000,
        )
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    # The served body really is the edited one (positive control).
    assert r["qrRight"] == ["no signal"], r
    assert r["qrChronic"] == ["no signal"], r
    assert r["qrWrong"] == ["Team checks do not apply in Arena"], r
    assert r["takeaway"] is not None, r
    assert r["takeaway"]["hidden"] is True, r
