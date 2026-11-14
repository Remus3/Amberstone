"""S144-P-911 - the claims in ``.github/CONTRIBUTING.md`` are pinned against the tree and the hook it describes.

CONTRIBUTING is the file GitHub shows on every new issue and pull request. Before this test only its path was a
named anchor (``tests/test_github_community_templates_s144p901.py``, ``tests/test_dot_prefix_strip_rm763.py``); no
test read what it SAYS. Its claims are checkable against the tree, and the commit-message section is a copy of a
hook's behaviour that can drift from the hook.

What this pins:

- every relative Markdown link target resolves to a tracked file or directory;
- every backticked repo path that is real-looking (and not a placeholder such as ``path/to/file.py:123``) is tracked;
- the commit types the guide lists equal ``TYPES`` in ``scripts/precommit_msg_check.py`` (read by AST, so the test
  does not import a non-package script), in the same order;
- the guide's own example subjects behave as the guide says through the hook's ``validate``: the plain and the
  scoped example pass, a merge subject naming a ``worktree-agent-`` branch or an ``agent-<8 hex>`` branch is refused,
  and git's own ``Merge remote-tracking branch 'origin/main'`` is accepted;
- the ``Co-Authored-By: Claude`` strip the guide describes is still a line of ``.githooks/commit-msg`` and that
  hook still calls ``scripts/precommit_msg_check.py``;
- the Apache-2.0 claim for ``rc-shell/`` matches ``rc-shell/package.json``;
- the file is 7-bit ASCII with LF endings.

Not pinned (named so an empty claim is not read as a covered one): that CI "enforces most" of the rules, and that a
PR is never merged on GitHub (``tests/test_no_bot_push_or_ui_merge.py`` and ``tests/test_bot_merge_check.py`` own
that).
"""
from __future__ import annotations

import ast
import json
import re
import subprocess
import types

from tests._repo_walk import REPO_ROOT

GUIDE = ".github/CONTRIBUTING.md"
CHECKER = "scripts/precommit_msg_check.py"
_LINK = re.compile(r"\]\(([^)\s]+)\)")
_BACKTICKED = re.compile(r"`([^`\n]+)`")
_PATHLIKE = re.compile(r"^[A-Za-z0-9_.\-]+(?:/[A-Za-z0-9_.\-]*)*$")
# Backticked tokens that contain a slash or a file extension but are not a tracked repo path.
_NOT_PATHS = {"path/to/file.py"}
_TYPES_LINE = re.compile(r"Types:\s*((?:`[a-z]+`[,.]?\s*(?:and\s+)?)+)", re.DOTALL)


def _text() -> str:
    return (REPO_ROOT / GUIDE).read_text(encoding="utf-8")


def _tracked() -> set[str]:
    out = subprocess.run(
        ["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
    ).stdout
    return {line for line in out.splitlines() if line}


def _exists(ref: str, tracked: set[str]) -> bool:
    ref = ref.rstrip("/")
    if ref in tracked or any(p.startswith(ref + "/") for p in tracked):
        return True
    # a bare file name in the guide means its .github/ sibling (the link text of `SECURITY.md`)
    return "/" not in ref and ".github/" + ref in tracked


def _link_targets(text: str) -> list[str]:
    """Relative link targets of the guide, resolved to a repo-root path (anchors and URLs skipped)."""
    base = GUIDE.rsplit("/", 1)[0]
    out = []
    for raw in _LINK.findall(text):
        if raw.startswith(("http://", "https://", "#", "mailto:")):
            continue
        parts = base.split("/")
        for seg in raw.split("#", 1)[0].split("/"):
            if seg in ("", "."):
                continue
            if seg == "..":
                parts.pop()
            else:
                parts.append(seg)
        out.append("/".join(parts))
    return out


def _path_refs(text: str) -> set[str]:
    refs = set()
    for tok in _BACKTICKED.findall(text):
        tok = tok.strip()
        if tok in _NOT_PATHS or " " in tok or not _PATHLIKE.match(tok):
            continue
        if "/" in tok or tok.endswith((".md", ".py", ".yml", ".txt")):
            refs.add(tok)
    return refs


def _guide_types(text: str) -> list[str]:
    m = _TYPES_LINE.search(" ".join(text.split()))
    return re.findall(r"`([a-z]+)`", m.group(1)) if m else []


def _checker_types(src: str) -> list[str]:
    for node in ast.parse(src).body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "TYPES" for t in node.targets
        ):
            return list(ast.literal_eval(node.value))
    return []


