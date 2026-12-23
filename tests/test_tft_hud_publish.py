"""TFT-HUD-01 / RM-2244: stage, level and gold reach /api/state as ``tft_hud``
without the coach file.

Measured 2026-12-13: a stage the screen reader had took 5.9 s (median) to reach
``/api/state``, because the only way there was the coach file, written after a
paid model answer. These tests pin the direct path: the reader's own thread
publishes, the dashboard joins the block to its cached bytes, the stream wakes
on it, and a value nobody re-reads is marked stale instead of staying current.
"""
from __future__ import annotations

import ast
import io
import json
import sys
import threading
import time
from pathlib import Path

import pytest

from dashboard import routes_state as rs
from tests import test_tft_standalone_client_log_s156 as client_log
from tests._timing_budget import fleet_test_guard
from tft import tft_ocr_reader, tft_standalone
from tft import tft_state_reader as tsr
from tft.hud import publish as hud_mod

ROOT = Path(__file__).resolve().parent.parent
TFT_STATE = {"mode_key": "tft", "coach": {"stage_round": "2-1", "level": 3, "gold": 5, "health": 96}}


class _Clock:
    """A fake ``time`` module: one clock drives both the wall and the age."""

    EPOCH = 1_797_800_000.0

    def __init__(self) -> None:
        self.mono = 1000.0

    def monotonic(self) -> float:
        return self.mono

    def time(self) -> float:
        return self.EPOCH + self.mono

    def sleep(self, seconds: float) -> None:
        self.mono += seconds


@pytest.fixture
def clock() -> _Clock:
    return _Clock()


@pytest.fixture
def hud(monkeypatch, clock):
    """A fresh publisher on the fake clock, in both modules that hold one."""
    pub = hud_mod.HudPublisher(clock.monotonic, clock.time)
    monkeypatch.setattr(tsr, "HUD", pub)
    monkeypatch.setattr(rs, "HUD", pub)
    return pub


@pytest.fixture
def cached_state(monkeypatch, clock):
    """/api/state served from a cache that never rebuilds: the coach file is frozen."""
    monkeypatch.setattr(rs, "_STATE_CACHE_PAYLOAD", json.dumps(TFT_STATE).encode())
    monkeypatch.setattr(rs, "_STATE_CACHE_TS", clock.mono)
    monkeypatch.setattr(rs, "time", clock)
    monkeypatch.setattr(rs, "_timed_build_state", lambda: pytest.fail("the cache is still fresh"))


class _Reply:
    """The handler seam ``_serve_state`` writes to."""

    sent = b""

    def _send(self, code, body, ctype):
        assert code == 200
        self.sent = body


def _get_state() -> dict:
    reply = _Reply()
    rs._serve_state(reply)
    return json.loads(reply.sent)


def _values(state: dict) -> dict:
    return {k: v["value"] for k, v in state["tft_hud"]["fields"].items()}


# -- the served block ----------------------------------------------------------


@pytest.mark.usefixtures("cached_state")
def test_a_get_inside_the_cache_ttl_carries_a_new_read(hud, clock):
    token = hud.open_session()
    assert "tft_hud" not in _get_state(), "nothing read yet"
    clock.mono += 0.4
    hud.publish(token, "ocr", {"stage": "3-2", "level": 6, "gold": 41},
                hud_mod.ReadInfo(clock.time() - 0.4, conf={"gold": 0.96789}))
    state = _get_state()
    assert _values(state) == {"stage": "3-2", "level": 6, "gold": 41}
    assert state["coach"] == TFT_STATE["coach"], "the coach copy is left as served"
    assert state["tft_hud"]["fields"]["gold"] == {
        "value": 41, "src": "ocr", "stale": False, "conf": 0.968,
        "captured_at": pytest.approx(clock.time() - 0.4, abs=0.01)}
    assert state["tft_hud"]["fresh"] is True
    hud.publish(token, "ocr", {"gold": 9})
    assert _values(_get_state())["gold"] == 9


