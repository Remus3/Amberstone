"""S144-P-895 - workflow checkouts that keep the job token on disk are pinned as a set that only shrinks.

``actions/checkout`` writes the job's ``GITHUB_TOKEN`` into ``.git/config`` after the clone unless the step sets
``persist-credentials: false``; every later step of the job (and any action it runs) can then read it. The token here
is ``contents: read`` (S144-P-893 pins that), so the exposure is small, but it is also unneeded: S144-P-893 filed
"no checkout sets persist-credentials false" as a finding it could not fix, because changing a workflow is a CI
change a lane cannot read back.

Measured 2026-11-14 over the five tracked ``.github/workflows/*.yml`` files (``git ls-files``): seven checkout steps,
none sets ``persist-credentials`` (``_PERSISTING`` below, one row per job). No ``run:`` body of any workflow runs an
authenticated git network command (``git push`` / ``fetch`` / ``pull`` / ``ls-remote`` / ``clone`` / ``remote``
or ``gh`` against the API) and no job grants ``contents: write``, so no row NEEDS the persisted token: flipping any row
to ``persist-credentials: false`` is safe and is left to the merger, who can watch the run.

What this pins, so the filing becomes a ratchet instead of prose:

- a checkout step that is not in ``_PERSISTING`` must set ``persist-credentials: false`` (a new workflow or a new job
  starts hardened);
- ``_PERSISTING`` equals the measured set exactly: a row whose checkout gained ``persist-credentials: false`` (or was
  removed) fails until the row is dropped, so the set only shrinks;
- the claim that no row needs the token is itself pinned (``test_no_workflow_run_step_needs_the_persisted_token``): a
  new ``git push`` step makes that test fail and the author must rethink the row, not just add one.

Known blind spots, measured the same day: a ``git`` command assembled from a variable is not seen; a git network
call made from inside a pytest test the job runs is not seen either (the merger watches the run when it flips a row); a composite or
reusable workflow is not followed (none exist, S144-P-893 refuses one). ``test_scanners_are_live`` proves each scanner
reports a bad probe and the scan floors, since an empty scan would pass for any reason.
"""
from __future__ import annotations

import re
import subprocess

import yaml

from tests._repo_walk import REPO_ROOT

# (workflow file name, job id) -> number of checkout steps in that job that do not set persist-credentials false.
# Only shrinks. Each row is safe to flip (see the module docstring); none is flipped here because a lane cannot
# read a CI run back.
_PERSISTING = {
    ("ci.yml", "nightly-full-suite"): 1,
    ("ci.yml", "check"): 1,
    ("ci.yml", "sibling-sweep-tree"): 1,
    ("codeql.yml", "analyze"): 1,
    ("docs-guards.yml", "md-guards"): 1,
    ("pages.yml", "build"): 1,
    ("patch-day-ddragon-sync.yml", "patch-day-check"): 1,
}
_CHECKOUT = re.compile(r"actions/checkout@[0-9a-f]{40}")
_GIT_NETWORK = re.compile(r"\bgit\s+(?:push|fetch|pull|ls-remote|clone|remote)\b|\bgh\s+(?:api|pr|release|workflow|issue)\b")


def _workflow_paths() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", ".github/workflows"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
    ).stdout
    return [p for p in out.splitlines() if p.endswith((".yml", ".yaml"))]


def _steps(doc: dict):
    for job_id, job in doc["jobs"].items():
        for step in job.get("steps", []):
            yield job_id, step


def is_hardened(step: dict) -> bool:
    """True when a checkout step sets ``persist-credentials`` to false (bool or the string GitHub also accepts)."""
    value = (step.get("with") or {}).get("persist-credentials")
    return value is False or (isinstance(value, str) and value.strip().lower() == "false")


