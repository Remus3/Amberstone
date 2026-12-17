# arch: lane 8 true-audit of the server-side arm-then-confirm gate | section=tests | frozen=no
"""True-audit of `dashboard/_arm_confirm.py` (s144 lane 8 cycle 571).

Five findings, each pinned by the sequence that shows it:

  S144-T-2280  A re-send of a confirm that is still IN FLIGHT was handed the
               key and dispatched into `_apply_idempotent`, where it waited on
               the first request's claim. When the first confirm then FAILED
               (a 503 or 400 abandons the claim), the waiter took the claim and
               ran the side effect a SECOND time under the one arm - the exact
               "one arm, two side effects" class the module docstring says it
               closed. The gate now waits on its OWN record and never
               dispatches a re-send: it replays a settled answer, refuses a
               released arm, or reports in-flight.
  S144-T-2281  `disarm()` compared the raw token while `resolve()` strips it,
               so a token pasted with a trailing newline could not be disarmed
               ("nothing was armed") yet still confirmed.
  S144-T-2282  The body pin on a spent arm was checked only when the re-send
               carried a pin, so a re-send with `pin=None` replayed an answer
               pinned to a different body.
  S144-T-2283  `arm()` took any window, action and target on a direct call: a
               NaN window armed a token that never expired and was never swept.
  S144-T-2284  Expiry and the consumed-retain window ran on the WALL clock: a
               backward step kept an arm live past its window, and a forward
               step dropped a retained answer so a transport re-send read as a
               forged token. Both now run on a monotonic clock; the advertised
               `expires_at` stays wall-clock for the client.
  S144-T-2285  settle() marked a record settled BEFORE copying its answer, so
               an answer that could not be copied left a settled record with a
               None answer. It now copies first and releases the arm on error.
"""
from __future__ import annotations

import json
import math
import sys
import threading
import time
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dashboard import _arm_confirm as armgate  # noqa: E402
from dashboard import _idempotency as idem  # noqa: E402
from dashboard import routes_loop_control as mod  # noqa: E402
from tests._timing_budget import fleet_test_guard  # noqa: E402

KEY_A = "aaaaaaaa-1111-2222-3333-444444444444"


class FakeHandler:
    def __init__(self):
        self.path = "/api/loop-control"
        self.sent = None

    def _send(self, status, body, ctype):
        self.sent = (status, body, ctype)


@pytest.fixture(autouse=True)
def clean_tables():
    idem.clear()
    armgate.clear()
    yield
    idem.clear()
    armgate.clear()


@pytest.fixture
def ctldir(tmp_path, monkeypatch):
    ctl = tmp_path / "control"
    ctl.mkdir()
    monkeypatch.setattr(mod, "CONTROL_DIR", ctl)
    return ctl


def _post(body):
    h = FakeHandler()
    mod._serve_loop_control(h, body)
    assert h.sent is not None
    status, raw, _ctype = h.sent
    return status, json.loads(raw.decode("utf-8"))


class BlockingFire:
    """Stand-in for `_fire_lane`: the first call blocks until released."""

    def __init__(self, first_status):
        self.calls = 0
        self.entered = threading.Event()
        self.release = threading.Event()
        self.first_status = first_status
        self._lock = threading.Lock()

    def __call__(self, body):
        with self._lock:
            self.calls += 1
            n = self.calls
        if n == 1:
            self.entered.set()
            assert self.release.wait(fleet_test_guard.budget(10.0))
            if self.first_status != 200:
                return self.first_status, {"ok": False, "action": "fire_lane",
                                           "error": "lane control unavailable"}
        return 200, {"ok": True, "action": "fire_lane", "lane": body.get("lane"),
                     "call": n}


def _arm_lane(lane="ds"):
    status, armed = _post({"action": "arm", "target_action": "fire_lane",
                           "lane": lane})
    assert status == 200, armed
    return armed["arm_token"]


def _confirm_body(token, lane="ds"):
    return {"action": "fire_lane", "lane": lane, "arm_token": token,
            "idempotency_key": KEY_A}


def _start(body, out):
    def run():
        out.append(_post(body))
    t = threading.Thread(target=run, name="s144t571-confirm", daemon=True)
    t.start()
    return t


# ============================================ S144-T-2280 in-flight re-send

