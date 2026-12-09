"""REL-8 (ADR-021 D8, s185 C46): static guard on .github/workflows/release-qa.yml.

The workflow cannot run until main is pushed, so these are the checks a
static read can make: it parses, it triggers ONLY on v* tags and manual
dispatch (never every push), it is least-privilege (contents: read, no job
grant, no secret), every action is pinned to a full SHA with a tag comment
and agrees with the SHA the other workflows pin for the same action, every
repo script it calls exists, budgets come only from tools/perf/budgets.json,
and the release-QA steps run in the order the D8 lifecycle needs.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

ROOT = Path(__file__).resolve().parents[1]
WF_DIR = ROOT / ".github" / "workflows"
WF = WF_DIR / "release-qa.yml"
RAW = WF.read_bytes()
TEXT = RAW.decode("ascii")
DOC = yaml.safe_load(TEXT)
# PyYAML reads the bare key `on` as the boolean True.
ON = DOC.get("on", DOC.get(True))
USES_RE = re.compile(r"^\s*(?:-\s*)?uses:\s*(?P<ref>\S+)(?P<tail>.*)$", re.M)
PINNED = re.compile(r"^(?P<action>[\w.-]+/[\w./-]+)@(?P<sha>[0-9a-f]{40})$")
TAG_COMMENT = re.compile(r"^\s*#\s*v\d+\.\d+\.\d+\s*$")


def _steps():
    return [s for job in DOC["jobs"].values() for s in job["steps"]]


def _runs():
    return "\n".join(str(s.get("run", "")) for s in _steps())


def test_ascii_lf_and_parses():
    assert b"\r" not in RAW, "LF only"
    assert all(b < 0x80 for b in RAW), "ASCII only"
    assert isinstance(DOC, dict) and DOC.get("jobs")


def test_triggers_are_v_tags_and_manual_dispatch_only():
    assert set(ON) == {"push", "workflow_dispatch"}
    assert ON["push"] == {"tags": ["v*"]}, "tags only: never branches, never every push"
    assert ON["workflow_dispatch"] in (None, {})


def test_least_privilege_permissions_and_no_secrets():
    assert DOC["permissions"] == {"contents": "read"}
    for name, job in DOC["jobs"].items():
        assert "permissions" not in job, f"job {name} widens permissions"
    assert "secrets." not in TEXT, "an unsigned QA build needs no secret"
    assert "pull_request_target" not in TEXT


def test_every_job_is_windows_latest_with_a_timeout():
    for name, job in DOC["jobs"].items():
        assert job["runs-on"] == "windows-latest", name
        assert isinstance(job.get("timeout-minutes"), int), name


def test_actions_are_pinned_and_agree_with_the_other_workflows():
    refs = list(USES_RE.finditer(TEXT))
    assert len(refs) >= 4, "checkout, setup-python, setup-node, upload-artifact"
    elsewhere = {}
    for wf in WF_DIR.glob("*.yml"):
        if wf.name == WF.name:
            continue
        for m in USES_RE.finditer(wf.read_text(encoding="utf-8")):
            p = PINNED.match(m.group("ref"))
            if p:
                elsewhere.setdefault(p.group("action"), set()).add(p.group("sha"))
    for m in refs:
        p = PINNED.match(m.group("ref"))
        assert p, f"not SHA-pinned: {m.group('ref')}"
        assert TAG_COMMENT.match(m.group("tail")), f"no # vX.Y.Z tag comment: {m.group(0)}"
        known = elsewhere.get(p.group("action"))
        if known:
            assert p.group("sha") in known, f"{p.group('action')} pinned differently from the other workflows"


def test_checkout_drops_the_token_and_skips_lfs():
    co = [s for s in _steps() if str(s.get("uses", "")).startswith("actions/checkout@")]
    assert len(co) == 1
    assert co[0]["with"]["persist-credentials"] is False
    assert co[0]["with"]["lfs"] is False


def test_every_referenced_repo_script_exists():
    paths = set(re.findall(r"(?<![\w/.-])((?:tools|rc-shell|ops|scripts)/[\w./-]+\.(?:json|py|js|ps1))\b", TEXT))
    assert {"tools/perf/release_qa.py", "tools/perf/process_inventory.py", "tools/perf/soak.py",
            "tools/perf/fake_game_loop.py", "tools/build_portable.py"} <= paths
    for rel in sorted(paths):
        assert (ROOT / rel).is_file(), f"the workflow calls a missing script: {rel}"


def test_pip_installs_are_hash_pinned_and_the_build_never_publishes():
    for line in _runs().splitlines():
        if "pip install" in line:
            assert "--require-hashes" in line, line
    assert "--publish never" in _runs()
    assert "--publish always" not in TEXT and "--publish onTag" not in TEXT


def test_budgets_come_only_from_the_budgets_file():
    # No budget number is restated in the workflow: the helpers read budgets.json.
    for key in ("cold_start_to_window_s_max", "quit_to_zero_processes_s_max", "installer_mb_max",
                "leak_private_mb_per_h_max", "leak_handles_per_h_max"):
        assert key not in TEXT
    assert "--budgets" not in TEXT, "the tracked budgets file is the default and the only one"


def test_the_d8_lifecycle_runs_in_order():
    runs = _runs()
    order = [
        "tools/build_portable.py",
        "npm run dist",
        "release_qa.py installer-size",
        "/D=",
        "release_qa.py check-install",
        "--qa-ready-file=",
        "release_qa.py wait-ready",
        "--require-ports 8888",
        "fake_game_loop.py",
        "soak.py",
        "release_qa.py quit",
        "--expect-empty",
        "Uninstall Amberstone.exe",
        "--expect absent",
        "/DELETEDATA",
    ]
    at = -1
    for needle in order:
        i = runs.find(needle, at + 1)
        assert i > at, f"{needle!r} missing or out of order"
        at = i
    soak_line = next(line for line in runs.splitlines() if "soak.py" in line)
    assert "--duration 1800" in soak_line, "the 30-minute CI smoke"
    assert "--warmup" not in soak_line, "the budgets' warm-up, never a shortened one"


def test_user_data_is_kept_by_a_silent_uninstall_and_deleted_by_deletedata():
    runs = _runs()
    first = runs.find("Uninstall Amberstone.exe")
    dele = runs.find("/DELETEDATA")
    kept = runs.find("--expect present", first)
    assert first < kept < dele, "after the plain /S uninstall the user data is asserted present"
    assert "--expect absent" in runs[dele:], "after /DELETEDATA it is asserted gone"


def test_artifacts_upload_always():
    up = [s for s in _steps() if str(s.get("uses", "")).startswith("actions/upload-artifact@")]
    assert len(up) == 1
    assert up[0].get("if") == "always()"
    assert "report.html" in str(up[0]["with"]["path"]) or "qa" in str(up[0]["with"]["path"])


def test_the_upgrade_job_wait_is_recorded():
    assert "UPGRADE" in TEXT and "first published release" in TEXT
