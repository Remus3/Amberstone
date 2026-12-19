"""The sharded full suite loses no test, and a cut-off run says so.

Dispatched ci run 50034256033 (2026-12-17) was stopped by pytest's own
`--session-timeout=9000` at 96 percent. Its summary read "26 failed, 131741
passed", so a suite with about 4700 tests never run looked like a complete red
one. ci.yml now runs the suite as a `full-suite-shard` matrix through
tests/_suite_shard.py; this module pins

- the partition: every module in exactly one shard, derived from the matrix;
- the workflow against itself: matrix size, the `/N` in SHARD and both limits;
- the sizing: the shards together hold the measured suite with 30 percent spare;
- truncation: a session-timeout, and a killed or never-started pytest, both red
  with INCOMPLETE and a count.

Reverses if: a hosted full run is measured under about 60 min in one job again.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests import _suite_shard as shard
from tests._git_bash import git_bash

_REPO = Path(__file__).resolve().parents[1]
_JOB = "full-suite-shard"

# MEASURED 2026-12-17. Run 50034256033 reached 96 percent 144 min into its test
# phase; in the three complete runs before it (49495200684, 49751886040,
# 50007447623) the time to 100 percent was 1.25 .. 1.26 times the time to 96.
# 144 x 1.25 = 180. Re-measure (sum the shards' COMPLETE lines) before lowering.
_WHOLE_SUITE_MIN = 180
# One sha ran 106.1 and 126.0 min on two hosted runners.
_SLOW_RUNNER = 1.2
# Round-robin balances modules, not minutes. ASSUMED, not measured: hosted runs
# print no per-file time. Replace with slowest / mean from the first sharded run.
_UNEVEN = 1.25
_HEADROOM = 0.30


def _job(name: str = _JOB) -> dict:
    yaml = pytest.importorskip("yaml", reason="PyYAML absent - CI pins it in requirements-ci.txt")
    return yaml.safe_load((_REPO / ".github/workflows/ci.yml").read_text(encoding="utf-8"))["jobs"][name]


def _matrix() -> list[int]:
    return _job()["strategy"]["matrix"]["shard"]


def _step(needle: str) -> dict:
    found = [s for s in _job()["steps"] if needle in str(s.get("run", ""))]
    assert len(found) == 1, f"{len(found)} {_JOB} steps hold {needle!r}"
    return found[0]


def _session_limit_s() -> int:
    return int(re.search(r"--session-timeout=(\d+)", _step("--rc-shard=")["run"])[1])


# ---- the partition -----------------------------------------------------------

def test_every_module_is_in_exactly_one_shard():
    modules = shard.suite_modules()
    assert len(modules) > 4000, "the module list collapsed, so the partition proves nothing"
    owner = shard.assign(modules, len(_matrix()))
    assert sorted(owner) == modules
    assert set(owner.values()) == set(_matrix())
    sizes = [list(owner.values()).count(i) for i in _matrix()]
    assert max(sizes) - min(sizes) <= 1


def test_the_module_list_is_what_the_impact_selector_calls_a_test_module():
    """Two readings of "a module of the dual suite" must not drift apart."""
    from tools.ci_impact_selector import TEST_TREES, is_test_module

    assert shard.TEST_TREES == TEST_TREES
    tracked = subprocess.run(["git", "ls-files", "-z", *TEST_TREES], cwd=_REPO, capture_output=True,
                             check=True, timeout=120).stdout.decode("utf-8").split("\0")
    assert shard.suite_modules() == sorted(p for p in tracked if is_test_module(p))


def test_the_heavy_stop_gate_family_is_spread_over_every_shard():
    """11.6k of its tests landed in one day; one shard must not hold them."""
    owner = shard.assign(shard.suite_modules(), len(_matrix()))
    family = [i for m, i in owner.items() if "/test_stop_claim_gate_" in m]
    assert len(family) > 100
    assert max(map(family.count, _matrix())) < 1.5 * len(family) / len(_matrix())


@pytest.mark.parametrize("bad", ["", "3", "0/6", "7/6", "1/0", "a/b", "1/6/2", "-1/6"])
def test_a_malformed_shard_is_refused(bad):
    with pytest.raises(ValueError, match="--rc-shard"):
        shard.parse_shard(bad)


# ---- the workflow ------------------------------------------------------------

def test_the_matrix_and_the_shard_total_agree():
    matrix = _matrix()
    assert matrix == list(range(1, len(matrix) + 1))
    assert _job()["env"]["SHARD"] == "${{ matrix.shard }}/" + str(len(matrix))
    assert '--rc-shard="$SHARD"' in _step("--rc-shard=")["run"]


def test_a_red_shard_does_not_cancel_the_others():
    assert _job()["strategy"]["fail-fast"] is False


def test_the_shards_hold_the_whole_suite_with_headroom():
    per_shard = _WHOLE_SUITE_MIN / len(_matrix()) * _SLOW_RUNNER * _UNEVEN
    limit = _session_limit_s() / 60
    assert per_shard <= limit * (1 - _HEADROOM), (
        f"a slow shard needs about {per_shard:.0f} min of a {limit:.0f} min limit - add a shard")


def test_the_report_step_grades_the_run_it_follows():
    """It must run after a red or killed suite step, read the same file and know
    the same limit, or the truncation verdict is decoration."""
    suite, report = _step("--rc-shard="), _step("_suite_shard.py report")
    steps = _job()["steps"]
    assert steps.index(report) == steps.index(suite) + 1
    assert report["if"] == "${{ !cancelled() }}"
    written = re.search(r'--rc-suite-report="([^"]+)"', suite["run"])[1]
    assert f'--file "{written}"' in report["run"]
    assert '--shard "$SHARD"' in report["run"]
    assert f"--limit-s {_session_limit_s()}" in report["run"]
    for step in (suite, report):
        assert "continue-on-error" not in step


@pytest.mark.parametrize("job", ["check", "nightly-full-suite"])
@pytest.mark.parametrize("result", ["success", "failure", "cancelled", "skipped", ""])
def test_the_verdict_steps_pass_on_success_only(job, result):
    (step,) = [s for s in _job(job)["steps"] if "SHARDS_RESULT" in (s.get("env") or {})]
    assert step["env"]["SHARDS_RESULT"] == "${{ needs.full-suite-shard.result }}"
    needs = _job(job)["needs"]
    assert _JOB in ([needs] if isinstance(needs, str) else needs)
    bash = git_bash()
    assert bash, "no bash to run the workflow step with"
    done = subprocess.run([bash, "-e", "-c", step["run"]], env={**os.environ, "SHARDS_RESULT": result},
                          capture_output=True, text=True, timeout=60, check=False)
    assert (done.returncode == 0) is (result == "success"), done
    assert ("INCOMPLETE" in done.stdout) is (result != "success")


def test_the_queue_driver_waits_out_a_full_run():
    """`check` starts after the shards, so its own ceiling is not the wait. On a
    full run its slice step is skipped and the rest of it is what is left."""
    from ops.loop import queue_loop

    check = _job("check")
    (slice_min,) = [s["timeout-minutes"] for s in check["steps"] if "@$RUNNER_TEMP" in str(s.get("run"))]
    worst = _job("plan")["timeout-minutes"] + _job()["timeout-minutes"] + check["timeout-minutes"] - slice_min
    assert worst * 60 <= queue_loop.DEFAULT_CI_WAIT_S


# ---- the plugin, run for real ------------------------------------------------

_CONFTEST = f"""
import sys
sys.path.insert(0, {str(_REPO)!r})
pytest_plugins = ["tests._suite_shard"]
"""


def _project(root: Path, files: dict[str, str]) -> Path:
    (root / "conftest.py").write_text(_CONFTEST, encoding="utf-8")
    (root / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    for name, body in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    for args in (["init", "-q"], ["add", "-A"]):
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, timeout=60)
    return root


def _run(root: Path, *args: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("PYTEST_", "GIT_")) and k != "PYTHONPATH"}
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *args],
                          cwd=root, env=env, capture_output=True, text=True, timeout=180, check=False)


def _report(root: Path) -> dict:
    return json.loads((root / "r.json").read_text(encoding="ascii"))


def _needs_xdist(workers: tuple) -> None:
    """A `-n` run needs pytest-xdist. docs-guards installs a deliberately small
    set without it (requirements-docs-guards.in), so there pytest answers `-n`
    with a usage error and no output (run 50254756809, 2026-12-18: both
    workers1 params red). The serial params still run there and the xdist ones
    run in ci.yml, whose requirements-ci.txt pins pytest-xdist. Called inside
    the test: a module-level importorskip would skip every test in the file."""
    if workers:
        pytest.importorskip("xdist", reason="pytest-xdist absent - ci.yml installs it, docs-guards does not")


@pytest.mark.parametrize("workers", [(), ("-n", "2", "--dist", "loadfile")])
def test_real_shards_union_to_the_full_collection(tmp_path, workers):
    _needs_xdist(workers)
    root = _project(tmp_path, {f"tests/test_m{i}.py": f"def test_a(): pass\ndef test_b{i}(): pass\n"
                               for i in range(5)})
    # Untracked: no shard owns it, so every shard must run it.
    (root / "tests" / "test_new.py").write_text("def test_n(): pass\n", encoding="utf-8")
    seen = []
    for i in (1, 2):
        done = _run(root, "tests", f"--rc-shard={i}/2", "--rc-suite-report=r.json", "-rA", *workers)
        assert done.returncode == 0, done.stdout + done.stderr
        ids = re.findall(r"^PASSED (\S+)", done.stdout, re.M)
        doc = _report(root)
        assert (doc["collected"], doc["ran"], doc["never_ran"]) == (len(ids), len(ids), 0)
        assert doc["finished"] and shard.is_complete(doc)
        seen += ids
    owned = [n for n in seen if "test_new" not in n]
    assert len(owned) == len(set(owned)) == 10
    assert seen.count("tests/test_new.py::test_n") == 2


@pytest.mark.parametrize("workers", [(), ("-n", "2", "--dist", "loadfile", "--max-worker-restart=0")])
def test_a_session_timeout_is_red_and_counts_what_never_ran(tmp_path, workers):
    _needs_xdist(workers)
    body = "import time, pytest\n@pytest.mark.parametrize('i', range(40))\ndef test_s(i): time.sleep(0.3)\n"
    root = _project(tmp_path, {"tests/test_a.py": body, "tests/test_b.py": body})
    done = _run(root, "tests", "--rc-suite-report=r.json", "--session-timeout=2", *workers)
    assert done.returncode != 0, done.stdout
    assert "failed" not in done.stdout.splitlines()[-1], "every test that ran passed"
    doc = _report(root)
    assert doc["collected"] == 80 and 0 < doc["ran"] < 80
    assert doc["never_ran"] == 80 - doc["ran"] == sum(doc["never_ran_files"].values())
    code, lines = shard.verdict_lines(doc, "2/6", 2)
    assert code == 1
    assert lines[0].startswith("::error ") and shard.INCOMPLETE in lines[0]
    assert f"{doc['never_ran']} of 80 collected tests never ran" in lines[0]


def test_a_run_cut_short_without_an_error_cannot_exit_zero(tmp_path):
    root = _project(tmp_path, {
        "tests/conftest.py": "def pytest_runtestloop(session): return True\n",
        "tests/test_a.py": "def test_a(): pass\n"})
    assert _run(root, "tests").returncode == 0, "control: pytest itself calls this run green"
    done = _run(root, "tests", "--rc-suite-report=r.json")
    assert done.returncode == 1 and _report(root)["never_ran"] == 1


def test_skips_xfails_and_errors_count_as_ran(tmp_path):
    root = _project(tmp_path, {"tests/test_a.py": (
        "import pytest\n@pytest.fixture\ndef boom(): raise RuntimeError('x')\n"
        "def test_err(boom): pass\n@pytest.mark.skip\ndef test_skip(): pass\n"
        "@pytest.mark.xfail\ndef test_x(): assert 0\ndef test_fail(): assert 0\n")})
    assert _run(root, "tests", "--rc-suite-report=r.json").returncode == 1
    doc = _report(root)
    assert (doc["collected"], doc["ran"]) == (4, 4) and shard.is_complete(doc)


def test_a_bad_shard_option_is_a_usage_error(tmp_path):
    root = _project(tmp_path, {"tests/test_a.py": "def test_a(): pass\n"})
    done = _run(root, "tests", "--rc-shard=3/2")
    assert done.returncode == pytest.ExitCode.USAGE_ERROR, done.stdout + done.stderr


# ---- the report CLI ----------------------------------------------------------

def _doc(**over) -> dict:
    return {"shard": "1/6", "collected": 100, "ran": 100, "never_ran": 0, "never_ran_files": {},
            "finished": True, "elapsed_s": 1800.0, **over}


def _grade(tmp_path, capsys, doc) -> tuple[int, str]:
    path = tmp_path / "r.json"
    if doc is not None:
        path.write_text(json.dumps(doc), encoding="ascii")
    code = shard.main(["report", "--file", str(path), "--shard", "1/6", "--limit-s", "5400"])
    return code, capsys.readouterr().out


def test_the_cli_passes_a_complete_shard_quietly(tmp_path, capsys):
    code, out = _grade(tmp_path, capsys, _doc())
    assert code == 0 and out.startswith("COMPLETE") and "::" not in out


def test_the_cli_warns_before_the_limit_is_reached(tmp_path, capsys):
    code, out = _grade(tmp_path, capsys, _doc(elapsed_s=0.71 * 5400))
    assert code == 0 and "::warning " in out and "add a shard" in out


@pytest.mark.parametrize("doc", [
    None,
    _doc(finished=False, ran=40, never_ran=60),
    _doc(finished=False),
    _doc(ran=99, never_ran=1, never_ran_files={"tests/test_a.py": 1}),
    _doc(collected=0, ran=0),
])
def test_the_cli_fails_anything_short_of_complete(tmp_path, capsys, doc):
    code, out = _grade(tmp_path, capsys, doc)
    assert code == 1 and out.startswith("::error ") and shard.INCOMPLETE in out
