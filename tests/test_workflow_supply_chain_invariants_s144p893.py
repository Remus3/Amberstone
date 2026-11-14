"""S144-P-893 - every GitHub Actions workflow keeps the supply-chain invariants its comments promise.

Measured 2026-11-14 over the five tracked ``.github/workflows/*.yml`` files (``git ls-files``, not a walk). The
properties below hold today but only the ``actions/cache`` pin of one ci.yml job was asserted anywhere
(test_ci_push_impact_slice_shape); a new workflow or a bumped step could drop any of them silently, and CI cannot
catch that because the workflow still runs. The comment in ci.yml ("Every ``uses:`` is pinned to a full commit SHA")
and the dependabot entry rely on the first one.

Pinned here, each at zero deviation:

- every ``uses:`` names ``owner/repo[/path]@<40 hex>`` with a trailing ``# vX.Y.Z`` tag comment (no tag, branch,
  local ``./`` or ``docker://`` reference);
- every workflow has a top-level ``permissions: {contents: read}`` and nothing else at that level;
- a job-level grant of ``write`` is named exactly (``_JOB_WRITES``): codeql ``analyze`` uploads SARIF, pages
  ``deploy`` publishes the artifact. A new write grant needs a reviewed row here;
- the triggers are only push, pull_request, schedule and workflow_dispatch (no ``pull_request_target``,
  ``workflow_run`` or comment-driven trigger, which run with a write token on untrusted input);
- a ``run:`` block never interpolates ``github.event`` / ``head_ref`` / ``inputs`` / ``secrets`` (script injection);
  the only expressions allowed there are ``steps.<id>.outputs.*``, ``matrix.*`` and ``env.*``;
- every ``pip install`` in a workflow carries ``--require-hashes``.

Known blind spots, measured the same day: a reusable workflow (``uses: ./.github/workflows/x.yml``) is refused
outright rather than followed (none exist); an expression assembled by ``format()`` is not decomposed. ``persist-
credentials: false`` is NOT pinned: no checkout sets it today (a filing, not a guard, because changing it is a CI
change a lane cannot read back). ``test_scanners_are_live`` proves the scan floors and that each scanner reports a
bad probe, since an empty scan would pass for any reason.
"""
from __future__ import annotations

import re
import subprocess

import pytest
import yaml

from tests._repo_walk import REPO_ROOT

# (workflow file name, job id) -> the exact set of permission scopes granted ``write`` at job level.
_JOB_WRITES = {
    ("codeql.yml", "analyze"): {"security-events"},
    ("pages.yml", "deploy"): {"pages", "id-token"},
}
_ALLOWED_TRIGGERS = {"push", "pull_request", "schedule", "workflow_dispatch"}
_USES_RE = re.compile(r"^\s*(?:-\s*)?uses:\s*(?P<ref>\S+)(?P<tail>.*)$")
_PINNED_REF = re.compile(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}")
_TAG_COMMENT = re.compile(r"\s*#\s*v\d+\.\d+\.\d+\s*$")
_EXPR = re.compile(r"\$\{\{(.*?)\}\}", re.DOTALL)
_SAFE_EXPR = re.compile(r"\s*(steps\.[\w-]+\.outputs\.[\w-]+|matrix\.[\w-]+|env\.[\w-]+)\s*")


def _workflow_paths() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", ".github/workflows"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
    ).stdout
    return [p for p in out.splitlines() if p.endswith((".yml", ".yaml"))]


def _load(path: str) -> dict:
    return yaml.safe_load((REPO_ROOT / path).read_text(encoding="utf-8"))


def scan_uses(text: str) -> list[str]:
    """Return one message per ``uses:`` line that is not a SHA pin with a vX.Y.Z tag comment."""
    bad = []
    for n, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("#"):
            continue
        m = _USES_RE.match(line)
        if not m:
            continue
        if not _PINNED_REF.fullmatch(m.group("ref")) or not _TAG_COMMENT.fullmatch(m.group("tail")):
            bad.append(f"line {n}: {line.strip()}")
    return bad


def scan_run_block(run: str) -> list[str]:
    """Return the expressions in a ``run:`` body that are not a steps output, matrix or env value."""
    return [e.strip() for e in _EXPR.findall(run) if not _SAFE_EXPR.fullmatch(e)]


def scan_pip(run: str) -> list[str]:
    """Return each ``pip install`` command line that lacks ``--require-hashes``."""
    out = []
    joined = run.replace("\\\n", " ")
    for line in joined.splitlines():
        if line.lstrip().startswith("#"):
            continue
        if re.search(r"\bpip\d?\s+install\b", line) and "--require-hashes" not in line:
            out.append(line.strip())
    return out


