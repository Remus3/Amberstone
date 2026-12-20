"""S144-P-898 - mypy.ini and the CI mypy step are pinned against each other and against the Python floor.

No test read ``mypy.ini``'s settings before this one (``tests/test_config_file_script_cites_s144p290.py`` only knows
the NAME as a config file; the two ratchets that mention mypy count ``type: ignore`` comments). The CI step is
``mypy`` with no arguments, so ``mypy.ini`` is the ONLY statement of what is checked. Three silent failure modes:

- ``files`` names a directory that was renamed or removed: mypy then checks nothing and the step still reads green
  (it is ``continue-on-error`` by design, a gradual-typing signal, so a red would not be seen either);
- ``python_version`` drifts from the floor ``requirements.in`` is resolved for (``--python-version 3.11``), so the
  checker reasons about a Python the code is not written for;
- someone adds a path argument to the CI step (``mypy core tools``), after which ``mypy.ini`` stops being the
  authority and the ``files`` pin here would lie.

Measured 2026-11-14 (``mypy.ini`` gained the pydantic lines later, see RM-2196 below): ``mypy.ini`` has one
``[mypy]`` section, ``python_version = 3.11``, ``files = core/``,
``ignore_missing_imports``, ``follow_imports = skip`` and ``check_untyped_defs`` on, the two ``disallow_*`` keys
off; ``ci.yml`` has exactly one ``run: mypy`` line; ``requirements.in`` is compiled twice with
``--python-version 3.11`` (header and comment); ``mypy`` is in ``.github/ci/requirements-ci.in``; ``core/`` holds
252 tracked ``.py`` files (recursive).

Pinned: the section set, every ``files`` entry is a tracked directory holding Python, ``python_version`` equals
the floor in ``requirements.in``, the CI step is bare ``mypy`` and stays ``continue-on-error`` (a flip to a hard
gate is a decision, not a drive-by), mypy is a CI dependency, and the strictness keys keep their measured values
(tightening ``disallow_untyped_defs`` would turn 100s of core functions red at once; that row is the operator's).
``test_scanners_are_live`` runs each reader on bad probes and the scan floors, since an empty scan passes for any
reason.

RM-2197: a step with no status function in its ``if:`` gets GitHub's implicit ``success()``, so one red test step
SKIPPED the mypy step and the run's log held no mypy line (run 48697043634: "full dual suite" failure, mypy skipped;
run 50181252719, all green: 540 errors in 128 files). ``continue-on-error`` does not change that: it covers the step's
own failure, not an earlier one. Every ``continue-on-error`` step in every workflow must therefore still run after a
red step.

RM-2196: ``follow_imports = skip`` makes every import outside ``files`` ``Any``, so ``CoachChoice`` (a pydantic
dataclass) lost its fields and each correct call was reported: 137 of 525 errors (measured 2026-12-18, Windows). The
``mypy-pydantic.*`` section follows pydantic alone; ``plugins = pydantic.mypy`` WITHOUT that section changes nothing
(525 before and after), and with it adds what the plain stubs miss: a positional ``Field`` default and a frozen
model. Following every import instead is no better (390 against 388). ``test_mypy_reads_pydantic_types`` runs mypy on
a probe, so neither half can go dead quietly.
"""
from __future__ import annotations

import configparser
import re
import subprocess
import sys

import pytest

from tests._repo_walk import REPO_ROOT

_EXPECTED_KEYS = {
    "python_version": "3.11",
    "ignore_missing_imports": "True",
    "follow_imports": "skip",
    "check_untyped_defs": "True",
    "disallow_untyped_defs": "False",
    "disallow_incomplete_defs": "False",
    "files": "core/",
    "plugins": "pydantic.mypy",
}
_EXPECTED_SECTIONS = {"mypy": _EXPECTED_KEYS, "mypy-pydantic.*": {"follow_imports": "silent"}}
# A line marked BAD must be reported and no other line may be.
_PYDANTIC_PROBE = """\
from pydantic import BaseModel, ConfigDict, Field

from core.coach_choices import CoachChoice


class Model(BaseModel):
    model_config = ConfigDict(frozen=True)
    a: int
    b: str = Field("x", max_length=3)


choice = CoachChoice(key="A", label="x", trigger="t")
CoachChoice(key="A", lable="x")  # BAD
CoachChoice(key="A", label=["x"])  # BAD
choice.key = "B"  # BAD
model = Model(a=1)
Model(b="x")  # BAD
model.a = 2  # BAD
"""
_FLOOR = re.compile(r"--python-version\s+(\d+\.\d+)")
_CI_MYPY_STEP = re.compile(r"^(?P<indent>\s*)- name: [^\n]*\n(?P<body>(?:(?P=indent)  [^\n]*\n)+)", re.MULTILINE)
_RUN_MYPY = re.compile(r"^\s*run:\s*(mypy\b.*)$", re.MULTILINE)
_RUNS_AFTER_RED = re.compile(r"!\s*cancelled\(\)|\balways\(\)")


