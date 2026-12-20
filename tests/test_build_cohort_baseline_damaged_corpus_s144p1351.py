"""tools/build_cohort_baseline.py: a damaged or missing corpus (S144-P-1351).

The tool replaces a TRACKED file. A run that found no usable row used to
write an empty table over it, and one unreadable sidecar ended the build.
Every match id here is synthetic.
"""
from __future__ import annotations

import json

import pytest

from core import riot_api
from tools import build_cohort_baseline as bcb

_POSITIONS = ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY")
_EARLIER = b'{"roles": {"TOP": {"kills": {"n": 99}}}}'


class _Cache:
    """Answers every match id with the same clean ten-seat match."""

    @staticmethod
    def get_immutable(_key):
        seats = [{"participantId": i + 1, "teamPosition": _POSITIONS[i % 5]}
                 for i in range(10)]
        return {"info": {"gameDuration": 1800, "participants": seats}}


def _sidecar_bytes() -> bytes:
    player = {"TIME_PLAYED": "1800", "CHAMPIONS_KILLED": "5"}
    return json.dumps({"players": [player] * 10}).encode()


@pytest.fixture
def corpus(tmp_path, monkeypatch):
    """Ten good games: 20 rows a role, the fewest that build a table."""
    monkeypatch.setattr(riot_api, "get_cache", _Cache)
    stats = tmp_path / "corpus" / "players" / "TOP" / "A-B" / "stats"
    stats.mkdir(parents=True)
    for i in range(10):
        (stats / f"XX1_{i}.json").write_bytes(_sidecar_bytes())
    return stats


def _run(tmp_path):
    out = tmp_path / "out.json"
    out.write_bytes(_EARLIER)
    rc = bcb.main(["--root", str(tmp_path / "corpus"), "--out", str(out)])
    return rc, out.read_bytes()


def test_a_good_corpus_is_written(tmp_path, corpus):
    rc, raw = _run(tmp_path)
    blob = json.loads(raw)
    assert rc == 0
    assert (blob["matches"], blob["player_rows"]) == (10, 100)
    assert blob["roles"]["TOP"]["kills"]["n"] == 20


@pytest.mark.parametrize("bad", [
    b'{"players": ["\xff"]}',
    b"[" * 200_000,
    b"{",
    b"[]",
    b"null",
    b'{"players": 7}',
    b'{"players": {"a": 1}}',
    b"{}",
], ids=["bad-byte", "too-deep", "cut-short", "list", "null",
        "players-int", "players-object", "no-players"])
def test_one_bad_sidecar_is_counted_and_the_rest_are_built(
        tmp_path, corpus, capsys, bad):
    (corpus / "XX1_99.json").write_bytes(bad)
    rc, raw = _run(tmp_path)
    blob = json.loads(raw)
    assert rc == 0
    # The bad game is not one of the matches the tables were built from.
    assert (blob["matches"], blob["player_rows"]) == (10, 100)
    assert "unreadable=1" in capsys.readouterr().out


def test_a_sidecar_with_a_byte_order_mark_is_read(tmp_path, corpus):
    (corpus / "XX1_99.json").write_bytes(b"\xef\xbb\xbf" + _sidecar_bytes())
    _rc, raw = _run(tmp_path)
    assert json.loads(raw)["player_rows"] == 110


@pytest.mark.parametrize("keep", [0, 9], ids=["no-game", "under-20-rows"])
def test_a_run_with_no_table_leaves_the_earlier_file(
        tmp_path, corpus, capsys, keep):
    for path in sorted(corpus.glob("*.json"))[keep:]:
        path.unlink()
    rc, raw = _run(tmp_path)
    assert (rc, raw) == (1, _EARLIER)
    assert "nothing written" in capsys.readouterr().out
