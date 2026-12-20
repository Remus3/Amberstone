"""s144 lane 8 (true-audit): core/obs_recorder.py hardening.

S144-T-3337 the operator is found by full Riot ID; a shared game name is null.
S144-T-3338 a game without a usable id is recorded once, and every time.
S144-T-3339 one junk number or shape costs that value, not the recording.
S144-T-3340 a stop that OBS did not confirm is retried once, then reported.

Every payload is synthetic. The OBS peer is the in-process fake from
tests/test_obs_recorder.py; nothing connects to a real OBS.
"""
from __future__ import annotations

import json
import logging
import math

import pytest

from core import obs_recorder as orc
from core.liveclient_cache import Snapshot
from tests._asyncio_isolation import run_coro
from tests.test_obs_recorder import Clock, FakeObs, _start_game, _with_fake, ev, lc, make, sidecar

ME = {"riotId": "Same#ME", "riotIdGameName": "Same", "summonerName": "Same#ME"}
TWIN = {"riotId": "Same#TWIN", "riotIdGameName": "Same", "summonerName": "Same#TWIN"}
BARE = {"summonerName": "Same"}


def row(who, deaths):
    return {**who, "scores": {"deaths": deaths}}


def frame(active, players, events=(), gt=10.0):
    return {"gameData": {"gameTime": gt}, "events": {"Events": list(events)},
            "activePlayer": active, "allPlayers": players}


def recorder(tmp_path):
    return orc.ObsRecorder({"record": {"enabled": True}}, sidecar_dir=tmp_path,
                           clock=lambda: 1000.0)


def ingest(tmp_path, data):
    """One frame into a game whose baseline was an empty event list."""
    rec = recorder(tmp_path)
    g = orc._Game("7001", 420, "CLASSIC", "sr", 1000.0)
    g.event_hw = -1
    rec._ingest(g, data, 1010.0)
    return g


def kill(victim, eid=1, t=5.0):
    return ev(eid, "ChampionKill", t, VictimName=victim)


# -- S144-T-3337: who the operator is ------------------------------------------

@pytest.mark.parametrize("active", [ME, {"riotId": "Same#ME"}, {"summonerName": "Same#ME"}])
def test_a_twin_listed_first_does_not_supply_the_deaths(tmp_path, active):
    g = ingest(tmp_path, frame(active, [row(TWIN, 9), row(ME, 2)]))
    assert g.death_count == 2


def test_a_twin_row_without_a_tag_does_not_supply_the_deaths(tmp_path):
    players = [row({"summonerName": "Same", "riotIdGameName": "Same"}, 9), row(ME, 2)]
    assert ingest(tmp_path, frame(ME, players)).death_count == 2


def test_only_the_twin_in_the_roster_claims_nobody(tmp_path):
    g = ingest(tmp_path, frame(ME, [row(TWIN, 9)], [kill("Same")]))
    assert g.death_count is None
    assert g.bookmarks[0]["own_death"] is None


def test_two_bare_rows_claim_nobody(tmp_path):
    g = ingest(tmp_path, frame(BARE, [row(BARE, 9), row(BARE, 3)], [kill("Same")]))
    assert g.death_count is None


def test_a_shared_game_name_is_an_unknown_victim(tmp_path):
    events = [kill("Same", 1), kill("Same#ME", 2), kill("Same#TWIN", 3), kill("Else", 4)]
    g = ingest(tmp_path, frame(ME, [row(TWIN, 0), row(ME, 1)], events))
    assert [b["own_death"] for b in g.bookmarks] == [None, True, False, False]


def test_an_unshared_game_name_is_still_the_operator(tmp_path):
    other = {"riotId": "Else#X", "riotIdGameName": "Else"}
    g = ingest(tmp_path, frame(ME, [row(other, 4), row(ME, 1)], [kill("Same"), kill("Else", 2)]))
    assert [b["own_death"] for b in g.bookmarks] == [True, False]
    assert g.death_count == 1


