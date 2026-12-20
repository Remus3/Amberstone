"""One operator-notify path (Y-02, external reference K).

Every notifier returns ``(ok, detail)`` and NEVER raises (KeyboardInterrupt and
SystemExit excepted: they pass through). A jsonl file is the floor.
``FirstThatWorks`` tries notifiers in order, stops at the first that reports
ok, and joins every attempt's detail so a failure is never silent.

RC_NOTIFY_HOLD=1 (tests/conftest.py sets it) makes every notifier that would
reach a person - the desktop toast - send nothing
and return ``(False, "held: ...")``. The file floor is not held: it reaches
nobody, and RC_NOTIFY_JSONL redirects it (conftest points it at a tmp dir).

WHY THIS EXISTS. Three watchers carried copy-pasted ``_toast`` functions that
interpolated title/body straight into toast XML. A ``&`` or ``<`` made LoadXml
throw, a bare except swallowed it, and the toast silently never showed. Here
the XML is escaped, the PowerShell exit code is read back, and a failed toast
falls through to the jsonl floor.

EXTENDING. A new sink (a local sink, a fleet sink) subclasses ``Notifier``,
implements ``_send`` and is inserted as a chain entry. Set ``holdable = True``
if it reaches a person or leaves the box: the base class then enforces the
HOLD before ``_send`` runs. Put any credential in an attribute whose name
contains token / secret / password / key: ``repr`` masks it.
"""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

_ROOT = Path(__file__).resolve().parents[1]

HOLD_ENV = "RC_NOTIFY_HOLD"
JSONL_ENV = "RC_NOTIFY_JSONL"
DEFAULT_JSONL = _ROOT / "ops" / "runtime" / "operator_notify.jsonl"

# The AppUserModelID two of the three replaced watchers used (lcu_push_watcher,
# live_flip_watcher). claude_quota_watch used the Windows Terminal AppId and
# passes it explicitly, so no watcher's toast attribution changes here.
DEFAULT_APP_ID = (
    "{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}"
    "\\WindowsPowerShell\\v1.0\\powershell.exe"
)
WINDOWS_TERMINAL_APP_ID = "Microsoft.WindowsTerminal_8wekyb3d8bbwe!App"

# Every spawn here runs under pythonw-hosted scheduled tasks: without this
# flag the powershell child gets a fresh console and flashes. Never
# DETACHED_PROCESS - powershell then exits at once, silently, rc=0.
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def _on_windows() -> bool:
    """Host check behind one seam, so the spawn contract can be tested on a
    non-Windows CI runner by faking the host instead of skipping."""
    return sys.platform == "win32"

PRIORITIES = ("min", "low", "default", "high", "urgent")

_MAX_TITLE = 200
_MAX_BODY = 2000
_MAX_LINK = 1000
# A Windows command line holds 32767 chars; a longer one is refused (WinError
# 206) and no toast shows. The three bounds above do not ensure that alone: one
# body char costs up to 18 encoded ones ("&" is 5 bytes as XML, then base64,
# UTF-16 and base64 again). The rest of the line is about 130 chars.
_MAX_ENCODED = 32000

# XML 1.0 forbids these even when escaped; LoadXml rejects them.
_XML_ILLEGAL = re.compile(
    "[" + "".join(f"\\x{c:02x}" for c in range(0x20) if c not in (9, 10, 13))
    + "\\ud800-\\udfff" + "\\uFFFE" + "\\uFFFF" + "]"
)
_SECRET_ATTR = re.compile(r"token|secret|password|passwd|key", re.IGNORECASE)


@dataclass(frozen=True)
class Notification:
    title: str
    body: str
    priority: str = "default"
    link: str | None = None
    tags: tuple[str, ...] = field(default_factory=tuple)


def is_held(environ=None) -> bool:
    env = os.environ if environ is None else environ
    return str(env.get(HOLD_ENV, "")).strip().lower() in ("1", "true", "yes", "on")


def _text(value: object) -> str:
    """``str(value)``, or a placeholder when its ``__str__`` raises."""
    try:
        return str(value)
    except BaseException as exc:
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise
        return f"<unprintable {type(value).__name__}>"


