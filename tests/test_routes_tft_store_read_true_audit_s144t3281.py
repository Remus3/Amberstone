"""s144 true-audit of dashboard/routes_tft.py's store reads (lane 8).

S144-T-3281: a FAILED read of the per-round store was served as an empty one
with store "ok": no live match (cached for up to two minutes), 404 for a stored
match, and an engine model rebuilt without the stored games. The exports left
the match out of the file without a word.
"""
from __future__ import annotations

import contextlib
import json
import sqlite3
import time

import pytest

from dashboard import routes_tft as rt
from tests.test_routes_tft import EOG_DOC, FIXTURE_GAME_ID, _get, _post, _rm616, _store
from tests.test_routes_tft import env as env  # noqa: PLC0414 - the shared fixture
from tft import tft_placement as tp
from tft.rounds.store import RoundStore, StoreReadError


@pytest.fixture
def broken(monkeypatch):
    """Let ``after`` store reads through, then fail them all (or ``times``)."""
    real = RoundStore._reader_conn
    left = {"ok": None, "reads": 0, "times": None}

    @contextlib.contextmanager
    def reader(self):
        left["reads"] += 1
        if left["ok"] is not None:
            if left["ok"] <= 0 and left["times"] != 0:
                if left["times"] is not None:
                    left["times"] -= 1
                raise sqlite3.OperationalError("disk I/O error at C:\\secret")
            left["ok"] -= 1
        with real(self) as conn:
            yield conn

    monkeypatch.setattr(RoundStore, "_reader_conn", reader)

    def set_broken(after=0, times=None):
        left.update(ok=after, reads=0, times=times)
        return left
    return set_broken


# ---------------------------------------------------------------- live


# The first read of a request is the open's own probe, so 0 = the store does not
# open and 1 = it opens and the first query fails.


@pytest.mark.parametrize("after", [0, 1, 2])
def test_live_says_the_store_failed(env, broken, after):
    _store(env)
    broken(after)
    body = _get("/api/tft/live").json()
    assert body["store"] == "error" and body["ok"] is True
    assert body["status"] == "no_match" and body["match"] is None
    assert "secret" not in json.dumps(body)


def test_a_failed_live_read_keeps_the_last_round_and_lets_it_age(env, broken):
    _store(env)
    now = time.time()
    good = rt._live_cached(now)
    assert good["status"] == "live" and good["store"] == "ok"
    rt._LIVE_CACHE["key"] = "the store was written"
    broken()
    kept = rt._live_cached(now + 10)
    assert kept["store"] == "error" and kept["round"] == good["round"]
    assert kept["age_s"] == pytest.approx(good["age_s"] + 10, abs=0.01)
    later = rt._live_cached(now + 20)          # a second failure: the age is not counted twice
    assert later["age_s"] == pytest.approx(good["age_s"] + 20, abs=0.01)
    old = rt._live_cached(now + 500)
    assert old["status"] == "stale" and old["fresh"] is False and old["store"] == "error"


def test_a_failed_live_read_is_retried_not_cached(env, broken):
    _store(env)
    now = time.time()
    left = broken()
    assert rt._live_cached(now)["store"] == "error"
    reads = left["reads"]
    assert rt._live_cached(now + 0.5)["store"] == "error"
    assert left["reads"] == reads               # still at most one build a second
    broken(after=99)
    body = rt._live_cached(now + 2)
    assert body["store"] == "ok" and body["status"] == "live"


def test_the_fit_line_stays_hidden_while_the_store_cannot_be_read(env, broken):
    _store(env, open_match=False)
    now = time.time()
    assert rt._fit_suppressed(now, live=False) is False
    rt._reset_for_tests()
    broken()
    assert rt._fit_suppressed(now, live=False) is True


# ---------------------------------------------------------------- matches / match / export


@pytest.mark.parametrize("after", [0, 1])
def test_matches_says_the_store_failed_and_still_lists_the_post_game_records(env, broken, after):
    _store(env)
    _rm616(env)
    broken(after)
    body = _get("/api/tft/matches").json()
    assert body["store"] == "error"
    assert [m["game_id"] for m in body["matches"]] == [FIXTURE_GAME_ID]


@pytest.mark.parametrize(("ident", "after"), [
    ("m-done-1", 0), ("m-done-1", 1), (str(FIXTURE_GAME_ID), 2), (str(FIXTURE_GAME_ID), 3)])
def test_match_says_the_store_failed(env, broken, ident, after):
    _store(env)
    broken(after)
    h = _get(f"/api/tft/match/{ident}")
    assert h.status == 404 and h.json()["store"] == "error"


