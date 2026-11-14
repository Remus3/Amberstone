"""S144-P-914 - what the GitHub issue and pull-request templates SAY is pinned against the rule or code it paraphrases.

``tests/test_github_community_templates_s144p901.py`` pins the templates' shape (front matter, every backticked path
is tracked, the suites block is two literal commands, ASCII / LF) and names its own blind spot: "the checklist prose is
not compared to the rules it paraphrases beyond the two path anchors". Each claim below is checkable against the tree,
so each is joined to its source here; a template that drifts from the rule it states misleads the one reader who
follows it literally (an outside contributor).

What this pins:

- the pull-request template's two suite commands are the SAME two roots as ``testpaths`` in ``pytest.ini`` and the
  commands ``.github/CONTRIBUTING.md`` shows, in order (the literal list in S144-P-901 would not notice a testpaths
  change; this does);
- the template's "7-bit ASCII ... no em-dashes or en-dashes, no smart quotes" claim is enforced by the commit gate:
  ``tools/precommit_gate.py _glyph_hits`` reports an em-dash, an en-dash and every smart quote;
- the "fresh clone runs ZERO hooks - ``core.hooksPath`` is local config" claim: ``scripts/install_hooks.py`` is what
  sets ``core.hooksPath`` and the directory it points at (``.githooks``) is tracked with a ``commit-msg`` hook in it;
- "the hook strips ``Co-Authored-By: Claude``": that strip is still a line of ``.githooks/commit-msg``;
- "the frozen list in ``CLAUDE.md``": CLAUDE.md still carries a ``Frozen files`` bullet that lists at least one file;
- the bug template's "``Security -> Report a vulnerability``" is the wording ``.github/SECURITY.md`` uses (compared
  whitespace-normalised: the policy wraps it across a line);
- the bug template's example ``curl -k https://127.0.0.1:8888/api/state`` names a route the dashboard really serves
  (``dashboard/routes_state.py`` route table);
- the idea template's quoted ``Settled - do not re-litigate`` list is a heading CLAUDE.md still has, and the
  ``docs/adr/`` it names is a directory with a README.

Not pinned (named so a gap is not read as covered): that a contributor really needs ``pytest agents/daemon_slayer`` and
not ``agents/daemon_slayer/tests`` (both collect the DS tests, and ``testpaths`` names the shorter one);
the "Co-Authored-By strips by POLICY" motive; the hosted label set; the GitHub vulnerability-reporting setting.
``test_probes_are_live`` shows each reader reports a bad input, since an empty parse would pass for any reason.
"""
from __future__ import annotations

import configparser
import importlib.util
import re

from tests._repo_walk import REPO_ROOT

_PR = ".github/PULL_REQUEST_TEMPLATE.md"
_BUG = ".github/ISSUE_TEMPLATE/bug_report.md"
_IDEA = ".github/ISSUE_TEMPLATE/question_or_idea.md"
_CONTRIBUTING = ".github/CONTRIBUTING.md"
_SECURITY = ".github/SECURITY.md"


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def _first_code_block_after(text: str, heading: str) -> list[str]:
    """Return the non-empty lines of the first fenced block after ``heading`` ([] when absent)."""
    at = text.find(heading)
    if at < 0:
        return []
    block = re.search(r"```[a-z]*\n(.*?)```", text[at:], re.S)
    return [ln.strip() for ln in block.group(1).splitlines() if ln.strip()] if block else []


def _testpaths() -> list[str]:
    cp = configparser.ConfigParser(interpolation=None)
    cp.read_string(_read("pytest.ini"))
    return cp["pytest"].get("testpaths", "").split()


def _pytest_roots(commands: list[str]) -> list[str]:
    roots = []
    for cmd in commands:
        parts = cmd.split()
        if len(parts) == 2 and parts[0] == "pytest":
            roots.append(parts[1])
    return roots


