"""True-audit (s144 lane 8 cycle 529) regressions for tools/gated_g412_capgap_chip.py.

The grader decides whether a captured dashboard chip shows what the client would
have fetched, so it must port the client's CURRENT rules. These pin the places
it had drifted from web/js or broke on junk input (S144-T-2065..2067), the team
rule it correctly keeps while the client is wrong (S144-T-2064, filed) and the
source facts that make the port honest (S144-T-2068). Every game input is hand-built (RM-906:
synthetic player names only, no real game, match or player id).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from core.enemy_aware_stats import active_player_team
from tools import gated_g412_capgap_chip as g

ROOT = Path(__file__).resolve().parent.parent
T0 = 1_000_000.0
ENEMIES = ["Soraka", "Aatrox", "Vladimir", "Sylas", "Warwick"]
ALLIES = ["Jinx", "Leona", "Ahri", "Garen", "Elise"]
GAP = {"applies": True, "top_gap": "sustain", "verdict": "Enemy heals a lot.",
       "gaps": [{"axis": "sustain"}, {"axis": "poke"}]}


def _rows() -> list:
    rows = [{"riotIdGameName": f"Ally{i}" if i else "PlayerOne", "summonerName": "",
             "championName": c, "team": "ORDER"} for i, c in enumerate(ALLIES)]
    rows += [{"riotIdGameName": f"Foe{i}", "summonerName": "", "championName": c,
              "team": "CHAOS"} for i, c in enumerate(ENEMIES)]
    return rows


def _lc(rows=None, me="PlayerOne", **ap) -> dict:
    active = {"riotIdGameName": me}
    active.update(ap)
    return {"activePlayer": active, "allPlayers": _rows() if rows is None else rows,
            "champion": "Jinx", "game_time_s": 412.0, "enemy_team": list(ENEMIES)}


def _state(lc=None, phase="InProgress") -> dict:
    st = {"mode_key": "sr", "coach": {"champion": "Jinx"},
          "liveclient": _lc() if lc is None else lc}
    if phase is not None:
        st["lcu"] = {"phase": phase}
    return st


def _dom(**kw) -> dict:
    d = {"ts": T0 + 1.0, "present": True, "hidden": False, "display": "block",
         "w": 300.0, "h": 40.0, "offset_parent": True, "axis_attr": "sustain",
         "axis_text": "Anti-heal", "verdict_text": "Enemy heals a lot."}
    d.update(kw)
    return d


def _fn(payload):
    return lambda _c, _e, _m: payload


# ---- S144-T-2064 (filed, not fixed here): the client's team rule ----------------
#
# The capability-gap path calls active_match.js's OWN local _resolveMyTeam (first
# roster row naming me wins, its team or null), not the hardened item_value.js
# export (exact Riot ID first, ambiguous game name -> null, S144-T-1917). The
# grader must grade what the client DOES, so it keeps the local rule; the drift is
# a web/js defect filed as S144-T-2064, and the source pin below fails the day the
# client changes, so the grader cannot silently fall behind again.

def _shared_name_rows() -> list:
    """An enemy listed FIRST shares my game name with a different tag."""
    rows = _rows()
    rows[0].update(riotIdGameName="Alpha", riotId="Alpha#NA1")
    foe = {"riotIdGameName": "Alpha", "riotId": "Alpha#EUW", "summonerName": "",
           "championName": "Zed", "team": "CHAOS"}
    return [foe] + rows[:5] + rows[6:]


def test_team_follows_the_local_client_rule_first_row_naming_me():
    lc = _lc(rows=_shared_name_rows(), me="Alpha#NA1")
    r = g.client_roster(lc)
    # What the live client does today (the S144-T-2064 defect, mirrored on purpose).
    assert r["team"] == "CHAOS" and r["my_champion"] == "Zed"
    # The hardened Python mirror disagrees - that disagreement IS the filing.
    assert active_player_team(lc) == "ORDER"


def test_a_blank_team_on_the_first_row_naming_me_is_unresolved():
    rows = _rows()
    rows.insert(0, {"riotIdGameName": "PlayerOne", "summonerName": "",
                    "championName": "Teemo", "team": ""})
    r = g.client_roster(_lc(rows=rows))
    assert r["team"] is None and r["enemies"] == []


# ---- S144-T-2065: roster = active_match.js _amCapgapEnemyNames -------------------

def test_unresolved_team_posts_no_roster_and_hides_the_chip():
    r = g.grade(_state(lc=_lc(me="Nobody")), _dom(), T0, _fn(GAP))
    assert r["verdict"] == "ROSTER_BAD" and r["enemies"] == []
    assert any("team unresolved" in p and "no roster" in p for p in r["problems"])
    assert not any("all players" in p for p in r["problems"])


def test_a_row_with_no_team_is_never_posted_as_an_enemy():
    for team in ("", None, 0):
        rows = _rows() + [{"riotIdGameName": "Spectre", "summonerName": "",
                           "championName": "Teemo", "team": team}]
        r = g.grade(_state(lc=_lc(rows=rows)), _dom(), T0, _fn(GAP))
        assert r["enemies"] == ENEMIES, team
        assert r["verdict"] == "RENDER_MATCH", (team, r.get("problems"))


@pytest.mark.parametrize("value,truthy", [
    ({}, True), ([], True), ("x", True), (1, True), (-0.5, True), (True, True),
    (None, False), ("", False), (0, False), (0.0, False), (float("nan"), False),
    (False, False),
])
def test_js_truthy_matches_javascript(value, truthy):
    assert g._js_truthy(value) is truthy


def test_an_empty_object_team_is_truthy_like_the_client():
    # JS `pl.team || null` keeps {}; every other row on a truthy team is posted.
    rows = _rows()
    rows[0]["team"] = {}
    r = g.client_roster(_lc(rows=rows))
    assert r["team"] == {} and r["enemies"] == ALLIES[1:] + ENEMIES
    probs = g.roster_problems(_lc(rows=rows), r, "Jinx")
    assert not any("team unresolved" in p for p in probs)


def test_non_list_all_players_reads_as_no_roster():
    lc = _lc()
    lc["allPlayers"] = {"0": _rows()[0]}
    assert g.client_roster(lc) == {"team": None, "my_champion": "", "enemies": []}


# ---- S144-T-2066: only phase InProgress repaints the chip ------------------------

@pytest.mark.parametrize("phase", [None, "", "-"])
def test_a_missing_or_blank_lcu_phase_is_no_game(phase):
    st = _state(phase=phase)
    if phase is None:
        st.pop("lcu", None)
    r = g.grade(st, _dom(), T0, _fn(GAP))
    assert r["verdict"] == "NO_GAME"


def test_inprogress_still_grades():
    assert g.grade(_state(), _dom(), T0, _fn(GAP))["verdict"] == "RENDER_MATCH"


# ---- S144-T-2067: junk input never tracebacks ------------------------------------

def _write(tmp_path, name, obj) -> str:
    p = tmp_path / name
    p.write_text(obj if isinstance(obj, str) else json.dumps(obj), encoding="utf-8")
    return str(p)


@pytest.mark.parametrize("gaps", [["sustain", None, {"axis": "poke"}], "sp", {"a": 1}, 7])
def test_junk_gaps_in_a_preview_never_traceback(tmp_path, capsys, gaps):
    st = _write(tmp_path, "s.json", _state())
    dm = _write(tmp_path, "d.json", _dom())
    pv = _write(tmp_path, "p.json", {"capability_gap": dict(GAP, gaps=gaps)})
    rc = g.main(["grade", "--state", st, "--dom", dm, "--preview", pv,
                 "--state-ts", str(T0)])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["verdict"] == "RENDER_MATCH"
    assert out["gaps"] == (["poke"] if isinstance(gaps, list) else [])


def test_a_too_deep_json_file_is_refused_not_a_traceback(tmp_path, capsys):
    deep = _write(tmp_path, "deep.json", "[" * 200_000 + "]" * 200_000)
    dm = _write(tmp_path, "d.json", _dom())
    assert g.main(["grade", "--state", deep, "--dom", dm]) == 2
    err = capsys.readouterr().err
    assert err.startswith("REFUSED: ") and "Traceback" not in err


def test_a_refusal_naming_a_non_ascii_path_survives_a_cp1252_stderr(tmp_path, monkeypatch):
    import io
    raw = io.BytesIO()
    err = io.TextIOWrapper(raw, encoding="cp1252", errors="strict")
    monkeypatch.setattr("sys.stderr", err)
    missing = str(tmp_path / (chr(0x4E2D) + "-state.json"))
    assert g.main(["grade", "--state", missing, "--dom", missing]) == 2
    err.flush()
    text = raw.getvalue().decode("ascii")
    assert text.startswith("REFUSED: FileNotFoundError") and "\\u4e2d" in text


@pytest.mark.parametrize("bad", ["nan", "inf", "-inf"])
def test_a_non_finite_state_ts_is_a_usage_error(tmp_path, capsys, bad):
    st = _write(tmp_path, "s.json", _state())
    with pytest.raises(SystemExit) as exc:
        g.main(["grade", "--state", st, "--dom", st, f"--state-ts={bad}"])
    assert exc.value.code == 2
    assert "finite" in capsys.readouterr().err


# ---- S144-T-2068: the source facts the port rests on -----------------------------

def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _fn_body(js: str, name: str) -> str:
    m = re.search(r"function " + re.escape(name) + r"\(.*?\n\}\n", js, re.S)
    assert m, name
    return m.group(0)


def test_capgap_roster_is_the_threat_roster_of_a_resolved_team():
    js = _read("web/js/panels/active_match.js")
    names = _fn_body(js, "_amCapgapEnemyNames")
    assert "_amThreatEnemies(lc)" in names
    assert "pl.championName || pl.rawChampionName" in names
    threat = _fn_body(js, "_amThreatEnemies")
    assert "const myTeam = _resolveMyTeam(lc);" in threat
    assert "if (!myTeam) return [];" in threat
    assert "pl.team && pl.team !== myTeam" in threat
    host = _fn_body(js, "_amRenderCapabilityGap")
    assert "_amCapgapEnemyNames(lc)" in host
    assert "if (!myChamp || !enemyNames.length) { block.hidden = true; return; }" in host


def test_capgap_uses_the_local_first_match_team_rule():
    js = _read("web/js/panels/active_match.js")
    assert not re.search(r"import \{[^}]*\b_resolveMyTeam\b", js)
    body = _fn_body(js, "_resolveMyTeam")
    assert 'const me = ap.summonerName || ap.riotIdGameName || "";' in body
    assert 'const rid = pl.riotIdGameName || pl.summonerName || "";' in body
    assert "return pl.team || null;" in body
    assert "exact" not in body  # S144-T-2064: not yet the item_value.js rule


def test_only_inprogress_is_live_in_render_active_match():
    js = _read("web/js/panels/active_match.js")
    assert 'const phase = (ctx && ctx.lcuPhase) || "-";' in js
    assert 'const isLive = (phase === "InProgress");' in js
    main = _read("web/js/main.js")
    # S144-U-1007: a blank phase reads InProgress only while the feed answers.
    # RM-2238: or while a TFT match the client does not name is on.
    assert re.search(r"lcuPhase: tftMatchUnnamed\(_tftViewMemo, \(state\.latest\.lcu \|\| \{\}\)\.phase, "
                     r"state\.latest, state\.mode\)\s*\? \"InProgress\" : liveMatchPhase\(state\.latest\),", main)
