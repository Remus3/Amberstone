"""s144 true-audit cycle 559: dashboard/routes_diag.py (S144-T-2208..2211).

Four measured defects in the decisions / diagnostics / OCR routes:

* S144-T-2208 - POST /api/decisions/<id> compared the RAW path segment to
  the pending id. Every id core/decision_detector.py mints carries ":"
  ("objective_contest:Dragon:300"), and a client that percent-encodes the
  path segment (encodeURIComponent, the standard move) sent "%3A", so the
  click answered 404 "id not pending" for a decision that was pending.
* S144-T-2209 - every GET body was json.dumps'd with allow_nan=True, so a
  NaN / Infinity in a file the route serves (json.loads accepts the bare
  tokens, and core/polled_json.atomic_write_json writes them) went onto the
  wire as a bare NaN token. A browser JSON.parse rejects it, so the whole
  panel's poll failed, not just the one field.
* S144-T-2210 - /api/ocr rebound the process-wide _DROP_FIELDS global for the
  length of the OCR call and restored a SAVED copy afterwards. Two concurrent
  calls (the dashboard server is a ThreadingHTTPServer) interleave: the
  second saves the first's drop set and restores it after the first has
  already restored the original, so nine fields stay disabled for every
  later read_fast_fields caller.
* S144-T-2211 - a pending decision's "options" was trusted to be a list of
  strings. A string "safe" became set("safe") so choice "s" was journalled;
  an unhashable option raised TypeError into a 500; respond_active indexed a
  string option list and journalled one character, or journalled a non-str
  option as the player's choice.
"""
from __future__ import annotations

import json
import sys
import threading
import time
import urllib.request
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import dashboard.routes_diag as rd  # noqa: E402
from tests._module_view import this_thread_only  # noqa: E402
from tests._timing_budget import fleet_test_guard  # noqa: E402


def _no_constants(token):
    raise ValueError(f"non-strict JSON token on the wire: {token}")


class _H:
    def __init__(self, path="/"):
        self.path = path
        self.sent = None

    def _send(self, status, payload, ctype):
        self.sent = (status, payload, ctype)

    @property
    def status(self):
        assert self.sent is not None, "_send was never called"
        return self.sent[0]

    def strict_body(self):
        assert self.sent is not None, "_send was never called"
        return json.loads(self.sent[1].decode("utf-8"),
                          parse_constant=_no_constants)


def _store(pending, entry=None):
    cls = mock.MagicMock()
    cls.return_value.list_pending.return_value = pending
    cls.return_value.record_choice.return_value = entry
    return cls


# -- S144-T-2208: the decision id is percent-decoded --------------------------

ID = "objective_contest:Dragon:300"


@pytest.mark.parametrize("path", [
    "/api/decisions/objective_contest%3ADragon%3A300",
    "/api/decisions/objective_contest%3aDragon%3a300",
    "/api/decisions/objective_contest:Dragon:300",
    "/api/decisions/objective_contest%3ADragon%3A300?x=1",
])
def test_encoded_and_raw_ids_both_resolve(path):
    cls = _store([{"id": ID, "options": ["contest", "give"]}],
                 {"id": ID, "choice": "contest"})
    h = _H(path)
    with mock.patch("core.decision_detector.DecisionStore", cls):
        rd._serve_decision_choice_post(h, {"choice": "contest"})
    assert h.status == 200, h.sent
    assert cls.return_value.record_choice.call_args[0][0] == ID


def test_undecodable_id_is_a_400_and_records_nothing():
    cls = _store([{"id": ID, "options": ["contest"]}])
    h = _H("/api/decisions/%FF%FE")
    with mock.patch("core.decision_detector.DecisionStore", cls):
        rd._serve_decision_choice_post(h, {"choice": "contest"})
    assert h.status == 400, h.sent
    cls.return_value.record_choice.assert_not_called()


def test_plus_is_not_read_as_a_space():
    """unquote, not unquote_plus: '+' in a path segment is a literal '+'."""
    cls = _store([{"id": "a+b", "options": ["x"]}], {"id": "a+b", "choice": "x"})
    h = _H("/api/decisions/a+b")
    with mock.patch("core.decision_detector.DecisionStore", cls):
        rd._serve_decision_choice_post(h, {"choice": "x"})
    assert h.status == 200, h.sent


# -- S144-T-2209: every GET body is strict JSON --------------------------------

