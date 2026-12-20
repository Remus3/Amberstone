"""s144 lane 8 (true-audit): core/obs_recorder.py, the stop RC still owes.

S144-T-3341 a recording RC could not stop is stopped later, once proven RC's.
S144-T-3346 nothing is sent on a new connection before ownership is proven.
S144-T-3347 a lost answer while re-proving ownership does not give it up.

Every payload is synthetic. The OBS peer is the in-process fake from
tests/test_obs_recorder.py; nothing connects to a real OBS.
"""
from __future__ import annotations

import json
import logging

import pytest

from core import obs_recorder as orc
from tests._asyncio_isolation import run_coro
from tests.test_obs_recorder import SESSION, Clock, FakeObs, _start_game, _with_fake, ev, lc, make, sidecar

RC_PATH = "/synthetic/vids/rc-1.mp4"
MINE = "/synthetic/vids/mine.mp4"


class Rig:
    """A recorder on a fake OBS that can be unreachable or lose one answer."""

    def __init__(self, port, tmp_path, fake, clock):
        self.fake, self.clock = fake, clock
        self.rec = make(port, tmp_path, clock)
        self.down = False
        self.attempts = 0
        self.lose: dict[str, list] = {}  # request type -> one hook per lost answer
        connect, answer = self.rec._factory, fake._answer

        async def factory(cfg, on_event):
            self.attempts += 1
            return None if self.down else await connect(cfg, on_event)

        async def lossy(ws, d):
            hooks = self.lose.get(d["requestType"])
            if not hooks:
                await answer(ws, d)
                return
            fake.requests.append((d["requestType"], {}))
            hooks.pop(0)()
            await ws.close()
        self.rec._factory = factory
        fake._answer = lossy

    async def cut(self):
        """OBS becomes unreachable."""
        self.down = True
        await self.fake.drop_all()

    async def ticks(self, n, dt=1.0):
        for _ in range(n):
            self.clock.t += dt
            self.sync()
            await self.rec.tick()

    def sync(self):
        """Keep RC's recording as long as the wall time since its start."""
        self.fake.duration_ms = (self.clock.t - 10_000.0) * 1000

    async def end(self):
        self.rec.on_gameflow_phase("EndOfGame")
        await self.ticks(1)
        assert self.rec._game is None


def play(tmp_path, scenario, **fake_kw):
    fake, clock = FakeObs(**{"status_path": True, **fake_kw}), Clock()

    async def body(port):
        rig = Rig(port, tmp_path, fake, clock)
        await _start_game(rig.rec, clock)
        assert rig.rec.ownership() == (True, False)
        await scenario(rig)
        await rig.rec.close()
    run_coro(_with_fake(fake, body))
    return fake


def stops(fake):
    return fake.types().count("StopRecord")


# -- S144-T-3341: the stop is still owed ----------------------------------------

@pytest.mark.parametrize("status_path", [True, False])
def test_a_game_ended_by_obs_failures_is_stopped_when_obs_is_back(tmp_path, caplog, status_path):
    async def scenario(rig):
        await rig.cut()
        with caplog.at_level(logging.WARNING, logger="rc.obs_recorder"):
            await rig.ticks(6)
        assert rig.rec._game is None
        first = sidecar(tmp_path)
        assert first["stop_reason"] == "obs_transport_failures"
        assert first["diagnostics"]["stop_failed"] == "obs_unreachable"
        assert first["diagnostics"]["late_stop"] is None
        assert first["obs_output_path"] is None
        rig.down = False
        await rig.ticks(70)
    fake = play(tmp_path, scenario, status_path=status_path)
    assert any("may still be recording" in r.getMessage() for r in caplog.records)
    assert fake.recording is False
    assert stops(fake) == 1
    sc = sidecar(tmp_path)
    assert sc["obs_output_path"] == RC_PATH
    assert sc["stop_reason"] == "obs_transport_failures"
    assert sc["diagnostics"]["late_stop"] == "stopped"
    assert sc["diagnostics"]["stop_failed"] is None
    assert sc["wall"]["record_stop"] > 10_006.0


def test_obs_unreachable_when_the_game_ends_keeps_the_stop(tmp_path):
    async def scenario(rig):
        await rig.cut()
        await rig.end()
        assert sidecar(tmp_path)["diagnostics"]["stop_failed"] == "obs_unreachable"
        assert sidecar(tmp_path)["diagnostics"]["ownership_lost"] is None
        rig.down = False
        await rig.ticks(10)
    fake = play(tmp_path, scenario)
    assert fake.recording is False
    assert sidecar(tmp_path)["obs_output_path"] == RC_PATH


