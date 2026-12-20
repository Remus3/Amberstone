"""core/operator_notify.py: true-audit regressions (s144 cycle 826).

Each test names the fault it guards: a notice lost from the file floor, a
toast too long to launch, a notifier that raised, and a Win32 failure
reported as the wrong exception class.
"""
from __future__ import annotations

import base64
import errno
import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from core import operator_notify as on
from tests._module_view import bind_module_view, bind_subprocess

WIN32_COMMAND_MAX = 32767  # CreateProcess lpCommandLine, with its NUL

win_only = pytest.mark.skipif(sys.platform != "win32",
                              reason="Win32 append is Windows-only")


class _Unprintable:
    def __str__(self):
        raise ValueError("no text")


class _UnprintableError(Exception):
    def __str__(self):
        raise ValueError("no text")


class _Member(on.Notifier):
    """Returns, or raises, what it was given."""

    def __init__(self, result):
        self.name = "member"
        self.result = result

    def _send(self, n):
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


def _rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="ascii").splitlines()]


def _toast(monkeypatch, n: on.Notification, **kw):
    """(ok, detail, command line length, toast XML root) with the spawn faked."""
    calls = []

    def _run(args, **_kw):
        calls.append(list(args))
        return subprocess.CompletedProcess(args, 0, "shown", "")

    monkeypatch.delenv("RC_NOTIFY_HOLD", raising=False)
    monkeypatch.setattr(on, "_on_windows", lambda: True)
    bind_subprocess(monkeypatch, on, run=_run)
    ok, detail = on.WinToastNotifier(**kw).notify(n)
    assert len(calls) == 1, detail
    args = calls[0]
    script = base64.b64decode(args[args.index("-EncodedCommand") + 1]).decode("utf-16-le")
    payload = re.search(r"FromBase64String\('([A-Za-z0-9+/=]+)'\)", script).group(1)
    root = ET.fromstring(base64.b64decode(payload).decode("utf-8"))
    return ok, len(subprocess.list2cmdline(args)), root


def _texts(root) -> list[str]:
    return [t.text or "" for t in root.iter("text")]


# --- the toast command line fits -------------------------------------------

@pytest.mark.parametrize(("title", "body", "link"), [
    ("t", "&" * 2000, None),
    ("&" * 200, "&" * 2000, None),
    ("\U0001f600" * 200, "\U0001f600" * 2000, None),
    ("\u4e00" * 200, "\u4e00" * 2000, "https://127.0.0.1/" + "\u4e00" * 980),
    ("&" * 200, "&" * 2000, "\"'" * 500),
])
def test_a_long_toast_still_fits_one_command_line(monkeypatch, title, body, link):
    ok, length, root = _toast(monkeypatch, on.Notification(title, body, link=link))
    assert ok is True
    assert length < WIN32_COMMAND_MAX
    shown_title, shown_body = _texts(root)
    assert shown_title == title
    assert shown_body.endswith("...")
    assert len(shown_body) > 3
    assert body.startswith(shown_body[:-3])


def test_a_body_that_fits_is_shown_whole(monkeypatch):
    _ok, _length, root = _toast(monkeypatch, on.Notification("t", "a" * 2000))
    assert _texts(root) == ["t", "a" * 2000]


def test_the_body_is_cut_no_further_than_it_must_be(monkeypatch):
    _ok, length, _root = _toast(monkeypatch, on.Notification("t", "&" * 2000))
    assert length > WIN32_COMMAND_MAX * 0.7


def test_an_app_id_that_can_never_fit_ends_the_search(monkeypatch):
    _ok, _length, root = _toast(monkeypatch, on.Notification("t", "b" * 2000),
                                app_id="A" * 40000)
    assert _texts(root)[0] == "t"


def test_a_link_over_the_bound_is_dropped_not_cut(monkeypatch):
    link = "https://127.0.0.1:8888/?q=" + "a" * 2000
    _ok, _length, root = _toast(monkeypatch, on.Notification("t", "b", link=link))
    assert root.get("launch") is None
    assert root.get("activationType") is None


def test_a_link_at_the_bound_is_kept_whole(monkeypatch):
    link = "h" * 1000
    _ok, _length, root = _toast(monkeypatch, on.Notification("t", "b", link=link))
    assert root.get("launch") == link


# --- the file floor keeps every notice --------------------------------------

@pytest.mark.parametrize(("kw", "field", "want"), [
    ({"link": Path("page")}, "link", "page"),
    ({"tags": 5}, "tags", ["5"]),
    ({"tags": "lcu-push"}, "tags", ["lcu-push"]),
    ({"tags": ""}, "tags", []),
    ({"tags": None}, "tags", []),
    ({"tags": ["a", 2]}, "tags", ["a", "2"]),
    ({"title": _Unprintable()}, "title", "<unprintable _Unprintable>"),
    ({"body": _Unprintable()}, "body", "<unprintable _Unprintable>"),
])
def test_notify_writes_a_row_whatever_the_argument_types(tmp_path, kw, field, want):
    p = tmp_path / "n.jsonl"
    args = {"title": "t", "body": "b", **kw}
    ok, detail = on.notify(args.pop("title"), args.pop("body"),
                           notifier=on.JsonlNotifier(p), **args)
    assert ok is True, detail
    assert _rows(p)[0][field] == want


