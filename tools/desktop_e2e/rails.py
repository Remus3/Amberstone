# arch: tool - desktop E2E rails (stdlib) | section=tools | frozen=no
"""Safety rails for the desktop E2E harness (ADR-019, operator order s182).

Pure stdlib: the normal test suite imports this module with the repo Python,
which has neither pywinauto nor mss. Every rail the harness enforces lives
here as a predicate or a raise, so `tests/test_desktop_e2e_rails.py` proves it
with a fake backend.

Rails (ADR-019):
  (a) no input to a Riot / League / TFT / Vanguard process - deny-list by
      image name (`DENY_PROCESS_PATTERNS`) - and no input at all while a game
      process (`GAME_PROCESS_PATTERNS`) runs. Whole-desktop screenshots stay
      allowed.
  (b) never queue, accept or play a match: structural - the harness has no
      client API surface and cannot send input to a denied process.
  (c) touch and close only processes the run started (`NotOwned`).
  (d) STOP file `ops/loop/control/desktop_e2e.STOP` (this tree and the main
      checkout) halts every action (`KillSwitchEngaged`).
  (e) never type a secret (`SecretRefused`), and redact before logging.
"""
from __future__ import annotations

import fnmatch
import importlib.util
import os
import re
from collections.abc import Iterable, Mapping
from pathlib import Path, PureWindowsPath
from types import ModuleType

# Riot client, League client and game, TFT client, Vanguard tray / service.
# Globs on the image basename, case-insensitive. NEVER empty (guarded).
DENY_PROCESS_PATTERNS: tuple[str, ...] = (
    "LeagueClient*",
    "League of Legends*",
    "TFTClient*",
    "RiotClient*",
    "Riot Client*",
    "vgc*",
    "vgtray*",
)

# While any of these runs a game is live: the harness sends NO input at all
# (focus can be stolen mid-keystroke, and Vanguard watches input).
GAME_PROCESS_PATTERNS: tuple[str, ...] = ("League of Legends*",)

STOP_NAME = "desktop_e2e.STOP"

_SECRET_ENV_NAME = re.compile(r"KEY|TOKEN|SECRET|PASSW|CREDENTIAL|AUTH", re.IGNORECASE)
_MIN_ENV_SECRET = 8
_KEY_SPECIALS = "{}+^%~()"
REDACTED = "<redacted>"


class RailViolation(RuntimeError):
    """A safety rail refused an action. Never retried."""


class KillSwitchEngaged(RailViolation):
    """The STOP file exists."""


class DeniedProcess(RailViolation):
    """The target is a Riot / League / TFT / Vanguard process."""


class GameRunning(RailViolation):
    """A game process runs; no input is sent."""


class NotOwned(RailViolation):
    """The target process was not started by this run."""


class SecretRefused(RailViolation):
    """The text looks like a secret; it is neither typed nor logged."""


def _as_text(name: object) -> str:
    """Return `name` as text: bytes and os.PathLike decode, None reads as ''."""
    if name is None:
        return ""
    if isinstance(name, (bytes, os.PathLike)):
        return os.fsdecode(name)
    return str(name)


def _basename(name: object) -> str:
    return PureWindowsPath(_as_text(name)).name.strip()


def _one_or_many(items: object) -> list:
    """Treat a lone str / bytes / os.PathLike as ONE item, never as characters."""
    if isinstance(items, (str, bytes, os.PathLike)):
        return [items]
    return list(items)


def _matches(name: str, patterns: Iterable[str]) -> bool:
    base = _basename(name).lower()
    if not base:
        return False
    return any(fnmatch.fnmatchcase(base, p.lower()) for p in patterns)


def is_denied_process(name: str) -> bool:
    """Report whether `name` (image name or full path) is on the deny-list."""
    return _matches(name, DENY_PROCESS_PATTERNS)


def assert_not_denied(name: str, what: str = "target") -> None:
    """Refuse a Riot / League / TFT / Vanguard process by image name."""
    if is_denied_process(name):
        msg = (f"refused: {what} {_basename(name)!r} is a Riot/League/TFT/Vanguard "
               "process; the desktop harness never sends input to it (ADR-019 rail a)")
        raise DeniedProcess(msg)


def game_running(names: Iterable[str]) -> str | None:
    """Return the first running image name that means a game is live, else None."""
    for n in _one_or_many(names):
        if _matches(n, GAME_PROCESS_PATTERNS):
            return _basename(n)
    return None


def assert_no_game(names: Iterable[str]) -> None:
    """Refuse any input while a game process is in the running set."""
    hit = game_running(names)
    if hit:
        msg = (f"refused: {hit!r} is running (a live game); the desktop harness "
               "sends no input while a game runs (ADR-019 rail a/b)")
        raise GameRunning(msg)


# -- (d) STOP file ------------------------------------------------------------

