"""
tests/test_suite_memory_rm2132.py
RM-2132 / RM-2250: `--rc-mem-log` names the test file that grows a worker.

The runs here are real child pytest processes over a small tree, with and
without xdist workers, because the promise is about them: rows per worker and
per file, and an outcome identical to the same run without the log.
"""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests import _suite_memory as mem

_REPO = Path(__file__).resolve().parents[1]
_GROWS = """
KEPT = []
def test_keeps_80_mb():
    KEPT.append(b"x" * (80 * 1024 * 1024))
def test_second():
    assert KEPT
"""
_SPIKES = """
def test_spikes_120_mb():
    assert len(b"x" * (120 * 1024 * 1024))
"""
_PLAIN = """
def test_ok():
    pass
def test_fails():
    assert 0
"""
_XDIST = importlib.util.find_spec("xdist") is not None
_WORKERS = [("-p", "no:xdist")] + ([("-n", "2", "--dist", "loadfile")] if _XDIST else [])


@pytest.fixture
def tree(tmp_path):
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="ascii")
    for name, body in (("test_a_grows", _GROWS), ("test_b_spikes", _SPIKES), ("test_c_plain", _PLAIN)):
        (tmp_path / f"{name}.py").write_text(body, encoding="ascii")
    return tmp_path


def _run(root: Path, *args: str, plugin=("-p", "tests._suite_memory")) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    env["PYTHONPATH"] = str(_REPO)
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *plugin, *args],
        cwd=root, env=env, capture_output=True, text=True, timeout=180, check=False)


@pytest.mark.parametrize("workers", _WORKERS)
def test_auto_reaches_the_workers_from_a_conftest_and_says_how_many_rows(tree, workers):
    """The way the repo loads it. xdist copies its options before `auto` is a
    directory, so the workers were handed the word and wrote nothing."""
    (tree / "conftest.py").write_text('pytest_plugins = ["tests._suite_memory"]\n', encoding="ascii")
    done = _run(tree, *workers, "--rc-mem-log=auto", plugin=())
    assert "1 failed, 4 passed" in done.stdout, done.stdout + done.stderr
    (run,) = mem._runs(tree / mem.DEFAULT_DIR)
    assert len(mem.load(run)[0]) == 3
    assert f"rc-mem-log: 3 file spans in {run}" in done.stdout


@pytest.mark.parametrize("workers", _WORKERS)
def test_each_file_is_logged_and_the_outcome_is_unchanged(tree, workers):
    done = _run(tree, *workers, "--rc-mem-log=log")
    assert done.returncode == 1, done.stdout + done.stderr
    assert "1 failed, 4 passed" in done.stdout
    assert f"rc-mem-log: 3 file spans in {tree / 'log'}" in done.stdout
    ends, unfinished = mem.load(tree / "log")
    assert unfinished == []
    rows = {r["file"]: r for r in ends}
    assert sorted(rows) == ["test_a_grows.py", "test_b_spikes.py", "test_c_plain.py"]
    assert len(ends) == 3
    assert {n: r["tests"] for n, r in rows.items()} == {
        "test_a_grows.py": 2, "test_b_spikes.py": 1, "test_c_plain.py": 2}
    assert all(r["errors"] == 0 for r in ends)
    if "-n" in workers:
        assert {r["worker"] for r in ends} <= {"gw0", "gw1"}
        assert len({r["log"] for r in ends}) == 2
    else:
        assert {r["worker"] for r in ends} == {"main"}
    start, peak, end = rows["test_a_grows.py"]["rss_mb"]
    assert end - start > 70
    assert peak >= end
    # The spike is gone by the end; only the OS's lifetime peak saw it. In one
    # process it must top the 80 MB the first file keeps, which 120 MB does.
    spike = rows["test_b_spikes.py"]
    assert spike["rss_mb"][1] - spike["rss_mb"][0] > 100
    assert spike["exact_peak"] is True
    assert spike["rss_mb"][2] - spike["rss_mb"][0] < 40


_CHILD_PEAK = (
    "import psutil\n"
    "from tests._suite_memory import _lifetime_peak_rss\n"
    "peak = _lifetime_peak_rss(psutil.Process().memory_info())\n"
    "print('none' if peak is None else peak // (1024 * 1024))\n")
_BIG_PARENT = (
    "import subprocess, sys\n"
    "HOLD = b'y' * (400 * 1024 * 1024)\n"
    "sys.exit(subprocess.run([sys.executable, '-c', sys.argv[1]]).returncode)\n")