@pytest.mark.parametrize(("n", "field", "want"), [
    (on.Notification("t", b"raw"), "body", "b'raw'"),
    (on.Notification(None, "b"), "title", None),
    (on.Notification(b"raw", "b"), "title", "b'raw'"),
    (on.Notification("t", "b", priority=b"low"), "priority", "b'low'"),
    (on.Notification("t", "b", tags=None), "tags", []),
    (on.Notification("t", "b", link=Path("page")), "link", "page"),
])
def test_the_floor_writes_a_hand_built_notification(tmp_path, n, field, want):
    p = tmp_path / "n.jsonl"
    ok, detail = on.JsonlNotifier(p).notify(n)
    assert ok is True, detail
    assert _rows(p)[0][field] == want


# --- never raises ------------------------------------------------------------

def test_an_exception_without_text_is_reported_not_raised():
    ok, detail = _Member(_UnprintableError()).notify(on.Notification("t", "b"))
    assert ok is False
    assert detail == "_UnprintableError: <unprintable _UnprintableError>"


def test_the_chain_reaches_the_floor_past_a_member_without_text(tmp_path):
    class _Loose:
        """Not a Notifier: nothing has cleaned its answer."""

        name = "loose"

        def __init__(self, result):
            self.result = result

        def notify(self, _n):
            if isinstance(self.result, BaseException):
                raise self.result
            return self.result

    p = tmp_path / "n.jsonl"
    chain = on.FirstThatWorks([_Loose(_UnprintableError()),
                               _Loose((False, _Unprintable())),
                               on.JsonlNotifier(p)])
    ok, detail = chain.notify(on.Notification("t", "b"))
    assert ok is True, detail
    assert len(_rows(p)) == 1


def test_a_sent_notice_with_an_unprintable_detail_still_reads_as_sent():
    ok, detail = _Member((True, _Unprintable())).notify(on.Notification("t", "b"))
    assert (ok, detail) == (True, "<unprintable _Unprintable>")


def test_module_notify_survives_an_exception_without_text():
    class _Broken:
        def notify(self, _n):
            raise _UnprintableError

    ok, detail = on.notify("t", "b", notifier=_Broken())
    assert ok is False
    assert "_UnprintableError" in detail


@pytest.mark.parametrize("exc", [KeyboardInterrupt, SystemExit])
def test_an_interrupt_is_never_swallowed(exc):
    class _Stops:
        def __str__(self):
            raise exc

    with pytest.raises(exc):
        _Member(exc()).notify(on.Notification("t", "b"))
    with pytest.raises(exc):
        on.notify(_Stops(), "b", notifier=_Member((True, "sent")))


# --- append failures ----------------------------------------------------------

@win_only
def test_win32_append_raises_what_open_would(tmp_path):
    with pytest.raises(FileNotFoundError) as missing:
        on._win32_append(tmp_path / "gone" / "x.jsonl", b"x\n")
    assert (missing.value.errno, missing.value.winerror) == (errno.ENOENT, 3)
    with pytest.raises(PermissionError) as refused:
        on._win32_append(tmp_path, b"x\n")
    assert (refused.value.errno, refused.value.winerror) == (errno.EACCES, 5)
    assert refused.value.filename == str(tmp_path)


@win_only
def test_win32_write_failure_carries_the_win32_code(tmp_path):
    """A byte-range lock held by another handle refuses the write itself."""
    import msvcrt

    p = tmp_path / "locked.jsonl"
    p.write_bytes(b"row\n")
    with p.open("r+b") as fh:
        fh.seek(0, 2)
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1024)
        try:
            with pytest.raises(PermissionError) as refused:
                on._win32_append(p, b"x\n")
        finally:
            fh.seek(4)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1024)
    assert refused.value.winerror == 33
    assert p.read_bytes() == b"row\n"


@win_only
def test_the_win32_append_checks_how_much_was_written(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(on, "_check_whole", lambda *a: seen.append(a))
    p = tmp_path / "n.jsonl"
    on._win32_append(p, b"row\n")
    assert seen == [(4, b"row\n", p)]


def test_a_short_portable_write_is_reported(tmp_path, monkeypatch):
    import os

    bind_module_view(monkeypatch, on, "os",
                     write=lambda fd, data: os.write(fd, data[:3]))
    ok, detail = on.JsonlNotifier(tmp_path / "n.jsonl", use_win32=False).notify(
        on.Notification("t", "b"))
    assert ok is False
    assert "short write 3/" in detail
