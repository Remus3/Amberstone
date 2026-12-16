"""True-audit s144 cycle 592: tools/champion_loadout_validate_meta.py.

The tool rewrites the live data/champion_loadouts.json the loadout resolver
reads. Each test points the module's ``_LOADOUTS`` at a tmp file and runs
``main()`` (or the scan) the way the CLI does.

S144-T-2393  a path holding only a boots token (or a misplaced one in a path
             too short to swap) raised IndexError out of the scan, so even
             --dry-run died with a traceback.
S144-T-2394  a path with two boots tokens and the first one misplaced got only
             the swap: the written file still carried two boots and the run
             exited 2 after rewriting the live file ([boots, boots, ...] was
             not changed at all).
S144-T-2395  the fix was applied to the FIRST path carrying the record's key:
             with two paths sharing a key the drifted path's fix overwrote
             the good one and the drifted one stayed; a path with no key was
             reported, backed up and rewritten but never fixed (exit 2).
S144-T-2396  a run whose only drift cannot be auto-fixed (NO_BOOTS) still
             wrote a backup and rewrote the live file with zero fixes.
S144-T-2397  the backup was a re-serialization of the parsed document, not the
             file's bytes, and a second run in the same second overwrote the
             first run's backup.
S144-T-2398  a missing, unreadable, non-UTF-8, non-JSON or wrong-shape file
             raised a traceback (AttributeError on a list), and a malformed
             node (a string items list, a list variant) raised or was scanned
             per character.
"""
from __future__ import annotations

import datetime
import io
import json
import sys
import types
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

from tools import champion_loadout_validate_meta as vm

BOOTS = "Berserker's Greaves"
SWIFT = "Boots of Swiftness"


def _doc(champs: dict) -> dict:
    return {"champions": champs}


def _sr(*paths: dict) -> dict:
    return {"variants": {"sr-collapsed": {"build_paths": list(paths)}}}


def _canon(payload: object) -> bytes:
    return (json.dumps(payload, indent=2, ensure_ascii=True)
            + "\n").encode("ascii")


@pytest.fixture
def target(tmp_path, monkeypatch):
    path = tmp_path / "champion_loadouts.json"
    monkeypatch.setattr(vm, "_LOADOUTS", path)
    return path


def _run(monkeypatch, *flags: str) -> tuple[int, str, str]:
    monkeypatch.setattr(sys, "argv", ["champion_loadout_validate_meta.py",
                                      *flags])
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = vm.main()
    return rc, out.getvalue(), err.getvalue()


def _siblings(target: Path) -> list[str]:
    return sorted(p.name for p in target.parent.iterdir() if p != target)


def _paths(target: Path, champ: str = "Ashe",
           mode: str = "sr-collapsed") -> list[dict]:
    doc = json.loads(target.read_bytes())
    return doc["champions"][champ]["variants"][mode]["build_paths"]


# --- characterization of the shipped contract -----------------------------

def test_single_misplaced_boots_is_swapped_into_index_one():
    doc = _doc({"Ashe": _sr({"key": "core", "items": [
        "Kraken Slayer", "Infinity Edge", "Lord Dominik's Regards", BOOTS]})})
    (rec,) = vm._scan_drift(doc)
    assert rec["kind"] == "BOOTS_AT_INDEX_3"
    assert rec["items_after"] == [
        "Kraken Slayer", BOOTS, "Lord Dominik's Regards", "Infinity Edge"]


def test_arena_and_bootsless_paths_lose_every_boots_token():
    doc = _doc({
        "Ashe": {"variants": {"arena-collapsed": {"build_paths": [
            {"key": "a", "items": ["Kraken Slayer", BOOTS, SWIFT]}]}}},
        "Yuumi": _sr({"key": "y", "items": ["Moonstone Renewer", BOOTS]}),
    })
    kinds = {r["champion"]: (r["kind"], r["items_after"])
             for r in vm._scan_drift(doc)}
    assert kinds == {
        "Ashe": ("ARENA_HAS_BOOTS", ["Kraken Slayer"]),
        "Yuumi": ("BOOTSLESS_HAS_BOOTS", ["Moonstone Renewer"]),
    }


def test_conformant_file_is_left_alone(target, monkeypatch):
    target.write_bytes(_canon(_doc({"Ashe": _sr(
        {"key": "core", "items": ["Kraken Slayer", BOOTS]})})))
    before = target.read_bytes()
    rc, out, _ = _run(monkeypatch)
    assert rc == 0
    assert "0 drift sites" in out
    assert target.read_bytes() == before
    assert _siblings(target) == []


