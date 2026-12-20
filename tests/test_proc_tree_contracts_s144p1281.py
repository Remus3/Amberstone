"""ops/loop/proc_tree.py contracts no other test pinned (S144-P-1281, repo lane).

tests/test_proc_tree_kill.py drives real processes and
tests/test_proc_tree_hardening_s144t731.py pins kill_tree's argument bounds and
KillJob.close. Neither reached these documented behaviours, so each could change with
every test still green:

- KillJob.create returns None (and closes the handle it got) when the OS refuses the
  job, the kill-on-close limit or the kernel32 load, and sets exactly KILL_ON_JOB_CLOSE
  on success;
- KillJob.pids tolerates ERROR_MORE_DATA (a partial list), raises OSError on any other
  refusal and never reads past its slot count;
- kill_tree reports survivors None when the job's list is unreadable, and the partial
  list when the job is still occupied at the deadline;
- a closed KillJob reaches no kernel32 call: pids [] / kill False / limit_flags None /
  adopt False, and a refused TerminateJobObject or AssignProcessToJobObject is False.

No real process or job is created: kernel32 is a fake that records each call and fills
the ctypes structure it is handed. ctypes.get_last_error / set_last_error exist only on
Windows, so the four cases that read a refusal's error code (and only those) are
Windows-only; every other case runs on any platform.
"""
from __future__ import annotations

import ctypes
import sys

import pytest

from ops.loop import proc_tree as PT

_ERROR_ACCESS_DENIED = 5
WIN = sys.platform == "win32"
win_only = pytest.mark.skipif(not WIN, reason="ctypes last-error is Windows-only")


class _K32:
    """A kernel32 stand-in. `query` maps an information class to a callable that
    fills the structure and returns (ok, last_error)."""

    def __init__(self, *, create=9, set_ok=1, terminate=1, assign=1, query=None):
        self.create, self.set_ok = create, set_ok
        self.terminate, self.assign = terminate, assign
        self.query = query or {}
        self.calls = []
        self.set_flags = []

    def CreateJobObjectW(self, attrs, name):  # noqa: N802 - Win32 name
        self.calls.append(("create",))
        return self.create

    def SetInformationJobObject(self, handle, cls, ref, size):  # noqa: N802 - Win32 name
        self.calls.append(("set", handle, cls))
        self.set_flags.append(int(ref._obj.BasicLimitInformation.LimitFlags))
        return self.set_ok

    def QueryInformationJobObject(self, handle, cls, ref, size, ret):  # noqa: N802 - Win32 name
        self.calls.append(("query", handle, cls))
        ok, err = self.query[cls](ref._obj)
        if WIN:
            ctypes.set_last_error(err)
        return ok

    def TerminateJobObject(self, handle, code):  # noqa: N802 - Win32 name
        self.calls.append(("terminate", handle))
        if isinstance(self.terminate, Exception):
            raise self.terminate
        return self.terminate

    def AssignProcessToJobObject(self, handle, proc_handle):  # noqa: N802 - Win32 name
        self.calls.append(("assign", handle, proc_handle))
        if isinstance(self.assign, Exception):
            raise self.assign
        return self.assign

    def CloseHandle(self, handle):  # noqa: N802 - Win32 name
        self.calls.append(("close", handle))
        return 1


def _ids(values, ok=1, err=0, count=None):
    """A query filler for the pid list: writes `values`, reports `count` of them."""
    def fill(buf):
        for i, value in enumerate(values):
            buf.ProcessIdList[i] = value
        buf.NumberOfProcessIdsInList = len(values) if count is None else count
        buf.NumberOfAssignedProcesses = buf.NumberOfProcessIdsInList
        return ok, err
    return fill


def _windows_with(monkeypatch, k32):
    monkeypatch.setattr(PT, "_IS_WINDOWS", True)
    monkeypatch.setattr(PT, "_kernel32", lambda: k32)


# --- KillJob.create -------------------------------------------------------------------

def test_create_sets_exactly_kill_on_close(monkeypatch):
    k32 = _K32()
    _windows_with(monkeypatch, k32)
    job = PT.KillJob.create()
    assert isinstance(job, PT.KillJob) and job.handle == 9
    assert k32.set_flags == [PT.JOB_KILL_ON_CLOSE]
    assert ("close", 9) not in k32.calls


def test_create_refused_job_is_none_and_sets_nothing(monkeypatch):
    k32 = _K32(create=0)
    _windows_with(monkeypatch, k32)
    assert PT.KillJob.create() is None
    assert k32.calls == [("create",)]


@win_only
def test_create_refused_limit_is_none_and_closes_the_handle(monkeypatch):
    """The handle is not leaked: a job without kill-on-close is never handed out."""
    k32 = _K32(set_ok=0)
    _windows_with(monkeypatch, k32)
    assert PT.KillJob.create() is None
    assert k32.calls == [("create",), ("set", 9, PT._EXTENDED_LIMITS), ("close", 9)]


@pytest.mark.parametrize("exc", [OSError("no kernel32"), AttributeError("no WinDLL"),
                                 ImportError("no ctypes")],
                         ids=["oserror", "attributeerror", "importerror"])