def test_a_resend_waiting_on_a_failed_confirm_never_dispatches(ctldir,
                                                               monkeypatch):
    fake = BlockingFire(first_status=503)
    monkeypatch.setattr(mod, "_fire_lane", fake)
    monkeypatch.setattr(armgate, "INFLIGHT_WAIT_S", 6.0)
    token = _arm_lane()
    first, second = [], []
    t1 = _start(_confirm_body(token), first)
    assert fake.entered.wait(fleet_test_guard.budget(5.0))
    t2 = _start(_confirm_body(token), second)
    time.sleep(0.4)  # let the re-send reach its wait
    released_at = time.monotonic()
    fake.release.set()
    t1.join(fleet_test_guard.budget(10.0))
    t2.join(fleet_test_guard.budget(10.0))
    assert not t1.is_alive() and not t2.is_alive()
    # The waiter is WOKEN by the outcome, not left to sit out its 6 s bound,
    # so the widened budget stays capped below it.
    assert time.monotonic() - released_at < min(fleet_test_guard.budget(3.0), 5.5)
    assert first[0][0] == 503
    # ONE arm, ONE side effect: the failed confirm released the arm, so the
    # waiting re-send must be refused rather than run the act again.
    assert fake.calls == 1, "the re-send dispatched a second side effect"
    status, payload = second[0]
    assert payload["ok"] is False
    assert status == 409 and payload["refused"] == armgate.RELEASED


def test_a_resend_waiting_on_a_successful_confirm_replays_it(ctldir,
                                                             monkeypatch):
    fake = BlockingFire(first_status=200)
    monkeypatch.setattr(mod, "_fire_lane", fake)
    monkeypatch.setattr(armgate, "INFLIGHT_WAIT_S", 6.0)
    token = _arm_lane()
    first, second = [], []
    t1 = _start(_confirm_body(token), first)
    assert fake.entered.wait(fleet_test_guard.budget(5.0))
    t2 = _start(_confirm_body(token), second)
    time.sleep(0.4)
    released_at = time.monotonic()
    fake.release.set()
    t1.join(fleet_test_guard.budget(10.0))
    t2.join(fleet_test_guard.budget(10.0))
    assert time.monotonic() - released_at < min(fleet_test_guard.budget(3.0), 5.5)
    assert fake.calls == 1
    assert first[0][0] == 200 and first[0][1]["ok"] is True
    status, payload = second[0]
    assert status == 200 and payload["ok"] is True
    assert payload["replayed"] is True
    assert payload["call"] == 1


def test_a_resend_that_outwaits_the_bound_is_told_to_wait_not_dispatched(
        ctldir, monkeypatch):
    fake = BlockingFire(first_status=200)
    monkeypatch.setattr(mod, "_fire_lane", fake)
    monkeypatch.setattr(armgate, "INFLIGHT_WAIT_S", 0.2)
    token = _arm_lane()
    first = []
    t1 = _start(_confirm_body(token), first)
    assert fake.entered.wait(fleet_test_guard.budget(5.0))
    started = time.monotonic()
    status, payload = _post(_confirm_body(token))
    assert time.monotonic() - started < min(fleet_test_guard.budget(5.0), 9.0)
    # The idempotency layer's own in-flight shape: 200 + ok false + refused,
    # never an invitation to re-arm and fire again.
    assert status == 200
    assert payload["ok"] is False
    assert payload["in_flight"] is True
    assert payload["refused"] == "in_flight"
    assert payload.get("arm_required") is not True
    fake.release.set()
    t1.join(fleet_test_guard.budget(10.0))
    assert fake.calls == 1
    # The real answer, not the in-flight refusal, is what a later re-send gets.
    status, payload = _post(_confirm_body(token))
    assert status == 200 and payload["ok"] is True and payload["replayed"]
    assert fake.calls == 1


def test_resolve_reports_released_and_in_flight_directly(monkeypatch):
    monkeypatch.setattr(armgate, "INFLIGHT_WAIT_S", 0.05)
    rec = armgate.arm("interrupt", "interrupt")
    tok = rec["arm_token"]
    v = armgate.resolve("interrupt", "interrupt", tok, None, "p")
    assert v.ok and v.reason is None
    v2 = armgate.resolve("interrupt", "interrupt", tok, None, "p")
    assert (v2.ok, v2.reason) == (False, armgate.IN_FLIGHT)
    armgate.settle(tok, 503, None)
    v3 = armgate.resolve("interrupt", "interrupt", tok, None, "p")
    assert v3.ok is False
    assert v3.reason in (armgate.BAD_TOKEN, armgate.RELEASED)
    assert "in flight" in armgate.detail_for(armgate.IN_FLIGHT)
    assert "released" in armgate.detail_for(armgate.RELEASED)


