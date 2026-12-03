"""S144-U-588 (closes S144-U-587): a user build's item ids are legal on the map.

coaches/sr_user_builds.format_for_display resolved a saved build's item
NAMES with coaches.loadout_resolver._resolve_item_ids(items) and no mode, so
each name became whichever DDragon id carrying it came last in the file. A
base item and its mode mirror share one display name and only the id carries
legality (LEDGER item-951), so an SR user build naming Warmog's Armor or
Overlord's Bloodmail resolved to the Arena mirrors 443083 / 447111. Those ids
reached the champ-select build chooser (/api/loadout/list merges user builds
into EVERY champ-select mode as "userbuild_<id>" rows) and the LCU item-set
push (/api/loadout/apply -> routes_loadout._resolve_user_build). S144-U-585
made the curated-loadout path mode-aware; this is its user-build sibling.

Ruling: format_for_display takes a keyword mode_key, default "sr" (the store
is SR-authored, coaches/sr_user_builds._normalize_record writes mode "sr"),
and resolves with it; a mode with no map (tft, "") falls back to "sr". Both
route call sites pass the request's mode, so a user build offered in an ARAM
or Arena champ select serves and pushes that map's ids. A name with no
same-name id legal on the map keeps the mode-blind id (the resolver's rule).
"""
from __future__ import annotations

import json
from unittest import mock

import pytest

import coaches.loadout_resolver as lr
from coaches import sr_user_builds as ub
from dashboard import routes_loadout as rt

_UID = "0a1b2c3d"
_REC = {
    "id": _UID,
    "label": "tank test",
    "mode": "sr",
    "role": "TOP",
    "runes": {
        "keystone": "Grasp of the Undying",
        "primary": "Resolve",
        "secondary": "Precision",
    },
    "summoner_spells": [4, 12],
    "items": ["Warmog's Armor", "Overlord's Bloodmail", "Trinity Force"],
}


@pytest.fixture()
def synthetic_items(tmp_path, monkeypatch):
    # Ids in the order that made the mode-blind index pick the mirror (last
    # wins); maps copied from DDragon 16.22.1 for these exact ids.
    data = {
        "3083": {"name": "Warmog's Armor", "maps": {"11": True, "12": True, "30": False}},
        "443083": {"name": "Warmog's Armor", "maps": {"11": False, "12": False, "30": True}},
        "2501": {"name": "Overlord's Bloodmail", "maps": {"11": True, "12": True, "30": False}},
        "447111": {"name": "Overlord's Bloodmail", "maps": {"11": False, "12": False, "30": True}},
        "3078": {"name": "Trinity Force", "maps": {"11": True, "12": True, "30": False}},
        "223078": {"name": "Trinity Force", "maps": {"11": False, "12": False, "30": True}},
    }
    path = tmp_path / "ddragon_items.json"
    path.write_text(json.dumps({"data": data}), encoding="utf-8")
    monkeypatch.setattr(lr, "_DDRAGON_ITEMS", path)
    monkeypatch.setattr(lr, "_items_by_name_cache", None)
    monkeypatch.setattr(lr, "_item_ids_by_name_cache", None, raising=False)
    return data


_SR = ["3083", "2501", "3078"]
_ARENA = ["443083", "447111", "223078"]


def test_default_resolves_the_sr_ids(synthetic_items):
    shaped = ub.format_for_display(dict(_REC))
    assert shaped["item_ids"] == _SR
    ids = [e["id"] for slot in ("start", "core") for e in shaped["item_skeleton"][slot]]
    assert ids == _SR


@pytest.mark.parametrize(
    ("mode_key", "want"),
    [("sr", _SR), ("aram", _SR), ("arena", _ARENA), ("tft", _SR), ("", _SR)],
)
def test_mode_key_picks_the_map_legal_id(synthetic_items, mode_key, want):
    assert ub.format_for_display(dict(_REC), mode_key=mode_key)["item_ids"] == want


class _Handler:
    def __init__(self) -> None:
        self.status = None
        self.body = b""

    def _send(self, status, body, _ct) -> None:
        self.status = status
        self.body = body


@pytest.mark.parametrize(("mode", "want"), [("sr", _SR), ("aram", _SR), ("arena", _ARENA)])
def test_loadout_list_user_row_serves_the_modes_ids(synthetic_items, mode, want):
    h = _Handler()
    with mock.patch("coaches.sr_user_builds.list_for", return_value=[dict(_REC)]), \
            mock.patch.object(lr, "list_variants", return_value=[]), \
            mock.patch.object(lr, "default_variant", return_value=None):
        rt._serve_loadout_list_post(h, {"champion": "Garen", "mode": mode})
    assert h.status == 200
    rows = [v for v in json.loads(h.body)["variants"] if v.get("is_user")]
    assert [r["key"] for r in rows] == ["userbuild_" + _UID]
    assert rows[0]["item_ids"] == want


@pytest.mark.parametrize(("mode", "want"), [("sr", _SR), ("aram", _SR), ("arena", _ARENA)])
def test_apply_pushes_the_modes_ids(synthetic_items, mode, want):
    with mock.patch("coaches.sr_user_builds.list_for", return_value=[dict(_REC)]):
        out = rt._resolve_user_build("Garen", "userbuild_" + _UID, mode, None)
    assert out["ok"]
    ids = [it["id"] for it in out["item_cmd"]["blocks"][0]["items"]]
    assert ids == want


def test_real_ddragon_sr_build_is_map_11_legal():
    # Over the committed DDragon file: the two names the filing measured
    # resolving to Arena mirrors resolve to SR-legal ids by default.
    lr._items_by_name_cache = None
    shaped = ub.format_for_display(
        {"label": "x", "items": ["Warmog's Armor", "Overlord's Bloodmail"]})
    data = json.loads(lr._DDRAGON_ITEMS.read_text(encoding="utf-8"))["data"]
    assert len(shaped["item_ids"]) == 2
    for iid in shaped["item_ids"]:
        assert data[iid]["maps"]["11"] is True, iid
