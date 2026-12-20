"""S144-Q-551: a scout run that mostly failed keeps a larger stored role list.

`tools/ladder_role_scout.py` exited 1 or 75 when calls failed (RM-510), but by
then it had already written its thin lists over `data/ladder_role_mains.json`,
which `tools/timeline_ingest.py --source ladder` reads.

A player is a distinct `riot_id` that reader can use. Both lists are counted as
stored, so after `--top` and over every tier of the run.

Fully offline: the Riot calls are stubbed. All ids are synthetic.
"""
from __future__ import annotations

import io
import json
from contextlib import redirect_stdout

import pytest

from core import riot_api as RA
from core import riot_retry
from tools import ladder_role_scout as lrs


def _stored(players: int, **top) -> bytes:
    rows = [{"riot_id": f"Old{i}#NA1", "lp": 1} for i in range(players)]
    return json.dumps({"tiers": "challenger", **top,
                       "roles": {"TOP": rows[::2], "MID": rows[1::2]}}).encode()


def _lose(outcome: str):
    RA._record_outcome(outcome)


class _Riot:
    """Account i has one ranked game, `Mi`, in which it plays TOP."""

    def __init__(self, accounts: int, lost_ids: int = 0, lost_games: int = 0,
                 outcome: str = "not_found") -> None:
        self.accounts, self.outcome = accounts, outcome
        self.lost_ids, self.lost_games = lost_ids, lost_games
        self.no_games = False

    def call(self, endpoint, url, rate_limit_timeout_s=5.0):
        del rate_limit_timeout_s
        RA._record_outcome("ok")
        if endpoint == "league_v4":
            return {"entries": [{"puuid": f"P{i}", "leaguePoints": 900 - i}
                                for i in range(self.accounts)]}
        i = int(url.split("/by-puuid/P")[1].split("/")[0])
        if i < self.lost_ids:
            return _lose(self.outcome)
        return [] if self.no_games else [f"M{i}"]

    def get_match(self, mid):
        i = int(mid[1:])
        # Games are lost from the top end, so they do not overlap lost ids.
        if i >= self.accounts - self.lost_games:
            return _lose(self.outcome)
        RA._record_outcome("ok")
        return {"info": {"participants": [
            {"puuid": f"P{i}", "teamPosition": "TOP",
             "riotIdGameName": f"New{i}", "riotIdTagline": "NA1"}]}}


@pytest.fixture
def scout(tmp_path, monkeypatch):
    monkeypatch.setattr(riot_retry, "_sleep", lambda _s: None)
    monkeypatch.setattr(lrs, "_MIN_INTERVAL_S", 0.0)
    out = tmp_path / "roles.json"

    def run(riot: _Riot, stored: bytes | None, *flags: str):
        if stored is not None:
            out.write_bytes(stored)
        monkeypatch.setattr(RA, "_call", riot.call)
        monkeypatch.setattr(RA, "get_match", riot.get_match)
        with redirect_stdout(io.StringIO()) as buf:
            code = lrs.main(["--out", str(out), *flags])
        return code, out.read_bytes(), buf.getvalue()

    return run


def _new_players(raw: bytes) -> int:
    rows = json.loads(raw)["roles"]["TOP"]
    assert all(r["riot_id"].startswith("New") for r in rows)
    return len(rows)


@pytest.mark.parametrize(("outcome", "code"), [
    ("not_found", 1), ("429", lrs.EX_TEMPFAIL)])
@pytest.mark.parametrize("lost", [{"lost_ids": 3}, {"lost_games": 3}])
def test_mostly_failed_run_keeps_the_larger_stored_list(scout, lost, outcome, code):
    before = _stored(3)
    got, raw, text = scout(_Riot(5, outcome=outcome, **lost), before)
    assert got == code
    assert raw == before
    assert "wrote " not in text
    (line,) = [ln for ln in text.splitlines() if ln.startswith("KEPT ")]
    assert "most calls failed" in line
    assert "2 players found" in line
    assert "3 stored" in line