def test_a_refused_stop_is_tried_again_later(tmp_path):
    async def scenario(rig):
        real, left = rig.fake._answer, [1]

        async def refuse_once(ws, d):
            if d["requestType"] == "StopRecord" and left:
                left.pop()
                rig.fake.requests.append(("StopRecord", {}))
                await rig.fake._reply(ws, d, ok=False)
                return
            await real(ws, d)
        rig.fake._answer = refuse_once
        await rig.end()
        assert sidecar(tmp_path)["diagnostics"]["stop_failed"] == "refused"
        await rig.ticks(10)
    fake = play(tmp_path, scenario)
    assert stops(fake) == 2
    assert fake.recording is False


def _taken(fake):
    """OBS took the stop; only its answer is lost."""
    def hook():
        fake.recording = False
    return hook


@pytest.mark.parametrize("status_path", [True, False])
def test_a_stop_whose_answer_was_lost_names_the_file(tmp_path, caplog, status_path):
    async def scenario(rig):
        rig.lose["StopRecord"] = [_taken(rig.fake)]
        with caplog.at_level(logging.WARNING, logger="rc.obs_recorder"):
            await rig.end()
    fake = play(tmp_path, scenario, status_path=status_path)
    assert stops(fake) == 1
    sc = sidecar(tmp_path)
    assert sc["obs_output_path"] == RC_PATH
    assert sc["diagnostics"]["ownership_lost"] is None
    assert sc["diagnostics"]["stop_failed"] is None
    assert caplog.records == []


def test_a_recording_found_ended_later_names_the_file(tmp_path):
    async def scenario(rig):
        await rig.cut()
        await rig.end()
        rig.fake.recording = False
        rig.down = False
        await rig.ticks(10)
    fake = play(tmp_path, scenario)
    assert stops(fake) == 0
    sc = sidecar(tmp_path)
    assert sc["obs_output_path"] == RC_PATH
    assert sc["diagnostics"]["late_stop"] == "already_ended"
    assert sc["wall"]["record_stop"] == 10_001.0  # when it really ended is unknown


def test_a_late_stop_never_stops_another_recording(tmp_path):
    async def scenario(rig):
        await rig.cut()
        await rig.end()
        rig.fake.path = MINE
        rig.down = False
        await rig.ticks(70)
    fake = play(tmp_path, scenario)
    assert stops(fake) == 0
    assert fake.recording is True
    sc = sidecar(tmp_path)
    assert sc["obs_output_path"] == RC_PATH
    assert sc["diagnostics"]["late_stop"] == "already_ended"


def test_a_late_stop_without_proof_is_given_up(tmp_path, caplog):
    """No path from OBS, and the duration is not RC's."""
    seen = []

    async def scenario(rig):
        await rig.cut()
        await rig.end()
        rig.sync = lambda: setattr(rig.fake, "duration_ms", 1_000_000)
        rig.down = False
        with caplog.at_level(logging.WARNING, logger="rc.obs_recorder"):
            await rig.ticks(10)
        seen.append(rig.attempts)
        await rig.ticks(70)
        seen.append(rig.attempts)
    fake = play(tmp_path, scenario, status_path=False)
    assert stops(fake) == 0
    assert fake.recording is True
    assert seen[0] == seen[1]
    sc = sidecar(tmp_path)
    assert sc["obs_output_path"] is None
    assert sc["diagnostics"]["late_stop"] == "unconfirmed"
    assert sc["diagnostics"]["stop_failed"] == "obs_unreachable"
    assert any("not proven" in r.getMessage() for r in caplog.records)


def test_the_owed_stop_is_retried_ever_more_slowly(tmp_path):
    async def scenario(rig):
        await rig.cut()
        await rig.end()
        rig.attempts = 0
        await rig.ticks(5)
        assert rig.attempts == 1
        await rig.ticks(10)
        assert rig.attempts == 2
        await rig.ticks(600)
        assert 10 <= rig.attempts <= 14
        rig.down = False
        await rig.ticks(60)
    assert play(tmp_path, scenario).recording is False


