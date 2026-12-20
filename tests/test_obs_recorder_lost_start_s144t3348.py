"""s144 lane 8 (true-audit): core/obs_recorder.py, a start RC cannot confirm.

S144-T-3348 a start whose answer or STARTED event was lost is checked, not dropped.
S144-T-3363 a STARTED event long after RC's StartRecord is not RC's recording.
S144-T-3364 a STARTED event read before OBS refuses RC's start is not RC's.

Every payload is synthetic. The OBS peer is the in-process fake from
tests/test_obs_recorder.py; nothing connects to a real OBS.
"""
from __future__ import annotations

import logging

import pytest

from core import obs_recorder as orc
from tests._asyncio_isolation import run_coro
from tests.test_obs_recorder import Clock, FakeObs, _start_game, _with_fake, lc, sidecar
from tests.test_obs_recorder_late_stop_s144t3341 import MINE, RC_PATH, Rig, stops


def play(tmp_path, scenario, *, status_path=False, recording=False):
    """Run ``scenario`` on a rig that has not started a game yet."""
    fake, clock = FakeObs(status_path=status_path, recording=recording), Clock()

    async def body(port):
        rig = Rig(port, tmp_path, fake, clock)
        # The fake adds 2 s per status answer; take them off again.
        rig.sync = lambda: setattr(fake, "duration_ms", (clock.t - 10_002.0) * 1000)
        await scenario(rig)
        await rig.rec.close()
    run_coro(_with_fake(fake, body))
    return fake


def lose_start(rig, *, recording=True, path=RC_PATH, duration_ms=-2000):
    """OBS gets StartRecord, then the socket closes without an answer."""
    def hook():
        rig.fake.recording, rig.fake.path = recording, path
        rig.fake.duration_ms = duration_ms  # the fake adds 2 s per status
    rig.lose["StartRecord"] = [hook]


async def start(rig):
    await _start_game(rig.rec, rig.clock)


def diag(tmp_path):
    return sidecar(tmp_path)["diagnostics"]


# -- S144-T-3348 -----------------------------------------------------------------

@pytest.mark.parametrize("status_path", [True, False])
def test_a_lost_start_answer_is_claimed_and_stopped(tmp_path, caplog, status_path):
    async def scenario(rig):
        lose_start(rig)
        with caplog.at_level(logging.WARNING, logger="rc.obs_recorder"):
            await start(rig)
        assert rig.rec.ownership() == (True, False)
        first = sidecar(tmp_path)
        assert (first["owner"], first["diagnostics"]["refused"]) == ("rc", None)
        assert first["diagnostics"]["lost_start"] == "claimed"
        assert first["wall"]["record_start"] == 10_000.0
        await rig.ticks(3)
        assert rig.rec.ownership() == (True, False)
        await rig.end()
    fake = play(tmp_path, scenario, status_path=status_path)
    assert any("may be recording" in r.getMessage() for r in caplog.records)
    assert stops(fake) == 1
    assert fake.recording is False
    assert fake.types().count("StartRecord") == 1
    assert sidecar(tmp_path)["obs_output_path"] == RC_PATH


def test_a_connection_lost_before_the_started_event_is_claimed(tmp_path):
    async def scenario(rig):
        answer = rig.fake._answer

        async def ack_then_close(ws, d):
            if d["requestType"] != "StartRecord":
                await answer(ws, d)
                return
            rig.fake.recording, rig.fake.path, rig.fake.duration_ms = True, RC_PATH, -2000
            await rig.fake._reply(ws, d)
            await ws.close()
        rig.fake._answer = ack_then_close
        await start(rig)
        assert rig.rec.ownership() == (True, False)
        await rig.end()
    fake = play(tmp_path, scenario)
    assert fake.recording is False
    assert diag(tmp_path)["lost_start"] == "claimed"


def test_a_connection_lost_long_after_the_answer_is_checked(tmp_path):
    """No STARTED event came in time; the socket dies on a later tick."""
    async def scenario(rig):
        rig.fake.emit_started = False
        await start(rig)
        assert rig.rec.ownership() == (False, False)
        await rig.fake.drop_all()
        await rig.ticks(2)
        assert rig.rec.ownership() == (True, False)
        await rig.end()
    assert play(tmp_path, scenario).recording is False