def test_an_uncopyable_answer_releases_the_arm_instead_of_settling_none(
        monkeypatch):
    """S144-T-2285. settle() set `settled` BEFORE copying the answer, so an
    answer deepcopy could not copy left a settled record whose answer was
    None - and the route's replay then crashed on dict(None). Now the arm is
    RELEASED (not left settled, and not left pending forever)."""
    monkeypatch.setattr(armgate, "INFLIGHT_WAIT_S", 0.05)
    rec = armgate.arm("interrupt", "interrupt")
    tok = rec["arm_token"]
    assert armgate.resolve("interrupt", "interrupt", tok, None, "p").ok
    with pytest.raises(TypeError):
        armgate.settle(tok, 200, {"ok": True, "lock": threading.Lock()})
    v = armgate.resolve("interrupt", "interrupt", tok, None, "p")
    assert v.ok is False
    assert v.answer is None
    assert v.reason == armgate.BAD_TOKEN


# ================================================ S144-T-2281 disarm strip

@pytest.mark.parametrize("pad", [" {} ", "{}\n", "\t{}\r\n"])
def test_disarm_accepts_the_same_padded_token_resolve_accepts(pad):
    rec = armgate.arm("interrupt", "interrupt")
    tok = rec["arm_token"]
    assert armgate.disarm(pad.format(tok)) is True
    v = armgate.resolve("interrupt", "interrupt", tok, None, "p")
    assert (v.ok, v.reason) == (False, armgate.BAD_TOKEN)


def test_the_disarm_route_drops_a_newline_padded_token(ctldir):
    token = _arm_lane()
    status, payload = _post({"action": "disarm", "arm_token": token + "\n"})
    assert status == 200 and payload["disarmed"] is True
    status, payload = _post(_confirm_body(token))
    assert status == 409 and payload["refused"] == "bad_token"


@pytest.mark.parametrize("junk", ["", "   ", None, 7, ["x"]])
def test_disarm_of_junk_is_false(junk):
    armgate.arm("interrupt", "interrupt")
    assert armgate.disarm(junk) is False
    assert armgate.armed_count() == 1


# ================================================ S144-T-2282 pin bypass

def test_a_spent_arm_refuses_a_resend_that_drops_the_pin():
    rec = armgate.arm("interrupt", "interrupt")
    tok = rec["arm_token"]
    assert armgate.resolve("interrupt", "interrupt", tok, None, "pin-1").ok
    armgate.settle(tok, 200, {"ok": True, "killed": [1]})
    v = armgate.resolve("interrupt", "interrupt", tok, None, None)
    assert (v.ok, v.reason) == (False, armgate.CONSUMED)
    v = armgate.resolve("interrupt", "interrupt", tok, None, "pin-1")
    assert v.ok and v.answer == {"ok": True, "killed": [1]}


def test_an_unpinned_first_confirm_still_replays_an_unpinned_resend():
    rec = armgate.arm("interrupt", "interrupt")
    tok = rec["arm_token"]
    assert armgate.resolve("interrupt", "interrupt", tok).ok
    armgate.settle(tok, 200, {"ok": True})
    v = armgate.resolve("interrupt", "interrupt", tok)
    assert v.ok and v.answer == {"ok": True}
    v = armgate.resolve("interrupt", "interrupt", tok, None, "pin-x")
    assert (v.ok, v.reason) == (False, armgate.CONSUMED)


# ================================================ S144-T-2283 arm() inputs

@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"),
                                 0, 0.0, -1.0])
def test_arm_refuses_a_window_that_is_not_a_finite_positive_number(bad):
    with pytest.raises(ValueError, match="arm window must be finite"):
        armgate.arm("interrupt", "interrupt", bad)
    assert armgate.armed_count() == 0


@pytest.mark.parametrize("bad", [True, "60", [60]])
def test_arm_refuses_a_window_that_is_not_a_real_number(bad):
    with pytest.raises(TypeError):
        armgate.arm("interrupt", "interrupt", bad)
    assert armgate.armed_count() == 0