def test_no_connection_is_kept_open_between_games(tmp_path):
    async def scenario(rig):
        await rig.cut()
        await rig.end()
        rig.down = False
        await rig.ticks(10)
        assert rig.rec._sess is None
    play(tmp_path, scenario)


def _next_game(rig, gid=7002):
    rig.rec.on_gameflow_session({**SESSION, "gameData": {**SESSION["gameData"], "gameId": gid}})
    rig.rec.on_liveclient_snapshot(lc(rig.clock, 0.0))


def test_the_next_game_stops_the_old_recording_first(tmp_path):
    async def scenario(rig):
        await rig.cut()
        await rig.end()
        rig.down = False
        _next_game(rig)
        await rig.ticks(1)
        assert rig.rec.ownership() == (True, False)
        assert sidecar(tmp_path)["obs_output_path"] == RC_PATH
    fake = play(tmp_path, scenario)
    assert [t for t in fake.types() if t in ("StartRecord", "StopRecord")] == [
        "StartRecord", "StopRecord", "StartRecord"]
    assert sidecar(tmp_path, "7002")["owner"] == "rc"


def test_a_start_that_finds_obs_idle_settles_the_old_recording(tmp_path):
    async def scenario(rig):
        await rig.cut()
        await rig.end()
        rig.down = False
        rig.lose["StopRecord"] = [_taken(rig.fake)]
        _next_game(rig)
        await rig.ticks(1)
        assert rig.rec.ownership() == (True, False)
        assert rig.rec._owed is None
    play(tmp_path, scenario, status_path=False)
    sc = sidecar(tmp_path)
    assert sc["obs_output_path"] == RC_PATH
    assert sc["diagnostics"]["late_stop"] == "already_ended"


def test_the_stop_is_still_owed_while_an_unrecorded_game_runs(tmp_path):
    async def scenario(rig):
        await rig.cut()
        await rig.end()
        _next_game(rig)
        await rig.ticks(1)
        assert sidecar(tmp_path, "7002")["diagnostics"]["refused"] == "obs_unreachable"
        rig.down = False
        await rig.ticks(15)
        assert rig.rec._game is not None
    assert play(tmp_path, scenario).recording is False


def _late_with(tmp_path, change):
    """The sidecar after a late stop, when ``change`` touched it in between."""
    async def scenario(rig):
        await rig.cut()
        await rig.end()
        change(tmp_path / "recordings" / "7001.json")
        rig.down = False
        await rig.ticks(10)
    play(tmp_path, scenario)
    return sidecar(tmp_path)


def test_a_late_stop_keeps_what_others_wrote_to_the_sidecar(tmp_path):
    def change(path):
        doc = json.loads(path.read_text(encoding="utf-8"))
        doc.update(pinned=True, death_reel={"path": "reel.mp4"}, death_count=4)
        path.write_text(json.dumps(doc), encoding="utf-8")
    sc = _late_with(tmp_path, change)
    assert (sc["pinned"], sc["death_reel"], sc["death_count"]) == (True, {"path": "reel.mp4"}, 4)
    assert sc["obs_output_path"] == RC_PATH


@pytest.mark.parametrize("text", [None, "{", "[]"])
def test_a_late_stop_replaces_an_unusable_sidecar(tmp_path, text):
    sc = _late_with(tmp_path, lambda p: p.unlink() if text is None else p.write_text(text, encoding="utf-8"))
    assert (sc["match_id"], sc["status"], sc["obs_output_path"]) == ("7001", "final", RC_PATH)


# -- S144-T-3346: prove ownership before sending anything ------------------------

def _restart_by_operator(fake):
    def hook():
        fake.path = MINE
    return hook


def test_a_stop_is_not_sent_unproven_after_a_lost_chapter(tmp_path):
    """The socket dies on the chapter; the stop follows in the same tick."""
    async def scenario(rig):
        rig.lose["CreateRecordChapter"] = [_restart_by_operator(rig.fake)]
        rig.rec.on_liveclient_snapshot(lc(rig.clock, 50.0, [ev(1, "DragonKill", 49.0)]))
        await rig.end()
    fake = play(tmp_path, scenario)
    assert stops(fake) == 0
    assert fake.recording is True
    sc = sidecar(tmp_path)
    assert sc["diagnostics"]["ownership_lost"] == "unconfirmed_after_reconnect"
    assert sc["obs_output_path"] == RC_PATH  # RC's own file, which has ended


