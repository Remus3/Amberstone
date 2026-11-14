"""S144-P-901 - the GitHub issue and pull-request templates are pinned against the tree they point into.

The three files under ``.github/`` that an outsider sees first (``ISSUE_TEMPLATE/bug_report.md``,
``ISSUE_TEMPLATE/question_or_idea.md``, ``PULL_REQUEST_TEMPLATE.md``) name a dozen repo paths in backticks (the
contributing guide, the security policy, the ADR directory, the hook installer, the living docs). No test read them
before this one (measured 2026-11-14: ``grep -rE 'ISSUE_TEMPLATE|PULL_REQUEST_TEMPLATE' tests`` returned nothing), so
renaming ``scripts/install_hooks.py`` or ``docs/DAEMON_SLAYER.md`` would have left a template sending a contributor to
a file that no longer exists, and a malformed front-matter block makes GitHub silently drop the template from the
"New issue" chooser.

What this pins:

- each issue template opens with a ``---`` front-matter block on line 1 that parses as a YAML mapping carrying the
  keys GitHub reads (``name``, ``about``, ``title``, ``labels``, ``assignees``), non-empty ``name`` and ``about``, and a
  ``name`` that is unique across templates;
- every backticked repo path in the three files (a token with a ``/`` or a ``.md`` / ``.py`` suffix, minus the
  documented example placeholders) is a TRACKED file or a tracked directory (with or without a trailing slash);
- the pull-request template's suites block lists exactly the two documented suite commands and never ``pytest .``
  (which deletes the live supervisor lock, CLAUDE.md "Hard rules" / memory ``reference_pytest_root_deletes_supervisor_lock``)
  as a command to run;
- the three files are 7-bit ASCII with LF endings (the repo hard rule; a template is authored prose, the likeliest
  place for a smart quote to enter).

Known blind spots, measured the same day: a path written WITHOUT backticks is not extracted (the three files only use
backticks for paths, ``test_scanners_are_live`` pins the extraction floor so that stays true); a label named in
front matter is not checked against the labels that exist on the hosted repo (not readable from a lane); the
checklist prose is not compared to the rules it paraphrases beyond the two path anchors above. ``test_scanners_are_live``
proves each scanner reports a bad probe, since an empty scan would pass for any reason.
"""
from __future__ import annotations

import re
import subprocess

import pytest
import yaml

from tests._repo_walk import REPO_ROOT

_ISSUE_DIR = ".github/ISSUE_TEMPLATE"
_PR_TEMPLATE = ".github/PULL_REQUEST_TEMPLATE.md"
_FRONT_MATTER_KEYS = ("name", "about", "title", "labels", "assignees")
# Documented example placeholders inside the templates' comments: they are shapes, not paths.
_EXAMPLE_PREFIXES = ("path/to/",)
_BACKTICKED = re.compile(r"`([^`\s]+)`")
_PATHLIKE = re.compile(r"^[A-Za-z0-9_.\-]+(?:/[A-Za-z0-9_.\-]*)*$")