def _runs(doc: dict):
    for job_id, job in doc["jobs"].items():
        for step in job.get("steps", []):
            if "run" in step:
                yield job_id, step["run"]


def test_every_uses_is_sha_pinned_with_tag_comment():
    problems = []
    for path in _workflow_paths():
        text = (REPO_ROOT / path).read_text(encoding="utf-8")
        problems += [f"{path} {p}" for p in scan_uses(text)]
    assert not problems, "unpinned or untagged uses: reference (pin to a full SHA, add '# vX.Y.Z'):\n" + "\n".join(problems)


def test_top_level_permissions_are_contents_read_only():
    for path in _workflow_paths():
        assert _load(path).get("permissions") == {"contents": "read"}, path


def test_job_level_write_grants_are_exactly_the_named_ones():
    found = {}
    for path in _workflow_paths():
        name = path.rsplit("/", 1)[-1]
        for job_id, job in _load(path)["jobs"].items():
            writes = {k for k, v in (job.get("permissions") or {}).items() if v == "write"}
            if writes:
                found[(name, job_id)] = writes
    assert found == _JOB_WRITES, f"job-level write grants changed: {found}"


def test_triggers_are_only_the_unprivileged_set():
    for path in _workflow_paths():
        doc = _load(path)
        on = doc.get(True, doc.get("on"))  # YAML 1.1 reads the key ``on`` as boolean True
        events = set(on) if isinstance(on, dict) else ({on} if isinstance(on, str) else set(on))
        assert events and events <= _ALLOWED_TRIGGERS, f"{path}: {sorted(events - _ALLOWED_TRIGGERS)}"


def test_run_blocks_interpolate_only_trusted_expressions():
    problems = []
    for path in _workflow_paths():
        for job_id, run in _runs(_load(path)):
            problems += [f"{path} {job_id}: {e}" for e in scan_run_block(run)]
    assert not problems, "untrusted expression inside a run: block (pass it through env: instead):\n" + "\n".join(problems)


def test_pip_installs_require_hashes():
    problems = []
    for path in _workflow_paths():
        for job_id, run in _runs(_load(path)):
            problems += [f"{path} {job_id}: {c}" for c in scan_pip(run)]
    assert not problems, "pip install without --require-hashes:\n" + "\n".join(problems)


def test_scanners_are_live():
    paths = _workflow_paths()
    assert len(paths) >= 5
    uses = sum(
        1
        for p in paths
        for line in (REPO_ROOT / p).read_text(encoding="utf-8").splitlines()
        if _USES_RE.match(line) and not line.lstrip().startswith("#")
    )
    assert uses >= 15
    assert sum(1 for p in paths for _ in _runs(_load(p))) >= 20
    assert sum(1 for p in paths for _, r in _runs(_load(p)) if "pip install" in r) >= 3
    sha = "0" * 40
    assert scan_uses(f"  - uses: a/b@{sha} # v1.2.3\n") == []
    for bad in (
        "  - uses: a/b@v4\n",
        f"  - uses: a/b@{sha}\n",
        f"  - uses: a/b@{sha} # main\n",
        f"  - uses: a/b@{sha[:39]} # v1.2.3\n",
        "  - uses: ./.github/workflows/x.yml\n",
        "  - uses: docker://alpine:3\n",
    ):
        assert scan_uses(bad), bad
    assert scan_uses("  # uses: a/b@v4\n") == []
    assert scan_run_block('echo "${{ steps.x.outputs.y }} ${{ matrix.py }} ${{ env.A }}"') == []
    for bad in ("github.event.pull_request.title", "github.head_ref", "inputs.x", "secrets.K", "steps.x.outputs"):
        assert scan_run_block("echo ${{ " + bad + " }}") == [bad], bad
    assert scan_pip("pip install --require-hashes -r a.txt") == []
    assert scan_pip("# `pip install --upgrade pip` is gone") == []
    assert scan_pip("pip install --upgrade pip") == ["pip install --upgrade pip"]
    assert scan_pip("python -m pip3 install x") == ["python -m pip3 install x"]
    assert scan_pip("pip install \\\n  --require-hashes -r a.txt") == []


@pytest.mark.parametrize("name", sorted({n for n, _ in _JOB_WRITES}))
def test_named_write_rows_are_tracked_workflows(name):
    assert f".github/workflows/{name}" in _workflow_paths()