@pytest.mark.usefixtures("cached_state")
def test_a_value_nobody_reads_again_goes_stale_and_the_game_end_removes_the_block(hud, clock, monkeypatch):
    monkeypatch.setattr(rs, "_STATE_CADENCE_S", 1e9)  # the coach file stays frozen throughout
    token = hud.open_session()
    hud.publish(token, "ocr", {"stage": "3-2", "gold": 41})
    clock.mono += hud_mod.HUD_STALE_S - 1
    hud.publish(token, "ocr", {"stage": "3-3"})
    clock.mono += 2
    block = _get_state()["tft_hud"]
    assert {k: v["stale"] for k, v in block["fields"].items()} == {"stage": False, "gold": True}
    assert block["fresh"] is True
    clock.mono += hud_mod.HUD_STALE_S
    block = _get_state()["tft_hud"]
    assert block["fresh"] is False
    assert all(v["stale"] for v in block["fields"].values())
    hud.close_session(token)
    assert "tft_hud" not in _get_state()


@pytest.mark.parametrize("payload", [
    b'{"mode_key": "aram", "coach": {"gold": 1200}}',
    b'{"mode_key": "sr", "last": {"mode_key": "tft"}}',
    b'{"mode_key": "client"}',
    b'{}',
    b'[]',
    b'not json',
])
def test_another_modes_payload_is_the_same_object(hud, payload):
    hud.publish(hud.open_session(), "ocr", {"gold": 41})
    assert rs._with_tft_hud(payload) is payload


@pytest.mark.parametrize(("field", "value"), [
    ("stage", "1-5"), ("stage", "8-1"), ("stage", "3-8"), ("stage", 32), ("stage", None),
    ("level", 0), ("level", 11), ("level", "6"), ("level", True), ("gold", -1), ("gold", 1000),
    ("gold", 4.0), ("hp", -9), ("hp", 101), ("hp", None), ("augments", ["x"]),
])
def test_a_value_no_game_can_show_is_not_served(hud, field, value):
    assert hud.publish(hud.open_session(), "ocr", {field: value}) is False
    assert hud.block() is None


@pytest.mark.usefixtures("cached_state")
def test_an_old_value_is_held_through_a_carousel_and_then_dropped(hud, clock, monkeypatch):
    """A carousel hides gold and level: 40 s at most on the s136 recordings."""
    monkeypatch.setattr(rs, "_STATE_CADENCE_S", 1e9)
    token = hud.open_session()
    hud.publish(token, "ocr", {"gold": 41})
    clock.mono += 40.0
    hud.publish(token, "ocr", {"stage": "3-4"})
    row = _get_state()["tft_hud"]["fields"]["gold"]
    assert (row["value"], row["stale"]) == (41, True), "held, and never served as current"
    clock.mono += hud_mod.HUD_HOLD_S - 40.0 + 0.1
    fields = _get_state()["tft_hud"]["fields"]
    assert (fields["gold"]["value"], fields["gold"]["stale"]) == (None, True)
    assert fields["stage"]["value"] == "3-4"
    hud.publish(token, "ocr", {"gold": 52})
    row = hud.block()["fields"]["gold"]
    assert (row["value"], row["stale"]) == (52, False)


def test_nothing_from_the_last_game_shows_in_the_next(hud, clock):
    first = hud.open_session()
    hud.publish(first, "ocr", {"gold": 50, "level": 9})
    clock.mono += 20.0
    hud.close_session(first)
    second = hud.open_session()
    assert hud.block() is None, "a held value goes with its game"
    late = clock.time() - 8.0
    assert hud.publish_event({"gold": 50}, captured_at=late) is False
    assert hud.publish(second, "ocr", {"gold": 50}, hud_mod.ReadInfo(late)) is False, "a frame the relay kept"
    assert hud.block() is None
    assert hud.publish(second, "ocr", {"gold": 0}) is True