def _load_checker() -> types.ModuleType:
    src = (REPO_ROOT / CHECKER).read_text(encoding="utf-8")
    mod = types.ModuleType("precommit_msg_check_s144p911")
    exec(compile(src, CHECKER, "exec"), mod.__dict__)  # a tracked repo script, run as a library
    return mod


def test_every_relative_link_target_is_tracked():
    tracked = _tracked()
    targets = _link_targets(_text())
    assert len(targets) >= 4, f"extraction floor: expected the guide's links, got {targets}"
    missing = sorted(t for t in targets if not _exists(t, tracked))
    assert not missing, f"{GUIDE} links to paths that are not tracked: {missing}"


def test_every_backticked_repo_path_is_tracked():
    tracked = _tracked()
    refs = _path_refs(_text())
    assert len(refs) >= 8, f"extraction floor: expected the guide's named paths, got {sorted(refs)}"
    missing = sorted(r for r in refs if not _exists(r, tracked))
    assert not missing, f"{GUIDE} names paths that are not tracked: {missing}"


def test_commit_types_match_the_hook():
    listed = _guide_types(_text())
    actual = _checker_types((REPO_ROOT / CHECKER).read_text(encoding="utf-8"))
    assert len(actual) >= 10, "the hook's TYPES tuple was not found: re-read the checker"
    assert listed == actual, f"{GUIDE} lists commit types {listed}, the hook accepts {actual}"


def test_the_guides_example_subjects_behave_as_described():
    chk = _load_checker()
    assert chk.validate("fix(RM-123): close the parse cap gap") == (True, None)
    assert chk.validate("merge(RM-123): stop-claim gate gaps") == (True, None)
    assert chk.validate("merge: stop-claim gate gaps") == (True, None)
    assert chk.validate("Merge remote-tracking branch 'origin/main'") == (True, None)
    for bad in (
        "merge: land worktree-agent-ab12cd34",
        "merge(RM-123): land agent-0123456789ab",
        "Merge branch 'worktree-agent-ab12cd34'",
    ):
        ok, err = chk.validate(bad)
        assert not ok and err == chk.AGENT_MERGE_ERROR, bad
    assert chk.MERGE_TEMPLATE_DOC == GUIDE, "the hook's error text points at a different file than this one"
    ok, _ = chk.validate("worked on stuff")
    assert not ok, "a non-conventional subject must still be refused"


def test_the_coauthor_strip_and_checker_call_are_in_the_commit_msg_hook():
    hook = (REPO_ROOT / ".githooks" / "commit-msg").read_text(encoding="utf-8")
    assert "grep -v -i '^Co-Authored-By: Claude'" in hook
    assert CHECKER in hook
    text = _text()
    assert "Co-Authored-By: Claude" in text and "strips it" in " ".join(text.split())


def test_the_rc_shell_licence_claim_matches_its_manifest():
    assert "`rc-shell/`" in _text() and "Apache-2.0" in _text()
    manifest = json.loads((REPO_ROOT / "rc-shell" / "package.json").read_text(encoding="utf-8"))
    assert manifest.get("license") == "Apache-2.0"


def test_guide_is_ascii_and_lf():
    raw = (REPO_ROOT / GUIDE).read_bytes()
    assert raw.isascii(), "non-ASCII byte in the guide"
    assert b"\r" not in raw, "CR in the guide"


def test_scanners_are_live():
    assert _link_targets("see [a](../LICENSE) and [b](./SECURITY.md#x) and [c](https://x.y) and [d](#top)") == [
        "LICENSE",
        ".github/SECURITY.md",
    ]
    assert _path_refs("`a/b.py` `path/to/file.py` `two words/x` `plain` `x.md` `<m f>`") == {"a/b.py", "x.md"}
    assert _guide_types("Types: `feat`, `fix`, `docs` and `merge`. Next") == ["feat", "fix", "docs", "merge"]
    assert _guide_types("no list here") == []
    assert _checker_types("TYPES = ('a', 'b')\n") == ["a", "b"]
    assert _checker_types("X = 1\n") == []
    assert _exists("agents/daemon_slayer/", {"agents/daemon_slayer/x.py"})
    assert not _exists("agents/other", {"agents/daemon_slayer/x.py"})
    assert _exists("SECURITY.md", {".github/SECURITY.md"}) and not _exists("OTHER.md", {".github/SECURITY.md"})
