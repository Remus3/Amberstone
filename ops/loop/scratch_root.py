#!/usr/bin/env python
"""RC's one named scratch root - what `<scratch>` means in CLAUDE.md and the
prompts (MAIN ORDER 2026-11-16 2145, E-ROOT).

Order: env RC_SCRATCH_DIR (absolute, and never a drive root or a drive-root
child), else the fleet kit's `<sidecar root>/RC/Scratch` (the folder name of
the sidecar root lives in the kit only, so no machine path enters this file),
else RuntimeError - there is no silent fallback, because the old fallbacks
(a drive-root tmp folder, a `..` climb out of a worktree) are the bug.

Either source is refused (RuntimeError, the value never echoed) when it is
relative, holds a control character (a NUL fails every later filesystem
call, a newline splits the CLI's one line), has a `..` part (the drive-root
test is lexical, so `<drive>x\\..` WAS the drive root and passed it; the rule
is "never `..`", so every climb is refused, not only one that lands on a
root), or is a drive root or a drive-root child (s144 true-audit,
S144-T-2045 / S144-T-2046).

The kit is imported as `ops.fleet_kit.fleet_lanes`, else loaded from the
file beside this one. A failed load leaves nothing in sys.modules and raises
RuntimeError("fleet kit unavailable: ..."), so a later call retries instead
of getting a half-made module (S144-T-2047).

`python ops/loop/scratch_root.py` prints the resolved path, exit 0; any
refusal, or a path the stdout encoding cannot hold, is one ASCII line on
stderr, exit 1, and nothing on stdout - a mangled path must never be
printed as if it were the root (S144-T-2048).
"""
from __future__ import annotations

import importlib
import importlib.util
import os
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
CODE = "RC"
ENV_VAR = "RC_SCRATCH_DIR"
_FALLBACK_NAME = "rc_fleet_kit_fleet_lanes"


def _kit():
    try:
        return importlib.import_module("ops.fleet_kit.fleet_lanes")
    except ImportError:
        pass
    except Exception as exc:
        raise RuntimeError(
            f"fleet kit unavailable: {type(exc).__name__} importing "
            "ops.fleet_kit.fleet_lanes") from exc
    name = _FALLBACK_NAME
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(
        name, _HERE.parent / "fleet_kit" / "fleet_lanes.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("fleet kit unavailable: no loader for fleet_lanes.py")
    mod = importlib.util.module_from_spec(spec)
    # Registered before exec_module (a module body may look itself up), and
    # taken out again on ANY failure, so the cache never holds a broken one.
    sys.modules[name] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException as exc:
        if sys.modules.get(name) is mod:
            del sys.modules[name]
        if not isinstance(exc, Exception):
            raise  # KeyboardInterrupt / SystemExit propagate unchanged
        raise RuntimeError(
            f"fleet kit unavailable: {type(exc).__name__} loading "
            "fleet_lanes.py") from exc
    return mod


def _refuse_root_child(p: Path, what: str) -> Path:
    if any(ord(c) < 0x20 or ord(c) == 0x7F for c in str(p)):
        raise RuntimeError(f"{what} holds a control character")
    if not p.is_absolute():
        raise RuntimeError(f"{what} must be an absolute path")
    if ".." in p.parts:
        raise RuntimeError(f"{what} must not climb with a '..' part")
    if p == Path(p.anchor) or p.parent == Path(p.anchor):
        raise RuntimeError(f"{what} refuses a drive root or a drive-root child")
    return p


def scratch_root(env=None) -> Path:
    env = os.environ if env is None else env
    override = (env.get(ENV_VAR) or "").strip().strip('"')
    if override:
        return _refuse_root_child(Path(override), ENV_VAR)
    kit = _kit()
    root = kit.sidecar_root(environ=env)
    got = kit.sidecar_dir(CODE, "Scratch", root=root or "")
    if got is None:
        raise RuntimeError(
            f"scratch root unresolved: set {ENV_VAR} or FLEET_SIDECAR_ROOT "
            f"(the sidecar root must hold a {CODE} folder)")
    return _refuse_root_child(Path(got), "sidecar scratch root")


def main() -> int:
    try:
        text = str(scratch_root())
    except RuntimeError as exc:
        print(f"scratch_root: {exc}", file=sys.stderr)
        return 1
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        text.encode(encoding)
    except (UnicodeEncodeError, LookupError):
        print(f"scratch_root: the resolved path {ascii(text)} cannot be "
              f"written in the stdout encoding {ascii(encoding)}; set "
              "PYTHONIOENCODING=utf-8 (or PYTHONUTF8=1) and re-run",
              file=sys.stderr)
        return 1
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
