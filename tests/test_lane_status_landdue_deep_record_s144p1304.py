"""ops/loop/lane_status_landdue.py stamp() on a too-deep or BOM status file (S144-P-1304).

stamp() documents "Raises OSError / ValueError on an unreadable status file", and
the --stamp CLI turns exactly those two into one stderr line and exit 1. A status
file nested too deep made json.loads raise RecursionError instead, so the CLI died
with a traceback. Measured on CPython 3.14 (stack-based C recursion guard, not
sys.getrecursionlimit): json.loads of 20000 nested lists or objects raises
RecursionError, and 10000 nested objects LOAD fine but json.dumps of them raises
RecursionError, so the write-back side needs the same guard. A status file written
with a UTF-8 BOM read as unreadable, so the LAND DUE block was never stamped.
Paths are under tmp_path; git is faked through the counts argument."""
from __future__ import annotations

import json

import pytest

from ops.loop import lane_status_landdue as LD


DEPTH = 200000


def _deep_bytes() -> bytes:
    return ("[" * DEPTH + "]" * DEPTH).encode("ascii")


def test_stamp_on_a_too_deep_status_file_raises_value_error(tmp_path):
    status = tmp_path / "s144-lanes.json"
    status.write_bytes(_deep_bytes())
    with pytest.raises(ValueError, match="too deep"):
        LD.stamp(tmp_path, ("queue",), status_path=status, counts={"queue": 3})
    # the unreadable file is left exactly as it was
    assert status.read_bytes() == _deep_bytes()


def test_stamp_on_a_too_deep_object_status_file_raises_value_error(tmp_path):
    status = tmp_path / "s144-lanes.json"
    status.write_bytes(('{"a":' * DEPTH + "1" + "}" * DEPTH).encode("ascii"))
    with pytest.raises(ValueError, match="too deep"):
        LD.stamp(tmp_path, ("queue",), status_path=status, counts={"queue": 3})


def test_cli_stamp_on_a_too_deep_status_file_is_one_error_line(tmp_path, monkeypatch,
                                                                 capsys):
    monkeypatch.setattr(LD, "ahead_counts", lambda root, lanes, **kw: {"queue": 101})
    status = tmp_path / LD.STATUS_REL
    status.parent.mkdir(parents=True)
    status.write_bytes(_deep_bytes())
    rc = LD.main(["--root", str(tmp_path), "--stamp"])
    out, err = capsys.readouterr()
    assert rc == 1
    assert "queue 101 ahead of main LAND DUE" in out
    assert err.count("\n") == 1 and "stamp failed: ValueError" in err
    assert "Traceback" not in err and "RecursionError" not in err


def test_stamp_whose_write_back_nests_too_deep_raises_value_error(tmp_path, monkeypatch):
    status = tmp_path / "s144-lanes.json"
    before = json.dumps({"pct": 1}).encode("ascii")
    status.write_bytes(before)

    def too_deep(*a, **kw):
        raise RecursionError("maximum recursion depth exceeded")

    monkeypatch.setattr(LD.json, "dumps", too_deep)
    with pytest.raises(ValueError, match="too deep"):
        LD.stamp(tmp_path, ("queue",), status_path=status, counts={"queue": 3})
    monkeypatch.undo()
    assert status.read_bytes() == before


def test_stamp_reads_a_bom_status_file_and_writes_it_back_without_one(tmp_path):
    status = tmp_path / "s144-lanes.json"
    status.write_bytes(b"\xef\xbb\xbf" + json.dumps({"pct": 7}).encode("ascii"))
    block = LD.stamp(tmp_path, ("queue",), status_path=status, counts={"queue": 4})
    raw = status.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    doc = json.loads(raw.decode("ascii"))
    assert doc["pct"] == 7
    assert doc["land_due"]["lanes"]["queue"]["ahead"] == 4 == block["lanes"]["queue"]["ahead"]


def test_stamp_on_a_non_object_status_file_still_raises_value_error(tmp_path):
    status = tmp_path / "s144-lanes.json"
    status.write_bytes(b"[1, 2]")
    with pytest.raises(ValueError, match="not an object"):
        LD.stamp(tmp_path, ("queue",), status_path=status, counts={"queue": 3})


def test_stamp_on_a_healthy_status_file_is_unchanged(tmp_path):
    status = tmp_path / "s144-lanes.json"
    status.write_bytes(json.dumps({"pct": 1, "step": "x"}).encode("ascii"))
    LD.stamp(tmp_path, ("queue",), status_path=status, counts={"queue": 150})
    doc = json.loads(status.read_bytes().decode("ascii"))
    assert doc["step"] == "x"
    assert doc["land_due"]["due"] == ["queue"]
