# arch: true-audit regression tests - ops/loop/scratch_root.py refuses a '..' climb and control characters, never poisons sys.modules, and its CLI never tracebacks | section=tests | frozen=no
"""s144 true-audit cycle 524 (S144-T-2045..S144-T-2048) - ops/loop/scratch_root.py.

The scratch root is what `<scratch>` means in CLAUDE.md (MAIN ORDER
2026-11-16 2145, E-ROOT): never a drive root or a drive-root child, never a
`..` climb. Measured on the pre-fix file:

- S144-T-2045: the drive-root refusal compared the LEXICAL path, so
  RC_SCRATCH_DIR=<drive>x\\.. (the drive root itself) and <drive>x\\..\\tmp
  (a drive-root child) were returned as valid, and so was a sidecar root
  spelled with a `..` part.
- S144-T-2046: a NUL, newline, tab or other control character in
  RC_SCRATCH_DIR was returned inside the Path; a NUL fails every later
  filesystem call and a newline splits the CLI's one-line output.
- S144-T-2047: the file-location fallback put the half-made module into
  sys.modules BEFORE exec_module and never took it out, so after one failed
  load every later call in the process returned that broken module; and a
  load failure escaped as a raw OSError / SyntaxError, past the CLI's
  RuntimeError handler, as a traceback.
- S144-T-2048: `python ops/loop/scratch_root.py` printed the path with
  print(), so a path the stdout encoding cannot hold (cp1252 on a redirected
  Windows stdout) died in a UnicodeEncodeError traceback.

Every drive-rooted literal is built from parts (see
tests/test_no_drive_root_scratch_e2145.py, which this file complements).
"""
from __future__ import annotations

import importlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "ops" / "loop" / "scratch_root.py"
FALLBACK_NAME = "rc_fleet_kit_fleet_lanes"
BS = chr(92)


def _mod():
    return importlib.import_module("ops.loop.scratch_root")


def _drive() -> str:
    """The host's drive of tmp, e.g. 'X:' + backslash, built from parts."""
    return os.path.splitdrive(os.path.normpath(Path(os.sep).absolute()))[0] + BS


# --------------------------------------------------------------------------- characterization
def test_override_absolute_path_is_returned_unchanged(tmp_path):
    deep = tmp_path / "a" / "b"
    assert _mod().scratch_root(env={"RC_SCRATCH_DIR": str(deep)}) == deep


def test_override_quotes_and_padding_are_stripped(tmp_path):
    deep = tmp_path / "a" / "b"
    got = _mod().scratch_root(env={"RC_SCRATCH_DIR": '  "' + str(deep) + '"  '})
    assert got == deep


def test_sidecar_derivation_without_override(tmp_path):
    sc = tmp_path / "sc"
    (sc / "RC").mkdir(parents=True)
    got = _mod().scratch_root(env={"FLEET_SIDECAR_ROOT": str(sc)})
    assert got == sc / "RC" / "Scratch"


# --------------------------------------------------------------------------- S144-T-2045
@pytest.mark.skipif(os.name != "nt", reason="drive roots are a Windows shape")
@pytest.mark.parametrize("tail", [
    "x" + BS + "..",
    "x" + BS + ".." + BS + "tmp",
    "a" + BS + "b" + BS + ".." + BS + ".." + BS + "tmp",
    "x" + BS + ".." + BS,
])
def test_override_dotdot_reaching_a_drive_root_is_refused(tail):
    with pytest.raises(RuntimeError, match=r"\.\."):
        _mod().scratch_root(env={"RC_SCRATCH_DIR": _drive() + tail})


def test_override_with_any_dotdot_part_is_refused(tmp_path):
    # Even a climb that lands deep is refused: the rule is "never `..`".
    climb = str(tmp_path / "a" / "b") + os.sep + ".." + os.sep + "c"
    with pytest.raises(RuntimeError, match=r"\.\."):
        _mod().scratch_root(env={"RC_SCRATCH_DIR": climb})


