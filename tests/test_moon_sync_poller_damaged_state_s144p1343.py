"""A damaged state file never stops the cross-repo poller or blinds it for good.

S144-P-1343. ``json.loads`` raises RecursionError, not ValueError, on JSON
nested too deep, and the poller's own files were read without a shape check:

- a prompt stamp file is read by the loop outside its per-poll guard, so a
  too-deep one, or a stamp too large for a float, ended the process;
- a seen store whose ``repos`` was not an object, or whose entry for one repo
  was not a list of names, was written back as it was, so every later poll
  reported the same fault;
- the hook log, the findings ledger and the ``--status`` view raised on the
  first too-deep record.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from tools import moon_sync_poller as P

_DEEP = "[" * 200_000


@pytest.fixture
def state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Resolve every state path, and the poller's own root, under tmp_path."""
    store = tmp_path / "state"
    store.mkdir()
    monkeypatch.setenv("RC_MOON_SYNC_STATE", str(store))
    root = tmp_path / "self-root"
    (root / "ops" / "runtime").mkdir(parents=True)
    monkeypatch.setattr(P, "_SELF_REPO", str(root))
    monkeypatch.setattr(P, "_repo_config", lambda: tmp_path / "absent.json")
    monkeypatch.setattr(P, "input_idle_seconds", lambda: 5.0)
    return store


@pytest.fixture
def repo(tmp_path: Path) -> str:
    """One participating tree whose inbox holds one note."""
    inbox = tmp_path / "sibling" / "moon_sync_inbox"
    inbox.mkdir(parents=True)
    (inbox / "first.md").write_bytes(b"first")
    return str(inbox.parent)


def _put(path: Path, text: str) -> None:
    path.write_bytes(text.encode("utf-8"))


def _now_text() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _plant_seen(state: Path, repos: object) -> None:
    _put(state / "poller_seen.json", json.dumps({"updated": _now_text(), "repos": repos}))


def _add_note(repo: str, name: str) -> None:
    (Path(repo) / "moon_sync_inbox" / name).write_bytes(name.encode("ascii"))


def test_the_deep_text_is_a_recursion_error() -> None:
    """The fixture reaches the fault it names."""
    with pytest.raises(RecursionError):
        json.loads(_DEEP)


# ---- prompt stamps ---------------------------------------------------------

_BAD_STAMPS = [
    pytest.param("1" + "0" * 400, id="past-float"),
    pytest.param("Infinity", id="infinity"),
    pytest.param("NaN", id="nan"),
]


def test_a_too_deep_stamp_file_reads_as_no_prompt(state: Path) -> None:
    _put(state / "activity.json", _DEEP)
    _put(P._ping_path(P._SELF_REPO), _DEEP)
    assert P.last_prompt_epoch() == 0.0


@pytest.mark.parametrize("stamp", _BAD_STAMPS)
def test_an_unusable_stamp_reads_as_no_prompt(state: Path, stamp: str) -> None:
    _put(P._ping_path(P._SELF_REPO), '{"stamp": ' + stamp + "}")
    assert P.last_prompt_epoch() == 0.0


@pytest.mark.parametrize("stamp", _BAD_STAMPS)
def test_an_unusable_legacy_stamp_does_not_hide_a_good_one(state: Path, stamp: str) -> None:
    _put(state / "activity.json", '{"repos": {"a": ' + stamp + ', "b": 1234.5}}')
    assert P.last_prompt_epoch() == 1234.5


@pytest.mark.parametrize("text", [_DEEP, '{"stamp": 1' + "0" * 400 + "}"], ids=["too-deep", "past-float"])
def test_the_loop_polls_past_a_damaged_stamp(state: Path, repo: str, text: str) -> None:
    """Drive the real ``run``: the stamp is read outside its per-poll guard."""
    _put(P._ping_path(P._SELF_REPO), text)
    assert P.run((repo,), once=True) == 0
    header = P.parse_status_header((state / "status.md").read_text(encoding="utf-8"))
    assert header["fault"] is None
    assert header["checked"] is not None


# ---- hook log --------------------------------------------------------------

def test_a_too_deep_hook_log_line_is_skipped(state: Path) -> None:
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())
    good = json.dumps({"ts": stamp, "event": "UserPromptSubmit", "payload": True})
    log = Path(P._SELF_REPO) / "ops" / "runtime" / P._INVOCATION_LOG
    _put(log, _DEEP + "\n" + good + "\n")
    text, dead = P.prompt_half()
    assert dead is True
    assert text.endswith("DEAD")


# ---- seen store ------------------------------------------------------------

