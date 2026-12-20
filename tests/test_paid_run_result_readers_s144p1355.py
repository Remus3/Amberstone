"""S144-P-1355..1357 (slices of S144-P-1343): what a run returned is read whole.

- S144-P-1355, ops/loop/drain_waves_2_3.py: with no result file the launcher
  took the last "{" of the final text, which opens one ROW of the result, so a
  paid build was recorded as its last row. A file saved with a byte order mark
  was dropped, and a too-deep one ended the slice.
- S144-P-1356, tools/inbox_responder_spawn.py: a too-deep reply raised out of
  `spawn_ok`, so the failed spawn was not counted toward the attempt cap.
- S144-P-1357, tools/rofl_archiver.py and core/rofl_archive.py: a too-deep LCU
  reply or archive index ended the run before the archive step.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import rofl_archive  # noqa: E402
from ops.loop import drain_waves_2_3 as drain  # noqa: E402
from tests._module_view import bind_urlopen  # noqa: E402
from tests._timing_budget import fleet_test_guard  # noqa: E402
from tools import inbox_responder_spawn as spawn  # noqa: E402
from tools import rofl_archiver  # noqa: E402

DEEP = "[" * 200_000
BUILD = {"slice": "W2-atomic", "branch": "b", "head_sha": "abc",
         "items": [{"id": "X-1", "status": "done", "summary": "a } brace { in text"},
                   {"id": "X-2", "status": "blocked", "summary": "s"}]}
VERDICT = {"slice": "W2-atomic", "per_item": [{"id": "X-1", "ok": False, "reason": "r"}]}
MERGE = {"merged": ["X-1"], "dropped": [], "pushed": True, "notes": {"ci": 1}}


# ---------------------------------------------------------------- S144-P-1355


@pytest.mark.parametrize(("obj", "key"), [(BUILD, "items"), (VERDICT, "per_item"), (MERGE, "merged")])
@pytest.mark.parametrize("wrap", ["{}", "Done, see {{this}}.\n{}", "```json\n{}\n```\n"])
def test_final_text_gives_the_whole_result_not_its_last_row(tmp_path, obj, key, wrap):
    text = wrap.format(json.dumps(obj, indent=1))
    assert drain._read_result(tmp_path / "absent.json", text, key) == obj


def test_the_last_whole_result_wins():
    first = dict(BUILD, head_sha="old")
    assert drain._last_json(f"{json.dumps(first)}\nthen\n{json.dumps(BUILD)}", "items") == BUILD


def test_a_cut_off_result_is_no_result():
    cut = json.dumps(BUILD)[:-4]
    assert drain._last_json(cut, "items") is None


@pytest.mark.parametrize("text", [None, "", "no braces", "{", "{not json}", "[1, 2]"])
def test_text_without_a_result_is_none(text):
    assert drain._last_json(text, "items") is None


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16"])
def test_the_result_file_is_read_in_any_encoding_powershell_saves(tmp_path, encoding):
    path = tmp_path / "r.json"
    path.write_bytes(json.dumps(BUILD).encode(encoding))
    assert drain._read_result(path, "", "items") == BUILD


@pytest.mark.parametrize("body", [DEEP.encode(), b"\xff\xfe\x00", b"{", b"[1]", b""])
def test_a_damaged_result_file_falls_back_to_the_final_text(tmp_path, body):
    path = tmp_path / "r.json"
    path.write_bytes(body)
    assert drain._read_result(path, json.dumps(BUILD), "items") == BUILD


def test_a_too_deep_final_text_is_none_and_quick():
    start = time.perf_counter()
    assert drain._last_json('{"a":' * 50_000, "items") is None
    assert time.perf_counter() - start < min(fleet_test_guard.budget(5), 20)  # a retry at every brace took 31 s


def test_slice_records_the_whole_build_and_verdict(tmp_path, monkeypatch):
    """Through `_slice`: each run's own key reaches the reader, and the pinned
    build file the verifier reads is the whole build."""
    monkeypatch.setattr(drain, "DRAIN_DIR", tmp_path)
    monkeypatch.setattr(drain, "_progress", lambda *_a, **_k: None)
    monkeypatch.setattr(drain, "build_prompt", lambda *_a: "build")
    monkeypatch.setattr(drain, "verify_prompt", lambda *_a: "verify")
    replies = {"build": BUILD, "verify": VERDICT}
    monkeypatch.setattr(drain, "_spawn", lambda prompt, **_k: {
        "result": f"Done.\n{json.dumps(replies[prompt])}", "error": None, "rc": 0})
    entry = drain._slice("W2", "note", "atomic", "rows", "sha", wt=tmp_path)
    assert entry["build"] == BUILD
    assert entry["verdict"] == VERDICT
    assert entry["error"] is None
    pinned = drain._paths("W2", "atomic")["build_result"]
    assert json.loads(pinned.read_bytes()) == BUILD


# ---------------------------------------------------------------- S144-P-1356


@pytest.mark.parametrize("stdout", [DEEP, DEEP.encode()])
def test_a_too_deep_reply_is_a_counted_spawn_failure(stdout):
    assert spawn.parse_result(stdout) is None
    res = spawn.SpawnResult(exit_code=0, stdout=DEEP.encode(), stderr=b"", exc=None,
                            wall_ms=1, timed_out=False, survived_kill=False, kill_skipped=False)
    assert spawn.spawn_ok(res) == ("bad-json", None)


def test_the_loop_config_reads_with_a_bom_and_a_too_deep_one_reads_as_absent(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    monkeypatch.setattr(spawn, "LOOP_CONFIG_PATH", path)
    shim = str(tmp_path / "claude.cmd")
    path.write_bytes(json.dumps({"executor_cmd": shim}).encode("utf-8-sig"))
    assert spawn._executor_cmd_from_loop_config() == shim
    path.write_text(DEEP, encoding="ascii")
    assert spawn._executor_cmd_from_loop_config() is None


# ---------------------------------------------------------------- S144-P-1357


class _Resp:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *_a) -> None:
        return None

    def read(self) -> bytes:
        return DEEP.encode()


def test_a_too_deep_lcu_reply_is_a_skip(tmp_path, monkeypatch):
    lock = tmp_path / "lockfile"
    lock.write_text("LeagueClient:4242:54321:pw:https", encoding="utf-8")
    monkeypatch.setattr(rofl_archiver, "_LOCKFILE", lock)
    bind_urlopen(monkeypatch, rofl_archiver, lambda *_a, **_k: _Resp())
    assert rofl_archiver.LcuReplayClient(lock).game_version() is None
    assert rofl_archiver._lcu_replays_path() is None


@pytest.mark.parametrize("extra", [[], ["--dry-run"]])
def test_a_too_deep_index_does_not_stop_the_archive(tmp_path, capsys, extra):
    src, arc = tmp_path / "Replays", tmp_path / "arc"
    src.mkdir()
    arc.mkdir()
    (src / "NA1-1000000001.rofl").write_bytes(b"RIOT\x02\x00" + b"\x00" * 32)
    (arc / "index.json").write_text(DEEP, encoding="ascii")
    assert rofl_archiver.main(["--source", str(src), "--archive", str(arc), *extra]) == 0
    out = capsys.readouterr().out
    assert ("would archive 1 replay(s)" if extra else "copied=1") in out
    if not extra:
        assert "NA1_1000000001" in rofl_archive.load_index(arc / "index.json")["replays"]