def test_a_dotdot_inside_a_name_is_not_a_climb(tmp_path):
    named = tmp_path / "a..b" / "..c"
    assert _mod().scratch_root(env={"RC_SCRATCH_DIR": str(named)}) == named


def test_sidecar_root_spelled_with_dotdot_is_refused(tmp_path):
    sc = tmp_path / "sc"
    (sc / "RC").mkdir(parents=True)
    (tmp_path / "x").mkdir()
    spelled = str(tmp_path / "x") + os.sep + ".." + os.sep + "sc"
    with pytest.raises(RuntimeError, match=r"\.\."):
        _mod().scratch_root(env={"FLEET_SIDECAR_ROOT": spelled})


# --------------------------------------------------------------------------- S144-T-2046
@pytest.mark.parametrize("code", [0x00, 0x09, 0x0A, 0x0D, 0x1F, 0x7F])
def test_override_with_a_control_character_is_refused(tmp_path, code):
    bad = str(tmp_path / "a") + chr(code) + "b"
    with pytest.raises(RuntimeError, match="control character"):
        _mod().scratch_root(env={"RC_SCRATCH_DIR": bad})


def test_refusal_message_does_not_echo_the_value(tmp_path):
    bad = str(tmp_path / "secretish") + chr(0) + "z"
    with pytest.raises(RuntimeError) as info:
        _mod().scratch_root(env={"RC_SCRATCH_DIR": bad})
    assert "secretish" not in str(info.value)


# --------------------------------------------------------------------------- S144-T-2047
@pytest.fixture
def fallback_only(monkeypatch, tmp_path):
    """Force the file-location fallback: the package import is blocked (None
    in sys.modules makes import_module raise ImportError) and _HERE points at
    a tmp tree whose fleet_kit/fleet_lanes.py the test writes (or not)."""
    mod = _mod()
    monkeypatch.setitem(sys.modules, "ops.fleet_kit.fleet_lanes", None)
    monkeypatch.delitem(sys.modules, FALLBACK_NAME, raising=False)
    here = tmp_path / "tree" / "ops" / "loop"
    here.mkdir(parents=True)
    monkeypatch.setattr(mod, "_HERE", here)
    yield mod, here.parent / "fleet_kit" / "fleet_lanes.py"
    sys.modules.pop(FALLBACK_NAME, None)


def test_missing_kit_file_is_a_runtime_error_every_call(fallback_only):
    mod, _kit_file = fallback_only
    for _ in range(2):
        with pytest.raises(RuntimeError, match="fleet kit unavailable"):
            mod._kit()
        assert FALLBACK_NAME not in sys.modules


def test_broken_kit_file_does_not_poison_sys_modules(fallback_only):
    mod, kit_file = fallback_only
    kit_file.parent.mkdir(parents=True)
    kit_file.write_bytes(b"def broken(:\n")
    for _ in range(2):
        with pytest.raises(RuntimeError, match="fleet kit unavailable"):
            mod._kit()
        assert FALLBACK_NAME not in sys.modules


def test_kit_file_raising_at_import_does_not_poison(fallback_only):
    mod, kit_file = fallback_only
    kit_file.parent.mkdir(parents=True)
    kit_file.write_bytes(b"raise OSError('boom')\n")
    with pytest.raises(RuntimeError, match="OSError"):
        mod._kit()
    assert FALLBACK_NAME not in sys.modules


def test_good_fallback_kit_loads_once_and_is_cached(fallback_only, tmp_path):
    mod, kit_file = fallback_only
    kit_file.parent.mkdir(parents=True)
    kit_file.write_bytes(
        b"LOADS = []\nLOADS.append(1)\n"
        b"def sidecar_root(environ=None):\n    return None\n"
        b"def sidecar_dir(code, kind, root=None):\n    return None\n")
    first = mod._kit()
    second = mod._kit()
    assert first is second
    assert sys.modules[FALLBACK_NAME] is first
    assert first.LOADS == [1]
    with pytest.raises(RuntimeError, match="scratch root unresolved"):
        mod.scratch_root(env={"FLEET_SIDECAR_ROOT": str(tmp_path)})


