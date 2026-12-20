# arch: tool - desktop E2E harness core (rails-gated) | section=tools | frozen=no
"""Desktop E2E harness core (ADR-019, operator order s182).

`Harness` wraps a backend (the real one is `backend.RealBackend`: pywinauto UIA,
mss, pywin32, imported only there and only inside the tools venv) and routes
EVERY action through the rails in `rails.py`:

  - the STOP file is checked before every action (rail d);
  - input goes only to windows of processes this run started (rail c), whose
    image is not on the deny-list (rail a), never while a game runs (rail a/b),
    and keystrokes only while the foreground window is owned;
  - text that looks like a secret is never typed or logged (rail e);
  - every action is appended to `<run dir>/actions.jsonl` (rail f), and
    `finish()` writes `report.json` with the sha256 of every evidence file,
    plus `report.json.sha256`.

Evidence lives under `<sidecar>/RC/Walk/<run id>/` (sibling of the scratch root
from `ops/loop/scratch_root.py`); the tools venv under `<sidecar>/RC/Tools/`.
This module imports no GUI package, so the normal suite unit-tests it.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import os
import re
import sys
import time
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import TYPE_CHECKING

from core.polled_json import atomic_write_bytes
from tools.desktop_e2e import rails

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

# A backend handle is opaque to this module. `backend` is any object with the
# operations `backend.RealBackend` provides (launch, find_window, window_pid,
# process_name, running_process_names, foreground_pid, focus, click,
# press_button, type_keys, read_text, screenshot_desktop, screenshot_window,
# close_window, pid_alive, kill); `win` is whatever find_window returns (a
# pywinauto WindowSpecification in the real backend, a dict in tests). Only the
# backend ever reads a window handle, so this module treats both as opaque.
Backend = object
Window = object

REPO = Path(__file__).resolve().parent.parent.parent


def _scratch_root() -> Path:
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    from ops.loop.scratch_root import scratch_root
    return Path(scratch_root())


def default_evidence_root() -> Path:
    """Return `<sidecar>/RC/Walk` - the sibling of RC's scratch root."""
    return _scratch_root().parent / "Walk"


def new_run_id(prefix: str = "desktop") -> str:
    """Return a unique run id: prefix, a local-time stamp and this pid."""
    stamp = time.strftime("%Y%m%dT%H%M%S", time.localtime())
    return f"{prefix}-{stamp}-{os.getpid()}"


def _now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


# The run's own records: an evidence file must never BE one of them (a
# screenshot named actions.jsonl would overwrite the rail-f log). Compared
# case-insensitively, because NTFS is.
_RECORD_NAMES = frozenset({"actions.jsonl", "report.json", "report.json.sha256"})
# Windows device names: "nul.png" opens the NUL device on Windows 10, not a file.
_DEVICE_STEM = re.compile(r"^(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])$", re.IGNORECASE)
# Characters Windows refuses in a file name, plus every control character.
_BAD_NAME_CHARS = re.compile(r'[<>:"|?*\x00-\x1f]')
# Keys `_log` and `step` own; a caller detail with one of these names is
# renamed `detail_<key>` instead of overwriting the record field.
_RESERVED_KEYS = frozenset({"at", "action", "step", "ok"})


def _safe_name(name: str) -> str:
    """Return a bare file name inside the run dir, or raise if it could escape."""
    # Refused: a path (separator, drive, absolute), "." / "..", a character
    # Windows refuses or any control character, a trailing dot or space (Win32
    # strips them, so "actions.jsonl." IS actions.jsonl), a device name such as
    # CON or nul.png, and the run's own record names in any letter case.
    name = str(name)
    stem = name.split(".", 1)[0].rstrip(" ")
    if (not name or name in (".", "..") or "/" in name or "\\" in name
            or _BAD_NAME_CHARS.search(name) or name[-1] in ". "
            or _DEVICE_STEM.match(stem)
            or name.lower() in _RECORD_NAMES
            or PureWindowsPath(name).is_absolute()
            or PurePosixPath(name).is_absolute()):
        msg = f"evidence name must be a bare file name: {name!r}"
        raise ValueError(msg)
    return name


