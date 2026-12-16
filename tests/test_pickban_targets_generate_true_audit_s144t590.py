"""True-audit s144t590: tools/daemon_slayer_pickban_targets_generate.py.

The generator writes data/daemon_slayer/<patch>/pickban_targets.json, the table
the champ-select coach reads live (core/pickban_targets.py). Each test below was
RED against the pre-audit file:

* S144-T-2380 - main() resolved its patch through resolve_patch() (with the
  S144-Q-234 newest-directory fallback) but then called DataSnapshot.load()
  with no patch, which re-read current.txt itself and raised SnapshotNotFound
  on the exact missing / empty file the fallback exists for (and on any other
  disagreement scored one patch's roster with another patch's engine data).
* S144-T-2381 - --limit (a dev-iteration flag) wrote an N-champion table over
  the live canonical table; --limit --check always reported drift; a negative
  --limit was silently ignored.
* S144-T-2382 - a non-numeric engine net_swing raised TypeError outside the
  fail-soft try and killed the run; a NaN / inf one was kept, poisoned the
  champion's colmean (every rel NaN, sort order undefined) and was serialized
  as the bare token NaN, which is not JSON.
* S144-T-2383 - a run in which every pair failed (wrong data, engine bug)
  wrote an all-empty table over the good one and exited 0.
* S144-T-2384 - --check compared decoded TEXT, so a CRLF copy of the table read
  as in sync (RM-481 is about exactly those bytes), and a non-UTF-8 table
  raised UnicodeDecodeError out of main() instead of reporting drift.
* S144-T-2385 - resolve_patch() took current.txt verbatim: a BOM-prefixed line
  named no directory, and '../..' / an absolute path built the output path
  outside the DS data root.
* S144-T-2386 - a resolved patch with no champions.json, or a champions.json
  whose top level is not an object, raised a traceback out of main(); one
  with no champion rows ('{}', '{"data": {}}' or '{"data": []}') wrote an
  empty table over the live one and exited 0.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import pytest

from tools import daemon_slayer_pickban_targets_generate as gen

_MATRIX = {
    ("Bully", "Specific"): 0.6, ("Bully", "Victim"): 0.7,
    ("Specific", "Bully"): -0.6, ("Specific", "Victim"): 0.5,
    ("Victim", "Bully"): -0.7, ("Victim", "Specific"): -0.5,
}
_ROSTER = ["Bully", "Specific", "Victim"]


class _Result:
    def __init__(self, net_swing: object) -> None:
        self.net_swing = net_swing


def _stub(snapshot, champ_a, champ_b, *, level_a, level_b, mode):
    return _Result(_MATRIX[(champ_a, champ_b)])


class _SnapRecorder:
    calls: list = []

    @classmethod
    def load(cls, patch=None, data_root=None):
        cls.calls.append({"patch": patch, "data_root": data_root})
        return object()


def _champions_doc(names) -> str:
    return json.dumps({"data": {n: {"id": n, "key": str(i + 1)}
                                for i, n in enumerate(names)}})


@pytest.fixture
def ds_root(tmp_path, monkeypatch):
    """A DS data root with patches 16.9.1 and 16.10.1 (newest), no current.txt."""
    root = tmp_path / "daemon_slayer"
    for patch in ("16.9.1", "16.10.1"):
        (root / patch).mkdir(parents=True)
        (root / patch / "champions.json").write_text(
            _champions_doc(_ROSTER), encoding="utf-8")
    monkeypatch.setattr(gen, "_DS_DIR", root)
    monkeypatch.setattr(gen, "_CURRENT_TXT", root / "current.txt")
    _SnapRecorder.calls = []
    monkeypatch.setattr(gen, "DataSnapshot", _SnapRecorder)
    monkeypatch.setattr(gen, "compute_matchup", _stub)
    return root


def _run(monkeypatch, *args: str) -> int:
    monkeypatch.setattr(sys, "argv", ["daemon_slayer_pickban_targets_generate.py",
                                      *args])
    return gen.main()


# --------------------------------------------------------------- S144-T-2380
def test_snapshot_is_loaded_for_the_resolved_patch_and_root(ds_root, monkeypatch):
    # current.txt absent: resolve_patch() falls back to the newest directory,
    # and the engine snapshot must be that same patch under that same root.
    assert _run(monkeypatch) == 0
    assert _SnapRecorder.calls == [{"patch": "16.10.1", "data_root": ds_root}]
    assert (ds_root / "16.10.1" / "pickban_targets.json").is_file()


def test_a_snapshot_load_failure_is_exit_2_not_a_traceback(ds_root, monkeypatch):
    from agents.daemon_slayer.data_loader import SnapshotNotFound

    class _Missing:
        @classmethod
        def load(cls, patch=None, data_root=None):
            raise SnapshotNotFound("Snapshot file missing: items.json")

    monkeypatch.setattr(gen, "DataSnapshot", _Missing)
    canonical = ds_root / "16.10.1" / "pickban_targets.json"
    canonical.write_bytes(b'{"prior": true}\n')
    assert _run(monkeypatch) == 2
    assert canonical.read_bytes() == b'{"prior": true}\n'


def test_snapshot_follows_current_txt_when_it_names_an_older_patch(
        ds_root, monkeypatch):
    (ds_root / "current.txt").write_text("16.9.1\n", encoding="utf-8")
    assert _run(monkeypatch) == 0
    assert _SnapRecorder.calls == [{"patch": "16.9.1", "data_root": ds_root}]


# --------------------------------------------------------------- S144-T-2381
def test_limit_without_out_never_overwrites_the_canonical_table(
        ds_root, monkeypatch):
    canonical = ds_root / "16.10.1" / "pickban_targets.json"
    canonical.write_bytes(b'{"prior": true}\n')
    assert _run(monkeypatch, "--limit", "2") == 2
    assert canonical.read_bytes() == b'{"prior": true}\n'
    assert _SnapRecorder.calls == []


def test_limit_with_check_is_refused(ds_root, monkeypatch, tmp_path):
    assert _run(monkeypatch, "--limit", "2", "--check") == 2
    # --out does not lift it: a capped roster always drifts from a full table.
    assert _run(monkeypatch, "--limit", "2", "--check",
                "--out", str(tmp_path / "out")) == 2
    assert _SnapRecorder.calls == []


def test_negative_limit_is_refused(ds_root, monkeypatch, tmp_path):
    out = tmp_path / "out"
    assert _run(monkeypatch, "--limit", "-1", "--out", str(out)) == 2
    assert not (out / "pickban_targets.json").exists()


def test_limit_with_out_writes_the_capped_roster_there(
        ds_root, monkeypatch, tmp_path):
    out = tmp_path / "out"
    assert _run(monkeypatch, "--limit", "2", "--out", str(out)) == 0
    doc = json.loads((out / "pickban_targets.json").read_text(encoding="utf-8"))
    assert sorted(doc["targets"]) == ["Bully", "Specific"]
    assert not (ds_root / "16.10.1" / "pickban_targets.json").exists()


# --------------------------------------------------------------- S144-T-2382
@pytest.mark.parametrize("bad", [None, "0.5", True, float("nan"),
                                 float("inf"), float("-inf"), [0.5]])
def test_swing_answers_none_for_a_non_finite_or_non_numeric_net_swing(
        monkeypatch, bad):
    monkeypatch.setattr(gen, "compute_matchup",
                        lambda *a, **k: _Result(bad))
    assert gen._swing(object(), "A", "B") is None


def test_swing_keeps_a_finite_int_or_float(monkeypatch):
    monkeypatch.setattr(gen, "compute_matchup", lambda *a, **k: _Result(1))
    assert gen._swing(object(), "A", "B") == 1.0


def test_a_nan_cell_never_reaches_the_table(monkeypatch):
    def nan_one(snapshot, a, b, *, level_a, level_b, mode):
        if (a, b) == ("Bully", "Victim"):
            return _Result(float("nan"))
        return _stub(snapshot, a, b, level_a=level_a, level_b=level_b, mode=mode)

    monkeypatch.setattr(gen, "compute_matchup", nan_one)
    payload = gen.generate_payload(object(), list(_ROSTER), "16.10.1", 8,
                                   verbose=False)
    text = gen._serialize(payload)
    assert "NaN" not in text
    for entry in payload["targets"].values():
        for row in entry["counters"] + entry["good_against"]:
            assert math.isfinite(row["net_swing"])
            assert math.isfinite(row["rel"])


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_serialize_refuses_a_non_finite_number(bad):
    with pytest.raises(ValueError, match="not JSON compliant"):
        gen._serialize({"x": bad})


# --------------------------------------------------------------- S144-T-2383
def test_every_pair_failing_refuses_to_write(ds_root, monkeypatch):
    def boom(*a, **k):
        raise KeyError("Unknown champion id")

    monkeypatch.setattr(gen, "compute_matchup", boom)
    canonical = ds_root / "16.10.1" / "pickban_targets.json"
    canonical.write_bytes(b'{"prior": true}\n')
    assert _run(monkeypatch) == 1
    assert canonical.read_bytes() == b'{"prior": true}\n'


def test_generate_payload_raises_on_an_empty_matrix(monkeypatch):
    monkeypatch.setattr(gen, "compute_matchup", lambda *a, **k: None)
    with pytest.raises(gen.EmptyMatrixError):
        gen.generate_payload(object(), list(_ROSTER), "16.10.1", 8,
                             verbose=False)


def test_a_one_champion_roster_is_not_an_empty_matrix(monkeypatch):
    payload = gen.generate_payload(object(), ["Bully"], "16.10.1", 8,
                                   verbose=False)
    assert payload["targets"] == {"Bully": {"counters": [], "good_against": []}}


def test_one_failed_pair_still_writes(ds_root, monkeypatch):
    def flaky(snapshot, a, b, *, level_a, level_b, mode):
        if (a, b) == ("Bully", "Victim"):
            return None
        return _stub(snapshot, a, b, level_a=level_a, level_b=level_b, mode=mode)

    monkeypatch.setattr(gen, "compute_matchup", flaky)
    assert _run(monkeypatch) == 0
    assert (ds_root / "16.10.1" / "pickban_targets.json").is_file()


# --------------------------------------------------------------- S144-T-2384
def _fresh_bytes() -> bytes:
    payload = gen.generate_payload(object(), list(_ROSTER), "16.10.1", 8,
                                   verbose=False)
    return gen._serialize(payload).encode("utf-8")


def test_check_passes_on_the_exact_bytes(ds_root, monkeypatch):
    canonical = ds_root / "16.10.1" / "pickban_targets.json"
    canonical.write_bytes(_fresh_bytes())
    assert _run(monkeypatch, "--check") == 0


def test_check_flags_a_crlf_copy_as_drift(ds_root, monkeypatch):
    canonical = ds_root / "16.10.1" / "pickban_targets.json"
    canonical.write_bytes(_fresh_bytes().replace(b"\n", b"\r\n"))
    assert _run(monkeypatch, "--check") == 1


def test_check_flags_a_non_utf8_table_as_drift(ds_root, monkeypatch):
    canonical = ds_root / "16.10.1" / "pickban_targets.json"
    canonical.write_bytes(b"\xff\xfe{}\n")
    assert _run(monkeypatch, "--check") == 1


def test_check_flags_a_directory_in_place_of_the_table_as_drift(
        ds_root, monkeypatch):
    (ds_root / "16.10.1" / "pickban_targets.json").mkdir()
    assert _run(monkeypatch, "--check") == 1


def test_check_flags_a_missing_table_as_drift(ds_root, monkeypatch):
    assert _run(monkeypatch, "--check") == 1


# --------------------------------------------------------------- S144-T-2385
def test_resolve_patch_reads_a_bom_prefixed_line(ds_root):
    (ds_root / "current.txt").write_bytes(b"\xef\xbb\xbf16.9.1\r\n")
    assert gen.resolve_patch() == "16.9.1"


@pytest.mark.parametrize("line", ["../..", "..", "16.9.1/../../x", "/etc",
                                  "C:/x", "16.09.1", "latest", "16.9.1 x"])
def test_resolve_patch_falls_back_on_a_non_patch_line(ds_root, line):
    (ds_root / "current.txt").write_text(line + "\n", encoding="utf-8")
    assert gen.resolve_patch() == "16.10.1"


def test_resolve_patch_falls_back_on_a_non_utf8_file(ds_root):
    (ds_root / "current.txt").write_bytes(b"\xff16.9.1\n")
    assert gen.resolve_patch() == "16.10.1"


def test_resolve_patch_falls_back_when_current_txt_is_a_directory(ds_root):
    (ds_root / "current.txt").mkdir()
    assert gen.resolve_patch() == "16.10.1"


def test_traversal_line_never_writes_outside_the_ds_root(ds_root, monkeypatch):
    (ds_root / "16.10.1" / "x").mkdir()
    (ds_root / "16.10.1" / "x" / "champions.json").write_text(
        _champions_doc(_ROSTER), encoding="utf-8")
    (ds_root / "current.txt").write_text("16.10.1/x\n", encoding="utf-8")
    assert _run(monkeypatch) == 0
    assert not (ds_root / "16.10.1" / "x" / "pickban_targets.json").exists()
    assert (ds_root / "16.10.1" / "pickban_targets.json").is_file()


# --------------------------------------------------------------- S144-T-2386
def test_main_refuses_a_patch_without_champions_json(ds_root, monkeypatch):
    (ds_root / "16.10.1" / "champions.json").unlink()
    assert _run(monkeypatch) == 2
    assert _SnapRecorder.calls == []


@pytest.mark.parametrize("body", ["[]", '"x"', "null", '{"data": []}',
                                  '{"data": {}}', "{}", "{not json", ""])
def test_main_refuses_a_wrong_shape_champions_json(ds_root, monkeypatch, body):
    (ds_root / "16.10.1" / "champions.json").write_text(body, encoding="utf-8")
    assert _run(monkeypatch) == 2
    assert _SnapRecorder.calls == []


@pytest.mark.parametrize("body", ["[]", "null", '{"data": []}'])
def test_load_roster_raises_type_error_on_a_wrong_shape(ds_root, body):
    (ds_root / "16.10.1" / "champions.json").write_text(body, encoding="utf-8")
    with pytest.raises(TypeError, match="not an object"):
        gen.load_roster("16.10.1")


@pytest.mark.parametrize("body", ["{}", '{"data": {}}', "{not json"])
def test_load_roster_raises_value_error_on_no_rows_or_bad_json(ds_root, body):
    (ds_root / "16.10.1" / "champions.json").write_text(body, encoding="utf-8")
    with pytest.raises(ValueError, match="Expecting property name|no champion rows"):
        gen.load_roster("16.10.1")


def test_load_roster_reads_the_canonical_roster(ds_root):
    assert gen.load_roster("16.10.1") == sorted(_ROSTER)


def test_source_is_ascii_lf():
    raw = (Path(gen.__file__)).read_bytes()
    assert raw.isascii()
    assert b"\r" not in raw