# --- S144-T-2393 ----------------------------------------------------------

@pytest.mark.parametrize("items", [[BOOTS], [BOOTS, SWIFT]])
def test_boots_only_path_is_reported_not_raised(items, target, monkeypatch):
    doc = _doc({"Ashe": _sr({"key": "core", "items": items})})
    (rec,) = vm._scan_drift(doc)
    assert rec["kind"] == "BOOTS_ONLY"
    assert rec["items_after"] == items

    target.write_bytes(_canon(doc))
    before = target.read_bytes()
    assert _run(monkeypatch, "--dry-run")[0] == 0
    rc, out, _ = _run(monkeypatch)
    assert rc == 0
    assert "operator-action" in out
    assert target.read_bytes() == before
    assert _siblings(target) == []


# --- S144-T-2394 ----------------------------------------------------------

@pytest.mark.parametrize(("items", "kind", "fixed"), [
    ([SWIFT, BOOTS, "Kraken Slayer", "Infinity Edge"], "BOOTS_AT_INDEX_0",
     ["Kraken Slayer", SWIFT, "Infinity Edge"]),
    (["Kraken Slayer", "Infinity Edge", SWIFT, "Bloodthirster", BOOTS],
     "BOOTS_AT_INDEX_2",
     ["Kraken Slayer", SWIFT, "Infinity Edge", "Bloodthirster"]),
    (["Kraken Slayer", SWIFT, "Infinity Edge", BOOTS], "MULTIPLE_BOOTS",
     ["Kraken Slayer", SWIFT, "Infinity Edge"]),
])
def test_two_boots_converge_in_one_run(items, kind, fixed, target,
                                       monkeypatch):
    target.write_bytes(_canon(_doc({"Ashe": _sr(
        {"key": "core", "items": items})})))
    rc, out, _ = _run(monkeypatch, "--no-backup")
    assert rc == 0, out
    assert kind in out
    assert _paths(target)[0]["items"] == fixed
    assert vm._scan_drift(json.loads(target.read_bytes())) == []


# --- S144-T-2395 ----------------------------------------------------------

def test_shared_key_fixes_the_drifted_path_not_the_first(target,
                                                          monkeypatch):
    good = ["Kraken Slayer", BOOTS, "Infinity Edge"]
    target.write_bytes(_canon(_doc({"Ashe": _sr(
        {"key": "core", "items": list(good)},
        {"key": "core", "items": ["Galeforce", "The Collector", BOOTS]},
    )})))
    rc, _, _ = _run(monkeypatch, "--no-backup")
    assert rc == 0
    paths = _paths(target)
    assert paths[0]["items"] == good
    assert paths[1]["items"] == ["Galeforce", BOOTS, "The Collector"]


def test_keyless_path_is_fixed(target, monkeypatch):
    target.write_bytes(_canon(_doc({"Ashe": _sr(
        {"items": ["Galeforce", "The Collector", BOOTS]})})))
    rc, _, _ = _run(monkeypatch, "--no-backup")
    assert rc == 0
    assert _paths(target)[0]["items"] == ["Galeforce", BOOTS, "The Collector"]


def test_stale_record_is_not_applied():
    doc = _doc({"Ashe": _sr({"key": "core", "items": [
        "Galeforce", "The Collector", BOOTS]})})
    drift = vm._scan_drift(doc)
    doc["champions"]["Ashe"]["variants"]["sr-collapsed"]["build_paths"][0][
        "items"] = ["Edited", "Elsewhere", BOOTS]
    assert vm._apply_fixes(doc, drift) == 0
    assert doc["champions"]["Ashe"]["variants"]["sr-collapsed"][
        "build_paths"][0]["items"] == ["Edited", "Elsewhere", BOOTS]


# --- S144-T-2396 ----------------------------------------------------------

def test_only_unfixable_drift_writes_nothing(target, monkeypatch):
    raw = json.dumps(_doc({"Ashe": _sr(
        {"key": "core", "items": ["Kraken Slayer", "Infinity Edge"]})}),
        separators=(",", ":")).encode("ascii")
    target.write_bytes(raw)
    rc, out, _ = _run(monkeypatch)
    assert rc == 0
    assert "NO_BOOTS" in out
    assert "operator-action" in out
    assert target.read_bytes() == raw
    assert _siblings(target) == []


# --- S144-T-2397 ----------------------------------------------------------