def _gate_module():
    spec = importlib.util.spec_from_file_location("_rc_precommit_gate_s144p914", REPO_ROOT / "tools" / "precommit_gate.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _frozen_bullet(claude_md: str) -> str:
    m = re.search(r"^- \*\*Frozen files\*\*.*?(?=^- \*\*|^## )", claude_md, re.S | re.M)
    return m.group(0) if m else ""


def test_pr_template_suite_roots_are_the_pytest_ini_testpaths_in_order():
    pr_roots = _pytest_roots(_first_code_block_after(_read(_PR), "## Suites run"))
    assert pr_roots, "the PR template's suites block lists no 'pytest <root>' command"
    assert pr_roots == _testpaths(), (
        f"PR template runs {pr_roots} but pytest.ini testpaths is {_testpaths()}; "
        "a bare root run and the template would then mean different suites"
    )


def test_contributing_shows_the_same_suite_commands_as_the_pr_template():
    pr = _first_code_block_after(_read(_PR), "## Suites run")
    guide = _read(_CONTRIBUTING)
    assert _pytest_roots(pr), "the PR template block is empty"
    for cmd in pr:
        assert cmd in guide, f"CONTRIBUTING.md does not show {cmd!r}, which the PR template tells a contributor to run"


def test_commit_gate_reports_every_glyph_the_template_bans():
    hits = _gate_module()._glyph_hits
    em, en = chr(0x2014), chr(0x2013)
    sq_open, sq_close, dq_open, dq_close = chr(0x2018), chr(0x2019), chr(0x201C), chr(0x201D)
    assert "em-dash" in hits(f"a{em}b")
    assert "en-dash" in hits(f"a{en}b")
    assert {"smart-quote-open", "smart-quote-close"} <= set(hits(f"{sq_open}x{sq_close}"))
    assert {"smart-dquote-open", "smart-dquote-close"} <= set(hits(f"{dq_open}x{dq_close}"))
    assert hits("plain ascii - with a spaced hyphen") == []
    template = _read(_PR)
    assert "em-dashes or en-dashes" in template and "smart quotes" in template, "the claim moved; update this pin"


def test_install_hooks_sets_hooks_path_to_a_tracked_hooks_directory():
    source = _read("scripts/install_hooks.py")
    assert re.search(r'"core\.hooksPath"\s*,\s*HOOKS_DIRNAME', source), "install_hooks no longer sets core.hooksPath"
    assert re.search(r'^HOOKS_DIRNAME\s*=\s*"\.githooks"', source, re.M), "HOOKS_DIRNAME is no longer .githooks"
    assert (REPO_ROOT / ".githooks" / "commit-msg").is_file()
    template = _read(_PR)
    assert "python scripts/install_hooks.py" in template and "core.hooksPath" in template


def test_commit_msg_hook_still_strips_the_claude_coauthor_trailer():
    hook = _read(".githooks/commit-msg")
    assert re.search(r"^grep -v -i '\^Co-Authored-By: Claude' ", hook, re.M), "the strip line is gone or reworded"
    assert "No `Co-Authored-By: Claude` trailer." in _read(_PR)


def test_claude_md_still_carries_the_frozen_list_the_pr_template_points_at():
    bullet = _frozen_bullet(_read("CLAUDE.md"))
    assert bullet, "CLAUDE.md has no 'Frozen files' bullet"
    assert re.search(r"`[A-Za-z_/]+\.py`", bullet), "the Frozen files bullet names no .py file"
    assert "frozen list" in _read(_PR) and "`CLAUDE.md`" in _read(_PR)


def test_bug_template_security_pointer_matches_the_policy_wording():
    pointer = "Security -> Report a vulnerability"
    assert pointer in _squash(_read(_BUG))
    assert pointer in _squash(_read(_SECURITY))


def test_bug_template_example_endpoint_is_a_route_the_dashboard_serves():
    template = _read(_BUG)
    m = re.search(r"curl -k https://127\.0\.0\.1:8888(/\S+)", template)
    assert m, "the bug template no longer shows a curl example"
    route = m.group(1)
    assert f'equals("{route}")' in _read("dashboard/routes_state.py"), f"{route} is not in the dashboard route table"


def test_idea_template_names_a_settled_list_and_an_adr_directory_that_exist():
    template = _read(_IDEA)
    assert "Settled -\n     do not re-litigate" in template or "Settled - do not re-litigate" in _squash(template)
    heading = re.search(r"^###? Settled - do not re-litigate", _read("CLAUDE.md"), re.M)
    assert heading, "CLAUDE.md lost its 'Settled - do not re-litigate' heading"
    assert (REPO_ROOT / "docs" / "adr" / "README.md").is_file()


def test_probes_are_live():
    assert _first_code_block_after("## A\n\n```\npytest x\n\npytest y\n```\n", "## A") == ["pytest x", "pytest y"]
    assert _first_code_block_after("nothing", "## A") == []
    assert _first_code_block_after("## A\nno fence", "## A") == []
    assert _pytest_roots(["pytest tests", "pytest -q tests", "echo hi"]) == ["tests"]
    assert _squash("a  b\n  c") == "a b c"
    frozen = "- **Frozen files** (x):\n  `main.py`, `core/a.py`.\n\n## Next\n"
    assert "`main.py`" in _frozen_bullet(frozen) and _frozen_bullet("no bullet") == ""
    assert len(_testpaths()) >= 2
