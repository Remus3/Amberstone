"""S144-R-245: stored TFT games completed from Riot's own TFT match API.

A game captured from the standalone client's file has no level, gold left, last
round or traits, and only the League client route filled them in. The command
asks TFT-Match-V1 for exactly those games. Synthetic ids, a fake API, stores
under tmp_path; no network.
"""
from __future__ import annotations

import contextlib
import json

import pytest

from core import live_game_gate, riot_api, riot_api_cache
from tests.test_tft_set_names_s144r244 import _standalone
from tft import setdata_infer
from tft import tft_match_v1_history as mh
from tft import tft_placement as tp

GID = 1000000001
ME = "puuid-under-the-tft-key"
OTHER = "puuid-of-somebody-else"


_LABEL = {"account": "account_v1", "match": "tft_match_v1_detail", "ids": "tft_match_v1_ids"}


class _Riot:
    """Stands in for core.riot_api: one account, one match, no wire."""

    def __init__(self, key=True, match=None, fail_at=None, outcome="forbidden"):
        self.key, self.fail_at, self.outcome = key, fail_at, outcome
        self.match = _match() if match is None else match
        self.calls = []
        self.scopes = []

    @contextlib.contextmanager
    def tft_key_scope(self):
        yield self.key

    @contextlib.contextmanager
    def track_outcomes(self):
        scope = riot_api.OutcomeScope()
        self.scopes.append(scope)
        yield scope

    def _answer(self, step, body):
        failed = self.fail_at == step
        for scope in self.scopes:
            scope.outcomes.append(self.outcome if failed else "ok")
            if failed and self.outcome == "forbidden":
                scope.refused_by = scope.refused_by or _LABEL[step]
        return None if failed else body

    def get_account_by_riot_id(self, name, tag, region="americas"):
        self.calls.append(("account", name, region))
        return self._answer("account", {"puuid": ME})

    def get_tft_match(self, match_id, region="americas"):
        self.calls.append(("match", match_id, region))
        return self._answer("match", self.match)

    def get_tft_match_ids(self, puuid, count=20, region="americas"):
        self.calls.append(("ids", count))
        return self._answer("ids", [])


class _Ident:
    def __init__(self, configured=True):
        self.configured = configured

    def is_configured(self):
        return self.configured

    def platform(self):
        return "NA1"

    def accounts(self):
        return [("Some One", "TAG")]


def _match(game_id=GID, puuid=ME, riot_id=("Some One", "TAG")):
    def player(who, name, place):
        return {"puuid": who, "riotIdGameName": name[0], "riotIdTagline": name[1],
                "placement": place, "level": 9 if place == 1 else 7, "gold_left": 3,
                "last_round": 33, "time_eliminated": 1700.5,
                "units": [{"character_id": "DA_Kaisa19", "tier": 2, "rarity": 4,
                           "itemNames": []}],
                "traits": [{"name": "DA_KDA19", "num_units": 5, "tier_current": 1}]}
    return {"metadata": {"match_id": f"NA1_{game_id}", "participants": [puuid, OTHER]},
            "info": {"gameId": game_id, "queue_id": 1100, "tft_set_number": 19,
                     "tft_set_core_name": "TFTSet19", "game_length": 1800.0,
                     "game_datetime": 1_790_000_000_000,
                     "participants": [player(puuid, riot_id, 1),
                                      player(OTHER, ("Any Body", "ELSE"), 2)]}}


@pytest.fixture
def box(tmp_path, monkeypatch):
    """A root with one eog-only game; returns (root, run)."""
    monkeypatch.setattr(live_game_gate, "HEALTH_PATH", tmp_path / "health.json")
    store = tmp_path / "data" / "tft_matches"
    assert tp.persist(_standalone(), store_dir=store)
    rated = []

    def run(riot, identity=None):
        return mh.fill(root=tmp_path, riot=riot, identity=identity or _Ident(),
                       rate=lambda root, gid, store_dir: rated.append(gid))
    run.rated, run.store, run.root = rated, store, tmp_path
    return run