_BAD_REPOS = [
    pytest.param(None, id="null"),
    pytest.param([], id="list"),
    pytest.param("text", id="string"),
    pytest.param(7, id="number"),
]
_BAD_ENTRIES = [
    pytest.param(None, id="null"),
    pytest.param(7, id="number"),
    pytest.param("first.md", id="string"),
    pytest.param([1, 2], id="numbers"),
    pytest.param([["a"]], id="nested"),
]


def _assert_recovers(state: Path, repo: str) -> None:
    """The next scan is a clean baseline, and the one after reports news."""
    first = P.scan_fleet((repo,))
    assert [row["status"] for row in first["rows"]] == ["OK"]
    assert first["findings"] == {}
    assert "SEEN STORE" in (state / "poller.log").read_text(encoding="utf-8")
    _add_note(repo, "second.md")
    second = P.scan_fleet((repo,))
    assert [P._entry_name(k) for k in second["findings"][repo]["new"]] == ["second.md"]


def test_a_too_deep_seen_store_is_a_baseline(state: Path, repo: str) -> None:
    _put(state / "poller_seen.json", _DEEP)
    _assert_recovers(state, repo)


@pytest.mark.parametrize("repos", _BAD_REPOS)
def test_a_wrong_shape_repos_value_is_a_baseline(state: Path, repo: str, repos: object) -> None:
    _plant_seen(state, repos)
    _assert_recovers(state, repo)


@pytest.mark.parametrize("entry", _BAD_ENTRIES)
def test_a_wrong_shape_entry_is_a_baseline_for_that_repo(state: Path, repo: str, entry: object) -> None:
    _plant_seen(state, {repo: entry})
    _assert_recovers(state, repo)


def test_a_wrong_shape_entry_leaves_the_other_repos_alone(state: Path, repo: str) -> None:
    _plant_seen(state, {"damaged": 7, repo: []})
    found = P.scan_fleet((repo,))["findings"]
    assert [P._entry_name(k) for k in found[repo]["new"]] == ["first.md"]


def test_an_absent_seen_store_is_a_quiet_baseline(state: Path, repo: str) -> None:
    """A fresh install is not damage, so nothing is logged."""
    assert P.scan_fleet((repo,))["findings"] == {}
    assert not (state / "poller.log").exists()


def test_boot_names_a_too_deep_seen_store(state: Path, repo: str) -> None:
    _put(state / "poller_seen.json", _DEEP)
    note = P._boot_rebaseline(time.time(), (repo,))
    assert note is not None
    assert "persisted seen unreadable (RecursionError)" in note


@pytest.mark.parametrize("repos", _BAD_REPOS)
def test_boot_names_a_wrong_shape_seen_store(state: Path, repo: str, repos: object) -> None:
    _plant_seen(state, repos)
    note = P._boot_rebaseline(time.time(), (repo,))
    assert note is not None
    assert "persisted seen unreadable (TypeError)" in note


def test_boot_resets_an_old_store_with_one_damaged_entry(state: Path, repo: str) -> None:
    blob = {"updated": "2020-01-01T00:00:00+00:00", "repos": {"damaged": 7, repo: []}}
    _put(state / "poller_seen.json", json.dumps(blob))
    note = P._boot_rebaseline(time.time(), ("damaged", repo))
    assert note is not None
    assert "would have reported: 1 NEW" in note


# ---- findings ledger -------------------------------------------------------

def test_a_too_deep_findings_ledger_is_unmeasured_then_rewritten(state: Path) -> None:
    _put(state / "findings.json", _DEEP)
    status = P.write_status({}, 1.0, 300, rows=[])
    assert "- findings: UNMEASURED (RecursionError)" in status.read_text(encoding="utf-8")
    P._record_findings([])
    assert json.loads((state / "findings.json").read_text(encoding="utf-8"))["findings"] == []


def test_a_findings_row_with_an_impossible_date_ages_out(state: Path) -> None:
    """A naive year-1 stamp has no epoch on Windows."""
    row = {"code": "RC", "name": "old.md", "kind": "NEW", "at_utc": "0001-01-01T00:00:00"}
    _put(state / "findings.json", json.dumps({"schema": 1, "findings": [row]}))
    P._record_findings([])
    assert json.loads((state / "findings.json").read_text(encoding="utf-8"))["findings"] == []


# ---- status view -----------------------------------------------------------

def test_the_status_view_reports_a_too_deep_seen_store(state: Path, repo: str) -> None:
    _put(state / "poller_seen.json", _DEEP)
    assert "seen store: UNMEASURED" in P.status_report(repos=(repo,))


def test_the_status_view_grades_a_status_file_with_a_bad_byte(state: Path, repo: str) -> None:
    status = P.write_status({}, 1.0, 300, rows=[])
    status.write_bytes(status.read_bytes() + b"\xff\n")
    assert "verdict LIVE" in P.status_report(repos=(repo,))