def _describe(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {_text(exc)}"


def _tag_texts(tags: object) -> tuple[str, ...]:
    """Tags as text; a bare string or a single value is one tag."""
    if tags is None or tags == "":
        return ()
    if isinstance(tags, Iterable) and not isinstance(tags, (str, bytes)):
        return tuple(_text(t) for t in tags)
    return (_text(tags),)


def _clean(text: object, limit: int) -> str:
    s = _XML_ILLEGAL.sub("", "" if text is None else _text(text))
    return s if len(s) <= limit else s[: limit - 3] + "..."


def build_toast_xml(title: str, body: str, link: str | None = None, *,
                    body_limit: int = _MAX_BODY) -> str:
    """ToastGeneric XML with title/body/link escaped (the measured defect).

    A link over the bound is left out: a cut one would open the wrong page.
    """
    attrs = ""
    target = "" if link is None else _XML_ILLEGAL.sub("", _text(link))
    if target and len(target) <= _MAX_LINK:
        attrs = f' activationType="protocol" launch={quoteattr(target)}'
    return (
        f'<toast{attrs}><visual><binding template="ToastGeneric">'
        f"<text>{escape(_clean(title, _MAX_TITLE))}</text>"
        f"<text>{escape(_clean(body, body_limit))}</text>"
        f"</binding></visual></toast>"
    )


class Notifier:
    """Base: ``notify`` is the never-raising, HOLD-enforcing entry point."""

    name = "notifier"
    holdable = False  # True = reaches a person or leaves the box

    def notify(self, n: Notification) -> tuple[bool, str]:
        try:
            if self.holdable and is_held():
                return False, f"held: {HOLD_ENV}=1, {self.name} sent nothing"
            ok, detail = self._send(n)
            return bool(ok), _text(detail)
        except BaseException as exc:  # contract: never raises
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            return False, _describe(exc)

    def _send(self, n: Notification) -> tuple[bool, str]:
        raise NotImplementedError

    def __repr__(self) -> str:
        """Return a repr with every secret-named attribute masked."""
        parts = []
        for k, v in sorted(vars(self).items()):
            shown = "***" if _SECRET_ATTR.search(k) and v else repr(v)
            parts.append(f"{k.lstrip('_')}={shown}")
        return f"{type(self).__name__}({', '.join(parts)})"


class WinToastNotifier(Notifier):
    """One WinRT toast through one hidden powershell.exe. Reads the exit code
    back, so a rejected payload is (False, detail), never a silent pass."""

    name = "toast"
    holdable = True

    def __init__(self, app_id: str = DEFAULT_APP_ID, timeout_s: float = 20.0):
        self.app_id = app_id
        self.timeout_s = timeout_s

    def script(self, n: Notification, body_limit: int = _MAX_BODY) -> str:
        xml = build_toast_xml(n.title, n.body, n.link, body_limit=body_limit)
        b64 = base64.b64encode(xml.encode("utf-8")).decode("ascii")
        app = self.app_id.replace("'", "''")
        return (
            "$ErrorActionPreference='Stop'\n"
            "try {\n"
            "[Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime]|Out-Null\n"
            "[Windows.UI.Notifications.ToastNotification,Windows.UI.Notifications,ContentType=WindowsRuntime]|Out-Null\n"
            "[Windows.Data.Xml.Dom.XmlDocument,Windows.Data.Xml.Dom.XmlDocument,ContentType=WindowsRuntime]|Out-Null\n"
            f"$t=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{b64}'))\n"
            "$x=New-Object Windows.Data.Xml.Dom.XmlDocument\n"
            "$x.LoadXml($t)\n"
            "$n=New-Object Windows.UI.Notifications.ToastNotification $x\n"
            f"[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{app}').Show($n)\n"
            "'shown'\n"
            "} catch { [Console]::Error.WriteLine($_.Exception.Message); exit 1 }\n"
        )

    def _encoded(self, n: Notification) -> str:
        """The -EncodedCommand value, with the body cut until the line fits."""
        limit = _MAX_BODY
        while True:
            enc = base64.b64encode(self.script(n, limit).encode("utf-16-le"))
            if len(enc) <= _MAX_ENCODED or limit <= 4:
                return enc.decode("ascii")
            limit = max(4, limit * 9 // 10)

    def _send(self, n: Notification) -> tuple[bool, str]:
        if not _on_windows():
            return False, "not windows"
        enc = self._encoded(n)
        try:
            r = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive",
                 "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
                 "-EncodedCommand", enc],
                capture_output=True, text=True, errors="replace",
                timeout=self.timeout_s,
                creationflags=CREATE_NO_WINDOW, check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return False, f"spawn failed: {_describe(exc)}"
        err = (r.stderr or "").strip().replace("\n", " ")[:300]
        if r.returncode == 0 and "shown" in (r.stdout or ""):
            return True, "shown"
        return False, f"rc={r.returncode} {err}".strip()


def _check_whole(written: int, data: bytes, path: Path) -> None:
    if written != len(data):
        raise OSError(f"short write {written}/{len(data)}: {path}")


def _win32_append(path: Path, data: bytes) -> None:
    """Append via CreateFileW(FILE_APPEND_DATA) - every WriteFile lands at EOF,
    atomically per call, even with concurrent writers. Shares read/write/delete
    so a reader or a rotation never blocks us (and we never block them).

    A failure raises the OSError subclass open() would, with ``winerror`` set:
    FileNotFoundError for a missing folder, PermissionError for a refusal."""
    import ctypes  # noqa: PLC0415 - Windows-only
    from ctypes import wintypes  # noqa: PLC0415

    FILE_APPEND_DATA = 0x0004
    SHARE_ALL = 0x1 | 0x2 | 0x4
    OPEN_ALWAYS = 4
    FILE_ATTRIBUTE_NORMAL = 0x80
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create = k32.CreateFileW
    create.restype = wintypes.HANDLE
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                       wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD,
                       wintypes.HANDLE]
    write = k32.WriteFile
    write.restype = wintypes.BOOL
    write.argtypes = [wintypes.HANDLE, wintypes.LPCVOID, wintypes.DWORD,
                      ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
    close = k32.CloseHandle
    close.argtypes = [wintypes.HANDLE]
    h = create(str(path), FILE_APPEND_DATA, SHARE_ALL, None, OPEN_ALWAYS,
               FILE_ATTRIBUTE_NORMAL, None)
    if not h or h == ctypes.c_void_p(-1).value:
        # The 4th argument is a Win32 code; as the 1st it would read as an errno.
        raise OSError(None, "CreateFileW failed", str(path), ctypes.get_last_error())
    try:
        written = wintypes.DWORD(0)
        if not write(h, data, len(data), ctypes.byref(written), None):
            raise OSError(None, "WriteFile failed", str(path), ctypes.get_last_error())
        _check_whole(written.value, data, path)
    finally:
        close(h)


def _portable_append(path: Path, data: bytes) -> None:
    """CI / non-Windows fallback: one os.write on an append-mode fd."""
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND
                 | getattr(os, "O_BINARY", 0), 0o644)
    try:
        _check_whole(os.write(fd, data), data, path)
    finally:
        os.close(fd)