@pytest.mark.parametrize(("riot", "stored", "kept"), [
    (_Riot(5, lost_ids=1), 100, 4),                # a few failures (RM-510)
    (_Riot(5, lost_games=1), 100, 4),
    (_Riot(4, lost_ids=2), 100, 2),                # as many failed as good
    (_Riot(4, lost_games=2), 100, 2),
    (_Riot(5, lost_ids=3), 2, 2),                  # the stored list is no larger
    (_Riot(5, lost_games=3), 1, 2),
])
def test_other_runs_with_failures_still_write(scout, riot, stored, kept):
    code, raw, text = scout(riot, _stored(stored))
    assert code == 1
    assert _new_players(raw) == kept
    assert "KEPT" not in text
    assert "wrote " in text


def test_a_small_clean_run_still_replaces_a_larger_list(scout):
    code, raw, _ = scout(_Riot(2), _stored(100))
    assert code == 0
    assert _new_players(raw) == 2


@pytest.mark.parametrize("stored", [
    None, b"", b"{", b"\xff\xfe", b"[]", b"3", b"{}", b"[" * 200_000,
    b'{"roles": null}', b'{"roles": []}', b'{"roles": {"TOP": null}}',
    b'{"roles": {"TOP": ["x", null, {}, {"riot_id": null}, {"riot_id": 7}]}}',
    # Rows the reader skips, and one player under three rows.
    b'{"roles": {"TOP": [{"riot_id": ""}, {"riot_id": "NoTag"}, {"riot_id": "x"}]}}',
    b'{"roles": {"TOP": [{"riot_id": "Ab#X"}, {"riot_id": "ab#x"}],'
    b' "MID": [{"riot_id": "AB#X"}]}}',
])
def test_mostly_failed_run_is_written_when_nothing_larger_is_stored(scout, stored):
    code, raw, _ = scout(_Riot(5, lost_ids=3), stored)
    assert code == 1
    assert _new_players(raw) == 2


def test_a_stored_list_with_a_bom_is_counted(scout):
    before = b"\xef\xbb\xbf" + _stored(3)
    _, raw, _ = scout(_Riot(5, lost_ids=3), before)
    assert raw == before


def test_players_are_counted_after_top(scout):
    """4 of 9 accounts arrive; --top decides how many of them would be stored."""
    before = _stored(3)
    _, raw, _ = scout(_Riot(9, lost_ids=5), before, "--top", "2")
    assert raw == before
    _, raw, _ = scout(_Riot(9, lost_ids=5), before, "--top", "3")
    assert _new_players(raw) == 3


def test_a_stored_list_from_other_tiers_counts_the_same(scout):
    before = _stored(3, tiers="challenger,grandmaster")
    _, raw, _ = scout(_Riot(5, lost_ids=3), before, "--tiers", "challenger")
    assert raw == before


@pytest.mark.parametrize("stored", [1, 100])
def test_a_run_without_players_never_empties_a_stored_list(scout, stored):
    """No call failed, so RM-510 alone would have said 0."""
    riot = _Riot(3)
    riot.no_games = True
    before = _stored(stored)
    code, raw, text = scout(riot, before)
    assert code == 1
    assert raw == before
    (line,) = [ln for ln in text.splitlines() if ln.startswith("KEPT ")]
    assert "no player has a main role" in line


def test_a_run_without_players_keeps_the_tempfail_code(scout):
    riot = _Riot(3, lost_ids=1, outcome="429")
    riot.no_games = True
    before = _stored(1)
    code, raw, _ = scout(riot, before)
    assert code == lrs.EX_TEMPFAIL
    assert raw == before


def test_a_run_without_players_is_written_when_nothing_is_stored(scout):
    riot = _Riot(3)
    riot.no_games = True
    code, raw, _ = scout(riot, None)
    assert code == 0
    assert _new_players(raw) == 0
