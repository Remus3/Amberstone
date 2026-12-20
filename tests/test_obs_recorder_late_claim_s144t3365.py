"""s144 lane 8 (true-audit): core/obs_recorder.py, a lost start settled after the game.

S144-T-3365 a start nobody confirmed stays an open question when the game ends.
S144-T-3366 a claim moves the recording start and keeps what the polls proved;
            a refused claim puts the start back.

Every payload is synthetic. The OBS peer is the in-process fake from
tests/test_obs_recorder.py; nothing connects to a real OBS.
"""
from __future__ import annotations

import json
import logging

import pytest

from core.vod_alignment import AlignmentTracker, Poll
from tests.test_obs_recorder import SESSION, ev, lc, sidecar
from tests.test_obs_recorder_late_stop_s144t3341 import MINE, RC_PATH, stops
from tests.test_obs_recorder_lost_start_s144t3348 import diag, lose_start, play, start, started


async def lost_and_down(rig, **kw):
    """OBS takes StartRecord, then cannot be reached any more."""
    lose_start(rig, **kw)
    hook = rig.lose["StartRecord"][0]

    def both():
        hook()
        rig.down = True
    rig.lose["StartRecord"] = [both]
    await start(rig)
    assert diag(rig.rec._sidecar_dir.parent)["lost_start"] == "unanswered"


def feed(rig, game_time, events=()):
    rig.rec.on_liveclient_snapshot(lc(rig.clock, game_time, events))


# -- S144-T-3365 -----------------------------------------------------------------

@pytest.mark.parametrize("status_path", [True, False])
def test_obs_back_after_the_game_is_claimed_and_stopped(tmp_path, caplog, status_path):
    async def scenario(rig):
        await lost_and_down(rig)
        await rig.ticks(30)
        await rig.end()
        sc = sidecar(tmp_path)
        assert (sc["status"], sc["owner"]) == ("final", "none")
        assert sc["diagnostics"]["lost_start"] == "unanswered"
        rig.down = False
        with caplog.at_level(logging.INFO, logger="rc.obs_recorder"):
            await rig.ticks(10)
        assert rig.rec._owed is None
        assert rig.rec._sess is None
    fake = play(tmp_path, scenario, status_path=status_path)
    assert stops(fake) == 1
    assert fake.recording is False
    sc = sidecar(tmp_path)
    assert (sc["status"], sc["owner"], sc["stop_reason"]) == ("final", "rc", "end_of_game")
    assert sc["obs_output_path"] == RC_PATH
    assert sc["ownership_token"] == (RC_PATH if status_path else None)
    assert sc["wall"]["record_start"] == 10_000.0
    assert sc["wall"]["record_stop"] > 10_031.0
    d = sc["diagnostics"]
    assert (d["lost_start"], d["late_stop"], d["refused"], d["stop_failed"]) == (
        "claimed", "stopped", None, None)


@pytest.mark.parametrize("duration_ms", [500_000, 3_000])
def test_the_operators_recording_after_the_game_is_left_alone(tmp_path, caplog, duration_ms):
    async def scenario(rig):
        await lost_and_down(rig)
        await rig.ticks(30)
        await rig.end()
        rig.sync = lambda: None
        rig.fake.path, rig.fake.duration_ms = MINE, duration_ms
        rig.down = False
        with caplog.at_level(logging.WARNING, logger="rc.obs_recorder"):
            await rig.ticks(10)
        assert rig.rec._owed is None
        asked = len(rig.fake.requests)
        await rig.ticks(70)
        assert len(rig.fake.requests) == asked
    fake = play(tmp_path, scenario, status_path=True)
    assert stops(fake) == 0
    assert fake.recording is True
    sc = sidecar(tmp_path)
    assert (sc["status"], sc["owner"], sc["obs_output_path"]) == ("final", "none", None)
    assert sc["diagnostics"]["lost_start"] == "unconfirmed"
    assert sc["diagnostics"]["late_stop"] is None
    assert any("not proven RC's" in r.getMessage() for r in caplog.records)


