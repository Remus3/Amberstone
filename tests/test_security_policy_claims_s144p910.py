"""S144-P-910 - the claims in ``.github/SECURITY.md`` are pinned against the tree and the tags they describe.

The security policy is the second file an outsider reads (GitHub links it from the repo's Security tab). Before this
test only its existence was asserted (``tests/test_github_community_templates_s144p901.py`` lists it as a checklist
anchor). Measured 2026-11-14: the policy said "There are no releases, no tags and no backports" while the repository
carries the ``v0.1.0`` tag and a GitHub release (``git ls-remote --tags origin`` lists ``refs/tags/v0.1.0``;
``docs/releases/v0.1.0.md`` is tracked; CLAUDE.md "Settled" RM-846 says the tag and release stay). A reporter deciding
whether a bug is in a supported version was being told something false.

What this pins:

- the "no releases, no tags" sentence cannot come back while a tracked ``docs/releases/*.md`` release-notes file exists;
- every backticked repo path in the policy is a tracked file or directory (the dependabot file, the workflows
  directory, the hashed CI directory, the responder spawn module, the bot-merge checker, the codeql workflow);
- ``tools/inbox_responder_spawn.py`` defines ``child_env`` and that function strips ``ANTHROPIC_API_KEY`` (the one
  concrete code claim in the policy; the behavioural test lives in ``test_api_key_single_lookup_env_apikey.py``, this
  pins that the NAMED symbol is still the one the prose cites);
- the policy's three Dependabot ecosystems equal the ``package-ecosystem`` set in ``.github/dependabot.yml`` and each
  is scheduled weekly with exactly one group;
- the policy's three CodeQL languages equal the matrix of ``.github/workflows/codeql.yml`` and the workflow still
  triggers on push and pull_request to ``main`` and on a schedule;
- the policy states the hashed-install claim and ``.github/ci/requirements-*.txt`` really carry ``--hash=`` lines;
- the file is 7-bit ASCII with LF endings.

Not pinned (named so an empty claim is not read as a covered one): the workflow-token and SHA-pin claims
(``tests/test_workflow_supply_chain_invariants_s144p893.py``), "GitHub's default CodeQL setup is switched off" and
"Dependabot alerts on" (hosted settings, not readable from a checkout), and the 2026-10-05 fuzzing ruling's rationale.
``test_scanners_are_live`` proves each scanner reports a bad probe.
"""
from __future__ import annotations

import ast
import re
import subprocess

import yaml

from tests._repo_walk import REPO_ROOT

POLICY = ".github/SECURITY.md"
_BACKTICKED = re.compile(r"`([^`\s]+)`")
_PATHLIKE = re.compile(r"^[A-Za-z0-9_.\-]+(?:/[A-Za-z0-9_.\-]*)*$")
_NO_RELEASE_CLAIM = re.compile(r"no\s+releases?\b[^.]*\bno\s+tags?\b", re.IGNORECASE)
# Words in the policy that are not repo paths even though they are backticked and contain a dot or slash.
_NOT_PATHS = {"ANTHROPIC_API_KEY", "child_env", "main", "contents:", "write"}