def test_obs_back_after_the_start_is_asked_again(tmp_path):
    async def scenario(rig):
        lose_start(rig)
        hook = rig.lose["StartRecord"][0]

        def lost_and_down():
            hook()
            rig.down = True
        rig.lose["StartRecord"] = [lost_and_down]
        await start(rig)
        assert diag(tmp_path)["lost_start"] == "unanswered"
        assert diag(tmp_path)["refused"] == "start_no_ack"
        rig.attempts = 0
        await rig.ticks(4)
        assert rig.attempts == 0
        rig.down = False
        await rig.ticks(1)
        assert rig.rec.ownership() == (True, False)
        assert diag(tmp_path)["lost_start"] == "claimed"
        await rig.end()
    assert play(tmp_path, scenario).recording is False


def test_a_game_that_ends_first_still_asks_once(tmp_path):
    async def scenario(rig):
        lose_start(rig)
        hook = rig.lose["StartRecord"][0]

        def lost_and_down():
            hook()
            rig.down = True
        rig.lose["StartRecord"] = [lost_and_down]
        await start(rig)
        rig.down = False
        await rig.end()
    fake = play(tmp_path, scenario)
    assert stops(fake) == 1
    assert sidecar(tmp_path)["obs_output_path"] == RC_PATH


@pytest.mark.parametrize("duration_ms", [98_000, 1_000])
def test_a_longer_recording_is_not_claimed(tmp_path, caplog, duration_ms):
    """Running before RC asked: it cannot be RC's."""
    async def scenario(rig):
        lose_start(rig, path=MINE, duration_ms=duration_ms)
        with caplog.at_level(logging.WARNING, logger="rc.obs_recorder"):
            await start(rig)
        assert rig.rec.ownership() == (False, False)
        await rig.ticks(20)
        await rig.end()
    fake = play(tmp_path, scenario)
    assert stops(fake) == 0
    assert fake.recording is True
    assert diag(tmp_path)["lost_start"] == "unconfirmed"
    assert any("not proven RC's" in r.getMessage() for r in caplog.records)


def test_a_recording_begun_long_after_is_not_claimed(tmp_path):
    async def scenario(rig):
        lose_start(rig, recording=False)
        await start(rig)
        rig.sync = lambda: None
        rig.fake.recording, rig.fake.path, rig.fake.duration_ms = True, MINE, -2000
        rig.clock.t += 7.0
        await rig.ticks(5)  # asked at 12 s, the recording is 0 s long
        assert rig.rec.ownership() == (False, False)
        await rig.end()
    fake = play(tmp_path, scenario)
    assert stops(fake) == 0
    assert diag(tmp_path)["lost_start"] == "unconfirmed"


def test_obs_still_starting_is_asked_again(tmp_path):
    async def scenario(rig):
        lose_start(rig, recording=False)
        await start(rig)
        assert diag(tmp_path)["lost_start"] == "unanswered"
        rig.fake.recording, rig.fake.path = True, RC_PATH
        await rig.ticks(5)
        assert rig.rec.ownership() == (True, False)
    play(tmp_path, scenario)


def test_obs_that_never_started_is_settled(tmp_path):
    async def scenario(rig):
        lose_start(rig, recording=False)
        await start(rig)
        await rig.ticks(15)
        assert diag(tmp_path)["lost_start"] == "not_recording"
        asked = len(rig.fake.requests)
        await rig.ticks(70)
        assert len(rig.fake.requests) == asked
    fake = play(tmp_path, scenario)
    assert stops(fake) == 0
    assert diag(tmp_path)["refused"] == "start_no_ack"


def test_obs_not_known_idle_before_is_not_claimed(tmp_path):
    async def scenario(rig):
        lose_start(rig)
        answer, first = rig.fake._answer, [1]

        async def vague(ws, d):
            if d["requestType"] == "GetRecordStatus" and first:
                first.pop()
                await rig.fake._reply(ws, d, data={})
                return
            await answer(ws, d)
        rig.fake._answer = vague
        await start(rig)
        assert rig.rec.ownership() == (False, False)
    play(tmp_path, scenario)
    assert diag(tmp_path)["lost_start"] == "unconfirmed"


def test_a_claimed_recording_is_lost_when_the_operator_restarts(tmp_path):
    """Claimed without a path: the duration still guards every reconnect."""
    async def scenario(rig):
        lose_start(rig)
        await start(rig)
        await rig.ticks(60)
        await rig.fake.drop_all()
        rig.fake.path, rig.fake.duration_ms = MINE, 0
        rig.sync = lambda: None
        await rig.ticks(3)
        assert rig.rec.ownership() == (False, False)
        await rig.end()
    assert stops(play(tmp_path, scenario)) == 0


