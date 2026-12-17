"""True-audit re-pass (s144 cycle 560) of coaches/sr_user_builds.py.

The store was first audited 2026-08-30 (lane 8 cycle 22,
tests/test_sr_user_builds_lane8_cycle22.py). Its docstring says hand-edits
of data/daemon_slayer/user_builds.json land without a restart, and its
records feed the live champ-select chooser (dashboard/routes_loadout.py
`_serve_loadout_list_post` merge loop and `_resolve_user_build`) and the
rune-page model (coaches/rune_pages.py). Each test below was RED against
the pre-fix module and names its finding:

  S144-T-2214 format_for_display RAISED on a malformed stored record (items
      a number, runes a list, minor runes a number, a non-str label)
      instead of returning None as its docstring promises. The list merge
      loop runs under one try, so one bad record hid EVERY user build after
      it from the chooser.
  S144-T-2215 a summoner-spell pair holding Infinity (json.loads accepts
      it in a POST body or a hand-edit) raised OverflowError out of add()
      (a 500) and out of format_for_display; a bool spell was stored as
      spell id 1; a junk stored created_at raised out of update().
  S144-T-2216 role was the one free-form field W5 left uncapped, and a
      non-str item (a dict, a number) was stored as its Python repr.
  S144-T-2217 a hand-edited store saved with a UTF-8 BOM (what PowerShell
      5.1 and Notepad write) failed to parse and was QUARANTINED, so every
      build vanished from the chooser.
  S144-T-2218 a transient read error (a sharing violation while an editor
      or scanner holds the file) was treated as corruption: the healthy
      store was renamed aside.
  S144-T-2219 a store whose "champions" is not an object raised
      AttributeError out of list_for / add / update / delete, and a
      per-champion value that is not a list raised out of add().
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from coaches import loadout_resolver
from coaches import sr_user_builds as ub

_GOOD = {
    "id": "aabbccdd",
    "label": "crit max",
    "mode": "sr",
    "role": "BOTTOM",
    "runes": {"keystone": "Lethal Tempo", "primary": "Precision",
              "secondary": "Domination"},
    "summoner_spells": [4, 21],
    "items": ["Infinity Edge", "Berserker's Greaves"],
}


@pytest.fixture
def store(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "user_builds.json"
    monkeypatch.setattr(ub, "_STORE_PATH", path)
    ub.clear_cache()
    yield path
    ub.clear_cache()


@pytest.fixture
def fake_ids(monkeypatch):
    # Deterministic item ids, so no test depends on the DDragon mirror.
    monkeypatch.setattr(loadout_resolver, "_resolve_item_ids",
                        lambda items, mode: [f"id{i}" for i, _ in enumerate(items)])


def _seed(path: Path, doc) -> None:
    path.write_bytes(json.dumps(doc).encode("utf-8"))
    ub.clear_cache()


def _quarantined(path: Path) -> list:
    return sorted(p.name for p in path.parent.glob("user_builds.corrupt-*"))


# --- S144-T-2214 ------------------------------------------------------------

@pytest.mark.parametrize("bad", [
    {**_GOOD, "items": 5},
    {**_GOOD, "items": "Infinity Edge"},
    {**_GOOD, "items": {"Infinity Edge": 1}},
    {**_GOOD, "items": [None, 7, {"a": 1}, "  "]},
    {**_GOOD, "runes": ["Lethal Tempo"]},
    {**_GOOD, "runes": "Lethal Tempo"},
    {**_GOOD, "label": 5},
    {**_GOOD, "label": ["crit"]},
    {**_GOOD, "label": "   "},
    {**_GOOD, "id": 5},
], ids=["items-int", "items-str", "items-dict", "items-no-str", "runes-list",
        "runes-str", "label-int", "label-list", "label-blank", "id-int"])
def test_malformed_record_is_none_not_a_raise(bad, fake_ids):
    assert ub.format_for_display(bad) is None


def test_junk_minor_runes_and_items_are_dropped_not_raised(fake_ids):
    rec = {**_GOOD, "items": ["Infinity Edge", 7, None, " ", "Bloodthirster"],
           "runes": {**_GOOD["runes"], "minor_primary": 5,
                     "minor_secondary": ["Taste of Blood", 3]}}
    shaped = ub.format_for_display(rec)
    assert shaped["build_path"] == ["Infinity Edge", "Bloodthirster"]
    assert shaped["runes"]["minor_primary"] == []
    assert shaped["runes"]["minor_secondary"] == ["Taste of Blood"]


def test_one_bad_record_no_longer_hides_the_later_user_builds(fake_ids,
                                                              monkeypatch):
    from dashboard import routes_loadout as rt

    later = {**_GOOD, "id": "11223344", "label": "later build"}
    monkeypatch.setattr(ub, "list_for",
                        lambda champ: [{**_GOOD, "runes": ["x"]}, later])

    class _H:
        path = ""
        sent = None

        def _send(self, status, body, ctype):
            self.sent = (status, body)

    h = _H()
    rt._serve_loadout_list_post(h, {"champion": "Caitlyn", "mode": "sr"})
    assert h.sent[0] == 200
    keys = [v["key"] for v in json.loads(h.sent[1])["variants"]]
    assert "userbuild_11223344" in keys


# --- S144-T-2215 ------------------------------------------------------------

@pytest.mark.parametrize("spells", [
    [float("inf"), 4], [4, float("-inf")], [True, 4], [4, False],
    [float("nan"), 4], [10 ** 400, 4], [10 ** 9, 4], [4, 0], [-4, 14],
], ids=["inf", "neg-inf", "true", "false", "nan", "huge", "past-cap", "zero",
        "negative"])
def test_junk_spell_pair_falls_back_on_add(store, spells):
    new_id = ub.add("Caitlyn", {**_GOOD, "summoner_spells": spells})
    (rec,) = ub.list_for("Caitlyn")
    assert rec["id"] == new_id
    assert rec["summoner_spells"] == [4, 14]


@pytest.mark.parametrize("spells", [[float("inf"), 4], [True, 4], [10 ** 400, 4]],
                         ids=["inf", "true", "huge"])
def test_junk_stored_spell_pair_falls_back_on_display(spells, fake_ids):
    shaped = ub.format_for_display({**_GOOD, "summoner_spells": spells})
    assert shaped["summoner_spells"] == [4, 14]


def test_a_real_spell_pair_still_round_trips(store, fake_ids):
    ub.add("Caitlyn", {**_GOOD, "summoner_spells": [4, 21]})
    (rec,) = ub.list_for("Caitlyn")
    assert rec["summoner_spells"] == [4, 21]
    assert ub.format_for_display(rec)["summoner_spells"] == [4, 21]


@pytest.mark.parametrize("created", ["abc", float("inf"), [1], {"a": 1}, True],
                         ids=["str", "inf", "list", "dict", "bool"])
def test_junk_stored_created_at_does_not_break_update(store, created):
    _seed(store, {"champions": {"Caitlyn": [{**_GOOD, "created_at": created}]},
                  "_schema_version": 1})
    assert ub.update("Caitlyn", _GOOD["id"], {"notes": "edited"}) is True
    (rec,) = ub.list_for("Caitlyn")
    assert rec["notes"] == "edited"
    assert isinstance(rec["created_at"], int)
    assert not isinstance(rec["created_at"], bool)


def test_a_real_created_at_survives_update(store):
    _seed(store, {"champions": {"Caitlyn": [{**_GOOD, "created_at": 1746345600}]},
                  "_schema_version": 1})
    assert ub.update("Caitlyn", _GOOD["id"], {"notes": "edited"}) is True
    assert ub.list_for("Caitlyn")[0]["created_at"] == 1746345600


# --- S144-T-2216 ------------------------------------------------------------

def test_role_is_capped_like_every_other_free_form_field(store):
    ub.add("Caitlyn", {**_GOOD, "role": "b" * 100000})
    (rec,) = ub.list_for("Caitlyn")
    assert len(rec["role"]) <= ub.MAX_ROLE_LEN


def test_non_string_items_are_dropped_not_stored_as_a_repr(store):
    ub.add("Caitlyn", {**_GOOD, "items": ["Infinity Edge", {"a": 1}, 3031,
                                         True, "  ", " Bloodthirster "]})
    (rec,) = ub.list_for("Caitlyn")
    assert rec["items"] == ["Infinity Edge", "Bloodthirster"]


# --- S144-T-2217 ------------------------------------------------------------

def test_a_bom_prefixed_hand_edit_is_read_not_quarantined(store):
    doc = {"champions": {"Caitlyn": [_GOOD]}, "_schema_version": 1}
    store.write_bytes(b"\xef\xbb\xbf" + json.dumps(doc).encode("utf-8"))
    ub.clear_cache()
    assert [b["id"] for b in ub.list_for("Caitlyn")] == [_GOOD["id"]]
    assert _quarantined(store) == []
    assert store.exists()


# --- S144-T-2218 ------------------------------------------------------------

def test_a_transient_read_error_never_quarantines_the_store(store, monkeypatch):
    _seed(store, {"champions": {"Caitlyn": [_GOOD]}, "_schema_version": 1})
    real_read = Path.read_text

    def _locked(self, *a, **kw):
        if self == store:
            raise PermissionError(13, "sharing violation")
        return real_read(self, *a, **kw)

    monkeypatch.setattr(Path, "read_text", _locked)
    with pytest.raises(OSError, match="sharing violation"):
        ub.list_for("Caitlyn")
    with pytest.raises(OSError, match="sharing violation"):
        ub.add("Caitlyn", {**_GOOD, "label": "second"})
    assert _quarantined(store) == []
    monkeypatch.setattr(Path, "read_text", real_read)
    # The healthy store is untouched: the read error neither moved it aside
    # nor let add() write a one-build store over it.
    assert [b["id"] for b in ub.list_for("Caitlyn")] == [_GOOD["id"]]


def test_a_store_removed_mid_read_reads_as_empty(store, monkeypatch):
    _seed(store, {"champions": {"Caitlyn": [_GOOD]}, "_schema_version": 1})

    def _gone(self, *a, **kw):
        raise FileNotFoundError(2, "gone")

    monkeypatch.setattr(Path, "read_text", _gone)
    assert ub.list_for("Caitlyn") == []
    assert _quarantined(store) == []


def test_real_corruption_is_still_quarantined(store):
    store.write_bytes(b"{not json")
    ub.clear_cache()
    assert ub.list_for("Caitlyn") == []
    assert len(_quarantined(store)) == 1


# --- S144-T-2219 ------------------------------------------------------------

@pytest.mark.parametrize("champs", [["Caitlyn"], "Caitlyn", 5],
                         ids=["list", "str", "int"])
def test_non_object_champions_is_quarantined_not_raised(store, champs):
    _seed(store, {"champions": champs, "_schema_version": 1})
    assert ub.list_for("Caitlyn") == []
    assert len(_quarantined(store)) == 1
    # The operator's bytes are preserved and the next add starts clean.
    assert ub.add("Caitlyn", dict(_GOOD))
    assert len(ub.list_for("Caitlyn")) == 1


@pytest.mark.parametrize("value", [{"a": 1}, "builds", 5],
                         ids=["dict", "str", "int"])
def test_non_list_champion_value_refuses_add_and_reads_empty(store, value):
    _seed(store, {"champions": {"Caitlyn": value, "Jhin": [_GOOD]},
                  "_schema_version": 1})
    assert ub.list_for("Caitlyn") == []
    with pytest.raises(ub.BuildValidationError) as exc:
        ub.add("Caitlyn", dict(_GOOD))
    assert "Caitlyn" not in exc.value.public_message
    # Nothing was written: the hand-edited value and the other champion stay.
    doc = json.loads(store.read_text(encoding="utf-8"))
    assert doc["champions"]["Caitlyn"] == value
    assert ub.update("Caitlyn", "aabbccdd", {"notes": "x"}) is False
    assert ub.delete("Caitlyn", "aabbccdd") is False
    assert [b["id"] for b in ub.list_for("Jhin")] == [_GOOD["id"]]