# argv as a list of str: a lone str / bytes / PathLike is ONE item, never its
# characters (the deny-list must see the real image name); an empty argv or a
# blank program is a ValueError before any backend call.
def _argv_items(argv: object) -> list[str]:
    if isinstance(argv, (str, bytes, os.PathLike)):
        argv = [argv]
    items = [os.fsdecode(a) if isinstance(a, (bytes, os.PathLike)) else str(a)
             for a in argv]
    if not items or not items[0].strip():
        msg = "launch argv must name a program"
        raise ValueError(msg)
    return items


# A wait in seconds that can end: NaN or an infinity would spin forever.
def _finite_seconds(timeout: object) -> float:
    value = float(timeout)
    if not math.isfinite(value):
        msg = f"timeout must be finite seconds, got {value!r}"
        raise ValueError(msg)
    return value


# finish()'s polite-close wait: one that could never end (NaN, an infinity, not
# a number) reads as 0, so teardown goes straight to the kill.
def _teardown_wait(timeout: object) -> float:
    try:
        return _finite_seconds(timeout)
    except (TypeError, ValueError):
        return 0.0


class Harness:
    """Rails-gated desktop actions with an evidence folder per run."""

    def __init__(self, backend: Backend, *, evidence_root: Path | None = None,
                 run_id: str | None = None, stop_paths: Sequence[Path] | None = None,
                 env: Mapping[str, str] | None = None, echo: bool = False) -> None:
        """Make a run folder under the evidence root and log the start marker."""
        self.backend = backend
        self.run_id = run_id or new_run_id()
        root = Path(evidence_root) if evidence_root else default_evidence_root()
        self.run_dir = root / _safe_name(self.run_id)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.stop_paths = list(stop_paths) if stop_paths is not None \
            else rails.stop_paths(REPO)
        self.env = dict(os.environ if env is None else env)
        self.echo = echo
        self.owned: list[int] = []
        self._windows: dict[int, Window] = {}
        self.steps: list[dict] = []
        self.started = _now()
        self._log("start", run_dir=str(self.run_dir))

    # -- logging (rail f) --------------------------------------------------------
    # `value` as strict-JSON data with every string redacted (rail e). Total: a
    # str anywhere (nested in a list, tuple or dict, or a dict key) is
    # redacted; bool / int / None and finite floats pass; a non-finite float,
    # bytes, a Path or any other object becomes its redacted str / repr, so a
    # record can always be written and never carries NaN.
    def _clean(self, value: object) -> object:
        if value is None or isinstance(value, (bool, int)):
            out = value
        elif isinstance(value, float):
            out = value if math.isfinite(value) else repr(value)
        elif isinstance(value, dict):
            out = {self._clean(k if isinstance(k, str) else repr(k)):
                   self._clean(v) for k, v in value.items()}
        elif isinstance(value, (list, tuple)):
            out = [self._clean(v) for v in value]
        else:
            text = value if isinstance(value, str) else (
                os.fsdecode(value) if isinstance(value, os.PathLike) else repr(value))
            out = rails.redact(text, self.env)
        return out

    # Caller detail, cleaned; a key naming a record field (at, action, step,
    # ok) is kept as `detail_<key>` rather than overwriting that field.
    def _detail(self, detail: Mapping[str, object]) -> dict:
        return {(f"detail_{k}" if k in _RESERVED_KEYS else k): self._clean(v)
                for k, v in detail.items()}

    def _log(self, action: str, **fields: object) -> None:
        row = {"at": _now(), "action": action}
        for k, v in fields.items():
            row[k] = self._clean(v)
        line = json.dumps(row, ensure_ascii=True, allow_nan=False)
        with (self.run_dir / "actions.jsonl").open("a", encoding="ascii",
                                                    newline="\n") as fh:
            fh.write(line + "\n")
        if self.echo:
            sys.stdout.write(line + "\n")
            sys.stdout.flush()

    def step(self, name: str, *, ok: bool, **detail: object) -> bool:
        """Record one named step result and log it; return `ok`."""
        # The name and every detail value are redacted at any depth and made
        # strict JSON (`_clean`), so a step can never break `finish()`; a
        # detail key naming a record field is kept as `detail_<key>`.
        row = {"step": self._clean(str(name)), "ok": bool(ok),
               **self._detail(detail)}
        self.steps.append(row)
        self._log("step", **row)
        return bool(ok)

    # -- guards --------------------------------------------------------------
    def _stop(self) -> None:
        rails.check_stop(self.stop_paths)

    def _owned_pid(self, pid: int) -> int:
        if pid not in self.owned:
            msg = (f"refused: pid {pid} was not started by run {self.run_id} "
                   "(ADR-019 rail c)")
            raise rails.NotOwned(msg)
        rails.assert_not_denied(self.backend.process_name(pid), "owned process")
        return pid

    def _guard(self, action: str, win: Window | None = None, *,
               input_: bool = False, keys: bool = False) -> int | None:
        """Gate one action (STOP, ownership, game, foreground); return the pid."""
        try:
            self._stop()
            pid = None
            if win is not None:
                pid = self._owned_pid(self.backend.window_pid(win))
            if input_:
                rails.assert_no_game(self.backend.running_process_names())
                if keys:
                    fg = self.backend.foreground_pid()
                    if fg not in self.owned:
                        msg = (f"refused: foreground pid {fg} is not owned by run "
                               f"{self.run_id}; keystrokes would land in it "
                               "(ADR-019 rail c)")
                        raise rails.NotOwned(msg)
                    rails.assert_not_denied(self.backend.process_name(fg),
                                            "foreground process")
        except rails.RailViolation as exc:
            self._log("refused", target=action, rail=type(exc).__name__,
                      reason=str(exc))
            raise
        return pid

    # -- actions ---------------------------------------------------------------
    def launch(self, argv: Sequence[str]) -> int:
        """Start a process the run owns, after the deny-list and STOP checks."""
        argv = _argv_items(argv)
        try:
            self._stop()
            rails.assert_not_denied(argv[0], "launch target")
        except rails.RailViolation as exc:
            self._log("refused", target="launch", rail=type(exc).__name__,
                      reason=str(exc))
            raise
        pid = int(self.backend.launch(argv))
        self.owned.append(pid)
        self._log("launch", argv=" ".join(argv), pid=pid)
        return pid

    def find_window(self, pid: int, timeout: float = 15.0) -> Window:
        """Find the top window of an owned pid and remember it for teardown."""
        try:
            self._stop()
            self._owned_pid(pid)
        except rails.RailViolation as exc:
            self._log("refused", target="find_window", rail=type(exc).__name__,
                      reason=str(exc))
            raise
        win = self.backend.find_window(pid, timeout)
        self._windows[pid] = win
        self._log("find_window", pid=pid)
        return win

    def focus(self, win: Window) -> None:
        """Bring an owned window to the foreground."""
        pid = self._guard("focus", win, input_=True)
        self.backend.focus(win)
        self._log("focus", pid=pid)

    def click(self, win: Window, spec: Mapping[str, object]) -> None:
        """Click a child of an owned window, re-checking the foreground."""
        spec = dict(spec)
        # Encoded BEFORE the click, from cleaned data, so the rail-f row can
        # never fail after the input already happened.
        spec_text = json.dumps(self._clean(spec), sort_keys=True, allow_nan=False)
        pid = self._guard("click", win, input_=True)
        self.backend.focus(win)
        # Real mouse input lands on whatever is on top: re-check the foreground.
        self._guard("click", win, input_=True, keys=True)
        self.backend.click(win, spec)
        self._log("click", pid=pid, spec=spec_text)

    def type_text(self, win: Window, text: str) -> None:
        """Type literal text into an owned, foreground window (never a secret)."""
        try:
            rails.assert_not_secret(text, self.env)
        except rails.SecretRefused as exc:
            self._log("refused", target="type_text", rail=type(exc).__name__,
                      reason=str(exc))
            raise
        pid = self._guard("type_text", win, input_=True, keys=True)
        self.backend.type_keys(win, rails.escape_keys(text))
        self._log("type_text", pid=pid, chars=len(text), text=text)

    def press_button(self, win: Window, title: str) -> None:
        """Invoke a titled button in an owned window (e.g. a save dialog)."""
        pid = self._guard("press_button", win, input_=True)
        self.backend.press_button(win, title)
        self._log("press_button", pid=pid, title=title)

    def read_text(self, win: Window, spec: Mapping[str, object]) -> str:
        """Read text from a child of an owned window through the UIA tree."""
        pid = self._guard("read_text", win)
        text = self.backend.read_text(win, dict(spec))
        self._log("read_text", pid=pid, chars=len(text or ""), text=text or "")
        return text

    def screenshot_desktop(self, name: str) -> tuple[int, int]:
        """Capture the whole desktop to `name` in the run dir; return its size."""
        name = _safe_name(name)
        self._guard("screenshot_desktop")
        dims = self.backend.screenshot_desktop(self.run_dir / name)
        self._log("screenshot_desktop", file=name, size=list(dims))
        return tuple(dims)

    def screenshot_window(self, win: Window, name: str) -> None:
        """Capture an owned window to `name` in the run dir."""
        name = _safe_name(name)
        pid = self._guard("screenshot_window", win)
        self.backend.screenshot_window(win, self.run_dir / name)
        self._log("screenshot_window", pid=pid, file=name)

    def close(self, win: Window) -> None:
        """Politely close an owned window (WM_CLOSE)."""
        pid = self._guard("close", win)
        self.backend.close_window(win)
        self._log("close", pid=pid)

    def wait_gone(self, pid: int, timeout: float) -> bool:
        """Wait up to `timeout` seconds for `pid` to exit; return whether it did."""
        # A NaN or infinite timeout is a ValueError: it would spin forever.
        deadline = time.monotonic() + max(0.0, _finite_seconds(timeout))
        while True:
            if not self.backend.pid_alive(pid):
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.2)

    # -- teardown + report -------------------------------------------------------
    def finish(self, *, ok: bool, close_timeout: float = 10.0) -> dict:
        """Close every owned pid still alive, then write the signed report.

        WM_CLOSE first, then taskkill of that pid only; never raises on the STOP
        file, because teardown of the run's OWN processes is always allowed. A
        NaN / infinite `close_timeout` skips the polite close (it could never
        end) and goes straight to the kill.
        """
        close_timeout = _teardown_wait(close_timeout)
        leftovers = []
        for pid in self.owned:
            if not self.backend.pid_alive(pid):
                continue
            win = self._windows.get(pid)
            if win is not None and close_timeout > 0:
                try:
                    self.backend.close_window(win)
                except Exception as exc:  # noqa: BLE001 - teardown must reach the kill
                    # The real backend's PostMessage raises pywintypes.error,
                    # which is not an OSError; a dead handle must not stop the
                    # teardown of every later pid or cost the run its report.
                    self._log("teardown_close_failed", pid=pid,
                              error=type(exc).__name__)
                else:
                    self._log("teardown_close", pid=pid)
                if self.wait_gone(pid, close_timeout):
                    continue
            self.backend.kill(pid)
            self._log("teardown_kill", pid=pid)
            leftovers.append(pid)
        alive = [p for p in self.owned if self.backend.pid_alive(p)]
        all_ok = bool(ok) and all(s["ok"] for s in self.steps) and not alive
        self._log("finish", ok=all_ok, killed=leftovers, still_alive=alive)
        files = {}
        for f in sorted(self.run_dir.iterdir()):
            if f.is_file() and f.name not in ("report.json", "report.json.sha256"):
                files[f.name] = hashlib.sha256(f.read_bytes()).hexdigest()
        report = {
            "run_id": self.run_id,
            "started": self.started,
            "finished": _now(),
            "ok": all_ok,
            "steps": self.steps,
            "owned_pids": list(self.owned),
            "killed_pids": leftovers,
            "still_alive": alive,
            "files": files,
            "rails": {
                "deny_process_patterns": list(rails.DENY_PROCESS_PATTERNS),
                "game_process_patterns": list(rails.GAME_PROCESS_PATTERNS),
                "stop_files": [str(p) for p in self.stop_paths],
            },
        }
        body = (json.dumps(report, indent=2, ensure_ascii=True, allow_nan=False)
                + "\n").encode("ascii")
        atomic_write_bytes(self.run_dir / "report.json", body)
        digest = hashlib.sha256(body).hexdigest()
        atomic_write_bytes(self.run_dir / "report.json.sha256",
                           f"{digest}  report.json\n".encode("ascii"))
        return report
