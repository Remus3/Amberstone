"""True-audit (s144 cycle 520) of tools/champion_loadout_sweep_item_s8.py.

The item-s8 sweep rewrites data/champion_loadouts.json, the tracked file
coaches.loadout_resolver serves live and the /api/loadout/apply LCU push
sends whole. Each test pins one finding:

- S144-T-2023: a build path whose ``items`` is a string was split into one
  "item" per character (and a non-string entry was kept as its str()), then
  refilled and written; the variant mirror copied a string primary the same
  way and a non-object primary made the SECOND path the mirror source. Now
  such a row or mirror is left unchanged, reported MALFORMED, exit 1.
- S144-T-2024: an absent, unreadable, non-UTF-8, non-JSON, too-deep or
  wrong-shaped loadouts file escaped main as a traceback; now one stderr
  line, exit 2, nothing written.
- S144-T-2025: an OSError writing the backup or the loadouts escaped main
  as a traceback; now one stderr line, exit 3, the prior file kept.
- S144-T-2026: a run that changed nothing still made a backup and rewrote
  the file (a live-reload churn and one more .bak per run); now no write.
- S144-T-2027: two runs in one second overwrote the first backup; a backup
  never overwrites an existing file.
- S144-T-2028: a strip violation left after the bounded fixpoint and a path
  still duplicating a sibling after diversification were written silently
  with exit 0; both are now FAILED rows (exit 1). A diversify of an empty
  row no longer grows it to one item.
- S144-T-2029: every printed line is ASCII, so a non-ASCII champion or item
  name on a redirected cp1252 stdout no longer raises before the write.
"""
from __future__ import annotations

import copy
import io
import json
import sys
from pathlib import Path

import pytest

from core import polled_json
from tools import champion_loadout_sweep_item_s8 as sw
from tools.champion_loadout_invariants import Violation

_REAL = Path(sw.__file__).resolve().parent.parent / "data" / "champion_loadouts.json"


def _ashe() -> dict:
    data = json.loads(_REAL.read_text(encoding="utf-8"))
    return copy.deepcopy(data["champions"]["Ashe"])


def _canonical(obj) -> bytes:
    return (json.dumps(obj, indent=2, ensure_ascii=True) + "\n").encode("ascii")


def _payload(entry: dict, name: str = "Ashe") -> dict:
    return {"_schema_version": 1, "champions": {name: entry}}


@pytest.fixture
def target(tmp_path, monkeypatch):
    path = tmp_path / "champion_loadouts.json"
    monkeypatch.setattr(sw, "_LOADOUTS_PATH", path)
    return path


# -- S144-T-2023 malformed rows -------------------------------------------

def test_string_items_row_is_left_unchanged_and_reported():
    entry = _ashe()
    v = entry["variants"]["sr-collapsed"]
    v["build_paths"][1]["items"] = "Infinity Edge"
    sweep = sw.Sweep()
    sweep.run(_payload(entry))
    assert v["build_paths"][1]["items"] == "Infinity Edge"
    assert any("Ashe|sr|adc-crit" in m for m in sweep.malformed)


def test_non_string_item_entry_row_is_left_unchanged_and_reported():
    entry = _ashe()
    v = entry["variants"]["sr-collapsed"]
    row = ["Infinity Edge", 3078, "Bloodthirster"]
    v["build_paths"][2]["items"] = list(row)
    sweep = sw.Sweep()
    sweep.run(_payload(entry))
    assert v["build_paths"][2]["items"] == row
    assert any("Ashe|sr|adc-on-hit" in m for m in sweep.malformed)


def test_string_primary_is_not_copied_into_the_mirror_as_characters():
    entry = _ashe()
    v = entry["variants"]["sr-collapsed"]
    mirror = list(v["items"])
    v["build_paths"][0]["items"] = "Infinity Edge"
    sweep = sw.Sweep()
    sweep.run(_payload(entry))
    assert v["items"] == mirror
    assert sweep.mirrors_resynced == 0


