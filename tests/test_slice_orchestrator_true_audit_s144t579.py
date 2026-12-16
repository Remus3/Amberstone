"""True-audit (s144 cycle 579) of tools/slice_orchestrator.py.

The slice manifest is the crash checkpoint of an unattended orchestrator run:
tools/headless_run.ps1 reads ``resume`` on every relaunch and tells the new
run "Already-committed slices are durable - do NOT redo them. Incomplete slice
ids from the manifest: [...]". Each test pins one finding:

- S144-T-2313: a present but unreadable, non-UTF-8, non-JSON or wrong-shaped
  manifest read as an EMPTY one, so ``resume`` and ``next`` printed nothing
  with exit 0 (read by the wrapper as "nothing left to redo"), ``add`` said
  "run init first" (whose --force would wipe the record) and a list-shaped
  file or an entry with no id escaped as a traceback. Now one stderr line,
  exit 2, the file untouched.
- S144-T-2314: ``resume`` dropped a slice whose status is not one of the five
  known ones, against its own contract ("re-surface everything that is not
  durably shipped"), and ``summary`` counts did not add up to its total. Now
  every non-``committed`` slice is resumed and ``summary`` counts ``unknown``.
- S144-T-2315: ``add`` / ``set`` / ``init`` read, modified and wrote the
  manifest with no lock, so two concurrent checkpoints lost one update (a
  lost ``committed`` mark re-runs shipped work). Now the read-modify-write
  holds an OS lock on ``<manifest>.lock``; a lock held past the timeout is
  exit 2, nothing written.
- S144-T-2316: ``add`` accepted an empty id or one carrying whitespace, which
  ``resume`` (newline-joined) and headless_run.ps1 (space-joined) split or
  drop. Now refused, exit 2.
- S144-T-2317: headless_run.ps1 ignored ``resume``'s exit code, so a failed
  read became "Incomplete slice ids: []". Now a non-zero exit is named in the
  resume prompt and the run is told to re-derive progress from git.
"""
from __future__ import annotations

import json
import re
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests._timing_budget import fleet_test_guard  # noqa: E402
from tools import slice_orchestrator as so  # noqa: E402

_REPO_ROOT = Path(__file__).resolve().parents[1]
_HEADLESS_RUN = _REPO_ROOT / "tools" / "headless_run.ps1"


def _mf(tmp_path: Path) -> str:
    return str(tmp_path / "slice_manifest.json")


def _seed(mf: str, ids: tuple[str, ...] = ("A", "B")) -> None:
    assert so.main(["--manifest", mf, "init", "--run-id", "r"]) == 0
    for sid in ids:
        assert so.main(["--manifest", mf, "add", "--id", sid, "--title", sid]) == 0


_BAD_BODIES = {
    "not_json": b"{not json",
    "truncated": b'{"run_id": "r", "slices": [',
    "non_utf8": b'{"run_id": "\xff\xfe", "slices": []}',
    "top_level_list": b'[{"id": "A", "status": "pending"}]',
    "slices_not_list": b'{"run_id": "r", "slices": {"A": "pending"}}',
    "slices_missing": b'{"run_id": "r"}',
    "entry_not_object": b'{"run_id": "r", "slices": ["A"]}',
    "entry_without_id": b'{"run_id": "r", "slices": [{"status": "pending"}]}',
    "entry_empty_id": b'{"run_id": "r", "slices": [{"id": "", "status": "pending"}]}',
    "entry_int_id": b'{"run_id": "r", "slices": [{"id": 7, "status": "pending"}]}',
}


# --- S144-T-2313: an unreadable manifest is an error, never "nothing to do" --


@pytest.mark.parametrize("cmd", ["resume", "next", "summary", "status"])
@pytest.mark.parametrize("body", sorted(_BAD_BODIES))
def test_read_commands_refuse_a_bad_manifest(tmp_path, capsys, cmd, body):
    mf = Path(_mf(tmp_path))
    mf.write_bytes(_BAD_BODIES[body])
    rc = so.main(["--manifest", str(mf), cmd])
    out, err = capsys.readouterr()
    assert rc == 2
    assert out == ""
    assert "unreadable" in err
    assert err.count("\n") == 1
    assert mf.read_bytes() == _BAD_BODIES[body]


@pytest.mark.parametrize("argv", [
    ["add", "--id", "C", "--title", "c"],
    ["set", "--id", "A", "--status", "committed"],
    ["status", "--id", "A"],
])
@pytest.mark.parametrize("body", sorted(_BAD_BODIES))
def test_write_commands_refuse_a_bad_manifest_and_keep_it(tmp_path, capsys, argv, body):
    mf = Path(_mf(tmp_path))
    mf.write_bytes(_BAD_BODIES[body])
    rc = so.main(["--manifest", str(mf), *argv])
    out, err = capsys.readouterr()
    assert rc == 2
    assert out == ""
    assert "unreadable" in err
    assert "run init first" not in err
    assert mf.read_bytes() == _BAD_BODIES[body]


