#!/usr/bin/env python
"""Release-QA assertions for the REL-8 workflow (ADR-021 D8, s185 C46).

Every budget comes from tools/perf/budgets.json (the ONE budgets file); every
check is an assertion with an exit code, never a log line. Subcommands:

  wait-ready     --file F [--timeout S]
                 Wait for the --qa-ready-file JSON the app writes once its
                 first window loaded and its services answered /api/health;
                 fail when window_s is not under cold_start_to_window_s_max.
  installer-size --file F
                 Fail when the installer is not under installer_mb_max.
  check-install  --install-dir D --expect present|absent [--exe N]
                 [--uninstaller N] [--shortcut P] [--timeout S]
                 present: the exe, the uninstaller and an HKCU uninstall entry
                 pointing into D (and the Start-menu shortcut when given);
                 absent: none of them. Polled up to --timeout, because the
                 NSIS uninstaller re-runs itself from %TEMP% and returns early.
  check-path     --path P --expect present|absent [--timeout S]
                 The user-data folder kept / deleted.
  quit           --exe E --exe-dir D [--ports P,Q] [--timeout S]
                 Launch `E --quit` (the running app's single-instance handler
                 runs the tray's Quit), then poll the process inventory until
                 nothing from D runs and nothing listens on the ports; fail
                 when that takes quit_to_zero_processes_s_max or longer.

Common: --budgets (default the tracked file), --out (write the result JSON),
--timeout (seconds, a finite number 0 or more).
Exit codes: 0 pass, 1 assertion failed, 3 usage error. Usage covers every
argument error, a budget the check needs that is missing or not a finite
number above 0 (the check never passes on a budget it could not read), and
an --out that cannot be written (the result is printed first).

It never launches League, the Riot client, Vanguard or a game; `quit` only
launches the exe it is given, with --quit.
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import importlib
import json
import math
import ntpath
import stat
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

if sys.platform == "win32":
    import winreg

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from types import ModuleType

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def _mod(name: str) -> ModuleType:
    """Import one module by its literal name (every caller in this file passes a literal)."""
    return importlib.import_module(name)


# Bound after the sys.path insert above, so a direct `python tools/perf/...` run resolves tools/.
soak_mod = _mod("tools.perf.soak")
inv_mod = _mod("tools.perf.process_inventory")
polled_json = _mod("core.polled_json")

EXIT_OK, EXIT_FAIL, EXIT_USAGE = 0, 1, 3
READY_SCHEMA = 1
MB = 1024 * 1024
POLL_S = 0.25
UNINSTALL_SUBKEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
_NO_WINDOW = 0x08000000
_QUOTED_PAIR = 2
QUIT_LAUNCH_TIMEOUT_S = 60.0


@dataclasses.dataclass(frozen=True)
class PollClock:
    """The polling clock (a test seam): monotonic clock, sleep and poll interval."""

    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep
    poll_s: float = POLL_S


REAL_CLOCK = PollClock()


def budget(budgets: dict, key: str) -> float:
    """Return budgets[key] as a finite float above 0, else raise ValueError.

    A missing, boolean, non-numeric, NaN, infinite, zero or negative budget
    would make its check pass (or fail) without measuring anything, so it is
    a usage error instead.
    """
    value = budgets.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        msg = f"budget {key} is missing or not a number: {value!r}"
        raise ValueError(msg)
    if not math.isfinite(value) or value <= 0:
        msg = f"budget {key} must be a finite number above 0: {value!r}"
        raise ValueError(msg)
    return float(value)


def _check_timeout(timeout_s: float) -> None:
    """Raise ValueError unless timeout_s is a finite number 0 or more (NaN never times out)."""
    numeric = isinstance(timeout_s, (int, float)) and not isinstance(timeout_s, bool)
    if not numeric or not math.isfinite(timeout_s) or timeout_s < 0:
        msg = f"timeout must be a finite number of seconds, 0 or more: {timeout_s!r}"
        raise ValueError(msg)


def _timeout_arg(text: str) -> float:
    """Argparse type for --timeout: a finite float, 0 or more."""
    try:
        value = float(text)
        _check_timeout(value)
    except ValueError as exc:
        msg = f"invalid timeout {text!r}: a finite number of seconds, 0 or more"
        raise argparse.ArgumentTypeError(msg) from exc
    return value


# ---------------------------------------------------------------- ready file


def judge_ready(payload: dict, budgets: dict) -> list:
    """Return the violations of a ready-file payload against the budgets.

    Raises ValueError when cold_start_to_window_s_max is unusable (see budget()).
    The schema must be the integer READY_SCHEMA (True and 1.0 compare equal to
    1 but are not it); window_s must be a finite number 0 or more, because
    NaN compares false against any cap and a negative time is no measurement.
    """
    cap = budget(budgets, "cold_start_to_window_s_max")
    schema = payload.get("schema")
    if type(schema) is not int or schema != READY_SCHEMA:
        return [f"ready file schema {schema!r} != {READY_SCHEMA}"]
    window = payload.get("window_s")
    if isinstance(window, bool) or not isinstance(window, (int, float)):
        return ["ready file has no numeric window_s"]
    if not math.isfinite(window) or window < 0:
        return [f"ready file window_s {window!r} is not a finite number 0 or more"]
    if window >= cap:
        return [f"cold start to window {window} s >= {cap} s"]
    return []


def read_json(path: Path) -> dict | None:
    """Return the JSON object at path, or None (absent, partial or not an object)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def wait_until(check: Callable[[], list], timeout_s: float, timer: PollClock = REAL_CLOCK) -> tuple:
    """Poll check() until it returns no violations or timeout_s passes.

    Returns (violations, elapsed_s); violations are the last ones seen.
    Raises ValueError when timeout_s is not finite and 0 or more (a NaN or
    infinite timeout would poll forever).
    """
    _check_timeout(timeout_s)
    start = timer.clock()
    while True:
        bad = check()
        elapsed = timer.clock() - start
        if not bad or elapsed >= timeout_s:
            return bad, round(elapsed, 3)
        timer.sleep(timer.poll_s)


