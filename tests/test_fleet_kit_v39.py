"""FLEET-KIT v39 (MAIN 2026-12-19 2046 ORDER to all ten, cumulative v34 to v39).

RC was at v38 (`d1c9f94a92`). v39 changes six kit .py files, the two token files and
MANIFEST.json; FLEET-COMMON.md is unchanged (no re-embed).
- fleet_claims: a `git config` that changes core.hooksPath is denied (RC hooks outage,
  2026-12-16). Reads and one-command overrides stay allowed. The hook reads the command
  line only, so `run_lane.ps1` keeps its own refusal (tests/test_run_lane_hooks_guard_s197.py).
- fleet_gitlock: the `unowned-staged` row gains `kind` and `sample`; still never refused.
- fleet_headless: public `verify_kit_commit`, fail closed.
- fleet_checklist: the `render` subcommand.
- fleet_suite_gate: an exclusive hold past its budget stops blocking other trees.
- fleet_identity: pre-push reads annotated tags.
- tokens: chart slots 11 (GT) and 12 (TOW).
CLAUDE.md carries the RC "KIT v39" line naming this guard; long form in
docs/FLEET_KIT_ADOPTION.md.
"""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT / "ops" / "fleet_kit"
V39_MANIFEST_SHA256 = "d373ba4e1ae2aa755dfef7629f7d436a90d71b5555cdd8105659dcbabd8cf49b"
V39_COMMON_BLOCK_SHA256 = "2d68f193cdb12a41418b09eba8080768807308a03aac4b1725ca8cfa4bdc3ca4"
# Section 1 of the ORDER: the files v39 changed since v38.
V39_CHANGED = {
    "fleet_checklist.py": "8e622f9adfe971c842f9f7f9799206c30b17fa36629003aa374dfd888f28e339",
    "fleet_claims.py": "d53bf724d075178cbeaa6056bf3b49f8ec68f5fa53317472a4b3efe64b2e79b9",
    "fleet_gitlock.py": "11f969ab866e93bf3dbbebca25e0c64040327301760b26a966d20af230adc805",
    "fleet_headless.py": "fb11d56be2328af08f415157317630e8a7366407a2f9e4e6842437d2829aa206",
    "fleet_identity.py": "af1508880f1c6453890c9ec86df489df196debca0db64f126164d8578ceb7ad3",
    "fleet_suite_gate.py": "84d1a433999f89591f90f86e69750ee5f97b182ec7ee7023a28d5de35db95e4f",
    "tokens.css": "fba5e5c71dbe41eb9627925b8cba5c1443b738177af6c776bba4c1862dbe890f",
    "tokens.json": "1ac2fe47166112385afa477f95538461dacb3d9acd4545205e13f3eee20e9e1f",
}
BEGIN, END = "<!-- FLEET-COMMON BEGIN -->\n", "<!-- FLEET-COMMON END -->"
OPERATOR = ("Op Erator", "op@example.invalid")
ZERO = "0" * 40


