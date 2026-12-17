"""tests/test_pickban_targets_true_audit_s144t550.py - lane 8 true-audit of
core/pickban_targets.py (s144 cycle 550; S144-T-2172, S144-T-2174..2177).

Every test points the reader at a temp DS tree (monkeypatched ``_DS_DIR`` and
``_CURRENT_TXT``), never at the committed tables.

- S144-T-2172: a patch is ASCII digits with no leading zero (one spelling,
  the ``core.ds_patch_resolver.is_patch_name`` rule). A current.txt first
  line of Arabic-Indic / fullwidth digits or ``016.23.1`` used to be taken
  as the active patch, so every lookup came back empty instead of falling
  back to the newest table.
- S144-T-2174: returned rows are DEEP copies; a nested value in a row no
  longer reaches the cache when the caller mutates it.
- S144-T-2175: the cache holds one parse per table FILE, not one per mode
  string (mode does not choose the file in v1).
- S144-T-2176: a table written with a UTF-8 BOM reads like one without.
- S144-T-2177: a table holding bytes that are not UTF-8 reads as no table
  (``{}`` / ``[]``) with one WARNING, instead of raising
  UnicodeDecodeError out of every lookup.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

import core.pickban_targets as pbt

_PATCH = "16.23.1"


def _db(extra: dict | None = None) -> dict:
    row = {"champion": "Zed", "net_swing": -0.5, "rel": 0.3}
    if extra:
        row.update(extra)
    return {
        "patch": _PATCH,
        "mode": "sr",
        "targets": {
            "Lux": {
                "counters": [row],
                "good_against": [
                    {"champion": "Garen", "net_swing": 0.6, "rel": 0.4}],
            },
        },
    }


def _write(ds: Path, patch: str, data: bytes) -> Path:
    d = ds / patch
    d.mkdir(parents=True, exist_ok=True)
    p = d / "pickban_targets.json"
    p.write_bytes(data)
    return p


def _json_bytes(payload: dict) -> bytes:
    return json.dumps(payload).encode("utf-8")


@pytest.fixture
def ds(tmp_path, monkeypatch):
    root = tmp_path / "data" / "daemon_slayer"
    root.mkdir(parents=True)
    monkeypatch.setattr(pbt, "_DS_DIR", root)
    monkeypatch.setattr(pbt, "_CURRENT_TXT", root / "current.txt")
    pbt._CACHE.clear()
    yield root
    pbt._CACHE.clear()


# --- S144-T-2172: one spelling per patch -----------------------------------

@pytest.mark.parametrize("line", [
    "\u0661\u0666.\u0662\u0663.\u0661",   # Arabic-Indic digits
    "\uff11\uff16.23.1",                  # fullwidth digits
    "016.23.1",                           # leading-zero alias
    "16.023.1",
])
def test_non_canonical_current_txt_falls_back_to_newest_table(ds, line):
    _write(ds, _PATCH, _json_bytes(_db()))
    (ds / "current.txt").write_bytes(line.encode("utf-8"))
    assert pbt._resolve_patch() == _PATCH
    assert [r["champion"] for r in pbt.counters_for("Lux")] == ["Zed"]


@pytest.mark.parametrize("patch", [
    "\u0661\u0666.\u0662\u0663.\u0661",
    "\uff11\uff16.23.1",
    "016.23.1",
])
def test_non_canonical_explicit_patch_reads_no_table(ds, patch):
    _write(ds, _PATCH, _json_bytes(_db()))
    assert pbt.load_pickban_targets(patch=patch) == {}
    assert pbt.counters_for("Lux", patch=patch) == []
    assert pbt._CACHE == {}


def test_patch_rule_is_the_shared_resolver_rule(ds):
    from core.ds_patch_resolver import is_patch_name
    for name in ("16.23.1", "16.22", "0.1.0", "016.23.1", "16.23.1.4",
                 "\u0661\u0666.1", "16..1", "", "999.999.999", "1000.1"):
        assert pbt._valid_patch(name) is is_patch_name(name), name


def test_canonical_current_txt_still_wins_over_newest(ds):
    _write(ds, "16.22.1", _json_bytes(_db()))
    _write(ds, _PATCH, _json_bytes({"targets": {}}))
    (ds / "current.txt").write_text("16.22.1\n", encoding="utf-8")
    assert pbt._resolve_patch() == "16.22.1"
    assert [r["champion"] for r in pbt.counters_for("Lux")] == ["Zed"]


# --- S144-T-2174: returned rows are deep copies ----------------------------

def test_mutating_a_nested_row_value_does_not_reach_the_cache(ds):
    _write(ds, _PATCH, _json_bytes(_db({"meta": [1], "why": {"k": 1}})))
    first = pbt.counters_for("Lux", patch=_PATCH)
    first[0]["meta"].append(2)
    first[0]["why"]["k"] = 99
    again = pbt.counters_for("Lux", patch=_PATCH)
    assert again[0]["meta"] == [1]
    assert again[0]["why"] == {"k": 1}


def test_ban_suggestions_rows_are_deep_copies(ds):
    _write(ds, _PATCH, _json_bytes(_db({"meta": [1]})))
    pbt.ban_suggestions("Lux", ["Ahri"], patch=_PATCH)[0]["meta"].clear()
    assert pbt.ban_suggestions("Lux", [], patch=_PATCH)[0]["meta"] == [1]


def test_row_nested_too_deep_to_copy_is_skipped_not_raised(ds):
    deep: list = []
    cur = deep
    for _ in range(900):
        nxt: list = []
        cur.append(nxt)
        cur = nxt
    payload = {"targets": {"Lux": {"counters": [
        {"champion": "Zed", "net_swing": -0.5, "rel": 0.3, "deep": deep},
        {"champion": "Ahri", "net_swing": -0.2, "rel": 0.1},
    ]}}}
    # json.dumps recurses too; build the bytes by hand (900 levels parse).
    text = json.dumps(payload).replace('"deep": []',
                                       '"deep": ' + "[" * 900 + "]" * 900)
    _write(ds, _PATCH, text.encode("utf-8"))
    rows = pbt.counters_for("Lux", patch=_PATCH)
    assert [r["champion"] for r in rows] == ["Ahri"]


# --- S144-T-2175: one parse per table file, not per mode -------------------

def test_cache_holds_one_entry_per_table_not_per_mode(ds):
    _write(ds, _PATCH, _json_bytes(_db()))
    for mode in ("sr", "aram", "x" * 50, "arena", ""):
        assert pbt.counters_for("Lux", mode=mode, patch=_PATCH)
    assert len(pbt._CACHE) == 1


def test_mode_still_must_be_a_str(ds):
    _write(ds, _PATCH, _json_bytes(_db()))
    assert pbt.counters_for("Lux", mode=None, patch=_PATCH) == []
    assert pbt.load_pickban_targets(mode=1, patch=_PATCH) == {}


def test_rewrite_is_still_seen_after_the_key_change(ds):
    p = _write(ds, _PATCH, _json_bytes(_db()))
    assert pbt.counters_for("Lux", patch=_PATCH)[0]["champion"] == "Zed"
    data = _db()
    data["targets"]["Lux"]["counters"][0]["champion"] = "Talon"
    p.write_bytes(_json_bytes(data) + b"  ")
    assert pbt.counters_for("Lux", patch=_PATCH)[0]["champion"] == "Talon"


# --- S144-T-2176: BOM-prefixed table ---------------------------------------

def test_bom_prefixed_table_reads(ds):
    _write(ds, _PATCH, b"\xef\xbb\xbf" + _json_bytes(_db()))
    assert [r["champion"] for r in pbt.counters_for("Lux", patch=_PATCH)] \
        == ["Zed"]


# --- S144-T-2177: non-UTF-8 bytes read as no table -------------------------

def test_non_utf8_table_reads_as_none_never_raises(ds, caplog):
    _write(ds, _PATCH, b'{"targets": "\xff\xfe"}')
    with caplog.at_level(logging.WARNING, logger=pbt.__name__):
        assert pbt.load_pickban_targets(patch=_PATCH) == {}
        assert pbt.counters_for("Lux", patch=_PATCH) == []
        assert pbt.good_against("Lux", patch=_PATCH) == []
        assert pbt.ban_suggestions("Lux", patch=_PATCH) == []
    warns = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warns) == 1
    assert "UnicodeDecodeError" in warns[0].getMessage()
    assert "\\xff" not in warns[0].getMessage()


def test_non_utf8_table_recovers_after_a_good_rewrite(ds):
    p = _write(ds, _PATCH, b'{"targets": "\xff"}')
    assert pbt.counters_for("Lux", patch=_PATCH) == []
    p.write_bytes(_json_bytes(_db()))
    assert [r["champion"] for r in pbt.counters_for("Lux", patch=_PATCH)] \
        == ["Zed"]


def test_too_deep_row_does_not_shadow_a_later_valid_duplicate(ds):
    text = ('{"targets": {"Lux": {"counters": ['
            '{"champion": "Zed", "net_swing": -0.5, "deep": '
            + "[" * 900 + "]" * 900 + '},'
            '{"champion": "Ahri", "net_swing": -0.2},'
            '{"champion": "Zed", "net_swing": -0.1}]}}}')
    _write(ds, _PATCH, text.encode("utf-8"))
    rows = pbt.counters_for("Lux", patch=_PATCH)
    assert [(r["champion"], r["net_swing"]) for r in rows] \
        == [("Ahri", -0.2), ("Zed", -0.1)]