def test_obs_idle_after_the_game_settles_it(tmp_path):
    async def scenario(rig):
        await lost_and_down(rig, recording=False)
        await rig.ticks(30)
        await rig.end()
        rig.down = False
        await rig.ticks(10)
        assert rig.rec._owed is None
    assert stops(play(tmp_path, scenario)) == 0
    sc = sidecar(tmp_path)
    assert (sc["owner"], sc["obs_output_path"]) == ("none", None)
    assert (sc["diagnostics"]["lost_start"], sc["diagnostics"]["late_stop"]) == (
        "not_recording", None)


def test_a_game_over_within_seconds_is_still_followed_up(tmp_path):
    """OBS was still starting when the game ended."""
    async def scenario(rig):
        lose_start(rig, recording=False)
        await start(rig)
        await rig.end()
        assert diag(tmp_path)["lost_start"] == "unanswered"
        rig.fake.recording, rig.fake.path = True, RC_PATH
        await rig.ticks(6)
    fake = play(tmp_path, scenario)
    assert stops(fake) == 1
    assert sidecar(tmp_path)["obs_output_path"] == RC_PATH


def test_a_closed_obs_is_asked_ever_more_slowly(tmp_path):
    async def scenario(rig):
        await lost_and_down(rig)
        await rig.end()
        rig.attempts = 0
        await rig.ticks(600)
        assert 5 <= rig.attempts <= 14
    play(tmp_path, scenario)


def test_the_claim_survives_a_lost_stop_answer(tmp_path):
    async def scenario(rig):
        await lost_and_down(rig)
        await rig.end()
        rig.down = False

        def lost_again():
            rig.down = True
        rig.lose["StopRecord"] = [lost_again]
        await rig.ticks(6)
        d = diag(tmp_path)
        assert (d["lost_start"], d["late_stop"]) == ("claimed", None)
        assert d["stop_failed"] == "obs_unreachable"
        rig.down = False
        await rig.ticks(20)
    fake = play(tmp_path, scenario)
    assert fake.recording is False
    assert diag(tmp_path)["late_stop"] == "stopped"
    assert diag(tmp_path)["stop_failed"] is None


def next_game(rig):
    rig.rec.on_gameflow_session(
        {**SESSION, "gameData": {**SESSION["gameData"], "gameId": 7002}})
    feed(rig, 0.0)


def test_the_next_game_settles_the_question_first(tmp_path):
    async def scenario(rig):
        await lost_and_down(rig)
        await rig.ticks(30)
        await rig.end()
        rig.down = False
        next_game(rig)
        await rig.ticks(1)
        assert rig.rec.ownership() == (True, False)
    fake = play(tmp_path, scenario)
    assert fake.types().count("StartRecord") == 2
    assert stops(fake) == 1
    assert diag(tmp_path)["late_stop"] == "stopped"
    assert sidecar(tmp_path, "7002")["owner"] == "rc"


def test_an_idle_obs_seen_by_the_next_game_settles_the_question(tmp_path):
    """The retry found OBS down; the next game's own first request did not."""
    async def scenario(rig):
        await lost_and_down(rig, recording=False)
        await rig.ticks(30)
        await rig.end()
        factory, missed = rig.rec._factory, [1]

        async def back_after_one(cfg, on_event):
            if missed:
                missed.pop()
                return None
            rig.down = False
            return await factory(cfg, on_event)
        rig.rec._factory = back_after_one
        next_game(rig)
        await rig.ticks(1)
        assert rig.rec._owed is None
        assert rig.rec.ownership() == (True, False)
    play(tmp_path, scenario)
    sc = sidecar(tmp_path)
    assert (sc["owner"], sc["obs_output_path"]) == ("none", None)
    assert (sc["diagnostics"]["lost_start"], sc["diagnostics"]["late_stop"]) == (
        "not_recording", None)