def _tracked() -> list[str]:
    out = subprocess.run(["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, text=True, check=True).stdout
    return out.splitlines()


def parse_mypy_ini(text: str) -> dict[str, dict[str, str]]:
    """Return the mypy.ini sections as ``{section: {key: value}}``."""
    parser = configparser.ConfigParser()
    parser.read_string(text)
    return {name: dict(parser[name]) for name in parser.sections()}


def files_entries(value: str) -> list[str]:
    """Split a mypy ``files`` value (comma or newline separated) into its path entries."""
    return [part.strip() for part in re.split(r"[,\n]", value) if part.strip()]


def python_floors(text: str) -> set[str]:
    """Return every ``--python-version X.Y`` named in a requirements header."""
    return set(_FLOOR.findall(text))


def ci_mypy_commands(text: str) -> list[str]:
    """Return the full ``run:`` command of every CI line that starts with ``mypy``."""
    return [m.group(1).strip() for m in _RUN_MYPY.finditer(text)]


def ci_mypy_step_blocks(text: str) -> list[str]:
    """Return the body of every workflow step whose ``run:`` is a mypy command."""
    return [m.group("body") for m in _CI_MYPY_STEP.finditer(text) if _RUN_MYPY.search(m.group("body"))]


def runs_after_a_red_step(condition: object) -> bool:
    """Return True when a step's ``if:`` lets it run after an earlier step of its job failed."""
    text = str(condition or "").strip()
    if text.startswith("${{") and text.endswith("}}"):
        text = text[3:-2]
    # An `||` can make a status function optional, so every side must carry one.
    return all(_RUNS_AFTER_RED.search(side) for side in text.split("||"))


def report_only_steps(text: str) -> list[tuple[str, str, object]]:
    """Return ``(job, step name, if)`` of every ``continue-on-error`` step of a workflow."""
    yaml = pytest.importorskip("yaml", reason="PyYAML absent - CI pins it in requirements-ci.txt")
    return [
        (job_name, str(step.get("name") or step.get("uses")), step.get("if"))
        for job_name, job in yaml.safe_load(text)["jobs"].items()
        for step in job.get("steps") or []
        if step.get("continue-on-error")
    ]


def _ini() -> dict[str, dict[str, str]]:
    return parse_mypy_ini((REPO_ROOT / "mypy.ini").read_text(encoding="utf-8"))


def test_mypy_ini_has_the_measured_sections_and_keys():
    ini = _ini()
    assert ini == _EXPECTED_SECTIONS, (
        "mypy.ini changed; if deliberate, update _EXPECTED_SECTIONS in the same commit and say why "
        f"(measured now: {ini})"
    )


def test_mypy_reads_pydantic_types(tmp_path):
    pytest.importorskip("mypy", reason="mypy absent - CI pins it in requirements-ci.txt")
    pytest.importorskip("pydantic")
    probe = tmp_path / "pydantic_probe.py"
    probe.write_text(_PYDANTIC_PROBE, encoding="utf-8", newline="\n")
    run = subprocess.run(
        [sys.executable, "-m", "mypy", "--config-file", "mypy.ini", "--cache-dir", str(tmp_path / "cache"),
         "core/coach_choices.py", str(probe)],
        cwd=REPO_ROOT, capture_output=True, text=True, check=False, timeout=240,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    # rc 2 is a crash or a bad config (a plugin that cannot be imported); 1 is "errors reported".
    assert run.returncode == 1, run.stdout + run.stderr
    reported = {int(n) for n in re.findall(r"pydantic_probe\.py:(\d+): error", run.stdout)}
    expected = {n for n, line in enumerate(_PYDANTIC_PROBE.splitlines(), 1) if line.endswith("# BAD")}
    assert reported == expected, run.stdout


def test_every_files_entry_is_a_tracked_directory_holding_python():
    paths = _tracked()
    entries = files_entries(_ini()["mypy"]["files"])
    assert entries, "mypy.ini names no files: mypy would check nothing"
    for entry in entries:
        prefix = entry.rstrip("/") + "/"
        held = [p for p in paths if p.startswith(prefix) and p.endswith(".py")]
        assert held, f"mypy.ini files entry {entry!r} holds no tracked .py file (renamed or removed?)"


def test_python_version_equals_the_requirements_floor():
    floors = python_floors((REPO_ROOT / "requirements.in").read_text(encoding="utf-8"))
    assert floors == {"3.11"}, f"requirements.in names floors {sorted(floors)}; expected exactly 3.11"
    assert _ini()["mypy"]["python_version"] in floors


def test_ci_mypy_step_is_bare_and_non_blocking():
    text = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert ci_mypy_commands(text) == ["mypy"], (
        "ci.yml must run exactly one bare `mypy` (mypy.ini is the only statement of what is checked); "
        f"found {ci_mypy_commands(text)}"
    )
    blocks = ci_mypy_step_blocks(text)
    assert len(blocks) == 1
    assert re.search(r"^\s*continue-on-error:\s*true\s*$", blocks[0], re.MULTILINE), (
        "the mypy step is a gradual-typing signal; making it a hard gate is a decision, not a drive-by"
    )


def test_the_mypy_step_still_reports_after_a_red_test_step():
    text = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    steps = [(name, cond) for job, name, cond in report_only_steps(text) if job == "check" and "mypy" in name]
    assert len(steps) == 1, steps
    assert runs_after_a_red_step(steps[0][1]), (
        f"the mypy step's `if:` is {steps[0][1]!r}: a red test step skips it and the run holds no mypy output"
    )


def test_every_report_only_step_runs_after_a_red_step():
    files = [p for p in _tracked() if re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", p)]
    assert len(files) >= 5, files
    found = [
        (path, *step) for path in files for step in report_only_steps((REPO_ROOT / path).read_text(encoding="utf-8"))
    ]
    assert found, "no continue-on-error step found: the scan is dead"
    lost = [step for step in found if not runs_after_a_red_step(step[3])]
    assert not lost, f"report-only steps that vanish when an earlier step fails: {lost}"


def test_mypy_is_a_ci_dependency():
    names = {
        line.split("#")[0].strip().split("==")[0].lower()
        for line in (REPO_ROOT / ".github" / "ci" / "requirements-ci.in").read_text(encoding="utf-8").splitlines()
    }
    assert "mypy" in names


def test_scanners_are_live():
    # scan floors: a non-empty real input
    assert len([p for p in _tracked() if p.startswith("core/") and p.endswith(".py")]) >= 150
    # parse_mypy_ini / files_entries
    assert parse_mypy_ini("[mypy]\nfiles = core/\n[other]\nx = 1\n") == {"mypy": {"files": "core/"}, "other": {"x": "1"}}
    assert files_entries("core/, tools/\n  app/") == ["core/", "tools/", "app/"]
    assert files_entries("  \n ") == []
    # python_floors
    assert python_floors("a --python-version 3.11 b\n--python-version  3.12") == {"3.11", "3.12"}
    assert python_floors("no floor here") == set()
    # CI step readers: a path argument is visible, a non-mypy step is not
    good = "    steps:\n      - name: mypy gradual typing\n        continue-on-error: true\n        run: mypy\n"
    bad = "    steps:\n      - name: mypy\n        run: mypy core tools\n"
    other = "    steps:\n      - name: tests\n        run: pytest -q\n"
    assert ci_mypy_commands(good) == ["mypy"]
    assert ci_mypy_commands(bad) == ["mypy core tools"]
    assert ci_mypy_commands(other) == []
    assert len(ci_mypy_step_blocks(good)) == 1
    assert "continue-on-error: true" in ci_mypy_step_blocks(good)[0]
    assert "continue-on-error" not in ci_mypy_step_blocks(bad)[0]
    assert ci_mypy_step_blocks(other) == []
    # step conditions: no `if:` means success(), and a status function on one side of `||` only is not enough
    assert runs_after_a_red_step("${{ !cancelled() }}")
    assert runs_after_a_red_step("always() && github.event_name == 'push'")
    assert not runs_after_a_red_step(None)
    assert not runs_after_a_red_step("github.event_name == 'push'")
    assert not runs_after_a_red_step("${{ cancelled() }}")
    assert not runs_after_a_red_step("!cancelled() && x == 'a' || y == 'b'")
    assert report_only_steps("jobs:\n  check:\n" + good) == [("check", "mypy gradual typing", None)]
    assert report_only_steps("jobs:\n  check:\n" + other) == []
