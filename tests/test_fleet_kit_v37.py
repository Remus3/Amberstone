"""FLEET-KIT v37 (MAIN 2026-12-07 2300 FIX to all ten, cumulative v34 + v35 + v36 + v37).

RC was at v36 (`dab64212a4`). v37 changes four kit files (fleet_gitlock.py,
fleet_claims.py, fleet_suite_gate.py, fleet_headless.py at KIT_VERSION 37) plus
MANIFEST.json; FLEET-COMMON.md is unchanged (no re-embed).
- fleet_gitlock `run` commits against a snapshot of the worktree index (the
  staged-sweep race of RC FIX 2026-12-07 closed), `git cherry-pick` is lock-only
  and claims the entries it changed, `filter-repo` / `filter-branch` / `rebase` /
  `replace` are refused with a pointer to fleet_rewrite.py, and `--owner` must be
  shaped <session>.<agent> (exit 3 otherwise).
- fleet_claims LOCK_ONLY_VERBS gains cherry-pick.
- fleet_suite_gate.py is ruff-clean; fleet_headless.py is not fully (RUF021).
RC ruling (MAIN docs/rulings/2026-12-07-rc-s180-filter-repo.md, CONFIRM WITH
CONDITIONS): the s180 rewrite stands as a one-time exception; every future
rewrite, unpushed ranges included, only on MAIN's ORDER via fleet_rewrite.py.
CLAUDE.md carries the RC "KIT v37" line naming this guard; long form in
docs/FLEET_KIT_ADOPTION.md.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT / "ops" / "fleet_kit"
V37_MANIFEST_SHA256 = "5ab033e6c7c668b9d89b1c2b8861d6aaa31d6631b82c389875dcf3313e9bd013"
V37_COMMON_BLOCK_SHA256 = "2d68f193cdb12a41418b09eba8080768807308a03aac4b1725ca8cfa4bdc3ca4"
# Section 1 of the FIX: the files v37 changed since v36.
V37_CHANGED = {
    "fleet_gitlock.py": "11f969ab866e93bf3dbbebca25e0c64040327301760b26a966d20af230adc805",
    "fleet_claims.py": "f892ca6d606b91bf9832cbd0bb916848f69302c58b8d8893f97062bd6d579526",
    "fleet_suite_gate.py": "84d1a433999f89591f90f86e69750ee5f97b182ec7ee7023a28d5de35db95e4f",
    "fleet_headless.py": "7703878346b4f962db058b30dd90448ab13cfe92c2bb58d7ea3cbfac6e93e265",
}
BEGIN, END = "<!-- FLEET-COMMON BEGIN -->\n", "<!-- FLEET-COMMON END -->"


def _load(name):
    if str(KIT) not in sys.path:
        sys.path.insert(0, str(KIT))  # fleet_gitlock imports fleet_claims
    spec = importlib.util.spec_from_file_location(f"rc_v37_probe_{name}", KIT / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_vendored_kit_still_carries_the_v37_files_at_v39_bytes_and_conforms():
    raw = (KIT / "MANIFEST.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == V37_MANIFEST_SHA256
    man = json.loads(raw.decode("ascii"))
    assert man["version"] == 39 and len(man["files"]) == 25
    assert man["common_block_sha256"] == V37_COMMON_BLOCK_SHA256
    for name, want in V37_CHANGED.items():
        assert man["files"][name] == want, name
    checked = 0
    for name, want in man["files"].items():
        assert hashlib.sha256((KIT / name).read_bytes()).hexdigest() == want, name
        checked += 1
    assert checked == 25
    fh = _load("fleet_headless")
    assert (fh.KIT_VERSION, fh.KIT_PATCH) == (39, 0)
    assert fh.conformance(ROOT) == []


def test_the_common_block_is_unchanged_from_v36():
    text = (ROOT / "CLAUDE.md").read_bytes().decode("ascii")
    block = text[text.index(BEGIN) + len(BEGIN):text.index(END)]
    assert block.encode("ascii") == (KIT / "FLEET-COMMON.md").read_bytes()
    assert hashlib.sha256(block.encode("ascii")).hexdigest() == V37_COMMON_BLOCK_SHA256


def test_claude_md_and_the_adoption_doc_name_this_guard():
    claude = (ROOT / "CLAUDE.md").read_text(encoding="ascii")
    rules = claude[claude.index(END):]
    line = next(ln for ln in rules.splitlines() if ln.startswith("**KIT v37 (MAIN 2026-12-07 2300"))
    assert "tests/test_fleet_kit_v37.py" in line
    assert "one-time exception" in line and "MAIN ORDER" in line
    doc = (ROOT / "docs" / "FLEET_KIT_ADOPTION.md").read_text(encoding="ascii")
    assert "## KIT v37 (MAIN 2026-12-07 2300" in doc


# ----------------------------------------------------------------- gitlock verbs


def test_v37_cherry_pick_runs_lock_only_and_rebase_is_refused_as_a_rewrite():
    gl = _load("fleet_gitlock")
    owner, _timeout, _cmd, (verb, _args, _cdir) = gl.parse(
        ["--owner", "s.a", "--", "git", "cherry-pick", "abc123"])
    assert (owner, verb) == ("s.a", "cherry-pick")
    assert "cherry-pick" in gl.LOCK_ONLY_VERBS and "cherry-pick" not in gl.VERBS
    for verb in ("rebase", "filter-repo", "filter-branch", "replace"):
        assert verb in gl.REWRITE_VERBS
        with pytest.raises(gl.LockRefused, match="rewrites history") as exc:
            gl.parse(["--owner", "s.a", "--", "git", verb, "main"])
        assert "fleet_rewrite.py" in str(exc.value)
    with pytest.raises(gl.LockRefused, match="git commit or git push"):
        gl.parse(["--owner", "s.a", "--", "git", "status"])


def test_v37_claims_lock_only_verbs_name_cherry_pick():
    claims = _load("fleet_claims")
    assert claims.LOCK_ONLY_VERBS == ("merge", "reset", "revert", "cherry-pick")


@pytest.mark.parametrize("owner", ["s.a", "sess-1.agent_2", "abc.main"])
def test_v37_owner_ids_shaped_session_dot_agent_are_accepted(owner):
    gl = _load("fleet_gitlock")
    assert gl.check_owner(owner, env={}) is None
    assert gl.check_owner(None, env={}) is None


@pytest.mark.parametrize("owner", ["owner1", "a.b.c", ".a", "a.", "a b.c", "x/y.z", ""])
def test_v37_a_malformed_owner_is_refused(owner):
    gl = _load("fleet_gitlock")
    with pytest.raises(gl.LockRefused, match="not an owner id"):
        gl.check_owner(owner, env={})


def test_v37_an_owner_naming_another_session_warns_but_is_not_refused():
    gl = _load("fleet_gitlock")
    assert gl.check_owner("other.a", env={gl.ENV_SESSION: "mine"}) == "foreign-session"
    assert gl.check_owner("mine.a", env={gl.ENV_SESSION: "mine"}) is None


def test_v37_gitlock_commits_against_an_index_snapshot():
    gl = _load("fleet_gitlock")
    assert gl.SNAP_PREFIX == "index.gitlock-snapshot-"
    src = (KIT / "fleet_gitlock.py").read_text(encoding="ascii")
    assert "GIT_INDEX_FILE" in src and "unowned-staged" in src and "commit-extra-paths" in src


# ------------------------------------------------------------------------- ruff


# Not a rule ratchet (no --select): the DEFAULT ruff rule set, config-free. Spelled as a
# constant so tests/test_ratchet_rules_union_s144q238.py does not read this file as one.
_NO_CONFIG = "--isolated"


def _ruff(*files):
    out = subprocess.run(
        [sys.executable, "-m", "ruff", "check", _NO_CONFIG, "--no-cache",
         "--output-format", "json", *map(str, files)],
        capture_output=True, text=True, encoding="utf-8", timeout=120, cwd=str(ROOT),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
    assert out.returncode in (0, 1), out.stderr[-400:]
    return json.loads(out.stdout)


@pytest.mark.skipif(importlib.util.find_spec("ruff") is None,
                    reason="ruff is not installed here, so the kit was not linted")
def test_v37_the_gate_and_headless_files_are_ruff_clean_under_the_default_rules():
    findings = _ruff(KIT / "fleet_suite_gate.py", KIT / "fleet_headless.py")
    assert findings == [], [(f["filename"], f["code"]) for f in findings]