def test_an_untagged_roster_row_still_matches_a_tagged_operator(tmp_path):
    assert ingest(tmp_path, frame(ME, [row(BARE, 3)])).death_count == 3


@pytest.mark.parametrize("active", [None, {}, {"riotId": ""}, {"riotId": 5}])
def test_an_unnamed_operator_owns_no_death(tmp_path, active):
    g = ingest(tmp_path, frame(active, [{"riotId": "", "scores": {"deaths": 4}}],
                               [kill(""), kill(None, 2), kill(5, 3)]))
    assert g.death_count is None
    assert [b["own_death"] for b in g.bookmarks] == [False, False, False]


@pytest.mark.parametrize("deaths", [None, "x", True, math.inf, math.nan, -1, 1e300, 10 ** 400, [1]])
def test_an_unusable_death_count_falls_back_to_the_kill_events(tmp_path, deaths):
    g = ingest(tmp_path, frame(ME, [row(ME, deaths)], [kill("Same"), kill("Same", 2)]))
    assert g.death_count == 2


# -- S144-T-3338: games without a usable id -------------------------------------

def session(gid):
    return {"phase": "InProgress",
            "gameData": {"gameId": gid, "queue": {"id": 450, "gameMode": "ARAM"}}}


async def _one_game(rec, clock, gid):
    rec.on_gameflow_session(session(gid))
    rec.on_liveclient_snapshot(lc(clock, 0.0))
    await rec.tick()
    clock.t += 60
    rec.on_gameflow_phase("EndOfGame")
    await rec.tick()
    clock.t += 60


@pytest.mark.parametrize("gid", [None, 0, "0", "", "../", True, math.nan, math.inf, "con", "LPT1"])
def test_every_game_without_an_id_is_recorded(tmp_path, gid):
    fake, clock = FakeObs(), Clock()

    async def body(port):
        rec = make(port, tmp_path, clock)
        await _one_game(rec, clock, gid)
        await _one_game(rec, clock, gid)
        await rec.close()
    run_coro(_with_fake(fake, body))
    assert fake.types().count("StartRecord") == 2
    names = [p.name for p in (tmp_path / "recordings").iterdir()]
    assert len(names) == 2
    assert all(n.startswith("unknown-") for n in names)


@pytest.mark.parametrize("late", [None, "../", 7002])
def test_a_game_that_ended_is_not_started_again_while_in_progress(tmp_path, late):
    """The GameEnd event lands while the phase still reads InProgress."""
    fake, clock = FakeObs(), Clock()

    async def body(port):
        rec = make(port, tmp_path, clock)
        rec.on_gameflow_session(session("../" if late == "../" else None))
        rec.on_liveclient_snapshot(lc(clock, 0.0))
        await rec.tick()
        rec.on_gameflow_session(session(late))
        rec.on_liveclient_snapshot(lc(clock, 900.0, [ev(5, "GameEnd", 900.0)]))
        for _ in range(3):
            await rec.tick()
            clock.t += 1
        await rec.close()
    run_coro(_with_fake(fake, body))
    assert fake.types().count("StartRecord") == 1


def test_the_session_payload_phase_also_ends_a_game_without_an_id(tmp_path):
    fake, clock = FakeObs(), Clock()

    async def body(port):
        rec = make(port, tmp_path, clock)
        for _ in range(2):
            rec.on_gameflow_session(session(0))
            rec.on_liveclient_snapshot(lc(clock, 0.0))
            await rec.tick()
            clock.t += 60
            rec.on_gameflow_session({**session(0), "phase": "Lobby"})
            await rec.tick()
            clock.t += 60
        await rec.close()
    run_coro(_with_fake(fake, body))
    assert fake.types().count("StartRecord") == 2


@pytest.mark.parametrize("gid", [None, 7001])
def test_a_refused_game_is_decided_once(tmp_path, gid):
    asked, clock = [], Clock()
    rec = make(1, tmp_path, clock, policy=lambda m, q: asked.append((m, q)) or False)
    rec.on_gameflow_session(session(gid))
    rec.on_liveclient_snapshot(lc(clock, 0.0))
    for _ in range(3):
        run_coro(rec.tick())
        clock.t += 1
    assert asked == [("aram", 450)]