def _row_text(value: object) -> str | None:
    """A field as JSON-safe text, so no value can cost the floor its row."""
    return None if value is None else _text(value)


class JsonlNotifier(Notifier):
    """The floor: one JSON row per notification. Reaches nobody, so not held."""

    name = "jsonl"
    holdable = False

    def __init__(self, path: str | os.PathLike | None = None,
                 use_win32: bool | None = None):
        if path is None:
            env = os.environ.get(JSONL_ENV)
            path = env or DEFAULT_JSONL
        self.path = Path(path)
        self.use_win32 = (sys.platform == "win32") if use_win32 is None else use_win32

    def _send(self, n: Notification) -> tuple[bool, str]:
        row = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "title": _row_text(n.title), "body": _row_text(n.body),
            "priority": _row_text(n.priority), "link": _row_text(n.link),
            "tags": list(_tag_texts(n.tags)), "pid": os.getpid(),
        }
        data = (json.dumps(row, ensure_ascii=True) + "\n").encode("ascii")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            (_win32_append if self.use_win32 else _portable_append)(self.path, data)
        except OSError as exc:
            return False, f"write failed: {exc}"
        return True, f"appended {self.path.name}"


class FirstThatWorks(Notifier):
    """Try each notifier in order; stop at the first ok; join every detail."""

    name = "chain"
    holdable = False  # each member enforces its own HOLD

    def __init__(self, notifiers: Iterable[Notifier]):
        self.notifiers: list[Notifier] = list(notifiers)

    def _send(self, n: Notification) -> tuple[bool, str]:
        details: list[str] = []
        for member in self.notifiers:
            label = getattr(member, "name", type(member).__name__)
            try:
                ok, detail = member.notify(n)
            except BaseException as exc:  # a member broke its contract
                if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                    raise
                ok, detail = False, _describe(exc)
            details.append(f"{label}: {_text(detail)}")
            if ok:
                return True, "; ".join(details)
        return False, "; ".join(details) if details else "no notifiers configured"


def default_chain(app_id: str = DEFAULT_APP_ID) -> FirstThatWorks:
    """Desktop toast, jsonl floor last. Both stay on this machine.

    The phone push that once went first (Y-45) was RETIRED 2026-12-08: RC is
    single-machine and loopback-only, so no chain entry leaves the box.
    """
    chain: list[Notifier] = [WinToastNotifier(app_id=app_id), JsonlNotifier()]
    return FirstThatWorks(chain)


def notify(title: str, body: str, priority: str = "default",
           link: str | None = None, tags: Sequence[str] = (), *,
           notifier: Notifier | None = None,
           app_id: str = DEFAULT_APP_ID) -> tuple[bool, str]:
    """The one operator-notify entry point. Never raises."""
    try:
        pr = priority if priority in PRIORITIES else "default"
        n = Notification(_text(title), _text(body), pr, link,
                         _tag_texts(tags))
        target = notifier if notifier is not None else default_chain(app_id)
        ok, detail = target.notify(n)
        return bool(ok), _text(detail)
    except BaseException as exc:  # contract: never raises
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise
        return False, _describe(exc)