def test_junk_stamps_and_sources_are_refused(hud, clock):
    token = hud.open_session()
    for src, stamp in (("ocr", float("nan")), ("ocr", clock.time() + 60), ("coach", clock.time())):
        assert hud.publish(token, src, {"gold": 4}, hud_mod.ReadInfo(stamp)) is False
    assert hud.block() is None


def test_an_older_read_never_replaces_a_newer_one(hud, clock):
    token = hud.open_session()
    hud.publish(token, "ocr", {"gold": 50})
    assert hud.publish(token, "ocr", {"gold": 10}, hud_mod.ReadInfo(clock.time() - 3)) is False
    assert hud.block()["fields"]["gold"]["value"] == 50


def test_a_finished_games_reader_cannot_write_into_the_next_game(hud):
    first = hud.open_session()
    hud.publish(first, "ocr", {"gold": 50})
    second = hud.open_session()
    assert hud.block() is None, "a new game starts with nothing known"
    assert hud.publish(first, "ocr", {"gold": 51}) is False
    hud.close_session(first)
    assert hud.publish(second, "ocr", {"gold": 4}) is True
    hud.close_session(second)
    assert hud.publish(second, "ocr", {"gold": 5}) is False
    assert hud.publish(None, "ocr", {"gold": 5}) is False


# -- the reader publishes ------------------------------------------------------


class _FakeOcr:
    """One scripted read, then the loop is told to stop."""

    available = True

    def __init__(self) -> None:
        self.captured_at, self.conf = None, {"stage_round": 0.9, "gold": 0.8}
        self.owner, self.data = None, {}

    def read(self) -> dict:
        self.owner._ocr_running = False
        return self.data


def _reader(monkeypatch, hud, clock, data, **attrs) -> tsr.TftStateReader:
    """A reader whose OCR loop has run exactly once, on this thread, over ``data``."""
    monkeypatch.setattr(tsr, "time", clock)
    rdr = tsr.TftStateReader()  # the suite's guard keeps the real OCR thread off
    for name, value in attrs.items():
        setattr(rdr, name, value)
    clock.mono += 0.5  # the frame is one of this game
    ocr = _FakeOcr()
    ocr.owner, ocr.data, ocr.captured_at = rdr, data, clock.time() - 0.5
    rdr._ocr, rdr._ocr_running = ocr, True
    rdr._ocr_loop()
    return rdr


@pytest.mark.usefixtures("cached_state")
def test_one_screen_read_shows_with_no_worker_tick_and_no_coach_write(hud, clock, monkeypatch):
    rdr = _reader(monkeypatch, hud, clock, {"stage_round": "3-2", "level": 6, "gold": 41, "hp": 77},
                  _poll_clock=(3, 900.0))
    clock.mono = rs._STATE_CACHE_TS  # still inside the cache TTL after the loop's sleep
    state = _get_state()
    assert _values(state) == {"stage": "3-2", "level": 6, "gold": 41, "hp": 77}
    fields = state["tft_hud"]["fields"]
    assert (fields["stage"]["conf"], fields["gold"]["conf"]) == (0.9, 0.8)
    assert state["coach"]["gold"] == 5
    rdr.shutdown()
    assert "tft_hud" not in _get_state()


def test_a_stage_the_poll_would_reject_is_not_published(hud, clock, monkeypatch):
    for poll, stage in (((3, 900.0), "6-2"), ((4, 900.0), "2-1"), (None, "4-2")):
        rdr = _reader(monkeypatch, hud, clock, {"stage_round": stage, "gold": 41},
                      _poll_clock=poll, _confirmed_stage=4, _confirmed_round=2)
        assert set(hud.block()["fields"]) == {"gold"}, stage
        rdr.shutdown()