def test_a_recording_stopped_before_rc_asked_is_lost_not_stopped(tmp_path):
    async def scenario(rig):
        rig.lose["CreateRecordChapter"] = [_taken(rig.fake)]
        rig.rec.on_liveclient_snapshot(lc(rig.clock, 50.0, [ev(1, "DragonKill", 49.0)]))
        await rig.end()
    assert stops(play(tmp_path, scenario)) == 0
    sc = sidecar(tmp_path)
    assert sc["diagnostics"]["ownership_lost"] == "unconfirmed_after_reconnect"
    assert sc["obs_output_path"] == RC_PATH


def test_a_chapter_is_not_sent_unproven_after_a_lost_chapter(tmp_path):
    async def scenario(rig):
        rig.lose["CreateRecordChapter"] = [_restart_by_operator(rig.fake)]
        rig.rec.on_liveclient_snapshot(lc(rig.clock, 50.0, [
            ev(1, "DragonKill", 48.0), ev(2, "BaronKill", 49.0)]))
        await rig.ticks(1)
        assert rig.rec.ownership() == (False, False)
    assert play(tmp_path, scenario).types().count("CreateRecordChapter") == 1


def test_a_chapter_waits_until_ownership_is_proven(tmp_path):
    async def scenario(rig):
        rig.lose["CreateRecordChapter"] = [rig.sync]
        rig.rec.on_liveclient_snapshot(lc(rig.clock, 50.0, [
            ev(1, "DragonKill", 48.0), ev(2, "BaronKill", 49.0)]))
        await rig.ticks(1)
        assert rig.rec._game.diag["chapters_created"] == 1
    play(tmp_path, scenario)


def test_an_open_question_is_settled_before_acting(tmp_path):
    async def scenario(rig):
        rig.rec._game.reverify = True
        assert rig.rec._sess is not None
        assert await rig.rec._may_control(rig.rec._game) is True
    play(tmp_path, scenario)


# -- S144-T-3347: no answer is not proof of loss ---------------------------------

def test_a_lost_answer_while_reproving_keeps_the_claim(tmp_path):
    async def scenario(rig):
        await rig.fake.drop_all()
        await rig.ticks(1)  # notices the dead socket, or reconnects
        rig.rec._game.reverify = True
        rig.lose["GetRecordStatus"] = [lambda: None, lambda: None]
        await rig.ticks(1)
        assert rig.rec.ownership() == (True, False)
        assert rig.rec._game.diag["ownership_lost"] is None
        await rig.ticks(2)
        assert rig.rec._game.reverify is False
        await rig.end()
    fake = play(tmp_path, scenario)
    assert fake.recording is False
    assert sidecar(tmp_path)["obs_output_path"] == RC_PATH


@pytest.mark.parametrize(("reply", "verdict"), [
    (None, None),
    ({"requestStatus": {"result": False}}, None),
    ({"outputActive": True, "outputPath": "a.mp4"}, "ours"),
    ({"outputActive": True, "outputPath": "b.mp4", "outputDuration": 60_000}, "replaced"),
    ({"outputActive": True, "outputDuration": 60_000}, "ours"),
    ({"outputActive": True, "outputPath": "", "outputDuration": 70_000}, "ours"),
    ({"outputActive": True, "outputDuration": 70_001}, "unproven"),
    ({"outputActive": True, "outputDuration": 49_999}, "unproven"),
    ({"outputActive": False, "outputPath": "a.mp4"}, "ended"),
    ({"outputActive": "yes", "outputPath": "a.mp4"}, "unproven"),
    ({"outputDuration": 60_000}, "unproven"),
    ({}, "unproven"),
])
def test_what_a_status_answer_proves(tmp_path, reply, verdict):
    rec = orc.ObsRecorder({"record": {"enabled": True}}, sidecar_dir=tmp_path, clock=lambda: 1060.0)
    g = orc._Game("7001", 420, "CLASSIC", "sr", 1000.0)
    g.owned, g.token, g.record_start_wall = True, "a.mp4", 1000.0

    async def req(_rtype, _data=None):
        if reply is None or "requestStatus" in reply:
            return reply
        return {"requestStatus": {"result": True}, "responseData": reply}
    rec._req = req
    assert run_coro(rec._probe_ownership(g)) == verdict
    g.token = None
    assert run_coro(rec._probe_ownership(g)) != "ours"