def test_vision_state_nan_is_served_as_null():
    h = _H("/api/vision-state")
    with mock.patch.object(rd, "read_json", return_value={
            "enemies": [{"x": float("nan"), "age": float("inf")}], "ok": 1}):
        rd._serve_vision_state(h)
    assert h.status == 200
    assert h.strict_body() == {"enemies": [{"x": None, "age": None}], "ok": 1}


def test_pending_decisions_nan_is_served_as_null():
    cls = _store([{"id": "a", "options": ["x"], "t": float("-inf")}])
    h = _H("/api/decisions")
    with mock.patch("core.decision_detector.DecisionStore", cls), \
            mock.patch("core.decision_detector.read_heartbeat",
                       return_value={"alive": True}):
        rd._serve_decisions(h)
    assert h.status == 200
    assert h.strict_body() == {"pending": [{"id": "a", "options": ["x"],
                                            "t": None}]}


def test_decisions_log_nan_line_is_served_as_null(tmp_path):
    log_path = tmp_path / "decisions_log.jsonl"
    log_path.write_bytes(b'{"id": "a", "choice": "x", "game_time": NaN}\n'
                         b'{"id": "b", "choice": "y", "game_time": 1.5}\n')
    h = _H("/api/decisions/log?limit=5")
    with mock.patch.object(rd, "_LOG_PATH", log_path):
        rd._serve_decisions_log(h)
    assert h.status == 200
    assert h.strict_body() == {"entries": [
        {"id": "b", "choice": "y", "game_time": 1.5},
        {"id": "a", "choice": "x", "game_time": None}]}


def test_heartbeat_nan_is_served_as_null():
    h = _H("/api/decisions/heartbeat")
    with mock.patch("core.decision_detector.read_heartbeat",
                    return_value={"alive": True, "age_s": float("nan")}):
        rd._serve_decisions_heartbeat(h)
    assert h.strict_body() == {"alive": True, "age_s": None}


def test_incident_summary_nan_is_served_as_null():
    h = _H("/api/incidents/summary")
    with mock.patch("ops.rc_incident_log.read_summary",
                    return_value={"available": True, "rate": float("inf")}):
        rd._serve_incident_summary(h)
    assert h.strict_body() == {"available": True, "rate": None}


def test_finite_body_bytes_are_unchanged():
    """Control: a body with no non-finite float is byte-identical to before."""
    payload = {"pending": [{"id": "a", "options": ["x"], "t": 1.25}]}
    cls = _store(payload["pending"])
    h = _H("/api/decisions")
    with mock.patch("core.decision_detector.DecisionStore", cls), \
            mock.patch("core.decision_detector.read_heartbeat",
                       return_value={"alive": True}):
        rd._serve_decisions(h)
    assert h.sent[1] == json.dumps(payload).encode("utf-8")


# -- S144-T-2210: /api/ocr never mutates the process-wide drop set ------------

class _Resp:
    def __init__(self, obj):
        self._b = json.dumps(obj).encode("utf-8")

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _fake_urlopen(req, timeout=None):
    url = req.full_url if hasattr(req, "full_url") else str(req)
    if url.endswith("/latest-liveclient"):
        return _Resp({"ts": time.time()})   # fresh -> nine fields dropped
    return _Resp({"b64": "AAAA", "ts": time.time()})


_REGIONS = {"cs": (0, 0, 1, 1), "gold": (0, 0, 1, 1),
            "skill_q_cd": (0, 0, 1, 1), "timer": (0, 0, 1, 1)}


def test_ocr_passes_the_drop_set_as_fields_and_leaves_the_global_alone():
    from core import vision_tesseract as vt
    seen = {}

    def fake_read(b64, fields=None, **kw):
        seen["fields"] = None if fields is None else list(fields)
        seen["global"] = set(vt._DROP_FIELDS)
        return {"skill_q_cd": 3}

    before = set(vt._DROP_FIELDS)
    h = _H("/api/ocr")
    with mock.patch.object(urllib.request, "urlopen",
                           this_thread_only(_fake_urlopen, urllib.request.urlopen)), \
            mock.patch.object(vt, "read_fast_fields", fake_read), \
            mock.patch.object(vt, "_regions", return_value=dict(_REGIONS)):
        rd._serve_ocr(h)
    assert h.status == 200, h.sent
    assert seen["global"] == before, "the OCR call rebound the global"
    assert seen["fields"] == ["skill_q_cd"]
    assert set(vt._DROP_FIELDS) == before


