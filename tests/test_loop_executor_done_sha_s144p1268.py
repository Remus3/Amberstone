"""S144-P-1268: the executor hands the controller a commit id or nothing.

Measured 2026-12-17 at lane/repo HEAD a8821a0164 (ops/loop/executor.py):

- SdkExecutor.run built ``DoneRecord.sha`` as ``str(so.get("sha") or "")``.
  DONE_SCHEMA types ``sha`` as a bare ``{"type": "string"}``, so the CLI's own
  schema check passes ANY model-authored text ("none", "see summary",
  "abc1234 (merge)", a padded or upper-case id).
- loop_controller reads ``new_sha = rec.sha or head()`` (the C2 block). A
  non-empty junk string therefore skipped the controller's own HEAD read and
  became the cycle's sha: the same-sha no-progress guard compared model text
  instead of commits (two different junk strings on a cycle that committed
  nothing read as progress; the same junk string on two cycles that did commit
  read as "no progress" and wrote STOP), and the auditor diffed a range git
  cannot resolve, so it judged an empty diff.
- AhkExecutor.run stored ``done.get("sha") or ""`` raw: a non-str value (an int
  in a hand-written claude.done) reached ``new_sha[:8]`` in the controller's log
  line and raised TypeError out of the loop.

Measured and NOT changed: ``tests_pass`` and ``regressions`` on the record have
no reader outside executor.py (the controller reads ``rec.raw``), and every
schema-valid sdk record and every done_sentinel.py payload already carries a str
and a bool there.

The fix: ``executor.done_sha(value)`` returns a stripped, lower-cased 7..64
character hex object name, else "". Both channels use it, and a present value it
refuses is logged clipped, so the controller falls back to its own HEAD read.
``raw`` is untouched: it is the director's view of the cycle.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import time
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

_spec = importlib.util.spec_from_file_location(
    "rc_loop_executor_done_sha_s144p1268", ROOT / "ops" / "loop" / "executor.py")
executor = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = executor
_spec.loader.exec_module(executor)


_JUNK_SHA = [
    pytest.param("none", id="word"),
    pytest.param("see summary", id="prose"),
    pytest.param("abc1234 (merge)", id="id-plus-prose"),
    pytest.param("abc123", id="six-hex"),
    pytest.param("a" * 65, id="sixty-five-hex"),
    pytest.param("abc123g", id="non-hex-letter"),
    pytest.param("--output=x", id="option-shaped"),
    pytest.param("HEAD", id="ref-name"),
    pytest.param("a" * 40 + "\n" + "b" * 40, id="two-ids"),
    pytest.param("\uff41" * 40, id="full-width-a"),
    pytest.param(5, id="int"),
    pytest.param(True, id="true"),
    pytest.param(["a" * 40], id="list"),
    pytest.param({"sha": "a" * 40}, id="object"),
]

_GOOD_SHA = [
    pytest.param("a" * 40, "a" * 40, id="sha1"),
    pytest.param("abc1234", "abc1234", id="short-7"),
    pytest.param("0" * 64, "0" * 64, id="sha256"),
    pytest.param(" a8821a0164\n", "a8821a0164", id="padded"),
    pytest.param("A8821A0164", "a8821a0164", id="upper-case"),
]


# ---- the helper ----------------------------------------------------------------

@pytest.mark.parametrize("raw", _JUNK_SHA)
def test_a_junk_sha_is_empty(raw):
    assert executor.done_sha(raw) == ""


@pytest.mark.parametrize("raw", [None, "", "   "])
def test_an_absent_sha_is_empty(raw):
    assert executor.done_sha(raw) == ""


@pytest.mark.parametrize(("raw", "want"), _GOOD_SHA)
def test_a_commit_id_is_kept_canonical(raw, want):
    got = executor.done_sha(raw)
    assert got == want
    assert type(got) is str


def test_the_sentinels_sha_shape_reads_back_unchanged():
    """done_sentinel.py writes `git rev-parse HEAD`: 40 lower-case hex, as is."""
    sentinel = (ROOT / "ops" / "loop" / "done_sentinel.py").read_text(encoding="utf-8")
    assert '"sha": head()' in sentinel
    assert '"rev-parse", "HEAD"' in sentinel
    head = "0123456789abcdef0123456789abcdef01234567"
    assert executor.done_sha(head) == head


# ---- the sdk channel ---------------------------------------------------------

class _Refused(Exception):
    pass


def _route(res: dict):
    class _Usage:
        @staticmethod
        def result_from_log(_path):
            return res

    class _Route:
        RouteRefused = _Refused

        @staticmethod
        def _usage_cause():
            return _Usage

        @staticmethod
        def spawn(_prompt, **_kw):
            return "", types.SimpleNamespace(stdout="", stderr="", returncode=0)

    return _Route


def _sdk(monkeypatch, tmp_path: Path, sha):
    so = {"sha": sha, "tests_pass": "1", "regressions": False, "summary": "s"}
    monkeypatch.setattr(executor, "_fleet_route_module",
                        lambda: _route({"structured_output": so, "session_id": "s-1",
                                        "total_cost_usd": 0.25}))
    monkeypatch.setattr(executor, "_git_head", lambda root: "")
    logs: list = []
    ex = executor.build({"channel": "sdk", "repo_root": str(tmp_path),
                         "cycle_deadline_sec": 60}, tmp_path,
                        log=logs.append, stop=lambda m: None, awrite=lambda p, t: None)
    return ex.run(1, "body", "fixed"), logs, so


@pytest.mark.parametrize("raw", _JUNK_SHA)
def test_sdk_run_hands_back_no_sha_for_junk(monkeypatch, tmp_path, raw):
    rec, logs, so = _sdk(monkeypatch, tmp_path, raw)
    assert rec.error is None, rec.error
    assert rec.sha == ""
    assert any("is not a commit id" in m for m in logs), logs
    # raw stays the director's untouched view of the cycle.
    assert rec.raw["sha"] == so["sha"]


@pytest.mark.parametrize(("raw", "want"), _GOOD_SHA)
def test_sdk_run_keeps_a_commit_id(monkeypatch, tmp_path, raw, want):
    rec, logs, _so = _sdk(monkeypatch, tmp_path, raw)
    assert rec.error is None, rec.error
    assert rec.sha == want
    assert not any("is not a commit id" in m for m in logs), logs


def test_sdk_run_with_an_empty_sha_logs_nothing(monkeypatch, tmp_path):
    rec, logs, _so = _sdk(monkeypatch, tmp_path, "")
    assert rec.sha == ""
    assert not any("is not a commit id" in m for m in logs), logs


def test_a_long_junk_sha_is_clipped_in_the_log(monkeypatch, tmp_path):
    _rec, logs, _so = _sdk(monkeypatch, tmp_path, "x" * 5000)
    hits = [m for m in logs if "is not a commit id" in m]
    assert hits
    assert all(len(m) < 400 for m in hits), [len(m) for m in hits]


# ---- the ahk channel ---------------------------------------------------------

def _ahk(done: dict):
    logs: list = []
    deps = dict(log=logs.append, stop=lambda m: None, awrite=lambda p, t: None,
                wait_for=lambda p, d, watch_bridge=False: True,
                wait_gone=lambda p, d: True,
                rjson=lambda p, d=None: dict(done), stall_action=lambda n: "stop",
                stall_recovery_directive=lambda c: "")
    rec = executor.build({"channel": "ahk"}, Path(), **deps).run(1, "body", "fixed")
    return rec, logs


@pytest.mark.parametrize("raw", _JUNK_SHA)
def test_ahk_run_hands_back_no_sha_for_junk(raw):
    rec, logs = _ahk({"sha": raw, "tests_pass": "1", "regressions": False})
    assert rec.sha == ""
    assert any("is not a commit id" in m for m in logs), logs
    assert rec.raw["sha"] == raw


def test_ahk_run_keeps_the_sentinel_sha():
    rec, logs = _ahk({"cycle": 1, "sha": "d" * 40, "tests_pass": "1",
                      "regressions": False, "ts": time.time()})
    assert rec.sha == "d" * 40
    assert not any("is not a commit id" in m for m in logs), logs


def test_ahk_run_with_the_sentinels_empty_head_logs_nothing():
    """done_sentinel.py degrades a failed git read to sha "" - not junk."""
    rec, logs = _ahk({"sha": "", "tests_pass": "1", "regressions": False})
    assert rec.sha == ""
    assert not any("is not a commit id" in m for m in logs), logs


# ---- the controller seam -------------------------------------------------------

@pytest.mark.parametrize("raw", _JUNK_SHA)
def test_the_controller_falls_back_to_head_and_can_log_it(raw):
    """loop_controller's C2 block: `new_sha = rec.sha or head()`, then
    `new_sha[:8]` in an f-string. A junk sha must take the head() branch."""
    rec, _logs = _ahk({"sha": raw})
    head_sha = "f" * 40
    new_sha = rec.sha or head_sha
    assert new_sha == head_sha
    assert f"{new_sha[:8]}" == "ffffffff"


def test_the_controller_still_reads_rec_sha_through_its_seam():
    """Pin the seam this fix relies on, so a controller rewrite re-opens it.
    S144-P-1269 moved the C2 read from `rec.sha or head()` to cycle_sha(),
    which reads HEAD itself and only cross-checks rec.sha."""
    src = (ROOT / "ops" / "loop" / "loop_controller.py").read_text(encoding="utf-8")
    assert "new_sha = cycle_sha(rec.sha)" in src


def test_done_schema_still_types_sha_as_a_bare_string():
    """The reason the vetting is needed: the CLI's check admits any string."""
    assert executor.DONE_SCHEMA["properties"]["sha"] == {"type": "string"}
    assert json.loads(json.dumps(executor.DONE_SCHEMA))["required"][0] == "sha"
