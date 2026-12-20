"""S144-P-1287 - the sibling-name sweep reads a BOM per-host config, and a
too-deep one is a FAULT (exit 3), not a traceback.

THE GAP (measured on lane/repo before the fix)
----------------------------------------------
``tools/sibling_name_sweep.py`` read the gitignored, hand-edited
``ops/moon_sync_repos.json`` as strict utf-8 in both ``load_config`` and
``_override_coded_parts``:

* a well-formed config saved with a UTF-8 BOM (Notepad, PowerShell 5.1
  ``Set-Content -Encoding UTF8``) read as ``JSONDecodeError`` and the sweep
  FAULTed, refusing every push, while ``tools/moon_sync_poller.py`` and
  ``tools/outbound_reciprocity_check.py`` read the same file fine;
* a config nested past the recursion limit raised ``RecursionError``, which
  neither reader caught, so the pre-push hook got a traceback and exit 1
  instead of the documented FAULT banner and exit 3.

THE DECISION
------------
Encoding only: both reads use utf-8-sig, and RecursionError joins OSError /
ValueError as "present but unreadable" (FAULT). Every fail-closed path stays:
junk JSON, a BOM followed by junk, non-utf-8 bytes and a malformed key are
still FAULT. The sweep stays ARMED WITH A MEASURED ESCAPE RATE ABOVE ZERO.

Synthetic placeholders only: every name is ASSEMBLED at run time.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

# HARD import: an absent gate must not read as a green run.
from tools import sibling_name_sweep as sweep  # noqa: E402

_D = "C:" + "\\"
_MAIN_LEAF = "Synth" + "keel" + "warden"
_RET_LEAF = "Synth" + "ember" + "dock"
_SIB_LEAF = "Synth" + "tide" + "mill"
_ENV_LEAF = "Synth" + "gale" + "yard"

_GOOD = {
    "repos": [_D + _SIB_LEAF],
    "participants": {"QW": _D + _SIB_LEAF},
    "narrowed_names": [],
    "retired": {"YQ": [_D + _RET_LEAF]},
    "supervisor": {"MAIN": _D + _MAIN_LEAF},
}
_BOM = b"\xef\xbb\xbf"
_DEEP = b'{"repos": ' + b"[" * 100000 + b"]" * 100000 + b"}"


@pytest.fixture(autouse=True)
def _hermetic_env(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("RC_MOON_SYNC_REPOS", raising=False)
    monkeypatch.delenv("RC_MOON_SYNC_NARROWED_NAMES", raising=False)
    monkeypatch.delenv("RC_SIBLING_SWEEP_BYPASS", raising=False)
    monkeypatch.setenv("RC_SIBLING_SWEEP_RUN_LOG", str(tmp_path / "runlog" / "runs.jsonl"))


def _root(tmp_path: Path, raw: bytes) -> Path:
    root = tmp_path / "cfgroot"
    (root / "ops").mkdir(parents=True, exist_ok=True)
    (root / "ops" / "moon_sync_repos.json").write_bytes(raw)
    return root


def _good_bytes() -> bytes:
    return json.dumps(_GOOD).encode("ascii")


def _env() -> dict:
    return {"RC_MOON_SYNC_REPOS": _D + _ENV_LEAF}


# --------------------------------------------------------------------------
# Red before the fix: a BOM config is read, not refused.
# --------------------------------------------------------------------------
def test_bom_config_arms_like_the_same_config_without_a_bom(tmp_path):
    plain = sweep.load_config(root=_root(tmp_path / "a", _good_bytes()), env={})
    bom = sweep.load_config(root=_root(tmp_path / "b", _BOM + _good_bytes()), env={})
    assert plain.mode == sweep.MODE_ARMED, plain.detail
    assert bom.mode == sweep.MODE_ARMED, bom.detail
    assert bom.names == plain.names
    assert bom.codes == plain.codes
    for leaf in (_SIB_LEAF, _MAIN_LEAF, _RET_LEAF):
        assert leaf in bom.names, leaf


def test_bom_config_keeps_coded_slots_under_the_env_override(tmp_path):
    plain = sweep.load_config(root=_root(tmp_path / "a", _good_bytes()), env=_env())
    bom = sweep.load_config(root=_root(tmp_path / "b", _BOM + _good_bytes()), env=_env())
    assert plain.mode == sweep.MODE_ARMED, plain.detail
    assert bom.mode == sweep.MODE_ARMED, bom.detail
    assert bom.names == plain.names
    for leaf in (_ENV_LEAF, _MAIN_LEAF, _RET_LEAF):
        assert leaf in bom.names, leaf


# --------------------------------------------------------------------------
# Red before the fix: a too-deep config is a FAULT, not a raised RecursionError.
# --------------------------------------------------------------------------
def test_too_deep_config_is_a_fault_not_a_raise(tmp_path):
    cfg = sweep.load_config(root=_root(tmp_path, _DEEP), env={})
    assert cfg.mode == sweep.MODE_FAULT
    assert "unreadable" in cfg.detail
    assert "RecursionError" in cfg.detail
    assert cfg.names == ()


def test_too_deep_config_under_the_env_override_is_a_fault_not_a_raise(tmp_path):
    cfg = sweep.load_config(root=_root(tmp_path, _DEEP), env=_env())
    assert cfg.mode == sweep.MODE_FAULT
    assert "unreadable" in cfg.detail
    assert "RecursionError" in cfg.detail
    assert cfg.names == ()


def test_main_exits_3_on_a_too_deep_config(tmp_path, capsys):
    root = _root(tmp_path, _DEEP)
    probe = tmp_path / "probe.txt"
    probe.write_text("nothing here\n", encoding="ascii")
    rc = sweep.main(["--scan-file", str(probe), "--config-root", str(root)])
    assert rc == sweep.EXIT_FAULT
    err = capsys.readouterr().err
    assert "FAULT" in err
    assert "Traceback" not in err


# --------------------------------------------------------------------------
# Controls: every fail-closed path stays closed (green before and after).
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "raw",
    [
        b"{not json",
        _BOM + b"{not json",
        _BOM + _BOM + _good_bytes(),
        b"\xff\xfe" + json.dumps(_GOOD).encode("utf-16-le"),
        b"\xff" + _good_bytes(),
    ],
    ids=["junk", "bom-then-junk", "double-bom", "utf16-bom", "non-utf8-byte"],
)
@pytest.mark.parametrize("override", [False, True], ids=["file", "env"])
def test_unreadable_configs_stay_fault(tmp_path, raw, override):
    cfg = sweep.load_config(root=_root(tmp_path, raw), env=_env() if override else {})
    assert cfg.mode == sweep.MODE_FAULT, cfg.mode
    assert "unreadable" in cfg.detail
    assert cfg.names == ()


def test_bom_config_with_a_malformed_key_stays_fault(tmp_path):
    blob = dict(_GOOD, supervisor=[_D + _MAIN_LEAF])
    cfg = sweep.load_config(
        root=_root(tmp_path, _BOM + json.dumps(blob).encode("ascii")), env={}
    )
    assert cfg.mode == sweep.MODE_FAULT
    assert len(cfg.malformed) == 1
    assert "'supervisor'" in sweep.mode_banner(cfg)
