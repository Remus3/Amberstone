"""S144-P-1323 and S144-P-1324: one bad corpus file never ends a timeline tool.

``tools/pgr_event_report.py`` read the chosen timeline file with no error
handling. Three neighbours guarded the same kind of read too narrowly: the
baseline loader and the ingest's partial-retry let RecursionError (JSON nested
deeper than the parser allows) through, and the pattern miner also let through
a file that is not UTF-8 and one whose top level is not an object.

Contract: the report names the file on one line and exits 2, the miner counts
the file as unreadable and mines the rest, the baseline loader raises its one
documented exception, and the ingest leaves the file alone.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from core import cohort_baseline as cb
from tools import (
    mine_event_patterns as mine,
    pgr_event_report as tool,
    timeline_ingest as ti,
)

# Synthetic match ids (RM-906): never a real Riot id.
GOOD_ID, BAD_ID = "NA1_1000000001", "NA1_1000000002"
TOO_DEEP = b"[" * 200_000
BAD_BYTES = {
    "malformed": b"{not json",
    "empty": b"",
    "not-utf8": b'{"match": "\xff"}',
    "too-deep": TOO_DEEP,
    "list": b"[]",
    "null": b"null",
    "string": b'"match"',
}
BAD = pytest.mark.parametrize("bad", BAD_BYTES.values(), ids=BAD_BYTES.keys())

_ROLES = ["TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"]


def _good_blob() -> dict:
    players = [{"participantId": i, "teamId": 100 if i <= 5 else 200,
                "teamPosition": _ROLES[(i - 1) % 5], "win": i > 5,
                "timePlayed": 1800} for i in range(1, 11)]
    frame = {"timestamp": 0, "participantFrames": {}, "events": []}
    return {"match": {"info": {"gameDuration": 1800, "participants": players}},
            "timeline": {"info": {"frameInterval": 60000, "frames": [frame]}}}


def _corpus(root: Path, files: dict[str, bytes]) -> Path:
    directory = root / "timelines"
    directory.mkdir()
    for match_id, body in files.items():
        (directory / f"{match_id}.json").write_bytes(body)
    return directory


def _good() -> bytes:
    return json.dumps(_good_blob()).encode("ascii")


def _report(root: Path, *extra: str) -> int:
    return tool.main(["--root", str(root), "--baselines", str(root / "none.json"), *extra])


def test_the_too_deep_sample_really_raises_recursion_error():
    with pytest.raises(RecursionError):
        json.loads(TOO_DEEP)


# ------------------------------------------------------- pgr_event_report


@BAD
def test_the_report_names_a_bad_timeline_file_on_one_line(bad, tmp_path, capsys):
    _corpus(tmp_path, {BAD_ID: bad})
    assert _report(tmp_path, "--match", BAD_ID) == 2
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    assert lines[0].startswith(f"{BAD_ID}.json is unreadable - ")


def test_the_report_names_a_timeline_path_it_cannot_open(tmp_path, capsys):
    (tmp_path / "timelines" / f"{BAD_ID}.json").mkdir(parents=True)
    assert _report(tmp_path, "--match", BAD_ID) == 2
    assert capsys.readouterr().out.startswith(f"{BAD_ID}.json is unreadable - ")


def test_the_report_still_calls_a_null_timeline_partial(tmp_path, capsys):
    blob = dict(_good_blob(), timeline=None)
    _corpus(tmp_path, {BAD_ID: json.dumps(blob).encode("ascii")})
    assert _report(tmp_path, "--match", BAD_ID) == 2
    assert capsys.readouterr().out == (
        f"{BAD_ID}.json is partial - no match or no timeline\n")


def test_the_report_still_renders_a_good_file(tmp_path, capsys):
    _corpus(tmp_path, {GOOD_ID: _good()})
    assert _report(tmp_path, "--match", GOOD_ID) == 0
    assert "PGR participant 1 " in capsys.readouterr().out


@pytest.mark.parametrize("kind", ["too-deep", "directory"])
def test_the_report_names_a_baseline_file_it_cannot_read(kind, tmp_path, capsys):
    _corpus(tmp_path, {GOOD_ID: _good()})
    baselines = tmp_path / "rank_baselines.json"
    if kind == "directory":
        baselines.mkdir()
    else:
        baselines.write_bytes(TOO_DEEP)
    assert tool.main(["--root", str(tmp_path), "--match", GOOD_ID,
                      "--baselines", str(baselines)]) == 2
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    assert lines[0].startswith("NOTE: ")
    assert "rank_baselines.json" in lines[0]


# -------------------------------------------------------- cohort_baseline


def test_the_baseline_loader_refuses_a_too_deep_file_with_value_error(tmp_path):
    path = tmp_path / "b.json"
    path.write_bytes(TOO_DEEP)
    with pytest.raises(ValueError, match=r"b\.json is nested too deep"):
        cb.load(path)


# ---------------------------------------------------- mine_event_patterns


@BAD
def test_the_miner_counts_a_bad_file_and_mines_the_rest(bad, tmp_path, capsys):
    _corpus(tmp_path, {GOOD_ID: _good(), BAD_ID: bad})
    dest = tmp_path / "out.json"
    mine.main(["--root", str(tmp_path), "--no-hygiene", "--min-sample", "1",
               "--out", str(dest)])
    assert "skipped 1 unreadable or partial files" in capsys.readouterr().out
    assert json.loads(dest.read_text(encoding="utf-8"))["rows"]


def test_the_miner_still_raises_on_a_fault_in_its_own_analysis(tmp_path, monkeypatch):
    """A fault in the analysis is a bug, and is never counted as a bad file."""
    def _boom(*_args):
        raise ValueError("analysis fault")

    _corpus(tmp_path, {GOOD_ID: _good()})
    monkeypatch.setattr(mine, "player_rows", _boom)
    with pytest.raises(ValueError, match="analysis fault"):
        mine.main(["--root", str(tmp_path), "--no-hygiene",
                   "--out", str(tmp_path / "out.json")])


# -------------------------------------------------------- timeline_ingest


@BAD
def test_the_ingest_retry_leaves_a_bad_file_alone(bad, tmp_path, monkeypatch):
    def _no_call(_match_id):
        raise AssertionError("a file that is not a partial must not cost a call")

    monkeypatch.setattr(ti.riot_api, "get_match", _no_call)
    monkeypatch.setattr(ti.riot_api, "get_match_timeline", _no_call)
    path = _corpus(tmp_path, {BAD_ID: bad}) / f"{BAD_ID}.json"
    assert ti.ingest_match(BAD_ID, path.parent, retry_partial=True) == "have"
    assert path.read_bytes() == bad