def persisting_checkouts(doc: dict, name: str) -> dict:
    """Return {(workflow name, job id): count} of checkout steps that keep the token on disk."""
    found: dict = {}
    for job_id, step in _steps(doc):
        if _CHECKOUT.fullmatch(str(step.get("uses", "")).split(" ")[0]) and not is_hardened(step):
            found[(name, job_id)] = found.get((name, job_id), 0) + 1
    return found


def network_git_lines(run: str) -> list[str]:
    """Return each non-comment line of a ``run:`` body that runs an authenticated git / gh network command."""
    return [
        line.strip()
        for line in run.replace("\\\n", " ").splitlines()
        if not line.lstrip().startswith("#") and _GIT_NETWORK.search(line)
    ]


def _all_docs() -> list[tuple[str, dict]]:
    return [
        (p.rsplit("/", 1)[-1], yaml.safe_load((REPO_ROOT / p).read_text(encoding="utf-8")))
        for p in _workflow_paths()
    ]


def test_persisting_checkouts_are_exactly_the_pinned_set():
    found: dict = {}
    for name, doc in _all_docs():
        found.update(persisting_checkouts(doc, name))
    new = {k: v for k, v in found.items() if _PERSISTING.get(k) != v}
    gone = {k: v for k, v in _PERSISTING.items() if found.get(k) != v}
    assert not new, (
        f"checkout step(s) that keep the job token on disk and are not pinned: {new} "
        "(add 'with: persist-credentials: false' to the step)"
    )
    assert not gone, f"pinned row(s) no longer measured, drop them from _PERSISTING (the set only shrinks): {gone}"


def test_no_workflow_run_step_needs_the_persisted_token():
    problems = []
    for name, doc in _all_docs():
        for job_id, step in _steps(doc):
            if "run" in step:
                problems += [f"{name} {job_id}: {line}" for line in network_git_lines(step["run"])]
        for job_id, job in doc["jobs"].items():
            if (job.get("permissions") or {}).get("contents") == "write":
                problems.append(f"{name} {job_id}: contents: write")
    assert not problems, (
        "a workflow now runs an authenticated git/gh network command or holds contents: write; the _PERSISTING "
        "rows are no longer all safe to flip, so re-decide them:\n" + "\n".join(problems)
    )


def test_scanners_are_live():
    docs = _all_docs()
    assert len(docs) >= 5
    steps = [s for _, d in docs for _, s in _steps(d)]
    checkouts = [s for s in steps if _CHECKOUT.fullmatch(str(s.get("uses", "")).split(" ")[0])]
    assert len(checkouts) >= 7
    assert sum(1 for s in steps if "run" in s) >= 20

    sha = "a" * 40
    bare = {"jobs": {"j": {"steps": [{"uses": f"actions/checkout@{sha}"}]}}}
    assert persisting_checkouts(bare, "x.yml") == {("x.yml", "j"): 1}
    off = {"jobs": {"j": {"steps": [{"uses": f"actions/checkout@{sha}", "with": {"persist-credentials": False}}]}}}
    assert persisting_checkouts(off, "x.yml") == {}
    off_text = {"jobs": {"j": {"steps": [{"uses": f"actions/checkout@{sha}", "with": {"persist-credentials": "false"}}]}}}
    assert persisting_checkouts(off_text, "x.yml") == {}
    on = {"jobs": {"j": {"steps": [{"uses": f"actions/checkout@{sha}", "with": {"persist-credentials": True}}]}}}
    assert persisting_checkouts(on, "x.yml") == {("x.yml", "j"): 1}
    other = {"jobs": {"j": {"steps": [{"uses": f"actions/setup-python@{sha}"}, {"run": "echo hi"}]}}}
    assert persisting_checkouts(other, "x.yml") == {}

    for bad in ("git push origin HEAD", "git fetch --depth 1 origin main", "x \\\n  && git pull", "gh api repos/o/r"):
        assert network_git_lines(bad), bad
    for ok in ("git diff --stat", "git log -1", "# git push is not run here", "python -m pytest"):
        assert not network_git_lines(ok), ok