def test_a_stage_read_before_the_first_poll_waits_for_the_clock(hud, clock, monkeypatch):
    """With no clock yet nothing can tell a misread; the next read is a second away."""
    rdr = _reader(monkeypatch, hud, clock, {"stage_round": "7-1", "gold": 0})
    assert set(hud.block()["fields"]) == {"gold"}
    rdr._parse({"gameData": {"gameTime": 40.0}}, gd={"gameTime": 40.0})
    rdr._publish_ocr({"stage_round": "7-1"})
    assert "stage" not in hud.block()["fields"], "gated by the clock the poll just set"
    rdr._publish_ocr({"stage_round": "1-2"})
    assert hud.block()["fields"]["stage"]["value"] == "1-2"
    rdr.shutdown()


def test_a_frame_the_relay_kept_serving_ages_from_its_capture(hud, clock, monkeypatch):
    """Tabbed out, the relay serves one frame for up to 90 s; each re-read is of that frame."""
    monkeypatch.setattr(tft_ocr_reader, "time", clock)
    monkeypatch.setattr(tft_ocr_reader, "_capture_full_frame", object)
    monkeypatch.setattr("modes.shared_vision.last_frame_ts", lambda: clock.EPOCH + 1000.0)
    ocr = tft_ocr_reader.TftOcrReader.__new__(tft_ocr_reader.TftOcrReader)
    ocr._available, ocr._last_read, ocr._cache = True, None, {}
    ocr._read_streak = tft_ocr_reader._Streak()
    ocr.read_frame_fields = lambda _img, _fields: {"gold": 41}
    token = hud.open_session()
    monkeypatch.setattr(tft_ocr_reader.TftOcrReader, "available", property(lambda _s: True))
    rdr = tsr.TftStateReader.__new__(tsr.TftStateReader)
    rdr._ocr, rdr._hud_token = ocr, token
    for wait, stale in ((0.0, False), (10.0, False), (10.0, True)):
        clock.mono += wait
        rdr._publish_ocr(ocr.read(force=True))
        row = hud.block()["fields"]["gold"]
        assert (row["stale"], row["captured_at"]) == (stale, clock.EPOCH + 1000.0)


def test_the_relay_client_reports_when_its_frame_was_captured(monkeypatch):
    from modes import shared_vision as sv

    body = {"b64": "aGk=", "ts": time.time() - 12.0}

    class _Resp(io.BytesIO):
        pass

    monkeypatch.setattr(sv, "open_local", lambda *_a, **_k: _Resp(json.dumps(body).encode()))
    assert sv._capture_screen() == "aGk="
    assert sv.last_frame_ts() == pytest.approx(body["ts"], abs=1.0)
    body["b64"] = ""
    assert sv._capture_screen() is None
    assert sv.last_frame_ts() == 0.0


# -- own HP from the per-round file --------------------------------------------


@pytest.fixture
def round_file(tmp_path, monkeypatch):
    """An idle League client, a live standalone match in TFT.log and its round file."""
    tft_standalone._reset_caches_for_tests()
    path = tmp_path / "TFTEoGStats.json"
    monkeypatch.setattr(tft_standalone, "eog_stats_path", lambda: path)
    monkeypatch.setattr(tft_standalone, "relay_lcu_snapshot", lambda: {"phase": "None"})
    monkeypatch.setattr(tft_standalone, "standalone_client_running", lambda *_a: True)
    (tmp_path / "TFT.log").write_bytes(
        (client_log.HEADER + "\n".join(client_log._match_lines()) + "\n").encode("ascii"))
    path.write_text(json.dumps(client_log._eog(local_hp=87)), encoding="utf-8")
    yield path
    tft_standalone._reset_caches_for_tests()


@pytest.mark.usefixtures("round_file")
def test_own_hp_comes_from_the_round_file_with_its_game_clock(hud, clock, monkeypatch):
    """Run B of s136: the coach copy still said health 96 when the file said 87."""
    monkeypatch.setattr(clock, "EPOCH", time.time() - clock.mono)
    rdr = tsr.TftStateReader()
    monkeypatch.setattr(rdr, "_fetch", tsr._standalone_raw)
    assert rdr.read()["health"] == 87
    row = json.loads(rs._with_tft_hud(json.dumps(TFT_STATE).encode()))["tft_hud"]["fields"]["hp"]
    assert (row["value"], row["src"], row["game_s"], row["stale"]) == (87, "eog", 650, False)
    clock.mono += hud_mod.HUD_STALE_S + 1
    assert hud.block()["fields"]["hp"]["stale"] is True, "the poll stopped confirming it"


