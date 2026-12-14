"""
tests/snapshot_panels/test_ui_mock_aram_last_match_shape.py
The ARAM Post Game Review ui_mock fixture is what /api/last-match really
sends (session 144, lane uiux, S144-U-496; the ARAM half of S144-U-492).

THE DEFECT. /api/last-match is dashboard/builders_last_match.py
_build_last_match(): one match_history.db row (mode / grade / label / kp /
gold per minute as performance_tracker.save_rating stores them), the shares
core.carry_share computes over the enriched roster, the OQ12
carry_normalized benchmark block and _compute_quick_review over the row and
the 20 games before it. But web/data/ui_mock/last_match_aram.json (the
?ui_mock=1&mode=aram audit fixture) was hand-written: an ISO "T" timestamp
(the store writes "YYYY-MM-DD HH:MM:SS"), grade "A" where
calculate_aram_rating grades this line S, a free-text label (the store
writes performance_tracker.GRADE_LABEL), a 89.4 KP the roster cannot give
(34 of 40 team kills; save_rating stores a rounded whole number), a total
gold of 13420 and a gold per minute of 716.5 (the store holds the unspent
gold the Live Client reports at game end and a whole gold per minute from
it), no dmg_share_pct and no carry_normalized, a Quick Review no builder
can emit ("Solid grade tier (A)", "Carry-tier kill output ..."), and an
enriched game_mode "CLASSIC" for a queue-450 game (all 2073 queue-450 games
in rewind_history.db carry game_mode "ARAM"; the carry benchmark resolves
on it). So the audit page hid the KP / Gold% / Damage benchmark sub-lines a
real ARAM game shows, and painted a grade, a gold-per-minute scale and
Quick Review lines a real game never shows.

THE FIX. The fixture's top-level match row and quick_review are exactly
what _build_last_match() returns for the store below: the fixture's own
game (Jinx 12/4/22, 56 CS, 18:44, a queue-450 win, its enriched block with
game_mode "ARAM", coach action and ingest stamp) stored the way save_rating
stores it - KP from the enriched roster's team kills, gold per minute and
the grade / label from calculate_aram_rating over the store's own gold
(717 is the median of the 241 non-zero ARAM rows in match_history.db) -
and, as the Quick Review baseline, one real run of 20 ARAM games from
match_history.db (mode, grade, K / D / A, CS, CS/min only; no id,
timestamp or name copied, RM-906). The enriched block is otherwise
untouched (it is the producer's input here; _enrich_from_lcu and the
timeline attach are stubbed to hand it back).

Pinned here:
  - the fixture equals the producer's payload for that store, key order
    included;
  - every match scalar carries the store's value shape, and the enriched
    game_mode is the one a queue-450 game reports;
  - under ?ui_mock=1&mode=aram#last-match the KP / Gold% / Damage
    benchmark sub-lines are shown with the producer's band and p50, the
    hero reads the store's mode, grade, KP and CS/min, and the three Quick
    Review columns carry the producer's text, at 1920x1080 and 1920x920.
"""
import copy
import json
import re
import sqlite3
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURE = ROOT / "web" / "data" / "ui_mock" / "last_match_aram.json"

# The store's unspent end-of-game gold for this row: the median of the 241
# non-zero ARAM rows in match_history.db (measured s144).
STORE_GOLD = 717

# One real run of 20 ARAM games from match_history.db, newest first
# (mode, grade, kills, deaths, assists, cs, cs_per_min) - the columns the
# Quick Review baseline query reads, nothing else.
HISTORY = [
    ["ARAM", "D", 10, 12, 8, 60, 4.6],
    ["ARAM", "D", 9, 12, 21, 50, 2.9],
    ["ARAM", "B", 13, 8, 32, 80, 4.1],
    ["ARAM", "B", 8, 10, 24, 30, 2.1],
    ["ARAM", "C", 6, 11, 27, 10, 0.5],
    ["ARAM", "C", 15, 10, 11, 30, 2.5],
    ["ARAM", "B", 47, 8, 9, 100, 5.5],
    ["ARAM", "B", 2, 9, 40, 20, 1.3],
    ["ARAM", "C", 10, 13, 24, 30, 1.7],
    ["ARAM", "B", 27, 11, 14, 50, 3.2],
    ["ARAM", "B", 24, 11, 19, 30, 1.7],
    ["ARAM", "D", 24, 16, 19, 40, 2.1],
    ["ARAM", "B", 9, 13, 56, 90, 3.6],
    ["ARAM", "D", 14, 13, 15, 50, 3.4],
    ["ARAM", "B", 21, 17, 39, 140, 5.7],
    ["ARAM", "C", 13, 14, 16, 90, 4.9],
    ["ARAM", "B", 25, 15, 28, 70, 3.0],
    ["ARAM", "D", 12, 16, 32, 80, 4.0],
    ["ARAM", "B", 8, 9, 29, 60, 4.3],
    ["ARAM", "C", 17, 12, 36, 40, 2.1],
]