def test_create_without_kernel32_is_none(monkeypatch, exc):
    def boom():
        raise exc
    monkeypatch.setattr(PT, "_IS_WINDOWS", True)
    monkeypatch.setattr(PT, "_kernel32", boom)
    assert PT.KillJob.create() is None


# --- KillJob.pids ---------------------------------------------------------------------

def test_pids_reads_the_listed_ids():
    """Positive control: the fake's structure write is what pids() returns."""
    k32 = _K32(query={PT._BASIC_PROCESS_ID_LIST: _ids([111, 222, 333])})
    assert PT.KillJob(k32, 7).pids() == [111, 222, 333]
    assert k32.calls == [("query", 7, PT._BASIC_PROCESS_ID_LIST)]


@win_only
def test_pids_tolerates_more_data_as_a_partial_list():
    k32 = _K32(query={PT._BASIC_PROCESS_ID_LIST:
                      _ids([41, 42], ok=0, err=PT._ERROR_MORE_DATA)})
    assert PT.KillJob(k32, 7).pids() == [41, 42]


@win_only
def test_pids_raises_on_any_other_refusal():
    k32 = _K32(query={PT._BASIC_PROCESS_ID_LIST:
                      _ids([41], ok=0, err=_ERROR_ACCESS_DENIED)})
    with pytest.raises(OSError, match=rf"\({_ERROR_ACCESS_DENIED}\)"):
        PT.KillJob(k32, 7).pids()


def test_pids_never_reads_past_its_slots():
    values = list(range(1, PT._PID_SLOTS + 1))
    k32 = _K32(query={PT._BASIC_PROCESS_ID_LIST:
                      _ids(values, count=PT._PID_SLOTS + 500)})
    got = PT.KillJob(k32, 7).pids()
    assert len(got) == PT._PID_SLOTS and got[-1] == PT._PID_SLOTS


# --- kill_tree with a real KillJob over the fake --------------------------------------

@win_only
def test_kill_tree_reports_an_unreadable_list_as_none():
    k32 = _K32(query={PT._BASIC_PROCESS_ID_LIST:
                      _ids([], ok=0, err=_ERROR_ACCESS_DENIED)})
    out = PT.kill_tree(None, job=PT.KillJob(k32, 7), grace_s=0)
    assert out == {"job": True, "taskkill_rc": None, "survivors": None}
    assert ("terminate", 7) in k32.calls


def test_kill_tree_reports_survivors_left_at_the_deadline():
    k32 = _K32(query={PT._BASIC_PROCESS_ID_LIST: _ids([501, 502])})
    out = PT.kill_tree(None, job=PT.KillJob(k32, 7), grace_s=0)
    assert out == {"job": True, "taskkill_rc": None, "survivors": [501, 502]}
    assert [c for c in k32.calls if c[0] == "terminate"] == [("terminate", 7)]


def test_kill_tree_reports_an_emptied_job_as_all_gone():
    k32 = _K32(query={PT._BASIC_PROCESS_ID_LIST: _ids([])})
    out = PT.kill_tree(None, job=PT.KillJob(k32, 7), grace_s=0)
    assert out["survivors"] == []


# --- limit_flags / kill / adopt -------------------------------------------------------

def _flags(value, ok=1):
    def fill(info):
        info.BasicLimitInformation.LimitFlags = value
        return ok, 0
    return fill


def test_limit_flags_reads_the_reported_flags():
    k32 = _K32(query={PT._EXTENDED_LIMITS: _flags(PT.JOB_KILL_ON_CLOSE)})
    assert PT.KillJob(k32, 7).limit_flags() == PT.JOB_KILL_ON_CLOSE


def test_limit_flags_is_none_when_the_query_is_refused():
    k32 = _K32(query={PT._EXTENDED_LIMITS: _flags(PT.JOB_KILL_ON_CLOSE, ok=0)})
    assert PT.KillJob(k32, 7).limit_flags() is None


def test_kill_is_false_when_terminate_raises():
    k32 = _K32(terminate=OSError("gone"))
    assert PT.KillJob(k32, 7).kill() is False


@pytest.mark.parametrize("ok", [1, 0])
def test_kill_reports_terminate(ok):
    k32 = _K32(terminate=ok)
    assert PT.KillJob(k32, 7).kill() is bool(ok)
    assert k32.calls == [("terminate", 7)]


class _Proc:
    _handle = 4321


def test_adopt_passes_the_process_handle():
    k32 = _K32()
    assert PT.KillJob(k32, 7).adopt(_Proc()) is True
    assert k32.calls == [("assign", 7, 4321)]


@pytest.mark.parametrize("assign", [0, OSError("denied")], ids=["refused", "raises"])
def test_adopt_is_false_when_the_os_refuses(assign):
    k32 = _K32(assign=assign)
    assert PT.KillJob(k32, 7).adopt(_Proc()) is False


def test_a_closed_job_reaches_no_kernel32_call():
    k32 = _K32(query={PT._BASIC_PROCESS_ID_LIST: _ids([1]),
                      PT._EXTENDED_LIMITS: _flags(PT.JOB_KILL_ON_CLOSE)})
    job = PT.KillJob(k32, 7)
    assert job.close(kill=False) is True
    k32.calls.clear()
    assert job.pids() == []
    assert job.kill() is False
    assert job.limit_flags() is None
    assert job.adopt(_Proc()) is False
    assert k32.calls == []