def _main_checkout(repo: Path) -> Path:
    """Return the main checkout of `repo` (itself unless a linked worktree)."""
    dotgit = repo / ".git"
    if not dotgit.is_file():
        return repo
    try:
        text = dotgit.read_text(encoding="utf-8").strip()
    except OSError:
        return repo
    if not text.startswith("gitdir:"):
        return repo
    gitdir = Path(text[len("gitdir:"):].strip())
    if not gitdir.is_absolute():
        gitdir = repo / gitdir
    common_file = gitdir / "commondir"
    try:
        common = (gitdir / common_file.read_text(encoding="utf-8").strip()).resolve()
    except OSError:
        common = gitdir.parent.parent
    return common.parent


def stop_paths(repo: Path) -> list[Path]:
    """Return the STOP files honoured for `repo`: its own and the main checkout's."""
    repo = Path(repo).resolve()
    out: list[Path] = []
    for root in (repo, _main_checkout(repo)):
        p = root / "ops" / "loop" / "control" / STOP_NAME
        if p not in out:
            out.append(p)
    return out


def _stop_present(path: Path) -> bool:
    """Report whether a STOP entry exists at `path`, failing CLOSED."""
    # os.lstat, not Path.exists(): a dangling symlink named STOP is still the
    # operator's STOP. Only a definite absence (no such file, or a parent that
    # is not a directory) reads as absent; any other error - an unreadable
    # parent, a NUL byte, an over-long name - reads as present, because a kill
    # switch that cannot be checked must not be read as off.
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except (OSError, ValueError):
        return True
    return True


def check_stop(paths: Iterable[Path] | Path | str) -> None:
    """Refuse every action while any STOP file in `paths` (or one path) exists."""
    # A lone str or os.PathLike is one path, never iterated per character.
    for p in _one_or_many(paths):
        if _stop_present(Path(p)):
            msg = f"refused: kill switch {Path(p).name} is present (ADR-019 rail d)"
            raise KillSwitchEngaged(msg)


# -- (e) secrets ----------------------------------------------------------------

def _credential_patterns() -> ModuleType:
    """Load RC's credential-pattern scanner (package import, file fallback)."""
    try:
        from tools import credential_patterns
    except ImportError:
        here = Path(__file__).resolve().parent.parent / "credential_patterns.py"
        spec = importlib.util.spec_from_file_location("rc_desktop_e2e_cp", here)
        if spec is None or spec.loader is None:
            raise
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    return credential_patterns


def _neutral(text: str, cp: ModuleType) -> str:
    """Return `text` with the scanner's line pragma defused, length unchanged."""
    # scan_text exempts any line carrying PRAGMA; text bound for a keyboard or
    # an evidence log is never a fixture, so the pragma must not exempt it. One
    # character of each occurrence is swapped, never deleted, so no token
    # around it shrinks and no nested occurrence can re-assemble (the pragma
    # has no self-overlap, so one pass leaves none).
    pragma = cp.PRAGMA
    cut = pragma.index(":")
    return text.replace(pragma, pragma[:cut] + ";" + pragma[cut + 1:])


def _scan(text: str, cp: ModuleType) -> bool:
    return bool(cp.scan_text(_neutral(text, cp)))


def _env_secret_values(env: Mapping[str, str] | None) -> list[str]:
    if not env:
        return []
    vals = [v for k, v in env.items()
            if _SECRET_ENV_NAME.search(k or "") and v and len(v) >= _MIN_ENV_SECRET]
    return sorted(set(vals), key=len, reverse=True)


def looks_secret(text: str, env: Mapping[str, str] | None = None) -> bool:
    """Report whether `text` carries a credential token or a secret env value."""
    text = str(text)
    if _scan(text, _credential_patterns()):
        return True
    return any(v in text for v in _env_secret_values(env))


def redact(text: str, env: Mapping[str, str] | None = None) -> str:
    """`text` with every secret-looking token and secret env value masked."""
    text = str(text)
    for v in _env_secret_values(env):
        text = text.replace(v, REDACTED)
    cp = _credential_patterns()
    parts = re.split(r"(\s+)", text)
    parts = [REDACTED if p and not p.isspace() and cp.scan_text(p) else p
             for p in parts]
    out = "".join(parts)
    if _scan(out, cp):  # a pattern that spans tokens: mask everything
        return REDACTED
    return out


def assert_not_secret(text: str, env: Mapping[str, str] | None = None) -> None:
    """Refuse text that looks like a secret before it is typed or logged."""
    if looks_secret(text, env):
        msg = ("refused: the text looks like a secret; it is not typed or logged "
               "(ADR-019 rail e)")
        raise SecretRefused(msg)


def escape_keys(text: str) -> str:
    """Return literal text for pywinauto send_keys with each special braced."""
    return "".join("{" + c + "}" if c in _KEY_SPECIALS else c for c in str(text))