def test_non_object_primary_does_not_make_the_second_path_the_mirror_source():
    entry = _ashe()
    v = entry["variants"]["sr-collapsed"]
    v["items"] = ["Stale"]
    v["build_paths"][0] = "not a path"
    sweep = sw.Sweep()
    sweep.run(_payload(entry))
    assert v["items"] == ["Stale"]
    assert any("Ashe|sr" in m and "primary" in m for m in sweep.malformed)


def test_non_object_variants_is_reported_not_a_traceback():
    sweep = sw.Sweep()
    sweep.run(_payload({"variants": ["sr-collapsed"]}))
    assert any(m.startswith("Ashe") for m in sweep.malformed)


def test_main_exits_one_on_a_malformed_row_and_keeps_it(target, capsys):
    entry = _ashe()
    entry["variants"]["aram-collapsed"]["build_paths"][0]["items"] = "Bork"
    target.write_bytes(_canonical(_payload(entry)))
    assert sw.main(["--no-backup"]) == 1
    out = capsys.readouterr().out
    assert "MALFORMED" in out
    after = json.loads(target.read_text(encoding="utf-8"))
    row = after["champions"]["Ashe"]["variants"]["aram-collapsed"]
    assert row["build_paths"][0]["items"] == "Bork"


# -- S144-T-2024 unreadable input ------------------------------------------

@pytest.mark.parametrize("raw", [
    b"{not json",
    b"\xff\xfe\x00garbage",
    b"[" * 200000,
    b"[]",
    b'{"champions": []}',
    b'{"no_champions": {}}',
])
def test_bad_input_file_is_one_line_exit_two_and_untouched(target, capsys, raw):
    target.write_bytes(raw)
    assert sw.main(["--no-backup"]) == 2
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and err[0].startswith("error:")
    assert target.read_bytes() == raw
    assert sorted(p.name for p in target.parent.iterdir()) == [target.name]


def test_absent_input_file_is_exit_two_and_nothing_created(target, capsys):
    assert sw.main(["--no-backup"]) == 2
    assert capsys.readouterr().err.startswith("error:")
    assert not target.exists()
    assert list(target.parent.iterdir()) == []


# -- S144-T-2025 write failures --------------------------------------------

def test_loadouts_write_failure_is_exit_three_prior_kept(target, monkeypatch, capsys):
    prior = json.dumps(_payload(_ashe())).encode("ascii")
    target.write_bytes(prior)

    def _refuse(path, data):
        raise PermissionError(5, "Access is denied")

    monkeypatch.setattr(polled_json, "atomic_write_bytes", _refuse)
    assert sw.main(["--no-backup"]) == 3
    assert capsys.readouterr().err.startswith("error:")
    assert target.read_bytes() == prior


def test_backup_failure_is_exit_three_and_no_loadouts_write(target, monkeypatch, capsys):
    prior = json.dumps(_payload(_ashe())).encode("ascii")
    target.write_bytes(prior)
    writes = []
    monkeypatch.setattr(polled_json, "atomic_write_bytes",
                        lambda p, d: writes.append(p))

    def _deny(*a, **k):
        raise PermissionError(13, "denied")

    monkeypatch.setattr(sw, "_create_exclusive", _deny)
    assert sw.main([]) == 3
    assert capsys.readouterr().err.startswith("error:")
    assert writes == []
    assert target.read_bytes() == prior


def test_a_failed_backup_write_leaves_no_torn_backup(target, monkeypatch, capsys):
    prior = json.dumps(_payload(_ashe())).encode("ascii")
    target.write_bytes(prior)
    real_open = open

    class _Full:
        def __init__(self, fh):
            self.fh = fh

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.fh.close()

        def write(self, data):
            self.fh.write(data[:10])
            raise OSError(28, "No space left on device")

    def _open(path, mode="r", *a, **k):
        fh = real_open(path, mode, *a, **k)
        return _Full(fh) if mode == "xb" else fh

    monkeypatch.setattr(sw, "open", _open, raising=False)
    assert sw.main([]) == 3
    assert sorted(p.name for p in target.parent.iterdir()) == [target.name]
    assert target.read_bytes() == prior


