"""tools/spec_watch.py first true-audit pass (S144-T-2854..2859).

Hermetic, same offline replay client as tests/test_spec_watch.py. Each test is
named for the weakness it pins:

- 2854: the newest version string from the feed is spliced into a CDN url and
  into the state / tracking feed; anything but dotted digits is refused (exit 2,
  nothing written).
- 2855: a feed whose newest version is OLDER than the stored snapshot (a stale
  CDN edge) is refused, never posted as a false "downgrade" change.
- 2856: an unreadable or malformed stored state is exit 2 with nothing written,
  never a traceback (which exits 1, the "delivery failed" code).
- 2857: a non-UTF-8 byte in the tracking feed does not crash the marker scan.
- 2858: a torn last line in the tracking feed (a crash mid-append) does not
  swallow the next record.
- 2859: a fetch reply whose body is not bytes is "unavailable" (exit 2), not a
  traceback.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from lib.game_data.replay import ReplayClient
from tools import spec_watch as sw

FIX = Path(__file__).resolve().parent / "fixtures" / "game_data_replay"
VERSIONS = "https://ddragon.leagueoflegends.com/api/versions.json"


@pytest.fixture
def env(tmp_path):
    rep = tmp_path / "replay"
    shutil.copytree(FIX, rep)
    return {
        "replay": rep,
        "state": tmp_path / "runtime" / "spec_watch_state.json",
        "events": tmp_path / "runtime" / "spec_watch_events.jsonl",
    }


def _run(env, apply=True):
    return sw.run(
        apply=apply,
        client=ReplayClient(env["replay"]),
        state_path=env["state"],
        events_path=env["events"],
    )


def _plant_version(env, version, *, new_item=False):
    """Make the replayed feed announce ``version`` with the 16.19.1 tables."""
    rep = env["replay"]
    idx_p = rep / "_index.json"
    idx = json.loads(idx_p.read_text(encoding="ascii"))
    champ = json.loads((rep / "ddragon_champion.json").read_text(encoding="ascii"))
    item = json.loads((rep / "ddragon_item.json").read_text(encoding="ascii"))
    if new_item:
        item["data"]["773161"] = dict(item["data"]["1055"], name="planted")
    (rep / "cX.json").write_text(json.dumps(champ), encoding="ascii")
    (rep / "iX.json").write_text(json.dumps(item), encoding="ascii")
    base = f"https://ddragon.leagueoflegends.com/cdn/{version}/data/en_US/"
    idx["responses"][base + "champion.json"] = "cX.json"
    idx["responses"][base + "item.json"] = "iX.json"
    (rep / "vX.json").write_text(json.dumps([version, "16.19.1"]), encoding="ascii")
    idx["responses"][VERSIONS] = "vX.json"
    idx_p.write_text(json.dumps(idx), encoding="ascii")


def _lines(env):
    return env["events"].read_bytes().split(b"\n")


# --------------------------------------------------------------- S144-T-2854
@pytest.mark.parametrize(
    "version",
    ["16.19.1/../../api", "16.20.1?x=1", "16.20.1#frag", "lolpatch_7.20", "16..1", "1e3", ".16.1"],
)
def test_2854_a_non_dotted_digit_version_is_refused_and_writes_nothing(env, version):
    _run(env)  # baseline on 16.19.1
    before = env["state"].read_bytes()
    _plant_version(env, version)
    code, summary = _run(env)
    assert code == 2 and summary["outcome"] == "fetch-failed"
    assert "version" in summary["detail"]
    assert env["state"].read_bytes() == before and not env["events"].exists()


def test_2854_a_bad_version_on_the_baseline_run_also_writes_nothing(env):
    _plant_version(env, "16.20.1/x")
    code, _summary = _run(env)
    assert code == 2 and not env["state"].exists()


def test_2854_a_plain_dotted_version_still_posts(env):
    _run(env)
    _plant_version(env, "16.20.1", new_item=True)
    code, summary = _run(env)
    assert code == 0 and summary["outcome"] == "posted"


# --------------------------------------------------------------- S144-T-2855
@pytest.mark.parametrize("older", ["16.18.1", "15.24.1", "16.19.0"])
def test_2855_an_older_feed_version_is_refused_not_posted_as_a_downgrade(env, older):
    _run(env)  # baseline on 16.19.1
    before = env["state"].read_bytes()
    _plant_version(env, older, new_item=True)
    code, summary = _run(env)
    assert code == 2 and summary["outcome"] == "fetch-failed"
    assert "older" in summary["detail"]
    assert env["state"].read_bytes() == before and not env["events"].exists()


def test_2855_an_older_feed_version_is_refused_on_a_dry_run_too(env):
    _run(env)
    _plant_version(env, "16.18.1", new_item=True)
    code, summary = _run(env, apply=False)
    assert code == 2 and summary["outcome"] == "fetch-failed"


def test_2855_numeric_not_lexical_ordering(env):
    """16.10.1 is NEWER than 16.9.1; a string compare would call it older."""
    _plant_version(env, "16.9.1")
    _run(env)  # baseline on 16.9.1
    _plant_version(env, "16.10.1", new_item=True)
    code, summary = _run(env)
    assert code == 0 and summary["outcome"] == "posted"


# --------------------------------------------------------------- S144-T-2856
@pytest.mark.parametrize(
    "raw",
    [
        b"{not json",
        b"[]",
        b'"x"',
        b'{"snapshot": "x"}',
        b'{"snapshot": {"version": "16.18.1", "champions": null, "items": [], "fields": {}}}',
        b'{"snapshot": {"version": "16.18.1", "champions": [], "items": [], "fields": []}}',
        b'{"snapshot": {"version": "16.18.1", "champions": [], "items": [], "fields": {"item": 5}}}',
        b'{"snapshot": {"version": 7, "champions": [], "items": [], "fields": {}}}',
        b'{"snapshot": {"version": "16.18.1", "champions": [], "items": [], "fields": {}}, "posted": []}',
        '{"snapshot": {"version": "16.18.1\u00e9"}}'.encode("utf-8"),
        b"\xff\xfe",
    ],
)
def test_2856_a_malformed_state_is_exit_2_and_untouched(env, raw):
    env["state"].parent.mkdir(parents=True, exist_ok=True)
    env["state"].write_bytes(raw)
    for apply in (False, True):
        code, summary = _run(env, apply=apply)
        assert code == 2 and summary["outcome"] == "state-unreadable"
        assert env["state"].read_bytes() == raw and not env["events"].exists()


def test_2856_a_state_without_a_snapshot_key_is_still_a_baseline(env):
    env["state"].parent.mkdir(parents=True, exist_ok=True)
    env["state"].write_bytes(b"{}")
    code, summary = _run(env)
    assert code == 0 and summary["outcome"] == "baseline"


def test_2856_a_prior_snapshot_missing_optional_lists_still_diffs(env):
    """An old snapshot may lack items / fields: those read as empty, not as corrupt."""
    env["state"].parent.mkdir(parents=True, exist_ok=True)
    env["state"].write_bytes(b'{"snapshot": {"version": "16.18.1", "champions": []}}')
    code, summary = _run(env)
    assert code == 0 and summary["outcome"] == "posted"


# --------------------------------------------------------------- S144-T-2857
def test_2857_a_non_utf8_byte_in_the_feed_does_not_crash_the_marker_scan(env):
    _run(env)
    _plant_version(env, "16.20.1", new_item=True)
    _code, dry = _run(env, apply=False)
    env["events"].parent.mkdir(parents=True, exist_ok=True)
    env["events"].write_bytes(
        b"\xff\xfe garbage\n" + json.dumps({"marker": dry["marker"], "status": "closed"}).encode("ascii") + b"\n"
    )
    code, summary = _run(env)
    assert code == 0 and summary["outcome"] == "already-said"


# --------------------------------------------------------------- S144-T-2858
def test_2858_a_torn_last_line_does_not_swallow_the_next_record(env):
    _run(env)
    _plant_version(env, "16.20.1", new_item=True)
    env["events"].parent.mkdir(parents=True, exist_ok=True)
    env["events"].write_bytes(b'{"marker": "0000000000000000", "sta')  # crash mid-append
    code, summary = _run(env)
    assert code == 0 and summary["outcome"] == "posted"
    lines = _lines(env)
    assert lines[0] == b'{"marker": "0000000000000000", "sta'
    rec = json.loads(lines[1])
    assert rec["marker"] == summary["marker"]
    assert summary["marker"] in sw._tracked_markers(env["events"])


def test_2858_an_append_to_a_clean_feed_adds_no_blank_line(env, tmp_path):
    feed = tmp_path / "f.jsonl"
    sw.append_event(feed, {"marker": "a"})
    sw.append_event(feed, {"marker": "b"})
    assert feed.read_bytes() == b'{"marker": "a"}\n{"marker": "b"}\n'


# --------------------------------------------------------------- S144-T-2859
class _Resp:
    def __init__(self, body, status=200):
        self.body = body
        self.status = status


class _Client:
    def __init__(self, bodies):
        self.bodies = bodies

    def get(self, url):
        return _Resp(self.bodies(url))


@pytest.mark.parametrize("bad", [None, "a str", 5])
def test_2859_a_non_bytes_index_body_is_unavailable_not_a_traceback(tmp_path, bad):
    def bodies(url):
        return b'["16.19.1"]' if url == VERSIONS else bad

    code, summary = sw.run(
        apply=True,
        client=_Client(bodies),
        state_path=tmp_path / "s.json",
        events_path=tmp_path / "e.jsonl",
    )
    assert code == 2 and summary["outcome"] == "fetch-failed"
    assert not (tmp_path / "s.json").exists()