# ---------------------------------------------------------------- install


def find_uninstall_entries(entries: Iterable[dict], install_dir: str) -> list:
    r"""Return the uninstall entries whose UninstallString points into install_dir.

    Windows path rules (ntpath) on every platform: the entries are registry
    strings, so a test on a Linux runner judges them the same way. A quoted
    command takes the quoted path; an unquoted one runs to the first ".exe"
    (Windows resolves an unquoted path with spaces the same way, so
    "C:\Program Files\App\Uninstall App.exe /S" is in C:\Program Files\App),
    else to the first space.
    """
    base = ntpath.normcase(ntpath.normpath(str(install_dir))).rstrip("\\")
    out = []
    for e in entries:
        cmd = str(e.get("UninstallString") or e.get("QuietUninstallString") or "").strip()
        exe = _command_exe(cmd)
        if exe and ntpath.normcase(ntpath.dirname(ntpath.normpath(exe))) == base:
            out.append(e)
    return out


def _command_exe(cmd: str) -> str:
    """Return the executable path at the head of an uninstall command line."""
    if cmd.startswith('"'):
        return cmd.split('"')[1] if cmd.count('"') >= _QUOTED_PAIR else ""
    end = cmd.lower().find(".exe")
    if end != -1:
        tail = cmd[end + 4 : end + 5]
        if tail in {"", " "}:
            return cmd[: end + 4]
    return cmd.split(" ", 1)[0]


def read_uninstall_entries() -> list:
    """Return every HKCU uninstall entry as a dict ([] off Windows)."""
    if sys.platform != "win32":
        return []
    out = []
    try:
        root = winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_SUBKEY)
    except OSError:
        return out
    with root:
        index = 0
        while True:
            try:
                name = winreg.EnumKey(root, index)
            except OSError:
                break
            index += 1
            row = {"key": name}
            with contextlib.suppress(OSError), winreg.OpenKey(root, name) as sub:
                for field in ("DisplayName", "DisplayVersion", "UninstallString", "QuietUninstallString"):
                    with contextlib.suppress(OSError):
                        row[field] = str(winreg.QueryValueEx(sub, field)[0])
            out.append(row)
    return out


def install_state(
    install_dir: Path,
    exe: str,
    uninstaller: str,
    shortcut: Path | None,
    entries: Iterable[dict],
) -> dict:
    """Return what of an install is on disk and in the registry."""
    d = Path(install_dir)
    return {
        "dir": d.is_dir(),
        "exe": (d / exe).is_file(),
        "uninstaller": (d / uninstaller).is_file(),
        "registry": len(find_uninstall_entries(entries, str(d))),
        "shortcut": None if shortcut is None else Path(shortcut).exists(),
    }


