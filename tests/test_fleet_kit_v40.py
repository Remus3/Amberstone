"""FLEET-KIT v40 (MAIN 2026-12-20 1653 ORDER to all ten, cumulative v35 to v40).

RC was at v39 (`b3517ca929`). v40 changes four kit .py files and MANIFEST.json;
FLEET-COMMON.md is unchanged (no re-embed).
- fleet_identity: an AI or bot NAME is refused before the operator address is asked
  (author, committer, tagger); a nested annotated tag is followed to its end, and an
  unreadable link or a chain past TAG_DEPTH_MAX refuses the push.
- fleet_checklist: the `needs-operator` row state renders `(needs you)` with no clock.
- fleet_claims: `run --help` / `run -h` passes without --owner; the deny for an
  unexpanded `--owner "$VAR"` says a literal id is needed.
- fleet_headless: the version only.
CLAUDE.md carries the RC "KIT v40" line naming this guard; long form in
docs/FLEET_KIT_ADOPTION.md.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT / "ops" / "fleet_kit"
V40_MANIFEST_SHA256 = "d373ba4e1ae2aa755dfef7629f7d436a90d71b5555cdd8105659dcbabd8cf49b"
V40_COMMON_BLOCK_SHA256 = "2d68f193cdb12a41418b09eba8080768807308a03aac4b1725ca8cfa4bdc3ca4"
# Section 1 of the ORDER: the files v40 changed since v39.
V40_CHANGED = {
    "fleet_checklist.py": "8e622f9adfe971c842f9f7f9799206c30b17fa36629003aa374dfd888f28e339",
    "fleet_claims.py": "d53bf724d075178cbeaa6056bf3b49f8ec68f5fa53317472a4b3efe64b2e79b9",
    "fleet_headless.py": "fb11d56be2328af08f415157317630e8a7366407a2f9e4e6842437d2829aa206",
    "fleet_identity.py": "af1508880f1c6453890c9ec86df489df196debca0db64f126164d8578ceb7ad3",
}
BEGIN, END = "<!-- FLEET-COMMON BEGIN -->\n", "<!-- FLEET-COMMON END -->"
OPERATOR = ("Op Erator", "op@example.invalid")
AI_ON_OPERATOR_MAIL = ("Claude", "op@example.invalid")
STRANGER = ("Some One", "one@example.invalid")
IDENTS_LINE = "Op Erator <op@example.invalid>"
ZERO = "0" * 40
ME = "s.a"  # the owner id of the hook payload below


def _load(name):
    if str(KIT) not in sys.path:
        sys.path.insert(0, str(KIT))  # kit modules import each other by name
    spec = importlib.util.spec_from_file_location(f"rc_v40_probe_{name}", KIT / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _git(cwd, *args, author=OPERATOR, committer=OPERATOR):
    env = dict(os.environ, GIT_AUTHOR_NAME=author[0], GIT_AUTHOR_EMAIL=author[1],
               GIT_COMMITTER_NAME=committer[0], GIT_COMMITTER_EMAIL=committer[1])
    out = subprocess.run(
        ["git", "-c", "core.hooksPath=", "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false",
         "-c", "core.autocrlf=false", *args],
        cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=True)
    return out.stdout.strip()


def test_the_vendored_kit_is_the_v40_order_bytes_and_conforms():
    raw = (KIT / "MANIFEST.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == V40_MANIFEST_SHA256
    man = json.loads(raw.decode("ascii"))
    assert man["version"] == 40 and len(man["files"]) == 25
    assert man["common_block_sha256"] == V40_COMMON_BLOCK_SHA256
    for name, want in V40_CHANGED.items():
        assert man["files"][name] == want, name
    for name, want in man["files"].items():
        assert hashlib.sha256((KIT / name).read_bytes()).hexdigest() == want, name
    fh = _load("fleet_headless")
    assert (fh.KIT_VERSION, fh.KIT_PATCH) == (40, 0)
    assert fh.conformance(ROOT) == []


def test_the_common_block_is_unchanged_from_v39():
    text = (ROOT / "CLAUDE.md").read_bytes().decode("ascii")
    block = text[text.index(BEGIN) + len(BEGIN):text.index(END)]
    assert block.encode("ascii") == (KIT / "FLEET-COMMON.md").read_bytes()
    assert hashlib.sha256(block.encode("ascii")).hexdigest() == V40_COMMON_BLOCK_SHA256


def test_claude_md_and_the_adoption_doc_name_this_guard():
    claude = (ROOT / "CLAUDE.md").read_text(encoding="ascii")
    rules = claude[claude.index(END):]
    line = next(ln for ln in rules.splitlines() if ln.startswith("**KIT v40 (MAIN 2026-12-20 1653"))
    for needle in ("NAME", "nested", "`needs-operator`", "run --help", "literal",
                   "tests/test_fleet_kit_v40.py"):
        assert needle in line, needle
    doc = (ROOT / "docs" / "FLEET_KIT_ADOPTION.md").read_text(encoding="ascii")
    assert "## KIT v40 (MAIN 2026-12-20 1653" in doc


# ------------------------------------------------------- identity: name before address


@pytest.fixture
def pushing(tmp_path):
    """(clone, ident module, idents, push): a clone level with its remote, so only
    what a test adds can refuse. push(ref) runs the real pre-push over that ref."""
    bare, clone = tmp_path / "remote.git", tmp_path / "clone"
    clone.mkdir()
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(bare))
    _git(clone, "init", "-q", "-b", "main")
    _git(clone, "commit", "-q", "--allow-empty", "-m", "base")
    _git(clone, "push", "-q", str(bare), "main")
    ident = _load("fleet_identity")
    idents = ident.operator_idents(clone, reader=lambda _c: IDENTS_LINE)
    base = _git(clone, "rev-parse", "HEAD")

    def push(ref):
        old = base if ref == "refs/heads/main" else ZERO
        sha = _git(clone, "rev-parse", ref)
        return ident.pre_push(str(bare), f"{ref} {sha} {ref} {old}\n", cwd=clone, idents=idents)
    return clone, ident, idents, push


@pytest.mark.parametrize(("author", "committer", "named"), [
    (AI_ON_OPERATOR_MAIL, OPERATOR, "ai-or-bot-author"),
    (OPERATOR, AI_ON_OPERATOR_MAIL, "ai-or-bot-committer"),
    (("dependabot[bot]", "op@example.invalid"), OPERATOR, "ai-or-bot-author"),
])
def test_v40_an_ai_name_on_the_operator_address_refuses_a_commit(pushing, capsys, author,
                                                                committer, named):
    clone, ident, idents, push = pushing
    _git(clone, "commit", "-q", "--allow-empty", "-m", "work", author=author, committer=committer)
    assert push("refs/heads/main") == 1
    assert named in capsys.readouterr().err
    assert ident.check("HEAD~1..HEAD", cwd=clone, idents=idents) == 1
    assert named in capsys.readouterr().err


def test_v40_the_operator_with_a_human_co_author_still_passes(pushing):
    clone, ident, idents, push = pushing
    _git(clone, "commit", "-q", "--allow-empty", "-m",
         "work\n\nCo-authored-by: Some One <one@example.invalid>")
    assert push("refs/heads/main") == 0
    assert ident.check("HEAD~1..HEAD", cwd=clone, idents=idents) == 0


def test_v40_an_ai_name_on_the_operator_address_refuses_a_tag(pushing, capsys):
    clone, _ident, _idents, push = pushing
    _git(clone, "tag", "-a", "v1", "-m", "release", committer=AI_ON_OPERATOR_MAIL)
    assert push("refs/tags/v1") == 1
    assert "ai-or-bot-tagger" in capsys.readouterr().err


# --------------------------------------------------------------- identity: nested tags


@pytest.mark.parametrize(("who", "message", "named"), [
    (OPERATOR, "inner", None),
    (STRANGER, "inner", "non-operator-tagger"),
    (AI_ON_OPERATOR_MAIL, "inner", "ai-or-bot-tagger"),
    (OPERATOR, "inner\n\nReviewed-by: Claude", "by-trailer"),
])
def test_v40_a_nested_tag_is_checked_to_its_end(pushing, capsys, who, message, named):
    clone, ident, _idents, push = pushing
    _git(clone, "tag", "-a", "deep", "-m", message, committer=who)
    _git(clone, "tag", "-a", "mid", "-m", "mid", "deep")
    _git(clone, "tag", "-a", "top", "-m", "top", "mid")
    want = [_git(clone, "rev-parse", f"refs/tags/{t}") for t in ("mid", "deep")]
    tag = ident.read_tag(clone, _git(clone, "rev-parse", "refs/tags/top"))
    assert [t["sha"] for t in tag["inner"]] == want
    assert push("refs/tags/top") == (1 if named else 0)
    err = capsys.readouterr().err
    assert (named or "") in err
    if named:
        assert want[1][:10] in err, "the refusal names the inner tag"


def test_v40_an_unreadable_inner_tag_refuses(pushing):
    clone, ident, _idents, push = pushing
    _git(clone, "tag", "-a", "deep", "-m", "deep")
    _git(clone, "tag", "-a", "top", "-m", "top", "deep")
    assert push("refs/tags/top") == 0
    sha = _git(clone, "rev-parse", "refs/tags/deep")
    _git(clone, "tag", "-d", "deep")
    loose = clone / ".git" / "objects" / sha[:2] / sha[2:]
    loose.chmod(stat.S_IWRITE | stat.S_IREAD)  # git writes loose objects read-only
    loose.unlink()
    assert ident.read_tag(clone, _git(clone, "rev-parse", "refs/tags/top")) is None
    assert push("refs/tags/top") == 1


def test_v40_a_chain_past_the_depth_limit_refuses(pushing, monkeypatch):
    clone, ident, _idents, push = pushing
    assert ident.TAG_DEPTH_MAX == 16
    monkeypatch.setattr(ident, "TAG_DEPTH_MAX", 2)
    for k in range(4):
        _git(clone, "tag", "-a", f"t{k}", "-m", "x", *([f"t{k - 1}"] if k else []))
    assert push("refs/tags/t2") == 0, "two inner tags are within the limit"
    assert push("refs/tags/t3") == 1


# ------------------------------------------------------------- checklist needs-operator


def test_v40_needs_operator_is_the_tokens_state_and_word():
    kit = _load("fleet_checklist")
    assert kit.NEEDS_OPERATOR == "needs-operator"
    tok = json.loads((KIT / "tokens.json").read_text(encoding="ascii"))
    assert kit.NEEDS_OPERATOR in tok["states"]


def test_v40_a_needs_operator_row_has_no_clock_and_never_reads_late():
    kit = _load("fleet_checklist")
    now = 1_000_000.0
    old = {"id": "A1", "task": "sign in", "pct": 10, "eta_s": 60, "started": now - 90_000}
    for age, word in ((100, "OVERRUN"), (9000, "STALE")):
        row = {**old, "state": "running", "updated": now - age}
        assert kit.line(row, now=now).endswith(f" {word})"), "the same row while running is late"
    row["state"] = kit.NEEDS_OPERATOR
    assert kit.line(row, now=now) == f"{kit.BOX} A1: sign in (needs you)"
    assert kit.line(row, added=True, now=now) == f"{kit.BOX} +A1: sign in (needs you)"


def test_v40_the_clock_starts_when_the_operator_wait_ends():
    kit = _load("fleet_checklist")
    clock = [1000.0]
    cl = kit.Checklist(1, [kit.item("A1", "sign in", kit.NEEDS_OPERATOR)], clock=lambda: clock[0])
    assert "(needs you)" in cl.start()
    assert "started" not in cl.remaining()[0]
    clock[0] = 5000.0
    cl.set_state("A1", "running", 600)
    assert cl.remaining()[0]["started"] == 5000.0


# ------------------------------------------------------------ claims: help and literal id


def _hook(claims, root, command, tool="Bash"):
    payload = {"tool_name": tool, "session_id": "s", "agent_id": "a", "cwd": str(root),
               "tool_input": {"command": command}}
    out = claims.run_hook(json.dumps(payload),
                          env={"CLAUDE_PROJECT_DIR": str(root), claims.ENV_MODE: "deny"})
    return json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"] if out else ""


HELPERS = ("fleet_suite_gate.py", "fleet_gitlock.py")


@pytest.mark.parametrize("helper", HELPERS)
@pytest.mark.parametrize("flag", ["--help", "-h"])
def test_v40_run_help_passes_without_an_owner(tmp_path, helper, flag):
    claims = _load("fleet_claims")
    for tool in ("Bash", "PowerShell"):
        assert _hook(claims, tmp_path, f"python ops/fleet_kit/{helper} run {flag}", tool) == ""


@pytest.mark.parametrize("command", [
    "python ops/fleet_kit/fleet_suite_gate.py run -- python -m pytest --help",
    "python ops/fleet_kit/fleet_gitlock.py run -- git commit -h",
    "python ops/fleet_kit/fleet_suite_gate.py run -- python -m pytest tests",
    "python ops/fleet_kit/fleet_gitlock.py run --owner other.b -- git push",
    "python ops/fleet_kit/fleet_gitlock.py run --help; "
    "python ops/fleet_kit/fleet_gitlock.py run -- git push",
])
def test_v40_help_after_the_separator_or_in_another_command_does_not_excuse_the_owner(
        tmp_path, command):
    reason = _hook(_load("fleet_claims"), tmp_path, command)
    assert reason.startswith("CLAIMS: pass your own owner id to "), reason
    assert f"--owner {ME}" in reason


@pytest.mark.parametrize("given", ["$OWNER", "$env:OWNER", "%OWNER%", "$(cat_id)", "`cat_id`"])
def test_v40_an_unexpanded_owner_is_denied_and_asks_for_a_literal(tmp_path, given):
    claims = _load("fleet_claims")
    for helper in HELPERS:
        reason = claims.owner_flag_reason(helper, given, ME)
        assert "not expanded by the hook" in reason and "literal" in reason
        assert f"--owner {ME}" in reason
    denied = _hook(claims, tmp_path,
                   f'python ops/fleet_kit/fleet_gitlock.py run --owner "{given}" -- git push')
    assert denied.startswith("CLAIMS: "), denied


def test_v40_the_hook_itself_gives_the_literal_id_message(tmp_path):
    reason = _hook(_load("fleet_claims"), tmp_path,
                   'python ops/fleet_kit/fleet_gitlock.py run --owner "$OWNER" -- git push')
    assert reason.startswith("CLAIMS: --owner $OWNER is not expanded by the hook"), reason