def _history_file(box):
    return box.store / f"{GID}.history.json"


def test_a_game_with_no_history_is_completed(box):
    riot = _Riot()
    assert box(riot) == {"status": "ok", "wanted": 1, "stored": 1}
    assert riot.calls == [("account", "Some One", "americas"),
                          ("match", f"NA1_{GID}", "americas")]
    rec = tp.load(GID, store_dir=box.store)
    assert rec["sources"] == ["eog", "history"]
    me = next(p for p in rec["players"] if p["is_local"])
    assert (me["level"], me["gold_left"], me["last_round"]) == (9, 3, 33)
    assert [t["units"] for t in me["traits"]] == [5]
    assert box.rated == [GID]


def test_the_file_names_nobody_and_says_where_it_came_from(box):
    box(_Riot())
    text = _history_file(box).read_text(encoding="utf-8")
    for secret in (ME, OTHER, "Some One", "Any Body", "TAG", "ELSE"):
        assert secret not in text
    route = json.loads(text)["source_route"]
    assert route == mh.SOURCE_ROUTE and "lol-match-history" not in route


def test_a_match_cached_under_an_older_key_is_found_by_riot_id(box):
    assert box(_Riot(match=_match(puuid="puuid-of-an-older-key", riot_id=("some one", "tag"))))[
        "stored"] == 1
    assert next(p for p in tp.load(GID, store_dir=box.store)["players"]
                if p["is_local"])["level"] == 9


@pytest.mark.parametrize("match", [
    _match(game_id=GID + 1), _match(puuid="x", riot_id=("Not Me", "TAG")),
    _match(puuid=["x"], riot_id=(None, 4)), {"info": None}, {}, []],
    ids=["other_game", "not_ours", "junk_ids", "no_info", "empty", "list"])
def test_an_answer_that_is_not_this_game_stores_nothing(box, match):
    out = box(_Riot(match=match))
    assert out["stored"] == 0 and not _history_file(box).exists() and box.rated == []


def test_a_completed_game_is_not_asked_for_again(box):
    box(_Riot())
    again = _Riot()
    assert box(again) == {"status": "ok", "wanted": 0, "stored": 0}
    assert again.calls == [] and box.rated == [GID]


def test_no_key_file_no_call(box):
    riot = _Riot(key=False)
    assert box(riot)["status"] == "no_key" and riot.calls == []


def test_no_identity_no_call(box):
    riot = _Riot()
    assert box(riot, _Ident(configured=False))["status"] == "no_identity" and riot.calls == []


def test_a_live_game_stops_the_command_before_any_call(box, monkeypatch):
    monkeypatch.setattr(live_game_gate, "live_game_now", lambda: True)
    riot = _Riot()
    assert box(riot)["status"] == "live_game" and riot.calls == []


@pytest.mark.parametrize("step", ["account", "match"])
def test_a_refused_key_says_so_and_stops(box, step):
    for extra in (GID + 1, GID + 2):
        rec = _standalone()
        rec["game_id"] = extra
        assert tp.persist(rec, store_dir=box.store)
    riot = _Riot(fail_at=step)
    got = box(riot)
    assert (got["status"], got["wanted"], got["stored"]) == ("refused", 3, 0)
    assert sum(1 for c in riot.calls if c[0] == step) == 1
    assert mh.last_status(box.root) == "refused"


def test_another_failure_is_an_error_not_an_ok(box):
    assert box(_Riot(fail_at="match", outcome="error"))["status"] == "error"
    assert mh.last_status(box.root) == "error"