def _tracked() -> set[str]:
    out = subprocess.run(
        ["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
    ).stdout
    return {line for line in out.splitlines() if line}


def _text() -> str:
    return (REPO_ROOT / POLICY).read_text(encoding="utf-8")


def _path_refs(text: str) -> set[str]:
    refs = set()
    for tok in _BACKTICKED.findall(text):
        if tok in _NOT_PATHS or not _PATHLIKE.match(tok):
            continue
        if "/" in tok or tok.endswith((".md", ".py", ".yml", ".txt")):
            refs.add(tok)
    return refs


def _resolves(ref: str, tracked: set[str]) -> bool:
    if ref in tracked:
        return True
    if "/" not in ref and ".github/" + ref in tracked:
        return True  # a bare file name in the policy means the .github/ sibling ("or declined in `dependabot.yml`")
    prefix = ref.rstrip("/") + "/"
    return any(p.startswith(prefix) for p in tracked)


def _claims_no_releases(text: str) -> bool:
    return bool(_NO_RELEASE_CLAIM.search(" ".join(text.split())))


def _release_notes(tracked: set[str]) -> list[str]:
    return sorted(p for p in tracked if p.startswith("docs/releases/") and p.endswith(".md"))


def _policy_ecosystems(text: str) -> set[str]:
    """The ecosystems the Supply chain section lists for Dependabot, from its 'for X, Y and Z' clause."""
    flat = " ".join(text.split())
    m = re.search(r"weekly version-update PRs for ([A-Za-z ,]+?), one grouped PR", flat)
    if not m:
        return set()
    names = {"GitHub Actions": "github-actions", "pip": "pip", "npm": "npm"}
    parts = [p.strip() for p in re.split(r",| and ", m.group(1)) if p.strip()]
    return {names.get(p, p) for p in parts}


def _policy_codeql_languages(text: str) -> set[str]:
    flat = " ".join(text.split())
    m = re.search(r"\(([a-z, \-]+), ?([a-z\-]+)\), from the checked-in advanced", flat)
    if not m:
        return set()
    return {s.strip() for s in re.split(r",", m.group(1) + "," + m.group(2)) if s.strip()}


def _strips_key(src: str) -> bool:
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "child_env":
            for sub in ast.walk(node):
                if (
                    isinstance(sub, ast.Call)
                    and isinstance(sub.func, ast.Attribute)
                    and sub.func.attr == "pop"
                    and sub.args
                    and isinstance(sub.args[0], ast.Constant)
                    and sub.args[0].value == "ANTHROPIC_API_KEY"
                ):
                    return True
    return False


def test_policy_does_not_claim_no_releases_while_release_notes_are_tracked():
    tracked = _tracked()
    notes = _release_notes(tracked)
    assert notes, "docs/releases/ has no tracked release notes: the premise of this pin is gone, re-read it"
    assert not _claims_no_releases(_text()), (
        f"{POLICY} says there are no releases and no tags, but {notes} is tracked and the v0.1.0 tag and "
        "release exist (RM-846 keeps them): state the true support position instead"
    )


def test_every_backticked_repo_path_in_the_policy_is_tracked():
    tracked = _tracked()
    refs = _path_refs(_text())
    assert len(refs) >= 5, f"extraction floor: expected the policy's named paths, got {sorted(refs)}"
    missing = sorted(r for r in refs if not _resolves(r, tracked))
    assert not missing, f"{POLICY} names paths that are not tracked: {missing}"


def test_the_named_api_key_strip_is_the_one_in_the_cited_module():
    text = _text()
    assert "tools/inbox_responder_spawn.py" in text and "ANTHROPIC_API_KEY" in text
    src = (REPO_ROOT / "tools" / "inbox_responder_spawn.py").read_text(encoding="utf-8")
    assert _strips_key(src), "child_env in tools/inbox_responder_spawn.py no longer pops ANTHROPIC_API_KEY"


def test_dependabot_ecosystems_in_the_policy_match_the_config():
    cfg = yaml.safe_load((REPO_ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8"))
    updates = cfg["updates"]
    config_eco = {u["package-ecosystem"] for u in updates}
    assert _policy_ecosystems(_text()) == config_eco
    for u in updates:
        assert u["schedule"]["interval"] == "weekly", u["package-ecosystem"]
        assert len(u["groups"]) == 1, f"{u['package-ecosystem']}: the policy says one grouped PR per ecosystem"


def test_codeql_languages_and_triggers_in_the_policy_match_the_workflow():
    wf = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "codeql.yml").read_text(encoding="utf-8"))
    langs = {row["language"] for row in wf["jobs"]["analyze"]["strategy"]["matrix"]["include"]}
    assert _policy_codeql_languages(_text()) == langs
    triggers = wf.get("on", wf.get(True))
    assert triggers["push"]["branches"] == ["main"]
    assert triggers["pull_request"]["branches"] == ["main"]
    assert triggers["schedule"], "the policy says CodeQL also runs once a week"


def test_hashed_install_claim_is_backed_by_the_ci_requirement_files():
    assert "--require-hashes" in _text()
    files = sorted((REPO_ROOT / ".github" / "ci").glob("requirements-*.txt"))
    assert len(files) >= 2, [f.name for f in files]
    for f in files:
        assert f.read_text(encoding="utf-8").count("--hash=") >= 50, f.name


def test_policy_is_ascii_and_lf():
    raw = (REPO_ROOT / POLICY).read_bytes()
    assert raw.isascii(), "non-ASCII byte in the security policy"
    assert b"\r" not in raw


def test_scanners_are_live():
    assert _claims_no_releases("There are no releases, no tags and\nno backports.")
    assert not _claims_no_releases("One tag, v0.1.0, exists. There are no backports.")
    assert _path_refs("see `docs/x.md`, `tools/a.py` and `plain` and `ANTHROPIC_API_KEY`") == {
        "docs/x.md",
        "tools/a.py",
    }
    assert _resolves("tools", {"tools/a.py"}) and not _resolves("nope/", {"tools/a.py"})
    assert _resolves("d.yml", {".github/d.yml"}) and not _resolves("d.yml", {"other/d.yml"})
    assert _policy_ecosystems("weekly version-update PRs for GitHub Actions, pip and npm, one grouped PR") == {
        "github-actions",
        "pip",
        "npm",
    }
    assert _policy_codeql_languages("(python, javascript-typescript, actions), from the checked-in advanced") == {
        "python",
        "javascript-typescript",
        "actions",
    }
    assert _strips_key('def child_env(e):\n    e = dict(e)\n    e.pop("ANTHROPIC_API_KEY", None)\n    return e\n')
    assert not _strips_key("def child_env(e):\n    return dict(e)\n")
    assert not _strips_key('def other(e):\n    e.pop("ANTHROPIC_API_KEY", None)\n')
