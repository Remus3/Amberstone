"""S144-P-1303: the Claude quota watcher and the queue loop's gh JSON reader read a
too-deep or wrong-shape JSON record as unreadable instead of raising.

Measured on CPython 3.14: json.loads("[" * 200000 + "]" * 200000) raises RecursionError,
which is not a ValueError.
- tools/claude_quota_watch.py runs every two hours from a scheduled task under
  pythonw.exe, so a traceback is silent and the run is lost. _load_state caught only
  (OSError, ValueError): a too-deep state file raised, and a state file holding a JSON
  list came back as a list, so state.get raised AttributeError. main() caught only
  (OSError, ValueError, SubprocessError) around json.loads of `teamclaude status
  --json`, and then walked the reply with no shape check: a list reply, a non-list
  "accounts", a non-object account, a null orgName, a non-object quota, a non-number
  unified7d or an infinite one (round(inf) raises OverflowError) all raised. A
  unified7d too large for a float (an int past 1e308) is read as not a fraction and
  stays quiet, where HEAD toasted a several-hundred-digit percentage.
- ops/loop/queue_loop.py _gh_json promises "Every shape surprise is a `why`" and must
  "degrade to `unavailable` rather than raise", but caught only (TypeError, ValueError),
  so a too-deep gh reply raised out of _ci_run_list and the CI wait.
Each now reads such a record as unreadable. A plain RuntimeError still surfaces (the
catch is RecursionError only). Paths are tmp; nothing live is read or run.
"""
from __future__ import annotations

import importlib
import json
from types import SimpleNamespace

import pytest

from tests._module_view import bind_subprocess
from tools import claude_quota_watch as cqw

qloop = importlib.import_module("ops.loop.queue_loop")

DEEP = "[" * 200000 + "]" * 200000
ACCT = "acct-a-synthetic"


@pytest.fixture
def watch(tmp_path, monkeypatch):
    """The watcher pointed at a tmp state file, a fake CLI reply and a toast recorder."""
    state = tmp_path / "state.json"
    toasts: list[tuple] = []
    reply = {"stdout": ""}

    def fake_run(*_a, **_k):
        return SimpleNamespace(stdout=reply["stdout"], returncode=0)

    monkeypatch.setattr(cqw, "STATE", state)
    monkeypatch.setattr(cqw, "ACCT_A", ACCT)
    monkeypatch.setattr(cqw, "ACCT_B", "acct-b-synthetic")
    bind_subprocess(monkeypatch, cqw, run=fake_run)
    monkeypatch.setattr(cqw.operator_notify, "notify",
                        lambda *a, **k: toasts.append((a, k)))
    return SimpleNamespace(state=state, toasts=toasts, reply=reply)


def _reply(wk, reset="2026-12-20T00:00:00Z", **acct):
    row = {"name": ACCT, "quota": {"unified7d": wk, "unified7dReset": reset}}
    row.update(acct)
    return json.dumps({"accounts": [row]})


# --- positive controls: the healthy path still toasts once per reset ---------

def test_high_quota_toasts_once_and_records_the_reset(watch):
    watch.reply["stdout"] = _reply(0.95)
    cqw.main()
    assert len(watch.toasts) == 1
    assert "95%" in watch.toasts[0][0][1]
    assert json.loads(watch.state.read_text(encoding="utf-8")) == {
        "alerted_reset": "2026-12-20T00:00:00Z"}
    cqw.main()
    assert len(watch.toasts) == 1


def test_org_name_prefix_still_matches_and_low_quota_is_quiet(watch):
    watch.reply["stdout"] = json.dumps({"accounts": [
        {"name": "other", "orgName": ACCT + "-org",
         "quota": {"unified7d": 1, "unified7dReset": "r1"}}]})
    cqw.main()
    assert len(watch.toasts) == 1
    assert "100%" in watch.toasts[0][0][1]
    watch.reply["stdout"] = _reply(0.5, reset="r2")
    cqw.main()
    assert len(watch.toasts) == 1


# --- the state file ----------------------------------------------------------

def test_too_deep_state_file_reads_as_empty(watch):
    watch.state.write_text(DEEP, encoding="utf-8")
    assert cqw._load_state() == {}


@pytest.mark.parametrize("body", ["[1, 2]", '"text"', "7", "null"])
def test_non_object_state_file_reads_as_empty(watch, body):
    watch.state.write_text(body, encoding="utf-8")
    assert cqw._load_state() == {}


def test_non_object_state_file_does_not_stop_the_toast(watch):
    watch.state.write_text("[]", encoding="utf-8")
    watch.reply["stdout"] = _reply(0.95)
    cqw.main()
    assert len(watch.toasts) == 1


# --- the CLI reply -----------------------------------------------------------

@pytest.mark.parametrize("stdout", [
    DEEP,
    "[]",
    '"text"',
    json.dumps({"accounts": 7}),
    json.dumps({"accounts": "acct-a"}),
    json.dumps({"accounts": [7, None, "x"]}),
    json.dumps({"accounts": [{"name": "other", "orgName": None}]}),
    json.dumps({"accounts": [{"name": ACCT, "quota": [0.99]}]}),
    _reply("0.99"),
    _reply(True),
    _reply(None),
    _reply(float("inf")),
    _reply(1e307),
    _reply(10 ** 400),
], ids=["deep", "list", "string", "accounts-int", "accounts-str", "rows-not-objects",
        "org-null", "quota-list", "wk-string", "wk-bool", "wk-null", "wk-inf",
        "wk-overflows-pct", "wk-huge-int"])
def test_bad_cli_reply_is_quiet(watch, stdout):
    watch.reply["stdout"] = stdout
    cqw.main()
    assert watch.toasts == []
    assert not watch.state.exists()


def test_non_object_rows_before_the_match_are_skipped(watch):
    watch.reply["stdout"] = json.dumps({"accounts": [
        7, {"name": "other", "orgName": None},
        {"name": ACCT, "quota": {"unified7d": 0.93, "unified7dReset": "r"}}]})
    cqw.main()
    assert len(watch.toasts) == 1


def test_plain_runtime_error_still_surfaces(watch, monkeypatch):
    def boom(_s):
        raise RuntimeError("not a recursion")

    monkeypatch.setattr(cqw.json, "loads", boom)
    with pytest.raises(RuntimeError):
        cqw.main()


# --- queue_loop._gh_json -----------------------------------------------------

def test_gh_json_too_deep_reply_is_a_why():
    data, why = qloop._gh_json(lambda _a: (0, DEEP), ["run", "list"])
    assert data is None
    assert "unparseable JSON" in why


def test_ci_run_list_too_deep_reply_is_unavailable():
    rows, why = qloop._ci_run_list(lambda _a: (0, DEEP))
    assert rows == []
    assert why


def test_gh_json_plain_runtime_error_still_surfaces(monkeypatch):
    def boom(_s):
        raise RuntimeError("not a recursion")

    monkeypatch.setattr(qloop.json, "loads", boom)
    with pytest.raises(RuntimeError):
        qloop._gh_json(lambda _a: (0, "[]"), ["run", "list"])


def test_gh_json_healthy_reply_parses():
    assert qloop._gh_json(lambda _a: (0, "[1]"), ["x"]) == ([1], None)