def test_package_import_raising_non_import_error_is_a_runtime_error(monkeypatch):
    mod = _mod()
    real = importlib.import_module

    def fake(name, *args, **kwargs):
        if name == "ops.fleet_kit.fleet_lanes":
            raise SyntaxError("half-made kit edit")
        return real(name, *args, **kwargs)

    monkeypatch.setattr(mod.importlib, "import_module", fake)
    with pytest.raises(RuntimeError, match="SyntaxError importing"):
        mod._kit()


def test_no_loader_for_the_kit_file_is_a_runtime_error(fallback_only, monkeypatch):
    mod, _kit_file = fallback_only
    monkeypatch.setattr(mod.importlib.util, "spec_from_file_location",
                        lambda *a, **k: None)
    with pytest.raises(RuntimeError, match="no loader"):
        mod._kit()
    assert FALLBACK_NAME not in sys.modules


def test_scratch_root_with_no_kit_raises_runtime_error(fallback_only):
    mod, _kit_file = fallback_only
    with pytest.raises(RuntimeError, match="fleet kit unavailable"):
        mod.scratch_root(env={"FLEET_SIDECAR_ROOT": ""})


def test_override_needs_no_kit(fallback_only, tmp_path):
    mod, _kit_file = fallback_only
    deep = tmp_path / "d" / "e"
    assert mod.scratch_root(env={"RC_SCRATCH_DIR": str(deep)}) == deep


# --------------------------------------------------------------------------- S144-T-2048 (CLI)
def _run_cli(env_extra: dict, encoding: str | None = None):
    env = {k: v for k, v in os.environ.items()
           if k not in ("PYTHONUTF8", "PYTHONIOENCODING", "RC_SCRATCH_DIR")}
    env.update(env_extra)
    if encoding:
        env["PYTHONIOENCODING"] = encoding
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(
        [sys.executable, str(SCRIPT)], check=False, env=env, capture_output=True,
        timeout=60, creationflags=flags, cwd=str(REPO_ROOT))


def test_cli_prints_the_override(tmp_path):
    deep = tmp_path / "a" / "b"
    proc = _run_cli({"RC_SCRATCH_DIR": str(deep)}, encoding="utf-8")
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.decode("utf-8").strip() == str(deep)
    assert proc.stderr == b""


def test_cli_refusal_is_one_stderr_line_exit_1(tmp_path):
    climb = str(tmp_path / "a") + os.sep + ".." + os.sep + "b"
    proc = _run_cli({"RC_SCRATCH_DIR": climb}, encoding="utf-8")
    assert proc.returncode == 1
    assert proc.stdout == b""
    err = proc.stderr.decode("ascii")
    assert err.startswith("scratch_root: ")
    assert "Traceback" not in err
    assert len(err.strip().splitlines()) == 1


def test_cli_unencodable_path_is_one_stderr_line_not_a_traceback(tmp_path):
    deep = tmp_path / ("a" + chr(0x65E5) + chr(0x672C))
    proc = _run_cli({"RC_SCRATCH_DIR": str(deep)}, encoding="cp1252")
    assert proc.returncode == 1
    assert proc.stdout == b"", "a mangled path must never reach stdout"
    err = proc.stderr.decode("ascii")
    assert "Traceback" not in err
    assert err.startswith("scratch_root: ")
    assert len(err.strip().splitlines()) == 1
    assert "PYTHONIOENCODING" in err


def test_cli_encodable_non_ascii_path_still_prints(tmp_path):
    deep = tmp_path / ("caf" + chr(0xE9))
    proc = _run_cli({"RC_SCRATCH_DIR": str(deep)}, encoding="cp1252")
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.decode("cp1252").strip() == str(deep)