@pytest.mark.parametrize(("raw", "stem"), [
    (7001, "7001"), ("7001", "7001"), (7001.0, "7001"), ("../../evil", "evil"),
    ("console", "console"), ("NA1_700", "NA1_700"), ("x" * 90, "x" * 64),
    (0, "unknown-5"), (7001.5, "unknown-5"), ("NUL", "unknown-5"), ("com1", "unknown-5"),
])
def test_match_id_file_stem(raw, stem):
    assert orc._safe_match_id(raw, 5.9) == stem


# -- S144-T-3339: junk numbers and shapes ---------------------------------------

@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf, 1e300, 10 ** 400, -5.0, "x", None, True])
def test_a_junk_event_time_costs_only_that_event(tmp_path, bad):
    rec = recorder(tmp_path)
    g = orc._Game("7001", 420, "CLASSIC", "sr", 1000.0)
    g.event_hw, g.chapters_supported, g.owned = -1, True, True
    rec._ingest(g, frame(ME, [row(ME, 0)], [ev(1, "DragonKill", bad), ev(2, "BaronKill", 8.0)]), 1010.0)
    assert [b["name"] for b in g.bookmarks] == ["BaronKill"]
    assert g.pending_chapters == ["BaronKill 00:08"]


@pytest.mark.parametrize("bad", [math.nan, None, "x"])
def test_a_game_end_without_a_usable_time_still_ends_the_game(tmp_path, bad):
    assert ingest(tmp_path, frame(ME, [], [ev(1, "GameEnd", bad)])).game_end_seen is True


@pytest.mark.parametrize("bad", [math.inf, math.nan, 1e300, 10 ** 400, True, None, -3])
def test_a_junk_event_id_does_not_hide_the_other_events(tmp_path, bad):
    rec = recorder(tmp_path)
    g = orc._Game("7001", 420, "CLASSIC", "sr", 1000.0)
    rec._baseline(g, frame(ME, [], [ev(bad, "DragonKill", 1.0)]))
    rec._ingest(g, frame(ME, [], [ev(bad, "DragonKill", 1.0), ev(3, "BaronKill", 8.0)]), 1010.0)
    assert [b["event_id"] for b in g.bookmarks] == [3]


@pytest.mark.parametrize("bad", [math.nan, math.inf, 1e300, 10 ** 400, -1.0, True, "x", None])
def test_a_junk_game_clock_is_no_clock(bad):
    assert orc.ObsRecorder._game_time({"gameData": {"gameTime": bad}}) is None


def test_a_real_game_clock_is_read():
    assert orc.ObsRecorder._game_time({"gameData": {"gameTime": "12.5"}}) == 12.5


@pytest.mark.parametrize("bad", [math.nan, math.inf, 10 ** 400, -1, "x", None])
def test_a_junk_duration_keeps_the_sidecar_valid_json(tmp_path, bad):
    fake, clock = FakeObs(recording=True), Clock()

    async def body(port):
        rec = make(port, tmp_path, clock)
        real = rec._req

        async def req(rtype, data=None):
            d = await real(rtype, data)
            if rtype == "GetRecordStatus":
                d["responseData"]["outputDuration"] = bad
            return d
        rec._req = req
        await _start_game(rec, clock)
        await rec._poll_status(rec._game)
        assert rec._game.prev_duration is None
        await rec.close()
    run_coro(_with_fake(fake, body))

    def refuse(token):
        raise AssertionError(token)
    text = (tmp_path / "recordings" / "7001.json").read_text(encoding="utf-8")
    assert json.loads(text, parse_constant=refuse)["wall"]["record_start"] == 10_000.0


