"""/api/ds-profile follows a DDragon mirror refresh without a restart (S144-Q-236).

Defect (measured at lane/queue cfafd8db6): ``dashboard/routes_ds_profile.py``
``_load_id_to_slug`` memoized ``data/meta/ddragon_champions.json`` in the
module global ``_ID_TO_SLUG`` for the process lifetime, a failed read
included (an empty map). ``_axis_maxima`` then took its champion universe
from that map and memoized the result forever too, so a first request that
met a missing or torn mirror computed every axis maximum over ZERO
champions: each maximum stayed at the 1e-9 floor and every axis with a
positive score answered ``pct`` 100 / ``tier`` HIGH, cached until a
restart. A mirror refresh that added a champion was never seen either.

The eight scorers this route aggregates are code-only registries (no DS
``current.txt`` read on the route's call path: no item ids are passed), so
the DS patch flip half of S144-Q-236 does not reach this route; only the
DDragon mirror does. The routes_ds_sweep id-map fix of this row is the shape
copied here.

Contract pinned here:
  * the id->slug map is re-read when its file changes, read once while the
    file is unchanged, a missing file is retried once it appears, and a torn
    rewrite or a removal keeps the loaded map;
  * the leaguewide axis maxima are recomputed when the champion universe
    changes and computed once while it does not;
  * with no champion universe and nothing computed, the maxima refuse
    (the route answers its fixed 503 and caches nothing) instead of
    memoizing the floor; once the mirror appears the route recovers.

ASCII only - use " - " for a clause break (repo hard rule).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from dashboard import routes_ds_profile as rt

_GAREN = ("86", "Garen")
_VAYNE = ("67", "Vayne")


class _StubHandler:
    def __init__(self, path: str) -> None:
        self.path = path
        self.status: int | None = None
        self.body: bytes = b""

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.status = status
        self.body = body

    def parsed(self) -> dict:
        return json.loads(self.body.decode("utf-8"))


def _get(path: str) -> _StubHandler:
    h = _StubHandler(path)
    rt._serve_ds_profile(h)
    return h


def _write_champs(path: Path, entries: dict[str, str], stamp_ns: int) -> None:
    doc = {"data": {slug: {"key": key, "id": slug}
                    for key, slug in entries.items()}}
    path.write_bytes(json.dumps(doc).encode("utf-8"))
    os.utime(path, ns=(stamp_ns, stamp_ns))


def _heads(slug: str) -> dict[str, float]:
    return rt._headlines(rt._compute_results(slug, "SR"))


@pytest.fixture
def champs_file(tmp_path, monkeypatch):
    path = tmp_path / "ddragon_champions.json"
    monkeypatch.setattr(rt, "_DDRAGON_CHAMPIONS", path, raising=False)
    monkeypatch.setattr(rt, "_ID_TO_SLUG", None)
    monkeypatch.setattr(rt, "_ID_TO_SLUG_SIG", None, raising=False)
    monkeypatch.setattr(rt, "_AXIS_MAX", None)
    monkeypatch.setattr(rt, "_AXIS_MAX_SLUGS", None, raising=False)
    rt._reset_caches()
    yield path
    rt._reset_caches()


# --- the champion id -> slug map ------------------------------------------


def test_id_map_reloads_when_the_file_changes(champs_file):
    _write_champs(champs_file, {"1": "Annie"}, 1_700_000_000_000_000_000)
    assert rt._load_id_to_slug() == {1: "Annie"}
    _write_champs(champs_file, {"1": "Annie", "950": "Newchamp"},
                  1_700_000_100_000_000_000)
    assert rt._load_id_to_slug() == {1: "Annie", 950: "Newchamp"}
    assert rt._resolve_champion("950") == "Newchamp"


def test_id_map_read_once_while_file_unchanged(champs_file):
    _write_champs(champs_file, {"1": "Annie"}, 1_700_000_000_000_000_000)
    a = rt._load_id_to_slug()
    # Same size, same mtime, different bytes: the signature says unchanged,
    # so the loaded map is served without a re-read.
    _write_champs(champs_file, {"2": "Bnnie"}, 1_700_000_000_000_000_000)
    b = rt._load_id_to_slug()
    assert a is b
    assert b == {1: "Annie"}


def test_id_map_missing_file_retried_once_it_appears(champs_file):
    assert rt._load_id_to_slug() == {}
    _write_champs(champs_file, {"1": "Annie"}, 1_700_000_000_000_000_000)
    assert rt._load_id_to_slug() == {1: "Annie"}


def test_id_map_torn_rewrite_keeps_loaded_map(champs_file):
    _write_champs(champs_file, {"1": "Annie"}, 1_700_000_000_000_000_000)
    loaded = rt._load_id_to_slug()
    champs_file.write_bytes(b'{"data": {"Ann')
    os.utime(champs_file, ns=(1_700_000_100_000_000_000,) * 2)
    assert rt._load_id_to_slug() is loaded
    champs_file.unlink()
    assert rt._load_id_to_slug() is loaded


def test_id_map_path_is_the_ddragon_mirror():
    expected = (Path(rt.__file__).resolve().parent.parent / "data" / "meta"
                / "ddragon_champions.json")
    configured = rt._DDRAGON_CHAMPIONS
    assert configured == expected


# --- the leaguewide axis maxima ---------------------------------------------


def test_axis_maxima_refuse_an_empty_universe(champs_file):
    with pytest.raises(RuntimeError):
        rt._axis_maxima()
    assert rt._AXIS_MAX is None


def test_axis_maxima_follow_the_champion_universe(champs_file):
    garen, vayne = _heads("Garen"), _heads("Vayne")
    # Precondition: Vayne raises at least one axis maximum over Garen alone.
    assert any(vayne[k] > max(garen[k], rt._AXIS_MAX_EPSILON) for k in garen)
    _write_champs(champs_file, dict([_GAREN]), 1_700_000_000_000_000_000)
    only_garen = rt._axis_maxima()
    assert only_garen == {k: max(v, rt._AXIS_MAX_EPSILON)
                          for k, v in garen.items()}
    _write_champs(champs_file, dict([_GAREN, _VAYNE]),
                  1_700_000_100_000_000_000)
    both = rt._axis_maxima()
    assert both == {k: max(garen[k], vayne[k], rt._AXIS_MAX_EPSILON)
                    for k in garen}


def test_axis_maxima_computed_once_while_universe_unchanged(champs_file,
                                                           monkeypatch):
    _write_champs(champs_file, dict([_GAREN, _VAYNE]),
                  1_700_000_000_000_000_000)
    calls: list[str] = []
    real = rt._compute_results

    def _counting(champion, mode):
        calls.append(champion)
        return real(champion, mode)

    monkeypatch.setattr(rt, "_compute_results", _counting)
    first = rt._axis_maxima()
    assert sorted(calls) == ["Garen", "Vayne"]
    assert rt._axis_maxima() is first
    assert len(calls) == 2


def test_axis_maxima_keep_computed_when_map_read_fails_later(champs_file):
    _write_champs(champs_file, dict([_GAREN, _VAYNE]),
                  1_700_000_000_000_000_000)
    first = rt._axis_maxima()
    champs_file.write_bytes(b'{"data": {"Gar')
    os.utime(champs_file, ns=(1_700_000_100_000_000_000,) * 2)
    assert rt._axis_maxima() is first


# --- the route --------------------------------------------------------------


def test_route_with_no_universe_is_503_and_not_cached(champs_file):
    h = _get("/api/ds-profile?champion=Garen")
    assert h.status == 503
    body = h.parsed()
    assert body == {"ok": False, "error": "DS engine compute failed"}
    assert rt._CACHE == {}
    assert rt._AXIS_MAX is None


def test_route_recovers_when_the_mirror_appears(champs_file):
    assert _get("/api/ds-profile?champion=Garen").status == 503
    _write_champs(champs_file, dict([_GAREN, _VAYNE]),
                  1_700_000_000_000_000_000)
    h = _get("/api/ds-profile?champion=86")
    assert h.status == 200
    body = h.parsed()
    assert body["ok"] is True
    assert body["champion"] == "Garen"
    assert body["cached"] is False
    garen, vayne = _heads("Garen"), _heads("Vayne")
    want = {k: rt._pct(garen[k], max(garen[k], vayne[k], rt._AXIS_MAX_EPSILON))
            for k in garen}
    got = {a["key"]: a["pct"] for a in body["axes"]}
    assert got == want
    # Not the floor-poisoned answer: some positive axis is below 100.
    assert any(0 < p < 100 for p in got.values())