def _tracked() -> set[str]:
    out = subprocess.run(
        ["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
    ).stdout
    return {line for line in out.splitlines() if line}


def _template_paths(tracked: set[str]) -> list[str]:
    issue = sorted(p for p in tracked if p.startswith(_ISSUE_DIR + "/") and p.endswith(".md"))
    return issue + ([_PR_TEMPLATE] if _PR_TEMPLATE in tracked else [])


def _front_matter(text: str):
    """Return the parsed front-matter mapping, or a string naming why it is bad."""
    lines = text.split("\n")
    if not lines or lines[0] != "---":
        return "line 1 is not '---'"
    try:
        end = lines.index("---", 1)
    except ValueError:
        return "front matter is never closed"
    try:
        data = yaml.safe_load("\n".join(lines[1:end]))
    except yaml.YAMLError as exc:  # pragma: no cover - message only
        return f"front matter is not YAML: {exc}"
    if not isinstance(data, dict):
        return "front matter is not a mapping"
    return data


def _front_matter_problems(text: str) -> list[str]:
    data = _front_matter(text)
    if isinstance(data, str):
        return [data]
    problems = [f"missing key {k!r}" for k in _FRONT_MATTER_KEYS if k not in data]
    for key in ("name", "about"):
        if not (isinstance(data.get(key), str) and data[key].strip()):
            problems.append(f"{key!r} is empty or not a string")
    return problems


def _repo_path_refs(text: str) -> set[str]:
    refs = set()
    for token in _BACKTICKED.findall(text):
        # Strip a trailing sentence mark or a ::test / :line suffix before judging the token.
        token = re.sub(r"[.,;:]+$", "", token)
        token = re.split(r"::|:\d+$", token)[0]
        if not _PATHLIKE.match(token):
            continue
        if "/" not in token and not token.endswith((".md", ".py")):
            continue
        if token.startswith(_EXAMPLE_PREFIXES):
            continue
        refs.add(token)
    return refs


def _resolves(ref: str, tracked: set[str]) -> bool:
    if ref in tracked:
        return True
    prefix = ref if ref.endswith("/") else ref + "/"
    return any(p.startswith(prefix) for p in tracked)


def _suite_commands(text: str) -> list[str]:
    block = re.search(r"## Suites run.*?```\n(.*?)```", text, re.S)
    return [ln.strip() for ln in block.group(1).splitlines() if ln.strip()] if block else []


def test_issue_template_front_matter_is_valid_and_unique():
    tracked = _tracked()
    issue = [p for p in _template_paths(tracked) if p.startswith(_ISSUE_DIR)]
    assert len(issue) >= 2, issue
    names = []
    for rel in issue:
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert _front_matter_problems(text) == [], (rel, _front_matter_problems(text))
        names.append(_front_matter(text)["name"])
    assert len(set(names)) == len(names), names


def test_every_backticked_repo_path_in_a_template_is_tracked():
    tracked = _tracked()
    broken = []
    total = 0
    for rel in _template_paths(tracked):
        refs = _repo_path_refs((REPO_ROOT / rel).read_text(encoding="utf-8"))
        total += len(refs)
        broken += [(rel, r) for r in sorted(refs) if not _resolves(r, tracked)]
    assert total >= 8, total
    assert broken == [], broken


def test_pull_request_template_suites_block_is_the_two_documented_commands():
    text = (REPO_ROOT / _PR_TEMPLATE).read_text(encoding="utf-8")
    assert _suite_commands(text) == ["pytest tests", "pytest agents/daemon_slayer"]
    assert "pytest ." not in "\n".join(_suite_commands(text))


@pytest.mark.parametrize("anchor", ["CLAUDE.md", "scripts/install_hooks.py", ".github/SECURITY.md"])
def test_checklist_anchor_files_the_templates_depend_on_are_tracked(anchor):
    tracked = _tracked()
    mentioned = any(anchor in (REPO_ROOT / p).read_text(encoding="utf-8") for p in _template_paths(tracked))
    assert mentioned, f"no template mentions {anchor}; drop the parametrize row"
    assert anchor in tracked


def test_templates_are_ascii_and_lf():
    tracked = _tracked()
    for rel in _template_paths(tracked):
        raw = (REPO_ROOT / rel).read_bytes()
        assert b"\r" not in raw, rel
        assert all(b < 0x80 for b in raw), rel


def test_scanners_are_live():
    good = "---\nname: A\nabout: b\ntitle: ''\nlabels: bug\nassignees: ''\n---\nbody\n"
    assert _front_matter_problems(good) == []
    assert _front_matter_problems("name: A\n---\n") == ["line 1 is not '---'"]
    assert _front_matter_problems("---\nname: A\n") == ["front matter is never closed"]
    assert _front_matter_problems("---\n- a\n---\n") == ["front matter is not a mapping"]
    assert "missing key 'labels'" in _front_matter_problems(good.replace("labels: bug\n", ""))
    assert any("'about'" in p for p in _front_matter_problems(good.replace("about: b", "about: ''")))

    refs = _repo_path_refs(
        "see `docs/adr/`, `README.md`, `path/to/file.py:123`, `pytest tests`, `tests/x.py::t`, `core.hooksPath`."
    )
    assert refs == {"docs/adr/", "README.md", "tests/x.py"}
    tracked = {"README.md", "docs/adr/0001.md"}
    assert _resolves("docs/adr/", tracked) and _resolves("README.md", tracked)
    assert _resolves("docs/adr", tracked)
    assert not _resolves("docs/gone.md", tracked) and not _resolves("docs/", set())

    assert _suite_commands("## Suites run\n\n<!-- c -->\n\n```\npytest .\n```\n") == ["pytest ."]
    assert _suite_commands("no block here") == []