@pytest.mark.parametrize("bad", [math.nan, 10 ** 400, None])
def test_a_junk_duration_never_confirms_ownership(tmp_path, bad):
    rec = recorder(tmp_path)
    g = orc._Game("7001", 420, "CLASSIC", "sr", 1000.0)
    g.owned, g.token, g.record_start_wall = True, "a.mp4", 1000.0

    async def req(rtype, data=None):
        return {"requestStatus": {"result": True},
                "responseData": {"outputActive": True, "outputDuration": bad}}
    rec._req = req
    run_coro(rec._reverify(g))
    assert g.owned is False


@pytest.mark.parametrize("status", ["ok", True, [1], None, {}])
def test_a_junk_request_status_is_not_ok(status):
    assert orc._ok({"requestStatus": status}) is False


@pytest.mark.parametrize("gd", ["x", [1], None])
def test_a_junk_game_data_block_does_not_stop_the_start(tmp_path, gd):
    fake, clock = FakeObs(), Clock()

    async def body(port):
        rec = make(port, tmp_path, clock)
        rec.on_gameflow_session({"phase": "InProgress", "gameData": {"gameId": 7001}})
        rec.on_liveclient_snapshot(Snapshot(data={"gameData": gd}, ts=clock.t, fetched_at=clock.t))
        await rec.tick()
        await rec.close()
    run_coro(_with_fake(fake, body))
    assert "StartRecord" in fake.types()


# -- S144-T-3340: a stop OBS did not confirm ------------------------------------

def _end_with(tmp_path, *, refuse=0, drop=0, restarted=False):
    """Record a game whose first StopRecord requests are refused or dropped."""
    fake, clock = FakeObs(status_path=True), Clock()
    left = {"refuse": refuse, "drop": drop}
    real = fake._answer

    async def answer(ws, d):
        if d["requestType"] == "StopRecord":
            if left["drop"]:
                left["drop"] -= 1
                fake.requests.append(("StopRecord", {}))
                if restarted:
                    fake.path = "/synthetic/vids/mine.mp4"
                await ws.close()
                return
            if left["refuse"]:
                left["refuse"] -= 1
                fake.requests.append(("StopRecord", {}))
                await fake._reply(ws, d, ok=False)
                return
        await real(ws, d)
    fake._answer = answer

    async def body(port):
        rec = make(port, tmp_path, clock)
        await _start_game(rec, clock)
        rec.on_gameflow_phase("EndOfGame")
        await rec.tick()
        assert rec._game is None
        await rec.close()
    run_coro(_with_fake(fake, body))
    return fake, sidecar(tmp_path)


def test_a_dropped_stop_is_sent_again(tmp_path):
    fake, sc = _end_with(tmp_path, drop=1)
    assert fake.recording is False
    assert sc["obs_output_path"] == "/synthetic/vids/rc-1.mp4"
    assert sc["diagnostics"]["stop_failed"] is None


def test_a_dropped_stop_never_stops_another_recording(tmp_path):
    fake, sc = _end_with(tmp_path, drop=1, restarted=True)
    assert fake.types().count("StopRecord") == 1
    assert fake.recording is True
    assert sc["diagnostics"]["ownership_lost"] == "unconfirmed_after_reconnect"
    assert sc["diagnostics"]["stop_failed"] is None


@pytest.mark.parametrize(("kw", "why", "sent"), [({"refuse": 1}, "refused", 1), ({"drop": 5}, "no_answer", 2)])
def test_an_unconfirmed_stop_is_reported(tmp_path, caplog, kw, why, sent):
    with caplog.at_level(logging.WARNING, logger="rc.obs_recorder"):
        fake, sc = _end_with(tmp_path, **kw)
    assert fake.types().count("StopRecord") == sent
    assert sc["status"] == "final"
    assert sc["diagnostics"]["stop_failed"] == why
    assert any("may still be recording" in r.getMessage() for r in caplog.records)


def test_a_clean_stop_reports_nothing(tmp_path, caplog):
    with caplog.at_level(logging.WARNING, logger="rc.obs_recorder"):
        _fake, sc = _end_with(tmp_path)
    assert sc["diagnostics"]["stop_failed"] is None
    assert caplog.records == []