def test_the_lifetime_peak_is_this_processes_not_its_parents():
    """RM-2288: Linux's ru_maxrss survives fork and exec, so a child started
    by a big pytest worker read the worker's peak as its own and no spike of
    its own could rise above it (hosted CI: `(120.7 - 120.7) > 100`)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    env["PYTHONPATH"] = str(_REPO)
    done = subprocess.run([sys.executable, "-c", _BIG_PARENT, _CHILD_PEAK], cwd=_REPO, env=env,
                          capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode == 0, done.stdout + done.stderr
    peak = done.stdout.strip()
    assert peak == "none" or int(peak) < 300, peak


def test_without_the_option_nothing_is_registered_or_written(tree):
    before = sorted(p.name for p in tree.iterdir())
    done = _run(tree, "-p", "no:xdist")
    assert "1 failed, 4 passed" in done.stdout
    assert "rc-mem-log" not in done.stdout
    assert sorted(p.name for p in tree.iterdir() if p.name != "__pycache__") == before


@pytest.mark.parametrize("workers", _WORKERS)
def test_without_psutil_it_says_off_and_the_run_is_unchanged(tree, workers):
    (tree / "psutil.py").write_text("raise ImportError('no psutil here')\n", encoding="ascii")
    done = _run(tree, *workers, "--rc-mem-log=log")
    assert "1 failed, 4 passed" in done.stdout, done.stdout + done.stderr
    assert "rc-mem-log: OFF (ImportError" in done.stdout
    assert not (tree / "log").exists()


def test_a_directory_that_cannot_be_made_is_off_not_an_error(tree):
    (tree / "log").write_text("a file\n", encoding="ascii")
    done = _run(tree, "-p", "no:xdist", "--rc-mem-log=log")
    assert "1 failed, 4 passed" in done.stdout, done.stdout + done.stderr
    assert "rc-mem-log: OFF (" in done.stdout


class _Reader:
    def __init__(self):
        self.mb, self.browser, self.fail = 100, 0, False

    def own(self):
        if self.fail:
            raise OSError("reading refused")
        n = self.mb * 1024 * 1024
        return {"rss": n, "priv": n, "rss_life": None, "priv_life": None}

    def kids(self):
        return self.browser * 1024 * 1024, 0


def _item(name, *fixtures):
    return SimpleNamespace(nodeid=f"{name}::test_x", fixturenames=fixtures)


def _drive(hook):
    next(hook)
    with pytest.raises(StopIteration):
        next(hook)


def _one_test(log, item, nextitem, during=lambda: None):
    _drive(log.pytest_runtest_setup(item))
    call = log.pytest_runtest_call(item)
    next(call)
    during()
    with pytest.raises(StopIteration):
        next(call)
    _drive(log.pytest_runtest_teardown(item, nextitem))


def test_the_browser_is_reported_apart_from_the_worker(tmp_path):
    reader = _Reader()
    log = mem.MemoryLog(tmp_path, "gw0", reader)
    page, plain = _item("test_page.py", "pw_browser"), _item("test_plain.py")

    def paints():
        reader.browser = 400

    _one_test(log, page, plain, paints)
    _one_test(log, plain, None)
    first, second = mem.load(tmp_path)[0]
    assert first["browser_mb"] == [0.0, 400.0, 400.0]
    assert first["rss_mb"] == [100.0, 100.0, 100.0]
    assert first["uses_browser"] is True
    # The session browser lives on: the next file starts from it, grows nothing.
    assert second["browser_mb"] == [400.0, 400.0, 400.0]
    assert second["uses_browser"] is False


def test_a_failed_reading_is_counted_and_never_raised(tmp_path):
    reader = _Reader()
    log = mem.MemoryLog(tmp_path, "gw0", reader)

    def refuse():
        reader.fail = True

    _one_test(log, _item("test_a.py"), None, refuse)
    ends, _ = mem.load(tmp_path)
    assert ends[0]["errors"] == 2
    _one_test(log, _item("test_b.py"), None)  # not even the first reading works


def test_a_worker_killed_mid_file_names_the_file(tmp_path):
    log = mem.MemoryLog(tmp_path, "gw3", _Reader())
    _one_test(log, _item("test_done.py"), _item("test_killed.py"))
    _drive(log.pytest_runtest_setup(_item("test_killed.py")))
    with log.path.open("a", encoding="ascii", newline="\n") as f:
        f.write('{"ev":"end","file":"test_ki')  # the kill cut the row
    ends, unfinished = mem.load(tmp_path)
    assert [r["file"] for r in ends] == ["test_done.py"]
    assert [r["file"] for r in unfinished] == ["test_killed.py"]
    assert "NEVER FINISHED" in "\n".join(mem.report_lines(ends, unfinished))


def test_a_workers_log_is_bounded_and_says_so(tmp_path):
    log = mem.MemoryLog(tmp_path, "gw0", _Reader(), max_bytes=2000)
    for k in range(50):
        _one_test(log, _item(f"test_{k}.py"), None)
    assert log.path.stat().st_size < 2000 + 20
    assert json.loads(log.path.read_text(encoding="ascii").splitlines()[-1]) == {"ev": "cap"}
    assert "log is full" in "\n".join(mem.report_lines(*mem.load(tmp_path)))


def test_prune_keeps_the_newest_runs_and_every_other_name(tmp_path):
    names = [f"20260101T00000{k}Z-{k}" for k in range(5)]
    for name in [*names, "mine"]:
        (tmp_path / name).mkdir()
        (tmp_path / name / "gw0-1.jsonl").write_text("{}\n", encoding="ascii")
    (tmp_path / names[0] / "notes.txt").write_text("kept\n", encoding="ascii")
    mem.prune(tmp_path, keep=2)
    assert sorted(p.name for p in tmp_path.iterdir()) == [names[0], names[3], names[4], "mine"]


def test_the_report_ranks_the_grower_first(tmp_path):
    reader = _Reader()
    log = mem.MemoryLog(tmp_path, "gw0", reader)

    def grow():
        reader.mb += 500

    _one_test(log, _item("test_small.py"), _item("test_big.py"))
    _one_test(log, _item("test_big.py"), None, grow)
    lines = mem.report_lines(*mem.load(tmp_path))
    first = lines[lines.index("GREW THE WORKER MOST (end - start)") + 1]
    assert "+500.0 MB" in first
    assert first.endswith("test_big.py")


def test_the_rootdir_conftest_installs_it(request):
    import conftest as root_conftest

    assert "tests._suite_memory" in root_conftest.pytest_plugins
    assert request.config.pluginmanager.is_registered(mem)