@pytest.mark.parametrize("path_later", [False, True])
def test_a_claim_without_a_path_survives_a_reconnect(tmp_path, path_later):
    async def scenario(rig):
        lose_start(rig)
        await start(rig)
        assert rig.rec._game.token is None
        await rig.ticks(30)
        rig.fake.status_path = path_later
        await rig.fake.drop_all()
        await rig.ticks(3)
        assert rig.rec.ownership() == (True, False)
        assert rig.rec._game.reverify is False
        await rig.end()
    fake = play(tmp_path, scenario)
    assert stops(fake) == 1
    assert fake.recording is False


def test_a_late_started_event_names_the_claimed_recording(tmp_path):
    async def scenario(rig):
        lose_start(rig)
        await start(rig)
        game = rig.rec._game
        rig.rec._on_obs_event(started(RC_PATH))
        assert (rig.rec.ownership()[0], game.token) == (True, RC_PATH)
        rig.rec._on_obs_event(started(MINE))
        assert rig.rec.ownership()[0] is False
    play(tmp_path, scenario)


def test_a_started_event_after_a_reconnect_is_not_adopted(tmp_path):
    async def scenario(rig):
        lose_start(rig)
        await start(rig)
        rig.rec._game.reverify = True
        rig.rec._on_obs_event(started(MINE))
        assert rig.rec.ownership()[0] is False
    play(tmp_path, scenario)


def started(path):
    return {"eventType": "RecordStateChanged",
            "eventData": {"outputState": orc.STARTED, "outputPath": path}}


def test_a_started_event_read_before_the_socket_closed_is_enough(tmp_path):
    async def scenario(rig):
        answer = rig.fake._answer

        async def event_then_close(ws, d):
            if d["requestType"] != "StartRecord":
                await answer(ws, d)
                return
            rig.fake.recording, rig.fake.path = True, RC_PATH
            await rig.fake._event(ws, orc.STARTED, RC_PATH)
            await ws.close()
        rig.fake._answer = event_then_close
        await start(rig)
        assert rig.rec.ownership() == (True, False)
    play(tmp_path, scenario, status_path=True)
    assert diag(tmp_path)["refused"] is None
    assert diag(tmp_path)["lost_start"] is None


def test_the_claim_places_game_time(tmp_path):
    async def scenario(rig):
        lose_start(rig, recording=False)
        await start(rig)
        rig.fake.recording = True
        rig.clock.t += 4.0
        rig.rec.on_liveclient_snapshot(lc(rig.clock, 30.0))
        rig.sync = lambda: setattr(rig.fake, "duration_ms", 1000)
        rig.rec._game.doubt.wait = 1
        await rig.ticks(1)  # 5 s after the start, 3 s of video
        assert rig.rec._game.record_start_wall == 10_002.0
        assert rig.rec._game.start_game_time == 27.0
    play(tmp_path, scenario)


# -- S144-T-3363 / S144-T-3364: whose STARTED event is it ------------------------

@pytest.mark.parametrize(("after", "owned"), [(10.0, True), (10.1, False)])
def test_a_late_started_event_is_rcs_only_for_a_while(tmp_path, after, owned):
    async def scenario(rig):
        rig.fake.emit_started = False
        await start(rig)
        rig.clock.t = 10_000.0 + after
        rig.rec._on_obs_event(started(MINE))
        assert rig.rec.ownership()[0] is owned
        rig.clock.t = 10_000.0
        rig.rec._on_obs_event(started(MINE))
        assert rig.rec.ownership()[0] is owned
    play(tmp_path, scenario)


def test_a_started_event_before_a_refusal_is_not_rcs(tmp_path):
    """The operator pressed record while RC was still probing."""
    async def scenario(rig):
        answer = rig.fake._answer

        async def operator_first(ws, d):
            if d["requestType"] == "StartRecord":
                rig.fake.recording, rig.fake.path = True, MINE
                await rig.fake._event(ws, orc.STARTED, MINE)
            await answer(ws, d)
        rig.fake._answer = operator_first
        await start(rig)
        assert rig.rec.ownership() == (False, False)
        assert rig.rec._game.owned is False
        await rig.end()
    fake = play(tmp_path, scenario)
    assert stops(fake) == 0
    assert fake.recording is True
    sc = sidecar(tmp_path)
    assert (sc["owner"], sc["diagnostics"]["refused"]) == ("none", "start_failed")
    assert (sc["ownership_token"], sc["wall"]["record_start"]) == (None, None)