def test_a_round_file_older_than_a_round_is_not_the_current_hp(hud, clock, monkeypatch):
    monkeypatch.setattr(tsr, "time", clock)
    rdr = tsr.TftStateReader()
    raw = {"rc_source": tft_standalone.SOURCE_TAG, "rc_standalone": {
        "eog": True, "eog_age_s": tsr._MISSED_GAP_S + 1, "as_of_game_s": 650, "local": {"health": 87}}}
    rdr._publish_round_file(raw)
    assert hud.block() is None
    raw["rc_standalone"]["eog_age_s"] = 34.0
    rdr._publish_round_file(raw)
    assert hud.block()["fields"]["hp"]["stale"] is False


def test_hp_seen_after_the_round_file_is_not_replaced_by_the_file(hud, clock):
    """The file holds HP from the start of the fight; the screen showed the loss since."""
    token = hud.open_session()
    old_file = hud_mod.ReadInfo(clock.time() - 30.0, holds_now=True)
    hud.publish(token, "eog", {"hp": 87}, old_file)
    hud.publish(token, "ocr", {"hp": 81}, hud_mod.ReadInfo(clock.time()))
    seen_at = clock.time()
    for wait, stale in ((5.0, False), (15.0, True), (hud_mod.HUD_HOLD_S, True), (300.0, True)):
        clock.mono += wait
        hud.publish(token, "eog", {"hp": 87}, old_file)
        row = hud.block()["fields"]["hp"]
        assert (row["value"], row["src"], row["stale"]) == (81, "ocr", stale), wait
        assert row["captured_at"] == pytest.approx(seen_at, abs=0.01), "its true age"
    hud.publish(token, "eog", {"hp": 74}, hud_mod.ReadInfo(clock.time() - 1.0, holds_now=True))
    row = hud.block()["fields"]["hp"]
    assert (row["value"], row["src"], row["stale"]) == (74, "eog", False), "the next round's file"
    assert hud.open_session() != token
    assert hud.block() is None, "a new game starts without an HP"


def test_an_eliminated_player_does_not_get_his_hp_back_from_the_file(hud, clock):
    token = hud.open_session()
    old_file = hud_mod.ReadInfo(clock.time() - 30.0, holds_now=True)
    hud.publish(token, "eog", {"hp": 9}, old_file)
    hud.publish(token, "ocr", {"hp": 0})
    for _ in range(12):
        clock.mono += 10.0
        hud.publish(token, "eog", {"hp": 9}, old_file)
        row = hud.block()["fields"]["hp"]
        assert (row["value"], row["src"]) == (0, "ocr")
    assert row["stale"] is True


def test_the_screens_hp_is_dropped_once_nobody_confirms_the_round(hud, clock):
    """The file still being the older one is what says that no new combat has begun."""
    token = hud.open_session()
    hud.publish(token, "eog", {"hp": 87}, hud_mod.ReadInfo(clock.time() - 30.0, holds_now=True))
    hud.publish(token, "ocr", {"hp": 81})
    clock.mono += hud_mod.HUD_HOLD_S + 1
    row = hud.block()["fields"]["hp"]
    assert (row["value"], row["src"], row["stale"]) == (None, "ocr", True)


def test_an_event_older_than_a_differing_screen_read_is_not_current(hud, clock):
    token = hud.open_session()
    hud.publish_event({"gold": 30, "level": 7}, captured_at=clock.time())
    clock.mono += hud_mod.HUD_STALE_S + 1
    hud.publish(token, "ocr", {"gold": 34, "level": 7})
    clock.mono += hud_mod.HUD_STALE_S + 1
    fields = hud.block()["fields"]
    assert (fields["gold"]["value"], fields["gold"]["stale"]) == (34, True)
    assert (fields["level"]["value"], fields["level"]["stale"]) == (7, False), "the screen agreed"