def judge_install(state: dict, expect: str) -> list:
    """Return the violations of an install state against present / absent."""
    bad = []
    if expect == "present":
        if not state["exe"]:
            bad.append("app exe missing from the install dir")
        if not state["uninstaller"]:
            bad.append("uninstaller missing from the install dir")
        if state["registry"] < 1:
            bad.append("no HKCU uninstall entry for the install dir")
        if state["shortcut"] is False:
            bad.append("Start-menu shortcut missing")
        return bad
    if state["dir"]:
        bad.append("install dir still present")
    if state["registry"]:
        bad.append("HKCU uninstall entry still present")
    if state["shortcut"]:
        bad.append("Start-menu shortcut still present")
    return bad


# ---------------------------------------------------------------- quit


def quit_and_wait(
    *,
    launch: Callable[[], object],
    check: Callable[[], list],
    budget_s: float,
    timeout_s: float,
    timer: PollClock = REAL_CLOCK,
) -> tuple:
    """Launch the quit, then poll check() until empty; judge the time taken.

    Returns (summary, violations). quit_to_zero_s is None when it never
    emptied within timeout_s. Raises ValueError (before launching) when
    timeout_s is not finite and 0 or more.
    """
    _check_timeout(timeout_s)
    start = timer.clock()
    launch()
    while True:
        last = check()
        elapsed = round(timer.clock() - start, 3)
        if not last:
            bad = [] if elapsed < budget_s else [f"quit to zero processes {elapsed} s >= {budget_s} s"]
            return {"quit_to_zero_s": elapsed, "budget_s": budget_s, "last": []}, bad
        if elapsed >= timeout_s:
            return (
                {"quit_to_zero_s": None, "budget_s": budget_s, "last": last},
                [f"still not empty after {timeout_s} s: " + "; ".join(last)],
            )
        timer.sleep(timer.poll_s)


# ---------------------------------------------------------------- CLI


def _emit(result: dict, out: Path | None) -> int:
    """Print the result, then write --out; an unwritable --out is a usage error."""
    text = json.dumps(result, indent=2, ensure_ascii=True, default=str) + "\n"
    sys.stdout.write(text)
    for v in result.get("violations", ()):
        sys.stdout.write(f"release_qa: FAIL {v}\n")
    if out is not None:
        try:
            polled_json.atomic_write_bytes(out, text.encode("ascii"))
        except OSError as exc:
            sys.stderr.write(f"release_qa: cannot write --out {out}: {type(exc).__name__}\n")
            return EXIT_USAGE
    return EXIT_FAIL if result.get("violations") else EXIT_OK


def _cmd_wait_ready(args: argparse.Namespace, budgets: dict) -> dict:
    budget(budgets, "cold_start_to_window_s_max")  # usage error now, not after the wait
    payload = None

    def check() -> list:
        nonlocal payload
        payload = read_json(args.file)
        return [] if payload is not None else [f"no ready file at {args.file}"]

    missing, waited = wait_until(check, args.timeout)
    bad = missing or judge_ready(payload or {}, budgets)
    return {"check": "wait-ready", "waited_s": waited, "ready": payload, "violations": bad}


def _cmd_installer_size(args: argparse.Namespace, budgets: dict) -> dict:
    cap = budget(budgets, "installer_mb_max")
    try:
        st = Path(args.file).stat()
    except OSError:
        return {"check": "installer-size", "violations": [f"no installer at {args.file}"]}
    if not stat.S_ISREG(st.st_mode):
        return {"check": "installer-size", "violations": [f"{args.file} is not a file"]}
    size_mb = round(st.st_size / MB, 3)
    bad = [] if size_mb < cap else [f"installer {size_mb} MB >= {cap} MB"]
    return {"check": "installer-size", "installer_mb": size_mb, "budget_mb": cap, "violations": bad}


def _cmd_check_install(args: argparse.Namespace, _budgets: dict) -> dict:
    state: dict = {}
    # The registry holds absolute paths: a relative --install-dir would match
    # no entry, so "absent" would pass with the entry still there.
    install_dir = Path(args.install_dir).absolute()

    def check() -> list:
        nonlocal state
        state = install_state(install_dir, args.exe, args.uninstaller, args.shortcut, read_uninstall_entries())
        return judge_install(state, args.expect)

    bad, waited = wait_until(check, args.timeout)
    return {"check": "check-install", "expect": args.expect, "state": state, "waited_s": waited, "violations": bad}