def test_load_manifest_raises_on_bad_and_returns_empty_only_when_absent(tmp_path):
    mf = Path(_mf(tmp_path))
    assert so.load_manifest(mf) == {}
    mf.write_bytes(b"{not json")
    with pytest.raises(so.ManifestError):
        so.load_manifest(mf)


def test_load_manifest_directory_is_an_error_not_empty(tmp_path):
    d = tmp_path / "slice_manifest.json"
    d.mkdir()
    with pytest.raises(so.ManifestError):
        so.load_manifest(d)


def test_absent_manifest_reads_stay_quiet_and_set_names_the_missing_file(tmp_path, capsys):
    mf = _mf(tmp_path)
    assert so.main(["--manifest", mf, "resume"]) == 0
    assert so.main(["--manifest", mf, "next"]) == 0
    capsys.readouterr()
    assert so.main(["--manifest", mf, "set", "--id", "A", "--status", "verified"]) == 2
    assert "no manifest" in capsys.readouterr().err
    assert not Path(mf).exists()


def test_a_failed_write_is_one_stderr_line_and_exit_2(tmp_path, monkeypatch, capsys):
    import core.polled_json as pj

    mf = _mf(tmp_path)
    _seed(mf, ("A",))
    before = Path(mf).read_bytes()

    def boom(path, data):
        raise PermissionError(13, "denied")

    monkeypatch.setattr(pj, "atomic_write_bytes", boom)
    capsys.readouterr()
    rc = so.main(["--manifest", mf, "set", "--id", "A", "--status", "committed"])
    out, err = capsys.readouterr()
    assert rc == 2
    assert out == ""
    assert "write failed" in err
    assert "PermissionError" in err
    assert err.count("\n") == 1
    assert Path(mf).read_bytes() == before


def test_init_force_repairs_a_bad_manifest(tmp_path):
    mf = Path(_mf(tmp_path))
    mf.write_bytes(b"{not json")
    assert so.main(["--manifest", str(mf), "init", "--run-id", "r2", "--force"]) == 0
    assert json.loads(mf.read_text(encoding="utf-8"))["run_id"] == "r2"


# --- S144-T-2314: everything not committed is resumed -----------------------


def _write(mf: str, slices: list[dict]) -> None:
    so.save_manifest(Path(mf), {"run_id": "r", "created_at": "t",
                                "head_sha": "", "slices": slices})


def test_resume_lists_a_slice_with_an_unknown_status(tmp_path, capsys):
    mf = _mf(tmp_path)
    _write(mf, [
        {"id": "A", "status": "committed"},
        {"id": "B", "status": "Committed"},
        {"id": "C", "status": "done"},
        {"id": "D"},
        {"id": "E", "status": "pending"},
    ])
    capsys.readouterr()
    assert so.main(["--manifest", mf, "resume"]) == 0
    assert capsys.readouterr().out.split() == ["B", "C", "D", "E"]


def test_summary_counts_unknown_statuses_so_counts_sum_to_total(tmp_path, capsys):
    mf = _mf(tmp_path)
    _write(mf, [
        {"id": "A", "status": "committed"},
        {"id": "B", "status": "done"},
        {"id": "C", "status": None},
        {"id": "D", "status": "pending"},
    ])
    capsys.readouterr()
    assert so.main(["--manifest", mf, "summary"]) == 0
    counts = json.loads(capsys.readouterr().out)
    assert counts["unknown"] == 2
    assert counts["total"] == 4
    assert sum(v for k, v in counts.items() if k != "total") == counts["total"]


def test_next_still_skips_unknown_and_committed(tmp_path, capsys):
    mf = _mf(tmp_path)
    _write(mf, [{"id": "A", "status": "done"}, {"id": "B", "status": "committed"}])
    capsys.readouterr()
    assert so.main(["--manifest", mf, "next"]) == 0
    assert capsys.readouterr().out.strip() == ""


# --- S144-T-2315: the read-modify-write holds a lock ------------------------


def _delay_first_load(monkeypatch, loaded: threading.Event, hold_s: float):
    real = so.load_manifest
    state = {"first": True}
    gate = threading.Lock()

    def slow(path):
        data = real(path)
        with gate:
            first = state["first"]
            state["first"] = False
        if first:
            loaded.set()
            time.sleep(hold_s)
        return data

    monkeypatch.setattr(so, "load_manifest", slow)


