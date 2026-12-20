"""GET /api/duo-synergy second audit (lane 8, S144-T-3222..3224 + 3164 site).

Defects pinned here, each measured on the module before the change:

* S144-T-3164: a cache hit was sent while ``_CACHE_LOCK`` was held, so one
  slow client blocked every other request of the route;
* S144-T-3222: a client that left mid-reply raised ``OSError`` into the
  last-resort arm, which logged a route fault with a traceback and sent a
  second reply onto the dead connection;
* S144-T-3223: one failed read of data/laning_tips_duo.json was kept as "no
  tips" until the next RC restart, with nothing in the log;
* S144-T-3224: a tip was looked up by exact spelling, so a pair the seed does
  not cover missed its own tip in lower case, and the "Senna:Tahm Kench" row
  could not be reached with the DDragon name "TahmKench".
"""
from __future__ import annotations

import json
import logging
import threading
from types import SimpleNamespace

import pytest

from core import smoothed_rates_101qq as S101
from dashboard import routes_duo_synergy as RDS
from tests._timing_budget import fleet_test_guard

_LOGGER = "rc.web_dashboard"


class _Handler:
    """Records each reply, and whether the cache lock was held during it."""

    def __init__(self, query: str, fail: Exception | None = None) -> None:
        self.path = "/api/duo-synergy?" + query
        self.fail = fail
        self.replies: list[tuple[int, dict]] = []
        self.lock_held: list[bool] = []

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        assert content_type == "application/json"
        self.lock_held.append(RDS._CACHE_LOCK.locked())
        self.replies.append((status, json.loads(body)))
        if self.fail is not None:
            raise self.fail


def _do(query: str, fail: Exception | None = None) -> _Handler:
    h = _Handler(query, fail)
    RDS._serve_duo_synergy(h)
    return h


@pytest.fixture(autouse=True)
def _static_seed(monkeypatch):
    monkeypatch.setenv("RC_DUO_SYNERGY_LIVE", "0")
    S101._reset_cache()
    RDS._reset_caches()
    yield
    RDS._reset_caches()
    S101._reset_cache()


@pytest.fixture
def clock(monkeypatch):
    """A hand-moved monotonic clock for the tips retry gate."""
    state = {"now": 1000.0}
    monkeypatch.setattr("core.failed_load_gate.time",
                        SimpleNamespace(monotonic=lambda: state["now"]))
    return state


# ---- S144-T-3164: no reply under the cache lock ---------------------------

def test_no_reply_is_sent_under_the_cache_lock() -> None:
    miss, hit = _do("my_role=bot"), _do("my_role=bot")
    assert [r[1]["cached"] for r in miss.replies + hit.replies] == [False, True]
    assert miss.lock_held == hit.lock_held == [False]


def test_a_stalled_client_does_not_block_another_request() -> None:
    _do("my_role=bot")
    entered, release = threading.Event(), threading.Event()

    class _Stalled(_Handler):
        def _send(self, status: int, body: bytes, content_type: str) -> None:
            entered.set()
            release.wait(20)

    slow = threading.Thread(
        target=RDS._serve_duo_synergy, args=(_Stalled("my_role=bot"),),
        daemon=True)
    other = _Handler("my_role=bot")
    quick = threading.Thread(
        target=RDS._serve_duo_synergy, args=(other,), daemon=True)
    slow.start()
    try:
        assert entered.wait(fleet_test_guard.budget(20))
        quick.start()
        quick.join(5)
        assert [r[0] for r in other.replies] == [200]
    finally:
        release.set()
        slow.join(20)


# ---- S144-T-3222: one reply per request -----------------------------------

@pytest.mark.parametrize("warm", [False, True])
@pytest.mark.parametrize("exc", [
    ConnectionResetError(10054, "reset by peer"),
    BrokenPipeError(32, "broken pipe"),
    TimeoutError("write timed out"),
])
def test_a_client_that_left_gets_one_reply_and_no_fault_line(
        caplog, exc, warm) -> None:
    if warm:
        _do("my_role=bot")
    with caplog.at_level(logging.DEBUG, logger=_LOGGER):
        h = _do("my_role=bot", fail=exc)
    assert [r[0] for r in h.replies] == [200]
    assert [r for r in caplog.records if r.levelno >= logging.WARNING] == []
    assert type(exc).__name__ in caplog.text


def test_a_refusal_to_a_client_that_left_is_one_reply(caplog) -> None:
    with caplog.at_level(logging.DEBUG, logger=_LOGGER):
        h = _do("top_n=x", fail=ConnectionResetError(10054, "reset"))
    assert [r[0] for r in h.replies] == [400]
    assert [r for r in caplog.records if r.levelno >= logging.WARNING] == []