# The LCU match detail the row carries: a queue-450 Howling Abyss game.
# ARAM has no lane roles, so _bench_role never reads a timeline. Synthetic
# ids only.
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
    game (performance_tracker.save_rating's own derivation, ARAM branch)."""
    import performance_tracker as pt

    m = fx["match"]
    e = m["enriched"]
    me = next(r for r in e["roster"] if r.get("is_me"))
    team_kills = sum(int(r["kills"]) for r in e["roster"]
                     if r["team_id"] == e["team_id"])
    game_secs = float(e["game_duration_s"])
    game_mins = max(1.0, game_secs / 60)
    gpm = round(STORE_GOLD / game_mins)
    stats = {"cs_per_min": round(me["cs"] / game_mins, 1),
             "deaths": me["deaths"], "kills": me["kills"],
             "assists": me["assists"], "game_mins": game_mins,
             "ally_kills_total": team_kills, "gold_per_min": gpm}
    grade, _notes = pt.calculate_aram_rating(stats)
    kp = round((stats["kills"] + stats["assists"])
               / max(1, team_kills) * 100)
    # S144-U-724: platform + gameId, as every LCU detail carries, so the
    # producer's rewind key (S144-U-688) is the fixture's "MOCK_<game_id>".
    lcu_detail = {"gameMode": "ARAM", "queueId": 450, "mapId": 12,
                  "platformId": "MOCK", "gameId": e["game_id"],
                  "participants": [{"participantId": me["participant_id"]}]}
    raw = {"coach_action": m["coach_action"],
           "game_mode": "ARAM",
           "lcu_match_detail": lcu_detail,
           "tracked_puuid": TRACKED,
           "lcu_ingested_at": m["lcu_ingested_at"]}
    return {
        "id": m["id"], "timestamp": m["timestamp"], "mode": "ARAM",
        "champion": m["champion"], "grade": grade,
        "kda_str": f"{me['kills']}/{me['deaths']}/{me['assists']}",
        "game_time_s": game_secs, "kills": me["kills"],
        "deaths": me["deaths"], "assists": me["assists"], "cs": me["cs"],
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
    assert m["mode"] == "ARAM"
    assert m["grade"] in ("S", "A", "B", "C", "D", "F")
    assert re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", m["timestamp"])
    assert m["kp_pct"] == int(m["kp_pct"])
    assert m["gold_per_min"] == int(m["gold_per_min"])
    assert m["cs_per_min"] == round(m["cs_per_min"], 1)
    assert m["kda_str"] == f"{m['kills']}/{m['deaths']}/{m['assists']}"
    e = m["enriched"]
    assert (e["queue_id"], e["map_id"], e["game_mode"]) == (450, 12, "ARAM")
    cn = m["carry_normalized"]
    assert cn["bench_key"] and cn["bench_key"].startswith("ARAM|")
    for metric in ("kp_pct", "gold_share_pct", "dmg_share_pct"):
        assert cn[metric]["value"] == m[metric]
        assert cn[metric]["p50"] is not None and cn[metric]["band"]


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
def test_the_aram_mock_shows_the_benchmarks_and_producer_text(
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
        page.goto(mock_server.url + "/?ui_mock=1&mode=aram#last-match",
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
    assert r["tag"] == "ARAM", r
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
    assert r["qrChronic"] == [i["text"] for i in qr["my_chronic"]], r
    assert r["pageOverflow"] <= 0, r