@pytest.mark.parametrize("src", ["ocr", "gep"])
def test_a_frame_from_before_the_game_opened_is_refused(hud, clock, src):
    token = hud.open_session()
    clock.mono += 3.0
    assert hud.publish(token, src, {"hp": 12}, hud_mod.ReadInfo(clock.time() - 3.2)) is False
    assert hud.block() is None
    assert hud.publish(token, src, {"hp": 100}, hud_mod.ReadInfo(clock.time() - 2.8)) is True


def test_a_round_file_newer_than_the_last_screen_read_is_served(hud, clock):
    token = hud.open_session()
    hud.publish(token, "ocr", {"hp": 87}, hud_mod.ReadInfo(clock.time()))
    clock.mono += hud_mod.HUD_STALE_S + 5
    hud.publish(token, "eog", {"hp": 81}, hud_mod.ReadInfo(clock.time() - 2.0, holds_now=True))
    assert _values({"tft_hud": hud.block()}) == {"hp": 81}


# -- which source is served ----------------------------------------------------


def test_the_event_feed_goes_ahead_of_the_screen_and_gives_way_when_quiet(hud, clock):
    token = hud.open_session()
    assert hud.publish_event({"gold": 30, "level": 7}, captured_at=clock.time()) is True
    hud.publish(token, "ocr", {"gold": 29})
    served = hud.block()["fields"]
    assert (served["gold"]["value"], served["gold"]["src"]) == (30, "gep")
    clock.mono += hud_mod.HUD_STALE_S + 1
    hud.publish(token, "ocr", {"gold": 34})
    served = hud.block()["fields"]
    assert (served["gold"]["value"], served["gold"]["src"]) == (34, "ocr")
    assert served["level"] == {"value": 7, "src": "gep", "stale": False,
                               "captured_at": served["level"]["captured_at"]}, "unchanged, and the feed is alive"
    clock.mono += hud_mod.FEED_ALIVE_S
    assert hud.block()["fields"]["level"]["stale"] is True


def test_an_event_with_no_game_open_is_dropped(hud, clock):
    assert hud.publish_event({"gold": 30}, captured_at=clock.time()) is False
    hud.open_session()
    assert hud.block() is None


# -- the stream ----------------------------------------------------------------


class _Stream:
    """A stream client: keeps each event, and leaves when told to."""

    connection = None

    def __init__(self, on_event=lambda _state: None) -> None:
        self.wfile, self.events, self.leave, self._on_event = self, [], False, on_event

    def send_response(self, code):
        assert code == 200

    def send_header(self, *_a):
        pass

    def end_headers(self):
        pass

    def flush(self):
        pass

    def write(self, data: bytes) -> None:
        if self.leave:
            raise ConnectionError
        if data.startswith(b"data: "):
            self.events.append(json.loads(data[6:]))
            self._on_event(self.events[-1])


def _replay_lag(monkeypatch, clock, hud, reads) -> list[float]:
    """Play (at, values) reads through one stream on the fake clock; return each
    read's publish-to-emit lag. The state is rebuilt every tick, as when live."""
    token, queue, lags, due = hud.open_session(), list(reads), [], {}

    def feed(until: float, *, wakes: bool) -> None:
        while queue and queue[0][0] <= until:
            clock.mono, values = max(clock.mono, queue[0][0]), queue.pop(0)[1]
            if hud.publish(token, "ocr", values):
                due[round(clock.time(), 3)] = clock.mono
                if wakes:
                    return
        clock.mono = max(clock.mono, until)

    def wait(_generation: int, timeout: float) -> int:
        feed(clock.mono + timeout, wakes=True)
        return hud.generation()

    def on_event(state: dict) -> None:
        stamp = state.get("tft_hud", {}).get("captured_at")
        if stamp in due:
            lags.append(clock.mono - due.pop(stamp))

    monkeypatch.setattr(clock, "sleep", lambda s: feed(clock.mono + s, wakes=False))
    monkeypatch.setattr(hud, "wait", wait)
    monkeypatch.setattr(rs, "time", clock)
    monkeypatch.setattr(rs, "_state_payload_cached", lambda: json.dumps(TFT_STATE).encode())
    monkeypatch.setattr(rs, "_SSE_MAX_DURATION_S", reads[-1][0] - clock.mono + 5)
    monkeypatch.setattr(rs, "_sse_count", 0)
    rs._serve_state_stream(_Stream(on_event))
    assert not queue
    assert not due, "every read reached the stream"
    return sorted(lags)


