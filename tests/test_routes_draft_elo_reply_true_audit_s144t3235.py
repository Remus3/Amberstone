"""GET /api/draft-elo second audit (lane 8, S144-T-3235..3236 + 3164 site).

Defects pinned here, each measured on the module before the change:

* S144-T-3164: a cache hit was sent while ``_CACHE_LOCK`` was held, so one
  slow client blocked every other request of the route;
* S144-T-3235: a client that left mid-reply raised ``OSError`` into the
  last-resort arm, which logged a route fault and sent a second reply onto
  the dead connection;
* S144-T-3236: the whole ``ally`` / ``enemy`` / ``queue`` value was trimmed
  with a bare ``str.strip()``, so a U+3000 or U+00A0 at either end was
  accepted although the same character inside the list is a 400, and a
  ``queue`` of only U+3000 read as "no queue filter".
"""
from __future__ import annotations

import json
import logging
import threading
from urllib.parse import quote

import pytest

from dashboard import routes_draft_elo as RDE
from tests._timing_budget import fleet_test_guard

_LOGGER = "rc.web_dashboard"
_ALLY = "22,64,55,89,12"
_ENEMY = "42,67,69,33,99"
_QS = f"ally={_ALLY}&enemy={_ENEMY}"


class _Handler:
    """Records each reply, and whether the cache lock was held during it."""

    def __init__(self, query: str, fail: Exception | None = None) -> None:
        self.path = "/api/draft-elo?" + query
        self.fail = fail
        self.replies: list[tuple[int, dict]] = []
        self.lock_held: list[bool] = []

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        assert content_type == "application/json"
        self.lock_held.append(RDE._CACHE_LOCK.locked())
        self.replies.append((status, json.loads(body)))
        if self.fail is not None:
            raise self.fail


def _do(query: str = _QS, fail: Exception | None = None) -> _Handler:
    h = _Handler(query, fail)
    RDE._serve_draft_elo(h)
    return h


def _fake_compute(ally, enemy, queues) -> dict:
    return {"ok": True, "ally": {"champs": list(ally)},
            "enemy": {"champs": list(enemy)},
            "queue_ids": list(queues) if queues else None,
            "top_contributions": []}


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(RDE, "_compute", _fake_compute)
    RDE._reset_caches()
    yield
    RDE._reset_caches()


def _faults(caplog) -> list:
    return [r for r in caplog.records if r.levelno >= logging.WARNING]


# ---- S144-T-3164: no reply under the cache lock ---------------------------

def test_no_reply_is_sent_under_the_cache_lock() -> None:
    miss, hit = _do(), _do()
    assert [r[1]["cached"] for r in miss.replies + hit.replies] == [False, True]
    assert miss.lock_held == hit.lock_held == [False]


def test_a_stalled_client_does_not_block_another_request() -> None:
    _do()
    entered, release = threading.Event(), threading.Event()

    class _Stalled(_Handler):
        def _send(self, status: int, body: bytes, content_type: str) -> None:
            entered.set()
            release.wait(20)

    slow = threading.Thread(
        target=RDE._serve_draft_elo, args=(_Stalled(_QS),), daemon=True)
    other = _Handler(_QS)
    quick = threading.Thread(
        target=RDE._serve_draft_elo, args=(other,), daemon=True)
    slow.start()
    try:
        assert entered.wait(fleet_test_guard.budget(20))
        quick.start()
        quick.join(5)
        assert [r[0] for r in other.replies] == [200]
    finally:
        release.set()
        slow.join(20)


# ---- S144-T-3235: one reply per request -----------------------------------

@pytest.mark.parametrize("warm", [False, True])
@pytest.mark.parametrize("exc", [
    ConnectionResetError(10054, "reset by peer"),
    BrokenPipeError(32, "broken pipe"),
    TimeoutError("write timed out"),
])
def test_a_client_that_left_gets_one_reply_and_no_fault_line(
        caplog, exc, warm) -> None:
    if warm:
        _do()
    with caplog.at_level(logging.DEBUG, logger=_LOGGER):
        h = _do(fail=exc)
    assert [r[0] for r in h.replies] == [200]
    assert _faults(caplog) == []
    assert type(exc).__name__ in caplog.text


@pytest.mark.parametrize("query", [
    "", f"ally={_ALLY}", _QS + "&queue=x"])
def test_a_refusal_to_a_client_that_left_is_one_reply(caplog, query) -> None:
    with caplog.at_level(logging.DEBUG, logger=_LOGGER):
        h = _do(query, fail=ConnectionResetError(10054, "reset"))
    assert [r[0] for r in h.replies] == [400]
    assert _faults(caplog) == []


@pytest.mark.parametrize(("cause", "status"), [
    (OSError("disk gone"), 503), (TypeError("bug"), 500)])
def test_a_failed_compute_is_logged_and_replied_once(
        monkeypatch, caplog, cause, status) -> None:
    def _boom(*_args):
        raise cause
    monkeypatch.setattr(RDE, "_compute", _boom)
    with caplog.at_level(logging.DEBUG, logger=_LOGGER):
        h = _do(fail=ConnectionResetError(10054, "reset"))
    assert [r[0] for r in h.replies] == [status]
    assert h.replies[0][1]["ok"] is False
    assert str(cause) not in json.dumps(h.replies[0][1])
    assert len(_faults(caplog)) == 1
    assert str(cause) in _faults(caplog)[0].getMessage()
    assert RDE._CACHE == {}


def test_a_payload_json_cannot_encode_is_the_500(monkeypatch, caplog) -> None:
    monkeypatch.setattr(RDE, "_compute", lambda *_a: {"ok": True, "x": object()})
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        h = _do()
    assert [r[0] for r in h.replies] == [500]
    assert len(_faults(caplog)) == 1


def test_a_hit_leaves_the_stored_entry_alone() -> None:
    _do()
    assert "top_contributions" not in _do().replies[0][1]
    h = _do(_QS + "&breakdown=1")
    assert h.replies[0][1]["cached"] is True
    assert h.replies[0][1]["top_contributions"] == []


# ---- S144-T-3236: only ASCII whitespace pads a value -----------------------

@pytest.mark.parametrize("pad", ["\u3000", "\u00a0", "\u2028"])
@pytest.mark.parametrize("side", ["ally", "enemy", "queue"])
def test_non_ascii_padding_around_a_value_is_refused(side, pad) -> None:
    values = {"ally": _ALLY, "enemy": _ENEMY, "queue": "420"}
    for raw in (pad + values[side], values[side] + pad):
        query = "&".join(f"{k}={quote(raw if k == side else v)}"
                         for k, v in values.items())
        status, body = _do(query).replies[0]
        assert status == 400, (side, raw)
        assert body["error"] == f"{side}: each id must be an integer"


def test_a_queue_of_only_non_ascii_space_is_not_the_default_set() -> None:
    assert _do(_QS + "&queue=" + quote("\u3000")).replies[0][0] == 400


def test_ascii_padding_still_reads_as_before() -> None:
    assert _do(f"ally=%20{_ALLY}%09&enemy=%0A{_ENEMY}%20").replies[0][0] == 200
    blank = _do(_QS + "&queue=%20%09").replies[0]
    assert (blank[0], blank[1]["queue_ids"]) == (200, None)
    assert _do(f"ally=%20&enemy={_ENEMY}").replies[0][1]["error"] == (
        "ally: missing required ids (expected 5)")
