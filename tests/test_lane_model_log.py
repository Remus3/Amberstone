"""ops/loop/lane_model_log.py: MAIN ORDER 2026-11-14 0930 section 3, the model change log.

When a lane's model differs from its previous run, write a line (lane, old model, new
model, reason, date) to the change ledger and the lane status file. The current and the
previous model both come from the kit usage ledger (one row per run, note
lane-s144-<lane>), so "previous run" means the previous recorded run. Paths are tmp."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from ops.loop import lane_model_log as ML

OPUS = "claude-opus-5-5"
SONNET = "claude-sonnet-5-5"


def _row(ts, model, note="lane-s144-ds"):
    return {"ts": ts, "note": note, "model": model, "rc": 0}


def _usage(path: Path, rows) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes("".join(json.dumps(r) + "\n" for r in rows).encode("ascii"))
    return path


def _lines(path: Path) -> list:
    return [json.loads(x) for x in path.read_text(encoding="ascii").splitlines() if x]


def test_start_line_models_reads_the_runner_line(tmp_path):
    log = tmp_path / "lane.log"
    log.write_bytes(b"\xef\xbb\xbflane start 2026-11-14T10:00:00 cwd=C:\\wt model=claude-sonnet-5-5 "
                    b"kit_lane_model= effort=high prompt=x route=fleet_route\r\nmore\r\n")
    assert ML.start_line_models(log) == (SONNET, "")
    assert ML.start_line_models(tmp_path / "absent.log") == (None, None)


def test_model_source_names_who_picked_the_model():
    assert ML.model_source(OPUS, OPUS, None).startswith("kit lane_model")
    assert ML.model_source(SONNET, "", SONNET).startswith("RC trial RC_LANE_MODEL")
    assert ML.model_source(OPUS, "", None).startswith("config.json executor_model")


def test_a_changed_model_writes_one_line_with_lane_old_new_reason_date(tmp_path):
    usage = _usage(tmp_path / "u.jsonl", [
        _row("2026-11-13T10:00:00-06:00", SONNET),
        _row("2026-11-13T11:00:00-06:00", SONNET, note="lane-s144-repo"),
        _row("2026-11-14T10:00:00-06:00", OPUS),
    ])
    ledger = tmp_path / "changes.jsonl"
    rec = {"run_id": "s144d500-abc", "model": "config"}
    got = ML.check_cycle(tmp_path, "ds", rec, _row("2026-11-14T10:00:00-06:00", OPUS),
                         usage_path=usage, ledger_path=ledger, source="config.json executor_model")
    assert got is not None
    (line,) = _lines(ledger)
    assert line["lane"] == "ds" and line["old"] == SONNET and line["new"] == OPUS
    assert line["date"] == "2026-11-14" and line["run_id"] == "s144d500-abc"
    assert "config.json executor_model" in line["reason"]
    assert ML.format_line(line) == (
        f"2026-11-14 ds model {SONNET} -> {OPUS} ({line['reason']})")


def test_the_same_model_writes_nothing(tmp_path):
    usage = _usage(tmp_path / "u.jsonl", [_row("2026-11-13T10:00:00-06:00", OPUS),
                                           _row("2026-11-14T10:00:00-06:00", OPUS)])
    ledger = tmp_path / "changes.jsonl"
    assert ML.check_cycle(tmp_path, "ds", {}, _row("2026-11-14T10:00:00-06:00", OPUS),
                          usage_path=usage, ledger_path=ledger) is None
    assert not ledger.exists()


def test_a_first_run_or_a_run_with_no_usage_row_writes_nothing(tmp_path):
    usage = _usage(tmp_path / "u.jsonl", [_row("2026-11-14T10:00:00-06:00", OPUS)])
    ledger = tmp_path / "changes.jsonl"
    assert ML.check_cycle(tmp_path, "ds", {}, _row("2026-11-14T10:00:00-06:00", OPUS),
                          usage_path=usage, ledger_path=ledger) is None
    assert ML.check_cycle(tmp_path, "ds", {}, None, usage_path=usage,
                          ledger_path=ledger) is None
    assert not ledger.exists()


def test_known_history_carries_the_recorded_reason():
    why = ML.known_reason("ds", "2026-11-08", SONNET, OPUS)
    assert "f1954a39d" in why and "RM-1267" in why and "LEDGER 2077" in why
    assert "a30d17b25" in ML.known_reason("research", "2026-11-01", OPUS, SONNET)
    assert ML.known_reason("queue", "2026-11-08", SONNET, OPUS) is None


def test_backfill_writes_the_history_once(tmp_path):
    usage = _usage(tmp_path / "u.jsonl", [
        _row("2026-10-31T10:00:00-06:00", OPUS),
        _row("2026-11-01T15:03:12-06:00", SONNET),
        _row("2026-11-08T11:29:16-06:00", OPUS),
        _row("2026-11-08T12:00:00-06:00", OPUS),
    ])
    ledger = tmp_path / "changes.jsonl"
    assert len(ML.backfill(usage, ledger)) == 2
    assert len(ML.backfill(usage, ledger)) == 0
    rows = _lines(ledger)
    assert [(r["old"], r["new"], r["date"]) for r in rows] == [
        (OPUS, SONNET, "2026-11-01"), (SONNET, OPUS, "2026-11-08")]
    assert "RM-1267" in rows[1]["reason"]


def test_stamp_merges_the_last_lines_into_the_status_file(tmp_path):
    ledger = tmp_path / "changes.jsonl"
    for i in range(15):
        ML.append(ledger, {"ts": f"2026-11-14T10:{i:02d}:00-06:00", "date": "2026-11-14",
                           "lane": "ds", "old": OPUS, "new": SONNET, "reason": f"r{i}"})
    status = tmp_path / "s144-lanes.json"
    status.write_bytes(b'{"task": "s144-lanes", "daily": {}}')
    block = ML.stamp(tmp_path, status_path=status, ledger_path=ledger, last=10)
    doc = json.loads(status.read_text(encoding="ascii"))
    assert doc["task"] == "s144-lanes" and doc["daily"] == {}
    assert doc["model_changes"] == block and len(block["lines"]) == 10
    assert block["lines"][-1].endswith("(r14)")


def test_str_paths_read_like_paths_and_usage_rows_reads_only_the_tail(tmp_path):
    """s165 C10: both reads are Path(x).open("rb"): a str path reads like the Path, an
    absent one reads as nothing, and usage_rows drops the partial first line of its tail."""
    log = tmp_path / "lane.log"
    log.write_bytes(b"\xef\xbb\xbflane start t model=claude-sonnet-5-5 kit_lane_model= x\r\n")
    assert ML.start_line_models(str(log)) == ML.start_line_models(log) == (SONNET, "")
    assert ML.start_line_models(str(tmp_path / "absent.log")) == (None, None)
    usage = _usage(tmp_path / "u.jsonl", [_row(f"2026-11-14T10:{i:02d}:00", OPUS) for i in range(60)])
    whole = ML.usage_rows(usage)
    assert len(whole) == 60 and ML.usage_rows(str(usage)) == whole
    tail = ML.usage_rows(str(usage), tail_bytes=200)
    assert tail and tail[-1] == whole[-1] and len(tail) < 60
    assert ML.usage_rows(str(tmp_path / "absent.jsonl")) == []


# ------------------------------------------------------------------ S144-R-131, the CLI root

def _linked_trees(tmp_path: Path) -> tuple[Path, Path]:
    """A fake main checkout and a linked worktree whose .git FILE points back at it."""
    main, linked = tmp_path / "main", tmp_path / "linked"
    (main / ".git" / "worktrees" / "w").mkdir(parents=True)
    linked.mkdir()
    (linked / ".git").write_bytes(f"gitdir: {main.as_posix()}/.git/worktrees/w\n".encode())
    return main, linked


def _change(root: Path, lane: str) -> str:
    rec = {"ts": "2026-11-14T10:00:00-06:00", "date": "2026-11-14", "lane": lane,
           "old": OPUS, "new": SONNET, "reason": "r"}
    ML.append(root / ML.LEDGER_REL, rec)
    return ML.format_line(rec)


@pytest.mark.parametrize("run_from", ["linked", "main"])
def test_the_cli_default_root_is_the_main_checkout(tmp_path, monkeypatch, capsys, run_from):
    main, linked = _linked_trees(tmp_path)
    line = _change(main, "ds")
    monkeypatch.setattr(ML, "_ROOT", {"linked": linked, "main": main}[run_from])
    assert ML.main([]) == 0
    out, err = capsys.readouterr()
    assert out == line + "\n" and err == ""


def test_an_explicit_root_is_taken_as_given(tmp_path, capsys):
    """--root on a linked worktree reads that worktree, not its main checkout."""
    main, linked = _linked_trees(tmp_path)
    _change(main, "ds")
    line = _change(linked, "repo")
    assert ML.main(["--root", str(linked)]) == 0
    assert capsys.readouterr().out == line + "\n"


def test_the_cli_names_a_missing_change_ledger_on_stderr(tmp_path, capsys):
    assert ML.main(["--root", str(tmp_path)]) == 0
    out, err = capsys.readouterr()
    assert out == ""
    assert err == f"lane_model_log: no change ledger at {tmp_path / ML.LEDGER_REL}\n"


def test_the_cli_backfill_names_a_missing_usage_ledger(tmp_path, capsys):
    _change(tmp_path, "ds")
    assert ML.main(["--root", str(tmp_path), "--backfill"]) == 0
    out, err = capsys.readouterr()
    assert out.startswith("backfilled 0 line(s)\n")
    assert err == f"lane_model_log: no usage ledger at {tmp_path / ML.USAGE_REL}\n"


def test_the_cli_backfill_from_a_linked_worktree_writes_the_main_ledger(
        tmp_path, monkeypatch, capsys):
    main, linked = _linked_trees(tmp_path)
    _usage(main / ML.USAGE_REL, [_row("2026-10-31T10:00:00-06:00", OPUS),
                                 _row("2026-11-01T15:03:12-06:00", SONNET)])
    monkeypatch.setattr(ML, "_ROOT", linked)
    assert ML.main(["--backfill"]) == 0
    out, err = capsys.readouterr()
    assert out.startswith("backfilled 1 line(s)\n") and err == ""
    assert len(_lines(main / ML.LEDGER_REL)) == 1
    assert not (linked / "ops").exists()