def _p95(lags: list[float]) -> float:
    return lags[min(len(lags) - 1, int(len(lags) * 0.95))]


def test_replayed_reads_reach_the_stream_inside_250_ms(hud, clock, monkeypatch):
    reads = [(1001.0 + 4.37 * i, {"stage": f"3-{i % 7 + 1}", "gold": i}) for i in range(40)]
    lags = _replay_lag(monkeypatch, clock, hud, reads)
    assert len(lags) == len(reads)
    assert lags[-1] <= 0.5, "the first read waits for one tick at most"
    assert _p95(lags) <= 0.25


@pytest.mark.parametrize("run", ["20261025-153652", "20261025-162857"])
def test_the_recorded_games_reads_reach_the_stream_inside_250_ms(hud, clock, monkeypatch, run):
    log = ROOT / "ops" / "runtime" / "tft_qa" / run / "ocr_reads.jsonl"
    if not log.is_file():
        pytest.skip(f"the run-local recording {run} is not on this machine")
    rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()][1:]
    start = rows[0]["ts"] - 1001.0
    reads = [(row["ts"] - start, {("stage" if k == "stage_round" else k): v for k, v in row["read"].items()
                                  if k != "hp"}) for row in rows if row["read"]]
    lags = _replay_lag(monkeypatch, clock, hud, reads)
    assert len(lags) > 600
    assert _p95(lags) <= 0.25


def test_two_streams_each_see_every_change_without_waiting_for_a_tick(monkeypatch):
    """Real threads, and a tick longer than the test: only the wake-up can deliver."""
    pub = hud_mod.HudPublisher()
    monkeypatch.setattr(rs, "HUD", pub)
    monkeypatch.setattr(rs, "_state_payload_cached", json.dumps(TFT_STATE).encode)
    monkeypatch.setattr(rs, "_SSE_TICK_S", 120.0)
    monkeypatch.setattr(rs, "_sse_count", 0)
    token = pub.open_session()
    pub.publish(token, "ocr", {"gold": 0})
    seen = threading.Semaphore(0)
    clients = [_Stream(lambda _state: seen.release()) for _ in range(2)]
    threads = [threading.Thread(target=rs._serve_state_stream, args=(c,), daemon=True) for c in clients]
    for thread in threads:
        thread.start()
    for gold in range(1, 7):
        for _ in clients:
            assert seen.acquire(timeout=fleet_test_guard.budget(20.0))
        if gold == 6:
            for client in clients:
                client.leave = True
        pub.publish(token, "ocr", {"gold": gold})
    for thread in threads:
        thread.join(fleet_test_guard.budget(20.0))
        assert not thread.is_alive()
    for client in clients:
        assert [e["tft_hud"]["fields"]["gold"]["value"] for e in client.events] == [0, 1, 2, 3, 4, 5]


# -- no model call on the path -------------------------------------------------


def test_the_publisher_imports_the_standard_library_only():
    for path in (Path(hud_mod.__file__), Path(hud_mod.__file__).with_name("__init__.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        names |= {n.module or "." for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        assert {n.split(".")[0] for n in names} <= sys.stdlib_module_names, path.name