def test_arm_clamps_an_over_long_window_to_the_cap():
    before = time.time()
    rec = armgate.arm("interrupt", "interrupt", 1e300)
    assert math.isfinite(rec["expires_at"])
    assert rec["expires_at"] - before <= armgate.MAX_WINDOW_S + 1.0


@pytest.mark.parametrize("action", ["steer", "stop", "arm", "", None])
def test_arm_refuses_an_ungated_action(action):
    with pytest.raises(ValueError, match="only a gated action"):
        armgate.arm(action, "x")
    assert armgate.armed_count() == 0


def test_arm_refuses_a_target_past_the_cap():
    with pytest.raises(ValueError, match="target is too long"):
        armgate.arm("fire_lane", "x" * (armgate.MAX_TARGET + 1))
    assert armgate.armed_count() == 0
    assert armgate.arm("fire_lane", "x" * armgate.MAX_TARGET)["arm_token"]


def test_arm_returns_only_the_advertised_fields():
    rec = armgate.arm("interrupt", "interrupt", 5.0)
    assert set(rec) == {"action", "target", "expires_at", "arm_token",
                        "idempotency_key"}


# ================================================ S144-T-2284 the clock

class FakeTime:
    def __init__(self):
        self.wall = 1_800_000_000.0
        self.mono = 5_000.0

    def time(self):
        return self.wall

    def monotonic(self):
        return self.mono


def test_a_backward_wall_step_does_not_keep_an_arm_live(monkeypatch):
    clock = FakeTime()
    monkeypatch.setattr(armgate, "time", clock)
    rec = armgate.arm("interrupt", "interrupt", 5.0)
    assert rec["expires_at"] == clock.wall + 5.0
    clock.wall -= 3600.0  # NTP stepped the wall clock back an hour
    clock.mono += 6.0     # ...while 6 real seconds passed
    v = armgate.resolve("interrupt", "interrupt", rec["arm_token"], None, "p")
    assert (v.ok, v.reason) == (False, armgate.EXPIRED)


def test_a_forward_wall_step_does_not_expire_a_live_arm(monkeypatch):
    clock = FakeTime()
    monkeypatch.setattr(armgate, "time", clock)
    rec = armgate.arm("interrupt", "interrupt", 5.0)
    clock.wall += 3600.0
    clock.mono += 1.0
    v = armgate.resolve("interrupt", "interrupt", rec["arm_token"], None, "p")
    assert v.ok and v.reason is None


def test_a_forward_wall_step_does_not_drop_a_retained_answer(monkeypatch):
    clock = FakeTime()
    monkeypatch.setattr(armgate, "time", clock)
    rec = armgate.arm("interrupt", "interrupt", 5.0)
    tok = rec["arm_token"]
    assert armgate.resolve("interrupt", "interrupt", tok, None, "p").ok
    armgate.settle(tok, 200, {"ok": True})
    clock.wall += armgate.CONSUMED_RETAIN_S * 2
    clock.mono += 1.0
    v = armgate.resolve("interrupt", "interrupt", tok, None, "p")
    assert v.ok and v.answer == {"ok": True}


def test_the_retain_window_still_ends_on_the_monotonic_clock(monkeypatch):
    clock = FakeTime()
    monkeypatch.setattr(armgate, "time", clock)
    rec = armgate.arm("interrupt", "interrupt", 5.0)
    tok = rec["arm_token"]
    assert armgate.resolve("interrupt", "interrupt", tok, None, "p").ok
    armgate.settle(tok, 200, {"ok": True})
    clock.mono += armgate.CONSUMED_RETAIN_S + 1.0
    v = armgate.resolve("interrupt", "interrupt", tok, None, "p")
    assert (v.ok, v.reason) == (False, armgate.BAD_TOKEN)


def test_fake_time_namespace_is_the_only_clock_the_module_reads(monkeypatch):
    """Guard for the tests above: a module that imported `time()` by name
    would bypass the patched namespace and these tests would prove nothing."""
    clock = types.SimpleNamespace(time=lambda: 42.0, monotonic=lambda: 7.0)
    monkeypatch.setattr(armgate, "time", clock)
    rec = armgate.arm("interrupt", "interrupt", 5.0)
    assert rec["expires_at"] == 47.0