def test_ocr_with_every_region_dropped_reads_nothing():
    """fields=[] would make read_fast_fields read EVERY region."""
    from core import vision_tesseract as vt
    reader = mock.Mock(return_value={"cs": 1})
    h = _H("/api/ocr")
    with mock.patch.object(urllib.request, "urlopen",
                           this_thread_only(_fake_urlopen, urllib.request.urlopen)), \
            mock.patch.object(vt, "read_fast_fields", reader), \
            mock.patch.object(vt, "_regions",
                              return_value={"cs": (0, 0, 1, 1)}):
        rd._serve_ocr(h)
    assert h.status == 200, h.sent
    reader.assert_not_called()
    assert h.strict_body()["fields"] == {}


def test_two_concurrent_ocr_calls_leave_the_global_as_they_found_it():
    from core import vision_tesseract as vt
    before = set(vt._DROP_FIELDS)
    entered = threading.Semaphore(0)
    gates = {}
    workers = []

    def fake_read(b64, fields=None, **kw):
        gate = gates[threading.current_thread().name]
        entered.release()
        gate.wait(5)
        return {}

    real = urllib.request.urlopen

    def scoped(req, timeout=None):
        if threading.current_thread() in workers:
            return _fake_urlopen(req, timeout)
        return real(req, timeout=timeout)

    def run():
        rd._serve_ocr(_H("/api/ocr"))

    try:
        with mock.patch.object(urllib.request, "urlopen",
                               this_thread_only(scoped, real)), \
                mock.patch.object(vt, "read_fast_fields", fake_read), \
                mock.patch.object(vt, "_regions",
                                  return_value=dict(_REGIONS)):
            for name in ("ocr-a", "ocr-b"):
                gates[name] = threading.Event()
                workers.append(threading.Thread(target=run, name=name,
                                                daemon=True))
            workers[0].start()
            assert entered.acquire(timeout=fleet_test_guard.budget(5))
            workers[1].start()
            entered.acquire(timeout=2)   # b may be held by a lock (fine)
            gates["ocr-a"].set()
            workers[0].join(fleet_test_guard.budget(5))
            gates["ocr-b"].set()
            workers[1].join(fleet_test_guard.budget(5))
        assert not any(w.is_alive() for w in workers)
        assert set(vt._DROP_FIELDS) == before, (
            f"concurrent /api/ocr left the drop set at {vt._DROP_FIELDS}")
    finally:
        vt.configure_drop_fields(before)


# -- S144-T-2211: malformed options never become a journalled choice ----------

def test_string_options_do_not_allow_one_character():
    cls = _store([{"id": "a", "options": "safe"}], {"id": "a", "choice": "s"})
    h = _H("/api/decisions/a")
    with mock.patch("core.decision_detector.DecisionStore", cls):
        rd._serve_decision_choice_post(h, {"choice": "s"})
    assert h.status == 400, h.sent
    cls.return_value.record_choice.assert_not_called()


def test_unhashable_option_is_not_a_500():
    cls = _store([{"id": "a", "options": [{"x": 1}, "safe"]}],
                 {"id": "a", "choice": "skip"})
    h = _H("/api/decisions/a")
    with mock.patch("core.decision_detector.DecisionStore", cls):
        rd._serve_decision_choice_post(h, {"choice": "safe"})
    assert h.status == 400, h.sent
    assert h.strict_body()["allowed"] == ["skip"]
    cls.return_value.record_choice.assert_not_called()


def test_skip_still_resolves_a_malformed_decision():
    cls = _store([{"id": "a", "options": None}], {"id": "a", "choice": "skip"})
    h = _H("/api/decisions/a")
    with mock.patch("core.decision_detector.DecisionStore", cls):
        rd._serve_decision_choice_post(h, {"choice": "skip"})
    assert h.status == 200, h.sent


@pytest.mark.parametrize("options", ["ab", [1, "punish"], {"0": "x"}])
def test_respond_active_never_journals_a_malformed_option(options):
    cls = _store([{"id": "a", "options": options}], {"id": "a", "choice": "?"})
    h = _H("/api/decisions/respond_active")
    with mock.patch("core.decision_detector.DecisionStore", cls):
        rd._serve_decisions_respond_active_post(h, {"choice_index": 0})
    assert h.status == 400, h.sent
    cls.return_value.record_choice.assert_not_called()


def test_respond_active_well_formed_options_still_resolve():
    cls = _store([{"id": "a", "options": ["safe", "punish"]}],
                 {"id": "a", "choice": "punish"})
    h = _H("/api/decisions/respond_active")
    with mock.patch("core.decision_detector.DecisionStore", cls):
        rd._serve_decisions_respond_active_post(h, {"choice_index": 1})
    assert h.status == 200, h.sent
    assert cls.return_value.record_choice.call_args[0][1] == "punish"