@pytest.mark.parametrize("code", [401, 403])
def test_the_status_file_separates_what_the_real_client_saw(box, monkeypatch, tmp_path, code):
    # The real client over a private cache: only the wire and the key are fakes.
    cache = riot_api_cache.RiotApiCache(tmp_path / "riot.db")
    key, calls, answers = ["one"], [], {"account": 200, "match": code}

    def get(url, _key, **_k):
        step = "account" if "/account/" in url else "match"
        calls.append(step)
        # The newest game is the one Riot serves in the "some_ok" case.
        body = {"puuid": ME} if step == "account" else _match(GID + 1)
        served = 200 if url.endswith(str(GID + 1)) else answers[step]
        return riot_api._HttpResp(served, json.dumps(body).encode(), {})

    def seen():
        del calls[:]
        out = box(riot_api)
        return out.get("account_lookup"), out.get("match_lookup"), mh.last_refusal(box.root), calls[:]
    monkeypatch.setattr(riot_api, "get_cache", lambda: cache)
    monkeypatch.setattr(riot_api, "_get_tft_api_key", lambda: key[0])
    monkeypatch.setattr(riot_api, "_http_get", get)
    assert seen() == ("ok", "refused", "no_tft_access", ["account", "match"])
    # The same key again: its account id is stored, so nothing vouches for the key now.
    again = seen()
    assert again[:3] == ("from_cache", "refused", "unclear") and "account" not in again[3]
    # A new key is asked about everything afresh.
    key[0] = "two"
    assert seen() == ("ok", "refused", "no_tft_access", ["account", "match"])
    # One game served, the next refused: the key does have TFT access.
    key[0], rec = "three", {**_standalone(), "game_id": GID + 1}
    assert tp.persist(rec, store_dir=box.store)
    assert seen() == ("ok", "some_ok", "unclear", ["account", "match", "match"])
    key[0], answers["account"] = "four", code
    assert seen() == ("refused", None, "account", ["account"])


@pytest.mark.parametrize("status", ["ok", None])
def test_a_match_served_now_does_not_stand_in_for_the_account_lookup(box, status):
    # The account id came from the cache, one game was served, the next refused.
    rec = {**_standalone(), "game_id": GID + 1}
    assert tp.persist(rec, store_dir=box.store)
    riot = _Riot()
    served = iter([status, "forbidden"])

    def match(_id, **_k):
        got = next(served)
        for scope in riot.scopes:
            if got:
                scope.outcomes.append(got)
            if got == "forbidden":
                scope.refused_by = "tft_match_v1_detail"
    riot.get_tft_match = match
    riot.get_account_by_riot_id = lambda *_a, **_k: {"puuid": ME}
    out = box(riot)
    assert out["account_lookup"] == "from_cache" and mh.last_refusal(box.root) == "unclear"


def test_a_game_riot_does_not_have_is_not_a_failure(box):
    assert box(_Riot(fail_at="match", outcome="not_found"))["status"] == "ok"


def test_the_last_status_is_kept_for_the_review(box):
    assert mh.last_status(box.root) == ""
    box(_Riot(fail_at="match"))
    box(_Riot())
    assert mh.last_status(box.root) == "ok"
    assert mh.last_refusal(box.root) == "unclear"
    mh.status_path(box.root).write_text("[1", encoding="utf-8")
    assert mh.last_status(box.root) == "" and mh.last_refusal(box.root) == "unclear"


@pytest.mark.parametrize(("fail_at", "endpoint", "lookups", "refusal"), [
    ("account", "account_v1", {"account_lookup": "refused"}, "account"),
    ("match", "tft_match_v1_detail", {"account_lookup": "ok", "match_lookup": "refused"},
     "no_tft_access")])
def test_the_status_file_names_the_refused_lookup_and_nobody(
        box, fail_at, endpoint, lookups, refusal):
    out = box(_Riot(fail_at=fail_at))
    kept = json.loads(mh.status_path(box.root).read_text(encoding="ascii"))
    assert kept.pop("at_unix") > 0
    assert kept == out == {"status": "refused", "refused_endpoint": endpoint,
                           **lookups, "wanted": out["wanted"], "stored": 0}
    assert mh.last_refusal(box.root) == refusal
    text = mh.status_path(box.root).read_text(encoding="ascii")
    assert ME not in text and str(GID) not in text and "RGAPI" not in text