@pytest.mark.parametrize("after", [0, 1])
def test_match_with_a_post_game_record_is_still_served(env, broken, after):
    _store(env)
    _rm616(env)
    broken(after)
    h = _get(f"/api/tft/match/{FIXTURE_GAME_ID}")
    body = h.json()
    assert h.status == 200 and body["store"] == "error"
    assert body["rounds_db"] is None and body["postgame"]["game_id"] == FIXTURE_GAME_ID


def test_an_absent_match_in_a_readable_store_is_still_ok_and_not_found(env):
    _store(env)
    h = _get("/api/tft/match/m-none")
    assert h.status == 404 and h.json()["store"] == "ok"


@pytest.mark.parametrize("after", [0, 1, 2])
def test_export_is_unavailable_not_not_found(env, broken, after):
    _store(env)
    broken(after)                               # 2 = the route's lookup works, the export's fails
    h = _post("/api/tft/match/m-done-1/export", {})
    assert h.status == 503
    assert h.json() == {"ok": False, "error": "store_unavailable", "store": "error"}
    assert not list((env / "exports").glob("*"))


# ---------------------------------------------------------------- engine


def _another_game(env_root):
    rec = tp.parse_eog(dict(EOG_DOC, gameId=FIXTURE_GAME_ID + 1), now=1700009000.0)
    assert tp.persist(rec, store_dir=env_root / "tft_matches")


def _model():
    rt._engine_refresh(18)
    return rt._ENGINE_MODELS.get(18)


def _reads_of_one_build(left):
    left = left(after=10_000)
    model = rt.build_engine_model(18)
    return model, left["reads"]


@pytest.mark.parametrize("times", [1, None])
@pytest.mark.parametrize("after", [0, 1, 3])
def test_a_failed_read_keeps_the_last_model(env, broken, after, times):
    _store(env)
    _rm616(env)
    good = _model()
    assert {"m-done-0", "m-done-1"} <= set(good["records"])
    _another_game(env)                          # a new post-game record asks for a rebuild
    broken(after, times)                        # 3 = the key is read, the build fails
    assert _model() is good
    broken(after=10_000)
    healed = _model()
    assert healed is not good and len(healed["records"]) == 3


def test_every_read_of_a_build_is_strict(env, broken):
    _store(env)
    _model_, reads = _reads_of_one_build(broken)
    assert reads >= 6                           # list + 2 matches, then the pair tables' own
    for n in range(reads):
        broken(after=n, times=1)                # one blip, every other read works
        with pytest.raises(StoreReadError):
            rt.build_engine_model(18)


def test_a_store_that_cannot_be_read_still_gives_a_first_model(env, broken):
    _store(env)
    _rm616(env)
    broken()
    first = _model()
    assert set(first["records"]) == {str(FIXTURE_GAME_ID)}
    assert _model() is first                    # nothing changed: not rebuilt every check
    _another_game(env)
    second = _model()
    assert len(second["records"]) == 2          # the post-game records still update it
    broken(after=10_000)
    assert {"m-done-0", "m-done-1"} <= set(_model()["records"])


def test_a_store_that_does_not_open_keeps_the_last_model(env, monkeypatch):
    _store(env)
    good = _model()
    monkeypatch.setattr(rt, "_open_store", lambda: (None, "error"))
    assert _model() is good


def test_a_failed_read_is_logged_once_per_streak(env, broken, caplog):
    _store(env)

    def warned():
        return [r for r in caplog.records if "without the rounds store" in r.getMessage()]
    broken()
    _model()
    _model()
    assert len(warned()) == 1
    broken(after=10_000)
    _model()
    broken()
    _model()
    assert len(warned()) == 2


# ---------------------------------------------------------------- store exports


@pytest.mark.parametrize("call", [
    lambda s, d: s.export_jsonl(["m-done-0"], d / "a.jsonl"),
    lambda s, d: s.export_csv(["m-done-0"], d / "csv"),
    lambda s, d: s.export_fixture("m-done-0", d, name="fx"),
])
def test_an_export_that_cannot_read_raises_and_writes_nothing(env, broken, call):
    _store(env)
    out = env / "out"
    out.mkdir()
    s = RoundStore.open(env / "tft" / "tft_rounds.db", readonly=True)
    broken()
    with pytest.raises(StoreReadError):
        call(s, out)
    assert list(out.rglob("*")) == []


def test_export_jsonl_still_skips_a_match_the_store_does_not_hold(env):
    _store(env)
    s = RoundStore.open(env / "tft" / "tft_rounds.db", readonly=True)
    lines = s.export_jsonl(["m-none", "m-done-0"], env / "a.jsonl").read_text("ascii").splitlines()
    assert json.loads(lines[0])["match_id"] == "m-done-0"