# -- S144-T-2026 no-op run ---------------------------------------------------

def test_second_run_writes_nothing_and_makes_no_backup(target, monkeypatch):
    target.write_bytes(json.dumps(_payload(_ashe())).encode("ascii"))
    assert sw.main([]) == 0
    first = sorted(p.name for p in target.parent.iterdir())
    assert len(first) == 2  # the loadouts plus one backup
    calls = []
    monkeypatch.setattr(polled_json, "atomic_write_bytes",
                        lambda p, d: calls.append(p))
    assert sw.main([]) == 0
    assert calls == []
    assert sorted(p.name for p in target.parent.iterdir()) == first


# -- S144-T-2027 backup collision ------------------------------------------

def test_a_backup_never_overwrites_an_earlier_one(target, monkeypatch):
    monkeypatch.setattr(sw.time, "strftime", lambda fmt: "20260101-000000")
    earlier = target.with_name(target.name + ".bak-items8-20260101-000000")
    earlier.write_bytes(b"earlier backup")
    prior = json.dumps(_payload(_ashe())).encode("ascii")
    target.write_bytes(prior)
    assert sw.main([]) == 0
    assert earlier.read_bytes() == b"earlier backup"
    baks = [p for p in target.parent.iterdir() if ".bak-items8-" in p.name]
    assert len(baks) == 2
    newer = next(p for p in baks if p != earlier)
    assert newer.read_bytes() == prior


# -- S144-T-2028 silent failures ---------------------------------------------

def test_strip_violation_left_after_the_fixpoint_is_a_failed_row(monkeypatch):
    entry = _ashe()
    v = entry["variants"]["arena-collapsed"]
    v["build_paths"] = v["build_paths"][:1]

    def _classify(champ, mode, arch, items, **kw):
        return [Violation("Pollution", "carry", "strip", "stub")] if (
            "Pollution" in items) else []

    monkeypatch.setattr(sw, "classify_row", _classify)
    sweep = sw.Sweep()
    monkeypatch.setattr(
        sweep.cleaner, "enforce_length",
        lambda champ, mode, arch, items, skip=frozenset(): [
            *[i for i in items if i != "Pollution"][:5], "Pollution"],
    )
    sweep.run(_payload(entry))
    assert any("Ashe|arena" in f and "strip" in f for f in sweep.failed_target)


def test_path_still_duplicating_a_sibling_is_a_failed_row(monkeypatch):
    entry = _ashe()
    v = entry["variants"]["sr-collapsed"]
    v["build_paths"][1]["items"] = list(v["build_paths"][0]["items"])
    monkeypatch.setattr(sw, "_MODE_POOLS", {"sr": {}, "aram": {}, "arena": {}})
    sweep = sw.Sweep()
    sweep.run(_payload(entry))
    assert any("Ashe|sr|adc-crit" in f and "duplicate" in f
               for f in sweep.failed_target)


def test_diversify_never_grows_an_empty_row():
    sweep = sw.Sweep()
    assert sweep._diversify([], "sr", "carry", {frozenset()}, frozenset()) == []


# -- S144-T-2029 ASCII output ------------------------------------------------

def test_non_ascii_names_print_on_a_cp1252_stdout(target, monkeypatch):
    name = "Ash" + chr(0x0101)
    entry = _ashe()
    entry["variants"]["sr-collapsed"]["build_paths"][0]["items"] = (
        "Edge" + chr(0x2192))
    target.write_bytes(_canonical(_payload(entry, name)))
    buf = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(
        buf, encoding="cp1252", errors="strict", newline="\n"))
    rc = sw.main(["--dry-run"])
    sys.stdout.flush()
    out = buf.getvalue().decode("ascii")
    assert rc == 1
    assert "Ash\\u0101|sr" in out