def _load(name):
    if str(KIT) not in sys.path:
        sys.path.insert(0, str(KIT))  # kit modules import each other by name
    spec = importlib.util.spec_from_file_location(f"rc_v39_probe_{name}", KIT / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _git(cwd, *args, ident=OPERATOR):
    name, mail = ident
    env = dict(os.environ, GIT_AUTHOR_NAME=name, GIT_AUTHOR_EMAIL=mail,
               GIT_COMMITTER_NAME=name, GIT_COMMITTER_EMAIL=mail)
    out = subprocess.run(
        ["git", "-c", "core.hooksPath=", "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false",
         "-c", "core.autocrlf=false", *args],
        cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=True)
    return out.stdout.strip()


def test_the_vendored_kit_still_carries_the_v39_files_at_v40_bytes_and_conforms():
    raw = (KIT / "MANIFEST.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == V39_MANIFEST_SHA256
    man = json.loads(raw.decode("ascii"))
    assert man["version"] == 40 and len(man["files"]) == 25
    assert man["common_block_sha256"] == V39_COMMON_BLOCK_SHA256
    for name, want in V39_CHANGED.items():
        assert man["files"][name] == want, name
    checked = 0
    for name, want in man["files"].items():
        assert hashlib.sha256((KIT / name).read_bytes()).hexdigest() == want, name
        checked += 1
    assert checked == 25
    fh = _load("fleet_headless")
    assert (fh.KIT_VERSION, fh.KIT_PATCH) == (40, 0)
    assert fh.conformance(ROOT) == []


def test_the_common_block_is_unchanged_from_v38():
    text = (ROOT / "CLAUDE.md").read_bytes().decode("ascii")
    block = text[text.index(BEGIN) + len(BEGIN):text.index(END)]
    assert block.encode("ascii") == (KIT / "FLEET-COMMON.md").read_bytes()
    assert hashlib.sha256(block.encode("ascii")).hexdigest() == V39_COMMON_BLOCK_SHA256


def test_claude_md_and_the_adoption_doc_name_this_guard():
    claude = (ROOT / "CLAUDE.md").read_text(encoding="ascii")
    rules = claude[claude.index(END):]
    line = next(ln for ln in rules.splitlines() if ln.startswith("**KIT v39 (MAIN 2026-12-19 2046"))
    for needle in ("core.hooksPath", "run_lane.ps1", "render", "3600 s", "tests/test_fleet_kit_v39.py"):
        assert needle in line, needle
    doc = (ROOT / "docs" / "FLEET_KIT_ADOPTION.md").read_text(encoding="ascii")
    assert "## KIT v39 (MAIN 2026-12-19 2046" in doc


# ------------------------------------------------------- git config hooksPath deny


def _hook(claims, root, command, tool="Bash"):
    payload = {"tool_name": tool, "session_id": "s", "agent_id": "a", "cwd": str(root),
               "tool_input": {"command": command}}
    out = claims.run_hook(json.dumps(payload),
                          env={"CLAUDE_PROJECT_DIR": str(root), claims.ENV_MODE: "deny"})
    return json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"] if out else ""


@pytest.mark.parametrize("command", [
    "git config core.hooksPath .githooks",
    "git config --unset core.hooksPath",
    "git config --unset-all core.hooksPath",
    'git -C "C:/a b/repo" config --local --unset core.hooksPath',
    "git config --replace-all CORE.HOOKSPATH x",
    "git config set core.hooksPath x",
    "git config unset core.hooksPath",
    "git config --remove-section core",
    "git config --edit",
    "cd sub && git config core.hooksPath /dev/null",
])
def test_v39_a_hooks_path_change_is_denied_and_logged(tmp_path, command):
    claims = _load("fleet_claims")
    for tool in ("Bash", "PowerShell"):
        assert _hook(claims, tmp_path, command, tool).startswith("GITCONFIG: "), tool
    rows = [json.loads(ln) for ln in
            (tmp_path / claims.LOG_REL).read_text(encoding="ascii").splitlines()]
    assert len(rows) == 2
    assert all("git" in row["command"] for row in rows)


@pytest.mark.parametrize("command", [
    "git config core.hooksPath",
    "git config --get core.hooksPath",
    "git config get core.hooksPath",
    "git config --list",
    "git config user.name x",
    "git -c core.hooksPath= log -1",
    'grep -n "git config core.hooksPath .githooks" README.md',
    "python scripts/install_hooks.py",
])
def test_v39_reads_one_command_overrides_and_the_installer_pass(tmp_path, command):
    # The installer is the documented fresh-clone step (CLAUDE.md Hard rules).
    assert _hook(_load("fleet_claims"), tmp_path, command) == ""


# ---------------------------------------------------------- gitlock unowned-staged


@pytest.mark.parametrize(("owner", "kind"), [
    ("01234567-89ab-cdef-0123-456789abcdef.a1", "agent"),
    ("01234567-89ab-cdef-0123-456789abcdef.main", "main"),
    ("lane-1.s144", "lane"),
    ("ci-watchdog.land", "lane"),  # tools/ci_watchdog.py _GITLOCK_OWNER
    (None, "lane"),
])
def test_v39_the_unowned_row_carries_the_owner_kind_and_a_sample(tmp_path, owner, kind):
    lock = _load("fleet_gitlock")
    paths = [tmp_path / "sub" / f"f{i}.txt" for i in range(7)]
    row = lock.unowned_row(tmp_path, owner, paths)
    assert (row["event"], row["owner"], row["kind"]) == ("unowned-staged", owner, kind)
    assert row["count"] == 7 and row["first"] == "sub/f0.txt"
    assert row["sample"] == [f"sub/f{i}.txt" for i in range(5)]


# --------------------------------------------------------------- verify_kit_commit


@pytest.fixture(scope="module")
def kit_repo(tmp_path_factory):
    """A stand-in MAIN checkout: one kit file, then a later change to it."""
    top = tmp_path_factory.mktemp("main-tree")
    _git(top, "init", "-q", "-b", "main")
    kit = top / "fleet-kit"
    kit.mkdir()
    shas = []
    for body in (b"one\n", b"two\n"):
        (kit / "a.py").write_bytes(body)
        _git(top, "add", "fleet-kit/a.py")
        _git(top, "commit", "-q", "-m", "kit")
        shas.append(_git(top, "rev-parse", "HEAD"))
    _git(top, "checkout", "-q", "-b", "side", shas[0])
    _git(top, "commit", "-q", "--allow-empty", "-m", "side")
    side = _git(top, "rev-parse", "HEAD")
    _git(top, "checkout", "-q", "main")
    return top, shas, side


def test_v39_verify_kit_commit_accepts_only_the_committed_bytes(kit_repo, tmp_path):
    verify = _load("fleet_headless").verify_kit_commit
    top, (first, head), _side = kit_repo
    one, two = (hashlib.sha256(b).hexdigest() for b in (b"one\n", b"two\n"))
    assert verify(top, head, {"a.py": two}) is True
    assert verify(top, first, {"a.py": one}) is True, "an ancestor of HEAD counts"
    assert verify(top, head, {"a.py": one}) is False
    local = tmp_path / "a.py"
    local.write_bytes(b"two\n")
    assert verify(top, head, [local]) is True
    local.write_bytes(b"two\r\n")
    assert verify(top, head, [local]) is False


def test_v39_verify_kit_commit_fails_closed(kit_repo, tmp_path):
    verify = _load("fleet_headless").verify_kit_commit
    top, (_first, head), side = kit_repo
    two = hashlib.sha256(b"two\n").hexdigest()
    one = hashlib.sha256(b"one\n").hexdigest()
    assert verify(top, side, {"a.py": one}) is False, "a commit outside HEAD's history"
    for commit, files in ((head, {}), (head, {"../a.py": two}), (head, {"b.py": two}),
                          ("HEAD", {"a.py": two}), ("", {"a.py": two}), ("f" * 40, {"a.py": two}),
                          (head, [tmp_path / "missing.py"])):
        assert verify(top, commit, files) is False, (commit, files)
    assert verify(tmp_path / "nowhere", head, {"a.py": two}) is False


# -------------------------------------------------------------- checklist render CLI


ROWS = [{"id": "A1", "task": "first task", "state": "pending"},
        {"id": "A2", "task": "second task", "state": "done"}]


def test_v39_render_prints_exactly_the_kit_block():
    kit = _load("fleet_checklist")
    for doc in (ROWS, {"task": "t", "checklist": ROWS}):
        rc, text = kit.render_cli(["--session", "7"], stdin=io.StringIO(json.dumps(doc)), now=0)
        assert rc == 0
        assert text == kit.render(7, kit.rows_from_json(json.dumps(ROWS)), now=0, cap=True)
    lines = text.splitlines()
    assert lines[0] == "Session 7 checklist"
    assert "A1: first task" in lines[1]
    assert lines[-1].endswith("/done")


@pytest.mark.parametrize(("args", "stdin"), [
    ([], "[]"), (["--session", "0"], "[]"), (["--session", "x"], "[]"),
    (["--session", "1", "--bogus"], "[]"), (["--session", "1"], "{not json"),
    (["--session", "1"], '"text"'), (["--session", "1"], "[1]"),
])
def test_v39_render_exits_2_on_a_usage_or_input_error(args, stdin):
    rc, text = _load("fleet_checklist").render_cli(args, stdin=io.StringIO(stdin))
    assert rc == 2 and text


# ------------------------------------------------------------ exclusive gate budget


def _holder(gate, d, start, tree="TOW"):
    rec = {"pid": 100, "pid_started": None, "start": start, "tree": tree, "cmd": "pytest",
           "exclusive": True}
    gate._slot(d, 0).write_text(json.dumps(rec), encoding="ascii", newline="\n")


def _take(gate, d, now, tree):
    return gate.acquire(d, 2, timeout=0, clock=lambda: now, sleep=lambda _s: None,
                        alive=lambda _pid: True, started=lambda _pid: None,
                        who={"tree": tree, "cmd": "pytest"})


@pytest.fixture
def gate(monkeypatch):
    mod = _load("fleet_suite_gate")
    monkeypatch.delenv(mod.ENV_EXCL_MAX, raising=False)
    return mod


def test_v39_an_exclusive_hold_blocks_other_trees_only_within_its_budget(gate, tmp_path):
    now = 1_000_000.0
    _holder(gate, tmp_path, now - 3599)
    with pytest.raises(gate.GateRefused):
        _take(gate, tmp_path, now, "RC")
    _holder(gate, tmp_path, now - 3601)
    assert _take(gate, tmp_path, now, "RC"), "past the budget another tree is admitted"


def test_v39_past_the_budget_the_same_tree_still_waits(gate, tmp_path):
    now = 1_000_000.0
    _holder(gate, tmp_path, now - 9000, tree="RC")
    with pytest.raises(gate.GateRefused):
        _take(gate, tmp_path, now, "RC")


def test_v39_the_budget_env_is_a_positive_number_or_the_default(gate):
    assert gate.EXCL_MAX_S == 3600.0
    assert gate.excl_max_s({gate.ENV_EXCL_MAX: "60"}) == 60.0
    for bad in ("", "0", "-5", "inf", "nan", "soon"):
        assert gate.excl_max_s({gate.ENV_EXCL_MAX: bad}) == 3600.0, bad
    assert gate.excl_overrun_s({"start": 0}, 9e9) is None, "a regular run has no budget"


def test_v39_status_marks_the_overrun(gate, tmp_path):
    now = 1_000_000.0
    for age, mark in ((10, " exclusive"), (4000, " exclusive-overrun")):
        _holder(gate, tmp_path, now - age)
        state = gate.gate_state(tmp_path, 2, alive=lambda _pid: True,
                                started=lambda _pid: None, clock=lambda: now)
        (line,) = [ln for ln in gate.status_lines(state) if "TOW" in ln]
        assert line.endswith(mark), line


# -------------------------------------------------------------- tag identity check


@pytest.fixture
def tagged(tmp_path):
    """A clone level with its remote, so only a pushed tag can refuse."""
    bare, clone = tmp_path / "remote.git", tmp_path / "clone"
    clone.mkdir()
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(bare))
    _git(clone, "init", "-q", "-b", "main")
    _git(clone, "commit", "-q", "--allow-empty", "-m", "base")
    _git(clone, "push", "-q", str(bare), "main")
    ident = _load("fleet_identity")
    idents = ident.operator_idents(clone, reader=lambda _c: "Op Erator <op@example.invalid>")

    def push(tag):
        sha = _git(clone, "rev-parse", f"refs/tags/{tag}")
        return ident.pre_push(str(bare), f"refs/tags/{tag} {sha} refs/tags/{tag} {ZERO}\n",
                              cwd=clone, idents=idents)
    return clone, push


def test_v39_an_operator_tag_and_a_lightweight_tag_pass(tagged):
    clone, push = tagged
    _git(clone, "tag", "-a", "v1", "-m", "release")
    _git(clone, "tag", "light")
    assert push("v1") == 0
    assert push("light") == 0


@pytest.mark.parametrize(("who", "message", "named"), [
    (("Claude", "noreply@anthropic.com"), "release", "ai-or-bot-tagger"),
    (("Some One", "one@example.invalid"), "release", "non-operator-tagger"),
    (OPERATOR, "release\n\nReviewed-by: Claude", "by-trailer"),
])
def test_v39_a_foreign_tagger_or_an_ai_trailer_in_a_tag_refuses(tagged, capsys, who, message, named):
    clone, push = tagged
    _git(clone, "tag", "-a", "v2", "-m", message, ident=who)
    assert push("v2") == 1
    assert named in capsys.readouterr().err


def test_v39_an_unreadable_tag_object_refuses(tagged, capsys):
    clone, _push = tagged
    ident = _load("fleet_identity")
    assert ident.read_tag(clone, "ab" * 20) is None
    sha = _git(clone, "rev-parse", "HEAD")
    line = f"refs/tags/v3 {sha} refs/tags/v3 {ZERO}\n"
    remote = str(clone.parent / "remote.git")
    for tag, want in (({}, 0), (None, 1)):
        assert ident.pre_push(remote, line, cwd=clone, idents={"op@example.invalid"},
                              tag_reader=lambda _sha, tag=tag: tag) == want
    assert "could not read a pushed tag object" in capsys.readouterr().err


# --------------------------------------------------------------------- chart slots


def test_v39_the_chart_palette_gains_gt_and_tow():
    tok = json.loads((KIT / "tokens.json").read_text(encoding="ascii"))
    assert tok["chart_order"][10:] == ["GT", "TOW"]
    css = (KIT / "tokens.css").read_text(encoding="ascii")
    for slot, light, dark in ((11, "#a300cc", "#d119ff"), (12, "#990029", "#93495f")):
        assert tok["chart"]["light"][slot - 1] == light
        assert tok["chart"]["dark"][slot - 1] == dark
        assert css.count(f"--fk-chart-{slot}:") == 3
        assert css.count(f"--fk-chart-{slot}: {dark};") == 2