def _cmd_check_path(args: argparse.Namespace, _budgets: dict) -> dict:
    def check() -> list:
        there = Path(args.path).exists()
        if args.expect == "present":
            return [] if there else [f"{args.path} is missing"]
        return [f"{args.path} still present"] if there else []

    bad, waited = wait_until(check, args.timeout)
    return {"check": "check-path", "expect": args.expect, "path": str(args.path), "waited_s": waited, "violations": bad}


def _cmd_quit(args: argparse.Namespace, budgets: dict) -> dict:
    quit_budget = budget(budgets, "quit_to_zero_processes_s_max")
    timeout = args.timeout if args.timeout is not None else max(3 * quit_budget, 30.0)
    ports = inv_mod.parse_ports(args.ports)
    final: dict = {}

    launched: dict = {}

    def launch() -> None:
        # The second instance hands --quit to the running app and exits at
        # once; it is waited for (bounded), and it counts as an app process
        # until it has gone.
        try:
            done = subprocess.run(
                [str(args.exe), "--quit"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=_NO_WINDOW if sys.platform == "win32" else 0,
                timeout=QUIT_LAUNCH_TIMEOUT_S,
                check=False,
            )
            launched["rc"] = done.returncode
        except (OSError, subprocess.SubprocessError) as exc:
            launched["error"] = type(exc).__name__

    def check() -> list:
        nonlocal final
        snap = inv_mod.snapshot(exe_dir=str(args.exe_dir), ports=ports)
        bad = inv_mod.evaluate(snap, expect_empty=True)
        snap.pop("_selected", None)
        final = snap
        return bad

    summary, bad = quit_and_wait(launch=launch, check=check, budget_s=quit_budget, timeout_s=timeout)
    if "error" in launched:
        bad = [f"could not run {args.exe} --quit ({launched['error']})", *bad]
    return {"check": "quit", **summary, "quit_launch": launched, "inventory": final, "violations": bad}


def build_parser() -> argparse.ArgumentParser:
    """Return the CLI parser (one subcommand per assertion)."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p: argparse.ArgumentParser, timeout: float | None) -> None:
        p.add_argument("--budgets", type=Path, default=soak_mod.BUDGETS_PATH)
        p.add_argument("--out", type=Path, default=None)
        p.add_argument("--timeout", type=_timeout_arg, default=timeout)

    p = sub.add_parser("wait-ready")
    p.add_argument("--file", type=Path, required=True)
    common(p, 240.0)
    p = sub.add_parser("installer-size")
    p.add_argument("--file", type=Path, required=True)
    common(p, 0.0)
    p = sub.add_parser("check-install")
    p.add_argument("--install-dir", type=Path, required=True)
    p.add_argument("--expect", choices=("present", "absent"), required=True)
    p.add_argument("--exe", default="Amberstone.exe")
    p.add_argument("--uninstaller", default="Uninstall Amberstone.exe")
    p.add_argument("--shortcut", type=Path, default=None)
    common(p, 0.0)
    p = sub.add_parser("check-path")
    p.add_argument("--path", type=Path, required=True)
    p.add_argument("--expect", choices=("present", "absent"), required=True)
    common(p, 0.0)
    p = sub.add_parser("quit")
    p.add_argument("--exe", type=Path, required=True)
    p.add_argument("--exe-dir", type=Path, required=True)
    p.add_argument("--ports", default="")
    common(p, None)
    return ap


_COMMANDS = {
    "wait-ready": _cmd_wait_ready,
    "installer-size": _cmd_installer_size,
    "check-install": _cmd_check_install,
    "check-path": _cmd_check_path,
    "quit": _cmd_quit,
}


def main(argv: list | None = None) -> int:
    """CLI entry: run one assertion; exit 0 pass, 1 fail, 3 usage."""
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:
        # argparse exits 2 on a bad argument (3 is this tool's usage code)
        # and 0 for --help.
        return EXIT_OK if exc.code in {0, None} else EXIT_USAGE
    try:
        budgets = soak_mod.load_budgets(args.budgets)
    except (OSError, ValueError) as exc:
        sys.stderr.write(f"release_qa: budgets: {exc}\n")
        return EXIT_USAGE
    try:
        result = _COMMANDS[args.cmd](args, budgets)
    except ValueError as exc:
        sys.stderr.write(f"release_qa: {exc}\n")
        return EXIT_USAGE
    return _emit(result, args.out)


if __name__ == "__main__":
    sys.exit(main())