def test_an_os_error_from_the_build_is_still_a_logged_500(
        monkeypatch, caplog) -> None:
    def _boom(*_args):
        raise PermissionError("seed locked")
    monkeypatch.setattr(RDS, "_build_payload", _boom)
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        h = _do("my_role=bot")
    assert [r[0] for r in h.replies] == [500]
    assert "PermissionError" in caplog.text
    assert RDS._CACHE == {}


# ---- S144-T-3223: a failed tips read is retried ---------------------------

_GOOD = {"default": "d", "pairs": {"Jinx:Senna": "stack souls"}}


@pytest.mark.parametrize("bad", [
    None, b"", b'{"default": "d", "pa', b"\xff\xfe", b"[]",
    b"[" * 200_000,
], ids=["missing", "empty", "torn", "not-utf8", "not-an-object", "too-deep"])
def test_a_failed_tips_read_is_logged_once_and_retried(
        tmp_path, monkeypatch, caplog, clock, bad) -> None:
    path = tmp_path / "tips.json"
    if bad is not None:
        path.write_bytes(bad)
    monkeypatch.setattr(RDS, "_TIPS_PATH", path)
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert RDS._load_tips() == {"default": "", "pairs": {}}
        clock["now"] += 60
        assert RDS._load_tips() == {"default": "", "pairs": {}}
    warned = [r for r in caplog.records if "laning tips" in r.getMessage()]
    assert len(warned) == 1
    assert path.name not in caplog.text         # an OSError names its path

    path.write_text(json.dumps(_GOOD), encoding="utf-8")
    clock["now"] += 60
    assert RDS._load_tips() == _GOOD


def test_a_failed_tips_read_backs_off_and_a_good_one_is_kept(
        tmp_path, monkeypatch, clock) -> None:
    path = tmp_path / "tips.json"
    monkeypatch.setattr(RDS, "_TIPS_PATH", path)
    RDS._load_tips()
    path.write_text(json.dumps(_GOOD), encoding="utf-8")
    assert RDS._load_tips()["pairs"] == {}      # inside the backoff window
    clock["now"] += 60
    assert RDS._load_tips() == _GOOD
    path.unlink()
    clock["now"] += 60
    assert RDS._load_tips() == _GOOD            # read once, then kept


def test_reset_caches_ends_the_backoff(tmp_path, monkeypatch, clock) -> None:
    path = tmp_path / "tips.json"
    monkeypatch.setattr(RDS, "_TIPS_PATH", path)
    RDS._load_tips()
    path.write_text(json.dumps(_GOOD), encoding="utf-8")
    RDS._reset_caches()
    assert RDS._load_tips() == _GOOD


# ---- S144-T-3224: a tip is found whatever the spelling --------------------

def _tip(bot: str, sup: str) -> str | None:
    h = _do(f"ally_bot_lock={bot}&ally_sup_lock={sup}")
    assert h.replies[0][0] == 200
    return h.replies[0][1]["laning_tips"]


def test_every_shipped_pair_reaches_its_own_tip_in_any_spelling() -> None:
    pairs = json.loads(RDS._TIPS_PATH.read_text(encoding="utf-8"))["pairs"]
    assert len(pairs) >= 20
    missed = []
    for key, text in pairs.items():
        bot, sup = (n.replace(" ", "") for n in key.split(":"))
        missed += [(b, s) for b, s in ((bot, sup), (bot.lower(), sup.upper()))
                   if _tip(b, s) != text]
    assert missed == []


def test_display_names_reach_the_tip() -> None:
    pairs = RDS._load_tips()["pairs"]
    assert _tip("Kai%27Sa", "Rakan") == pairs["Kaisa:Rakan"]
    assert _tip("Senna", "Tahm%20Kench") == pairs["Senna:Tahm Kench"]


def test_an_exact_key_beats_a_respelled_one(monkeypatch) -> None:
    monkeypatch.setattr(RDS, "_TIPS_CACHE", {
        "default": "d", "pairs": {"jinx:lux": "other", "Jinx:Lux": "exact"}})
    assert RDS._laning_tips_for("Jinx", "Lux") == "exact"


def test_swapped_or_unknown_pairs_still_get_the_default() -> None:
    default = RDS._load_tips()["default"]
    assert _tip("Lux", "Caitlyn") == default
    assert _tip("Zed", "Yasuo") == default
