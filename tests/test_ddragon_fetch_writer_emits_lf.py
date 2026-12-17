r"""``lib.ddragon.fetch._atomic_write_json`` must emit LF bytes, atomically.

WHAT IS ALREADY COVERED, AND BY WHAT (RM-410, 2026-09-11). The class guard
``tests/test_tracked_json_producers_emit_lf_bytes.py`` DOES call this writer.
Its ``_PRODUCERS`` table carries the row at ``:66-67``
``("lib.ddragon.fetch", "_atomic_write_json", "json", ...)``, and the
parametrised behavioural half - its own ``:132`` docstring reads "The
behavioural half - run the real function, read the real bytes" - invokes it at
``:115`` ``fn(target, _PAYLOAD)``, reads ``:137`` ``raw = out.read_bytes()``,
then asserts ``:141`` ``pairs == 0`` and ``:146`` ``b"\r" not in raw``.
Measured: ``pytest tests/test_tracked_json_producers_emit_lf_bytes.py -q
-p no:randomly -k fetch`` -> 3 passed, 17 deselected.

``test_atomic_write_json_emits_no_crlf`` below therefore DUPLICATES green
coverage on purpose. It is kept as a deliberate LOCAL ANCHOR so a regression
names this one writer and this one file, instead of surfacing only as a
parametrised id inside a six-row table. It is overlap, not a gap, and it should
not be cited as this file's reason to exist.

WHAT IS NET-NEW HERE - the actual reason this file exists. The class guard
asserts NONE of the following:
  1. The exact compact-encoding byte pin - ``raw`` equals
     ``json.dumps(payload, separators=(",", ":")).encode("utf-8")``, which fixes
     the separators, the encoding and the absence of a trailing newline. The
     guard only round-trips through ``json.loads``, so it stays green against
     any re-formatting that still parses.
  2. The measured finding that a compact dump contains no literal LF, which is
     why the HISTORICAL pre-fix ``write_text`` line was byte-identical to
     today's ``write_bytes`` and why the class guard could never have caught a
     revert to it. The reachable regression is an ``indent=``, not a revert.
     See ``test_compact_separators_emit_no_literal_newline``.
  3. The ``indent=2`` positive control, which measures 20 CRLF pairs on this
     machine against the real writer's 0.
  4. The no-surviving-``.tmp`` assertion on the SUCCESS path.
  5. The ``os.replace``-raises fault injection, proving a pre-existing target
     keeps its bytes when the swap fails. The injection is DESTINATION-SCOPED
     and carries a control assertion inside its own armed window - see that
     test's docstring for why an unscoped shim is a process-wide hazard.
  6. A zero-patching arm that induces a REAL ``os.replace`` failure. Until the
     RM-258 residual (s144) this arm CHARACTERIZED a ``.tmp`` leak on the
     failure path (the writer had no ``try``/``finally``); the writer now goes
     through ``core.polled_json.atomic_write_bytes``, so both failure arms
     assert that NO scratch file survives, flipped on purpose.
  7. RM-258 residual (s144): a transient ``PermissionError`` (WinError 5) on
     the rename is retried, a squatter at the old fixed ``<dest>.tmp`` name no
     longer blocks the write, and a source pin keeps the module off a local
     re-roll of the rename.

HONESTY NOTE, kept deliberately. An earlier draft of this docstring claimed the
producer had no direct caller and that this file was the first to call it. That
was FALSE - refuted by a verifier and by an independent re-probe before merge.
The paragraph above is the corrected account.

Sibling precedent in style: ``tests/test_ddragon_mirror_writes_bytes.py``, the
direct test of ``tools/ddragon_mirror_refresh._atomic_write_json``.

WRITER GROUND TRUTH, verified against the tree this test ships with:
``lib/ddragon/fetch.py`` ``_atomic_write_json(path, data)`` encodes
``json.dumps(data, separators=(",", ":")).encode("utf-8")`` and hands the bytes
to ``core.polled_json.atomic_write_bytes`` (mkdir on demand, a per-writer
scratch name, fsync, the bounded WinError 5 retry, the scratch removed on
failure). The rename therefore happens in ``core.polled_json``, so its ``os``
global - the stdlib module itself - is the fault-injection handle used below.

THE RED-PROOF HONESTY NOTE - read this before "improving" the teeth.
The pre-fix line (commit ``c00b9af89``, which replaced it) was
``tmp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")``.
Reverting to it CANNOT be made to fail with a JSON payload, so any claim of a
red-proof against the historical line would be FALSE. Reason: compact
separators emit no literal newline for any payload (newlines inside strings are
escaped to backslash-n), so text mode has nothing to translate and write_text is
byte-identical to write_bytes even on Windows. ``lib/ddragon/fetch.py`` (`_atomic_write_json`)
says this in its own comment and names the reachable regression: adding an
``indent=``. ``test_compact_separators_emit_no_literal_newline`` below pins that
measured fact so the reasoning is not just prose.

Teeth therefore come from a POSITIVE CONTROL rather than a revert: a sibling
file written with the named regression shape (``indent=2`` through
``write_text``) is asserted to carry the platform line ending. OBSERVED on this
machine (Windows, ``os.linesep == "\r\n"``): the control file carries 20 CRLF
pairs, against 0 for the real writer's output. The control assertion is written
portably, so it stays green where ``os.linesep`` is LF while still proving the
byte assertions are not vacuous here.

Every assertion is on BYTES. ``read_text`` is never used: it translates CRLF
back to LF on Windows, so a version of this test written that way would pass
against the broken writer by construction.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path

import pytest

import lib.ddragon.fetch as fetch_mod
from core import polled_json
from lib.ddragon.fetch import _atomic_write_json

# Multi-key and nested, matching the sibling test's shape. An indent= regression
# needs structure to have anything to indent, which is what the positive control
# below exercises.
_PAYLOAD = {
    "bundles": ["champion", "item", "runesReforged", "summoner"],
    "latest_pulled": "16.18.1",
    "locale": "en_US",
    "nested": {"a": 1, "b": [2, 3, 4], "c": {"d": "e"}},
}

_SENTINEL = b'{"pre-existing":"do not clobber"}'


def test_atomic_write_json_emits_no_crlf(tmp_path):
    target = tmp_path / "champion.json"
    _atomic_write_json(target, _PAYLOAD)
    raw = target.read_bytes()
    pairs = raw.count(b"\r\n")
    assert pairs == 0, f"{target.name} carries {pairs} CRLF pairs on disk"
    assert b"\r" not in raw


def test_atomic_write_json_bytes_are_exactly_the_compact_encoding(tmp_path):
    """Pins compact separators, utf-8, and NO trailing newline."""
    target = tmp_path / "item.json"
    _atomic_write_json(target, _PAYLOAD)
    raw = target.read_bytes()
    assert raw == json.dumps(_PAYLOAD, separators=(",", ":")).encode("utf-8")
    assert json.loads(raw.decode("utf-8")) == _PAYLOAD


def test_compact_separators_emit_no_literal_newline():
    """MEASURED FINDING - why a "revert to write_text" red-proof would lie.

    With compact separators the encoded payload holds no literal newline, so
    text mode has nothing to rewrite and the historical pre-fix line is
    byte-identical to today's write_bytes. Only an ``indent=`` change can
    reintroduce the defect, which is exactly what the positive control below
    demonstrates.
    """
    compact = json.dumps(_PAYLOAD, separators=(",", ":"))
    assert "\n" not in compact
    assert "\r" not in compact
    # The regression shape does carry newlines - the defect is reachable, it is
    # just not reachable through the separators the writer uses today.
    assert json.dumps(_PAYLOAD, indent=2).count("\n") > 0


def test_positive_control_write_text_indent_carries_platform_line_endings(tmp_path):
    """The teeth: prove the byte assertions above are not vacuous here.

    Writes a sibling control file with the regression shape named by
    ``lib/ddragon/fetch.py`` (`_atomic_write_json`) and asserts the on-disk bytes carry
    ``os.linesep``. OBSERVED on this machine: 20 CRLF pairs.
    """
    target = tmp_path / "real.json"
    _atomic_write_json(target, _PAYLOAD)

    control = tmp_path / "control.json"
    indented = json.dumps(_PAYLOAD, indent=2)
    control.write_text(indented, encoding="utf-8")

    control_raw = control.read_bytes()
    assert control_raw == indented.replace("\n", os.linesep).encode("utf-8")
    if os.linesep == "\r\n":
        pairs = control_raw.count(b"\r\n")
        assert pairs > 0, "positive control proved nothing on a CRLF platform"
        assert target.read_bytes().count(b"\r\n") == 0
        assert len(control_raw) > len(indented.encode("utf-8"))


def test_atomic_write_json_leaves_no_tmp_behind(tmp_path):
    target = tmp_path / "summoner.json"
    _atomic_write_json(target, _PAYLOAD)
    assert list(tmp_path.glob("*.tmp")) == []
    assert target.exists()


def test_atomic_write_json_leaves_target_intact_when_replace_fails(
    tmp_path, monkeypatch
):
    """A failed ``os.replace`` must not leave a partially written TARGET.

    The writer puts the payload in a scratch file and only then swaps it in,
    so the target either holds its old bytes or the new ones - never a
    half-written file. Fault-injected at ``core.polled_json``'s ``os`` handle,
    where the rename now happens.

    THE INJECTION IS DESTINATION-SCOPED, AND THAT SCOPING IS LOAD-BEARING.
    ``polled_json.os`` is NOT a per-module copy - it is the stdlib ``os``
    module singleton itself, so
    ``monkeypatch.setattr(polled_json.os, "replace", ...)`` replaces
    ``os.replace`` PROCESS-WIDE for as long as the patch is armed. An
    unconditional shim therefore breaks ``os.replace`` for everything else
    running in that process during this test - background threads in
    particular, plus pytest plugins and any other atomic writer - and those
    victims fail somewhere else entirely, which is the expensive part. The shim
    below raises ONLY when the destination resolves under this test's
    ``tmp_path`` and DELEGATES to the real callable captured before patching
    for every other destination.

    The control assertion inside the armed window is the proof of that
    delegation, and it is the red-before-green arm: swap ``_scoped_boom`` for an
    unconditional ``raise`` and the control ``os.replace`` below is what fails
    first.

    The injected error is a plain ``OSError``, not ``PermissionError``, so
    ``core.polled_json`` does not retry it and the failure surfaces at once.
    """
    target = tmp_path / "runesReforged.json"
    target.write_bytes(_SENTINEL)

    # Captured BEFORE patching - this is what the shim delegates to.
    _real_replace = os.replace
    _tmp_root = tmp_path.resolve()

    def _scoped_boom(src, dst):
        resolved = Path(os.fspath(dst)).resolve()
        if resolved == _tmp_root or _tmp_root in resolved.parents:
            raise OSError("injected: replace failed")
        return _real_replace(src, dst)

    control_dir = Path(tempfile.mkdtemp())
    try:
        monkeypatch.setattr(polled_json.os, "replace", _scoped_boom)

        # CONTROL, inside the armed window: a replace whose destination lives
        # OUTSIDE tmp_path must still SUCCEED, because the process-wide patch
        # has to stay inert for everyone but this test.
        control_src = control_dir / "control.src"
        control_dst = control_dir / "control.dst"
        control_src.write_bytes(b"control-payload")
        os.replace(control_src, control_dst)
        assert control_dst.read_bytes() == b"control-payload"
        assert not control_src.exists()

        with pytest.raises(OSError, match="injected"):
            _atomic_write_json(target, _PAYLOAD)
    finally:
        shutil.rmtree(control_dir, ignore_errors=True)

    assert target.read_bytes() == _SENTINEL

    # RM-258 residual (s144): no scratch file survives a failed swap.
    assert sorted(p.name for p in tmp_path.iterdir()) == ["runesReforged.json"]


def test_atomic_write_json_surfaces_a_real_replace_failure(tmp_path):
    """The same guarantee with ZERO patching - a REAL ``os.replace`` failure.

    The destination is pre-created as a non-empty DIRECTORY, which no platform
    lets a file replace. Nothing is monkeypatched here, so this arm is immune to
    the process-wide ``os`` singleton hazard described above, and it proves the
    scoped shim in that test models a failure the OS really produces rather than
    one only a mock can.

    ``OSError`` is caught BROADLY on purpose: the concrete subclass is
    platform-specific. MEASURED on this machine (Windows) it is
    ``PermissionError`` - ``[WinError 5] Access is denied`` - while POSIX raises
    ``IsADirectoryError`` / ``NotADirectoryError``. All are ``OSError``
    subclasses; pinning the Windows one would red this file on a POSIX runner.

    NO SCRATCH FILE SURVIVES (flipped on purpose by the RM-258 residual,
    s144). This arm used to CHARACTERIZE a leak: the old hand-rolled writer
    had no ``try``/``finally`` around ``os.replace``, so
    ``runesReforged.json.tmp`` survived carrying the full new payload. The
    writer now goes through ``core.polled_json.atomic_write_bytes``, which
    removes its scratch file when the rename fails for good (on Windows the
    directory refusal is a ``PermissionError``, so the bounded retry runs
    first - about 0.3 s - and then gives up).
    """
    target = tmp_path / "runesReforged.json"
    target.mkdir()
    marker = target / "marker.txt"
    marker.write_bytes(b"marker-stays")

    with pytest.raises(OSError):
        _atomic_write_json(target, _PAYLOAD)

    # The pre-existing destination is untouched, contents included.
    assert target.is_dir()
    assert sorted(p.name for p in target.iterdir()) == ["marker.txt"]
    assert marker.read_bytes() == b"marker-stays"

    # No scratch file of any name is left beside the destination.
    assert sorted(p.name for p in tmp_path.iterdir()) == ["runesReforged.json"]


def test_a_leftover_at_the_old_fixed_scratch_name_does_not_block_the_write(tmp_path):
    """The old writer always used ``<dest>.tmp``; a directory squatting on
    that name made every write fail. core.polled_json uses a per-writer
    scratch name, so the squatter is ignored."""
    target = tmp_path / "champion.json"
    (tmp_path / "champion.json.tmp").mkdir()
    _atomic_write_json(target, _PAYLOAD)
    assert target.read_bytes() == json.dumps(
        _PAYLOAD, separators=(",", ":")).encode("utf-8")


def test_a_transient_permission_error_on_replace_is_retried(tmp_path, monkeypatch):
    """One WinError 5 (a reader holding the cache file open) used to raise at
    once; core.polled_json retries it with a bounded backoff."""
    target = tmp_path / "item.json"
    target.write_bytes(_SENTINEL)
    real_replace = polled_json.os.replace
    tmp_root = tmp_path.resolve()
    calls = {"n": 0}

    def flaky(src, dst):
        resolved = Path(os.fspath(dst)).resolve()
        if resolved == tmp_root or tmp_root in resolved.parents:
            calls["n"] += 1
            if calls["n"] == 1:
                raise PermissionError(5, "Access is denied")
        return real_replace(src, dst)

    monkeypatch.setattr(polled_json.os, "replace", flaky)
    monkeypatch.setattr(polled_json.time, "sleep", lambda _s: None)
    _atomic_write_json(target, _PAYLOAD)
    assert target.read_bytes() == json.dumps(
        _PAYLOAD, separators=(",", ":")).encode("utf-8")
    assert calls["n"] == 2
    assert sorted(p.name for p in tmp_path.iterdir()) == ["item.json"]


def test_the_module_does_not_hand_roll_the_rename():
    """Source pin: the writer is core.polled_json's, not a local re-roll."""
    src = Path(fetch_mod.__file__).read_text(encoding="utf-8")
    assert "os.replace(" not in src
    assert ".replace(path)" not in src
    assert '".tmp"' not in src
    assert ".write_text(" not in src
    assert "from core.polled_json import atomic_write_bytes" in src
    assert fetch_mod.atomic_write_bytes is polled_json.atomic_write_bytes