@pytest.mark.parametrize(("fail_at", "outcome", "want"), [
    ("ids", "forbidden", "refused"), ("account", "forbidden", "refused"),
    ("ids", "error", "error"), ("ids", "429", "error"), (None, "", "ok")])
def test_pull_reports_a_refused_key(tmp_path, fail_at, outcome, want):
    got = setdata_infer.pull(root=tmp_path, riot=_Riot(fail_at=fail_at, outcome=outcome),
                             identity=_Ident())
    assert got == {"status": want, "fetched": 0, "stored": 0}


# -- the client says which calls the key was refused on ----------------------------------

@pytest.mark.parametrize(("status", "refused"), [(200, False), (401, True), (403, True),
                                            (404, False), (429, False), (500, False)])
def test_a_scope_knows_a_refused_key(monkeypatch, status, refused):
    monkeypatch.setattr(riot_api, "_get_api_key", lambda: "RGAPI-fake")
    monkeypatch.setattr(riot_api._BUCKET, "acquire", lambda timeout_s=0: True)
    monkeypatch.setattr(riot_api._BUCKET, "note_429", lambda s: None)
    monkeypatch.setattr(riot_api, "_http_get", lambda url, key: riot_api._HttpResp(
        status=status, headers={}, body=b"{}"))
    with riot_api.track_outcomes() as outer, riot_api.track_outcomes() as scope:
        riot_api._call("tft_match_v1_ids", "https://example.invalid/x")
    assert scope.refused is refused and outer.refused is refused
    assert scope.refused_by == outer.refused_by == ("tft_match_v1_ids" if refused else "")


def test_the_first_refused_endpoint_is_the_one_named(monkeypatch):
    monkeypatch.setattr(riot_api, "_get_api_key", lambda: "RGAPI-fake")
    monkeypatch.setattr(riot_api._BUCKET, "acquire", lambda timeout_s=0: True)
    monkeypatch.setattr(riot_api, "_http_get", lambda url, key: riot_api._HttpResp(
        status=403 if "match" in url else 200, headers={}, body=b"{}"))
    with riot_api.track_outcomes() as scope:
        for label in ("account_v1", "tft_match_v1_detail", "tft_match_v1_ids"):
            riot_api._call(label, f"https://example.invalid/{label}")
    assert scope.refused_by == "tft_match_v1_detail"


def test_a_remembered_refusal_is_still_a_refusal(monkeypatch):
    class _Cache:
        def get_immutable(self, key):
            return None

        def get_ttl(self, key):
            return {riot_api._NEGATIVE_MARKER: True, "outcome": kind["v"]}
    kind = {"v": "forbidden"}
    monkeypatch.setattr(riot_api, "_get_api_key", lambda: "RGAPI-fake")
    monkeypatch.setattr(riot_api, "get_cache", lambda: _Cache())
    for kind["v"], want in (("forbidden", True), ("not_found", False)):
        with riot_api.track_outcomes() as scope:
            assert riot_api.get_tft_match("NA1_1") is None
        assert scope.refused is want and scope.outcomes == []
        assert scope.refused_by == ("tft_match_v1_detail" if want else "")


def test_a_refusal_names_the_key_file_in_use(monkeypatch, caplog):
    monkeypatch.setattr(riot_api, "_get_tft_api_key", lambda: "RGAPI-fake")
    monkeypatch.setattr(riot_api._BUCKET, "acquire", lambda timeout_s=0: True)
    monkeypatch.setattr(riot_api, "_http_get", lambda url, key: riot_api._HttpResp(
        status=403, headers={}, body=b""))
    with caplog.at_level("WARNING"), riot_api.tft_key_scope():
        riot_api._call("tft_match_v1_ids", "https://example.invalid/x")
    assert "API-Key-Riot-TFT.txt" in caplog.text and "RGAPI" not in caplog.text
