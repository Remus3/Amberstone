"""S144-P-1362: a damaged data file no longer fails the champ-select routes.

`dashboard/routes_pickban.py` builds four lookup maps from two JSON files. The
readers caught only a missing file and a file cut short. A bad byte or a
too-deep file raised, so the counter-picks and damage-mix routes answered 500.
A file that parses but is not an object gave an empty map that was then kept
until the next restart, even after the file was repaired.

Each of those files now gives an empty map, and the next call reads the file
again.
"""
from __future__ import annotations

import pytest

from dashboard import routes_pickban as rp

_GOOD = {
    "_COUNTERS_PATH": b'{"counters": {"Ahri": ["Zed"]}}',
    "_DDRAGON_CHAMPS_PATH": (
        b'{"data": {"Ahri": {"id": "Ahri", "key": "103", "name": "Ahri",'
        b' "info": {"attack": 3, "magic": 8}},'
        b' "Zed": {"id": "Zed", "key": "238", "name": "Zed",'
        b' "info": {"attack": 9, "magic": 1}}}}'
    ),
}
_LOADERS = {
    "_load_counters_index": ("_COUNTERS_PATH", {"ahri": ["Zed"]}),
    "_load_champ_name_to_id": ("_DDRAGON_CHAMPS_PATH", {"ahri": 103, "zed": 238}),
    "_load_champ_id_to_name": ("_DDRAGON_CHAMPS_PATH", {103: "Ahri", 238: "Zed"}),
    "_load_champ_id_to_info": ("_DDRAGON_CHAMPS_PATH", {103: (3, 8), 238: (9, 1)}),
}
_DAMAGED = {
    "cut short": b'{"data": {"Ahri": ',
    "empty": b"",
    "nul bytes": b"\x00" * 64,
    "bad byte": b'{"data": "\xff", "counters": "\xff"}',
    "too deep": b"[" * 200_000,
    "a list": b"[1, 2]",
    "a string": b'"Ahri"',
    "a number": b"7",
    "null": b"null",
    "the map is a list": b'{"data": [1], "counters": [1]}',
    "the map is null": b'{"data": null, "counters": null}',
}
_damaged = pytest.mark.parametrize("raw", _DAMAGED.values(), ids=_DAMAGED.keys())


@pytest.fixture(autouse=True)
def data_files(tmp_path, monkeypatch):
    """Point both paths at good scratch files and start with empty caches."""
    files = {}
    for attr, raw in _GOOD.items():
        files[attr] = tmp_path / f"{attr}.json"
        files[attr].write_bytes(raw)
        monkeypatch.setattr(rp, attr, files[attr])
    for cache in ("_COUNTERS_INDEX", "_CHAMP_NAME_TO_ID", "_CHAMP_ID_TO_NAME",
                  "_CHAMP_ID_TO_INFO"):
        monkeypatch.setattr(rp, cache, None)
    return files


@_damaged
@pytest.mark.parametrize("loader", _LOADERS)
def test_a_damaged_file_gives_an_empty_map_until_it_is_repaired(
        data_files, loader, raw) -> None:
    attr, expected = _LOADERS[loader]
    data_files[attr].write_bytes(raw)
    assert getattr(rp, loader)() == {}
    data_files[attr].write_bytes(_GOOD[attr])
    assert getattr(rp, loader)() == expected


@pytest.mark.parametrize("loader", _LOADERS)
def test_a_good_file_is_read_once(data_files, loader) -> None:
    attr, expected = _LOADERS[loader]
    assert getattr(rp, loader)() == expected
    data_files[attr].unlink()
    assert getattr(rp, loader)() == expected


def test_a_champion_file_with_no_data_key_is_still_read_whole(data_files) -> None:
    data_files["_DDRAGON_CHAMPS_PATH"].write_bytes(
        b'{"Ahri": {"id": "Ahri", "key": "103", "name": "Ahri"}}')
    assert rp._load_champ_id_to_name() == {103: "Ahri"}


class _Handler:
    """Takes the place of the request handler and keeps what was sent."""

    def __init__(self, path: str) -> None:
        self.path = path


@_damaged
@pytest.mark.parametrize("attr", _GOOD)
@pytest.mark.parametrize(("serve", "path"), [
    (rp._serve_counter_picks, "/api/champ-select/counter-picks?enemies=103"),
    (rp._serve_team_damage_mix, "/api/champ-select/team-damage-mix?team_ids=103"),
], ids=["counter-picks", "team-damage-mix"])
def test_the_route_answers_200_beside_a_damaged_file(
        data_files, monkeypatch, serve, path, attr, raw) -> None:
    sent = []
    monkeypatch.setattr(rp, "_send_json", lambda _h, code, payload:
                        sent.append((code, payload["ok"])))
    data_files[attr].write_bytes(raw)
    serve(_Handler(path))
    assert sent == [(200, True)]