@pytest.mark.parametrize("second", [
    ["set", "--id", "B", "--status", "committed", "--commit", "bbb"],
    ["add", "--id", "C", "--title", "c"],
])
def test_concurrent_writers_do_not_lose_an_update(tmp_path, monkeypatch, second):
    mf = _mf(tmp_path)
    _seed(mf)
    loaded = threading.Event()
    _delay_first_load(monkeypatch, loaded, 0.5)
    results = {}

    def first():
        results["a"] = so.main(["--manifest", mf, "set", "--id", "A",
                                "--status", "committed", "--commit", "aaa"])

    t = threading.Thread(target=first, name="slice-orch-writer-a")
    t.start()
    assert loaded.wait(fleet_test_guard.budget(5))
    results["b"] = so.main(["--manifest", mf, *second])
    t.join(fleet_test_guard.budget(10))
    assert results == {"a": 0, "b": 0}
    data = json.loads(Path(mf).read_text(encoding="utf-8"))
    by_id = {s["id"]: s for s in data["slices"]}
    assert by_id["A"]["status"] == "committed"
    assert by_id["A"]["commit"] == "aaa"
    if second[0] == "set":
        assert by_id["B"]["status"] == "committed"
    else:
        assert "C" in by_id


def test_save_happens_while_the_lock_is_held(tmp_path, monkeypatch):
    mf = _mf(tmp_path)
    _seed(mf, ("A",))
    seen = []
    real = so.save_manifest

    def probe(path, data):
        seen.append(so._try_lock_once(Path(str(path) + ".lock")))
        real(path, data)

    monkeypatch.setattr(so, "save_manifest", probe)
    assert so.main(["--manifest", mf, "set", "--id", "A", "--status", "verified"]) == 0
    assert so.main(["--manifest", mf, "add", "--id", "B", "--title", "b"]) == 0
    assert so.main(["--manifest", mf, "init", "--run-id", "r3", "--force"]) == 0
    assert seen == [False, False, False]


def test_a_lock_held_past_the_timeout_is_exit_2_and_nothing_written(tmp_path, monkeypatch, capsys):
    mf = _mf(tmp_path)
    _seed(mf, ("A",))
    before = Path(mf).read_bytes()
    monkeypatch.setattr(so, "LOCK_TIMEOUT_S", 0.3)
    with so._manifest_lock(Path(mf)):
        capsys.readouterr()
        t0 = time.monotonic()
        rc = so.main(["--manifest", mf, "set", "--id", "A", "--status", "committed"])
        waited = time.monotonic() - t0
    assert rc == 2
    assert "busy" in capsys.readouterr().err
    assert 0.25 <= waited < fleet_test_guard.budget(5)
    assert Path(mf).read_bytes() == before
    # released: the next writer goes through
    assert so.main(["--manifest", mf, "set", "--id", "A", "--status", "committed"]) == 0


def test_read_commands_do_not_take_the_lock(tmp_path, monkeypatch, capsys):
    mf = _mf(tmp_path)
    _seed(mf, ("A",))
    monkeypatch.setattr(so, "LOCK_TIMEOUT_S", 0.1)
    with so._manifest_lock(Path(mf)):
        capsys.readouterr()
        assert so.main(["--manifest", mf, "resume"]) == 0
        assert capsys.readouterr().out.split() == ["A"]


# --- S144-T-2316: slice ids survive the resume round trip -------------------


@pytest.mark.parametrize("bad", ["", "   ", "two words", "A\nB", "tab\tid", "cr\rid"])
def test_add_refuses_an_id_resume_cannot_carry(tmp_path, capsys, bad):
    mf = _mf(tmp_path)
    _seed(mf, ("A",))
    before = Path(mf).read_bytes()
    capsys.readouterr()
    assert so.main(["--manifest", mf, "add", "--id", bad, "--title", "x"]) == 2
    assert "slice id" in capsys.readouterr().err
    assert Path(mf).read_bytes() == before


def test_add_keeps_ordinary_ids(tmp_path, capsys):
    mf = _mf(tmp_path)
    _seed(mf, ("S1-engine", "slice_2.b"))
    capsys.readouterr()
    assert so.main(["--manifest", mf, "resume"]) == 0
    assert capsys.readouterr().out.split() == ["S1-engine", "slice_2.b"]


# --- S144-T-2317: the wrapper reads resume's exit code ----------------------


def test_headless_run_checks_the_resume_exit_code():
    text = _HEADLESS_RUN.read_text(encoding="ascii")
    start = text.index('slice_orchestrator.py" --manifest $Manifest resume')
    block = text[start:text.index('$p = "Resume', start)]
    # the exit code GATES the list: a non-zero resume replaces it
    assert re.search(
        r'if \(\$LASTEXITCODE -ne 0\) \{\s*\$incomplete = "UNREADABLE', block,
    )
    # the catch path (interpreter not runnable) is flagged the same way, never
    # left as an empty list
    catch = block[block.index("catch"):]
    assert "UNREADABLE" in catch