def test_backup_holds_the_files_own_bytes(target, monkeypatch):
    raw = json.dumps(_doc({"Ashe": _sr({"key": "core", "items": [
        "Galeforce", "The Collector", BOOTS], "note": "caf\u00e9"})}),
        ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    target.write_bytes(raw)
    rc, _, _ = _run(monkeypatch)
    assert rc == 0
    (bak,) = target.parent.glob("champion_loadouts.json.bak-slice-a-*")
    assert bak.read_bytes() == raw
    assert _paths(target)[0]["items"] == ["Galeforce", BOOTS, "The Collector"]


def test_backup_never_overwrites_an_earlier_one(target, monkeypatch):
    fixed = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc)

    class _Clock(datetime.datetime):
        @classmethod
        def now(cls, _tz=None):
            return fixed

    monkeypatch.setattr(vm, "_dt", types.SimpleNamespace(
        datetime=_Clock, timezone=datetime.timezone))
    earlier = target.parent / "champion_loadouts.json.bak-slice-a-20260101T000000Z"
    earlier.write_bytes(b"EARLIER")
    raw = _canon(_doc({"Ashe": _sr({"key": "core", "items": [
        "Galeforce", "The Collector", BOOTS]})}))
    target.write_bytes(raw)

    rc, _, _ = _run(monkeypatch)
    assert rc == 0
    assert earlier.read_bytes() == b"EARLIER"
    baks = sorted(target.parent.glob("champion_loadouts.json.bak-slice-a-*"))
    assert len(baks) == 2
    assert [b.read_bytes() for b in baks if b != earlier] == [raw]


# --- S144-T-2398 ----------------------------------------------------------

@pytest.mark.parametrize("raw", [
    None,
    b"\xff\xfe{}",
    b"{not json",
    b"\xef\xbb\xbf" + _canon(_doc({})),
    b"[]",
    b'{"champions": []}',
    b'{"champions": null}',
    b"[" * 200000,
], ids=["missing", "non-utf8", "non-json", "bom", "list-root",
        "list-champions", "null-champions", "deep"])
def test_unreadable_file_exits_bad_input_without_traceback(raw, target,
                                                           monkeypatch):
    if raw is not None:
        target.write_bytes(raw)
    rc, out, err = _run(monkeypatch)
    assert rc == vm.EXIT_BAD_INPUT
    assert out == ""
    assert err.count("\n") == 1
    assert target.name in err
    if raw is not None:
        assert target.read_bytes() == raw
        assert _siblings(target) == []


@pytest.mark.parametrize("champ", [
    ["not", "a", "dict"],
    {"variants": ["sr-collapsed"]},
    {"variants": {"sr-collapsed": "x"}},
    {"variants": {"sr-collapsed": {"build_paths": {"key": "core"}}}},
    {"variants": {"sr-collapsed": {"build_paths": ["core"]}}},
    {"variants": {"sr-collapsed": {"build_paths": [
        {"key": "core", "items": BOOTS}]}}},
    {"variants": {"sr-collapsed": {"build_paths": [
        {"key": "core", "items": {"0": BOOTS}}]}}},
], ids=["champ-list", "variants-list", "variant-str", "paths-dict",
        "path-str", "items-str", "items-dict"])
def test_malformed_node_is_reported_and_left_untouched(champ, target,
                                                       monkeypatch):
    doc = _doc({
        "Ashe": _sr({"key": "core", "items": [
            "Galeforce", "The Collector", BOOTS]}),
        "Zed": champ,
    })
    kinds = sorted((r["champion"], r["kind"]) for r in vm._scan_drift(doc))
    assert kinds == [("Ashe", "BOOTS_AT_INDEX_2"), ("Zed", "MALFORMED")]

    target.write_bytes(_canon(doc))
    rc, out, _ = _run(monkeypatch, "--no-backup")
    assert rc == 0, out
    after = json.loads(target.read_bytes())
    assert after["champions"]["Zed"] == champ
    assert _paths(target)[0]["items"] == ["Galeforce", BOOTS, "The Collector"]


def test_only_malformed_drift_writes_nothing(target, monkeypatch):
    raw = _canon(_doc({"Zed": {"variants": {"sr-collapsed": {
        "build_paths": [{"key": "core", "items": BOOTS}]}}}}))
    target.write_bytes(raw)
    rc, out, _ = _run(monkeypatch)
    assert rc == 0
    assert "MALFORMED" in out
    assert target.read_bytes() == raw
    assert _siblings(target) == []