def test_a_late_claim_places_the_bookmarks_and_keeps_the_reel(tmp_path):
    async def scenario(rig):
        await lost_and_down(rig, recording=False)
        rig.fake.recording = True  # the recording began 4 s after the request
        rig.sync = lambda: setattr(rig.fake, "duration_ms", (rig.clock.t - 10_006.0) * 1000)
        rig.clock.t += 20.0
        feed(rig, 12.0)
        rig.clock.t += 10.0
        feed(rig, 22.0, [ev(1, "FirstBlood", 20.0)])
        await rig.end()
        path = tmp_path / "recordings" / "7001.json"
        doc = json.loads(path.read_text(encoding="utf-8"))
        assert doc["bookmarks"][0]["video_time"] == 28.0
        path.write_text(json.dumps({**doc, "reel": ["kept"]}), encoding="utf-8")
        # The next game is already on the Live Client: its clock is not this one's.
        feed(rig, 900.0)
        rig.down = False
        await rig.ticks(6)
    play(tmp_path, scenario)
    sc = sidecar(tmp_path)
    assert sc["reel"] == ["kept"]
    assert sc["wall"]["record_start"] == 10_004.0
    assert sc["game_time_offset_s"] == 4.0
    assert sc["alignment"]["proven"] is True
    assert sc["bookmarks"][0]["video_time"] == 24.0
    assert sc["start_game_time_s"] is None


# -- S144-T-3366 -----------------------------------------------------------------

def test_a_refused_start_puts_the_recording_start_back(tmp_path):
    """The operator pressed record a moment before RC; OBS then refused RC."""
    async def scenario(rig):
        answer = rig.fake._answer

        async def operator_first(ws, d):
            if d["requestType"] == "StartRecord":
                rig.clock.t += 5.0
                rig.fake.recording, rig.fake.path = True, MINE
                rig.rec._on_obs_event(started(MINE))
            await answer(ws, d)
        rig.fake._answer = operator_first
        await start(rig)
        assert rig.rec.ownership() == (False, False)
        for gt in (1.0, 2.0):
            rig.clock.t += 1.0
            feed(rig, gt, [ev(1, "FirstBlood", 1.5)] if gt == 2.0 else ())
        await rig.end()
    play(tmp_path, scenario)
    sc = sidecar(tmp_path)
    assert sc["wall"]["record_start"] is None
    assert sc["game_time_offset_s"] == 5.0
    assert sc["bookmarks"][0]["video_time"] == 6.5


def test_a_claim_during_the_game_keeps_the_proven_offset(tmp_path):
    """Polls before the claim count: a pause before it is not forgotten."""
    async def scenario(rig):
        await lost_and_down(rig)
        rig.clock.t += 10.0
        feed(rig, 10.0, [ev(1, "FirstBlood", 9.0)])
        rig.clock.t += 60.0  # a pause: the video rolls, the game clock does not
        feed(rig, 10.0)
        rig.clock.t += 10.0
        feed(rig, 20.0)
        rig.down = False
        await rig.ticks(5)
        assert rig.rec.ownership() == (True, False)
        await rig.end()
    play(tmp_path, scenario)
    sc = sidecar(tmp_path)
    assert sc["bookmarks"][0]["video_time"] == 9.0
    assert [a["offset_s"] for a in sc["alignment"]["anchors"]] == [0.0, 60.0]


# -- AlignmentTracker.rebase ----------------------------------------------------

def test_rebase_moves_anchors_and_markers():
    tr = AlignmentTracker(record_start_wall=100.0)
    early = tr.mark(game_time=None, wall=108.0)
    tr.observe(Poll(wall=110.0, game_time=1.0))
    tr.observe(Poll(wall=111.0, game_time=2.0))
    assert (early["video_time"], tr.video_time_for(2.0)) == (8.0, 11.0)
    tr.rebase(104.0)
    assert tr.video_time_for(2.0) == 7.0
    res = tr.resolve()
    assert res["game_time_offset_s"] == 5.0
    assert res["markers"][0]["video_time"] == 4.0
    assert tr.observe(Poll(wall=112.0, game_time=3.0)) is False


@pytest.mark.parametrize("junk", [None, True, float("nan"), float("inf"), "x"])
def test_rebase_ignores_a_junk_start(junk):
    tr = AlignmentTracker(record_start_wall=100.0)
    tr.observe(Poll(wall=110.0, game_time=1.0))
    tr.observe(Poll(wall=111.0, game_time=2.0))
    tr.rebase(junk)
    assert tr.video_time_for(2.0) == 11.0


def test_rebase_gives_an_unusable_start_a_usable_one():
    tr = AlignmentTracker(record_start_wall=None)
    tr.rebase(100.0)
    tr.observe(Poll(wall=110.0, game_time=1.0))
    assert tr.observe(Poll(wall=111.0, game_time=2.0)) is True
    assert tr.video_time_for(2.0) == 11.0
