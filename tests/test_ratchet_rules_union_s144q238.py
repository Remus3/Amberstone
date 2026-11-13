"""tools/ratchet_rules_union.py: one pass of every isolated ruff ratchet rule over a lane's touched files.

S144-Q-237 found six lane-introduced findings (PT012, SIM300, RUF005, F401, RUF043, PLC0414) that sat red for
several cycles: each is held at zero by a tree-wide ``ruff check --isolated`` ratchet test that no per-cycle
covering set ran. The helper reads the rule selections out of those ratchet tests (AST, never a hand list), runs
them over a set of files, and reports only findings that are NEW against a base ref, naming the ratchet test
files that hold each rule.

The extraction tests read the real tests/ tree, so a ratchet written in a shape the reader does not resolve fails
here instead of silently dropping out of the union. The probe tests run the real ruff.
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

from tools import ratchet_rules_union as rru

REPO_ROOT = Path(__file__).resolve().parent.parent
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# A ruff command list in a ratchet test spells "--isolated" as a list element. An independent text read (not the
# module's AST walk) so an extraction miss cannot hide by shrinking both sides.
_ISOLATED_ELEMENT = re.compile(r'"--isolated"\s*,')

# The six rules S144-Q-237 found escaped, each with a probe that trips it.
_ESCAPED_PROBES = {
    "PT012": (
        "import pytest\n\n\ndef test_x():\n    with pytest.raises(ValueError):\n"
        "        a = 1\n        raise ValueError(a)\n"
    ),
    "SIM300": "def f(x):\n    return 1 == x\n",
    "RUF005": "def f(a):\n    return (1,) + a\n",
    "F401": "import os\n",
    "RUF043": (
        'import pytest\n\n\ndef test_x():\n    with pytest.raises(ValueError, match="a.b"):\n'
        '        raise ValueError("a.b")\n'
    ),
    "PLC0414": "import os as os\n\nprint(os.sep)\n",
}
_PROBE_NAME = "tests/test_probe_s144q238.py"


@pytest.fixture(scope="module")
def table():
    return rru.collect(REPO_ROOT)


def _texts_with_isolated_list() -> set[str]:
    found = set()
    for path in sorted((REPO_ROOT / "tests").glob("*.py")):
        if _ISOLATED_ELEMENT.search(path.read_text(encoding="utf-8")):
            found.add(path.relative_to(REPO_ROOT).as_posix())
    return found


def test_every_ratchet_file_contributes_rules(table):
    expected = _texts_with_isolated_list()
    assert len(expected) > 0, "the text read found no ratchet file; its pattern is wrong"
    holders = {f for rules in table.groups.values() for files in rules.values() for f in files}
    missing = sorted(expected - holders)
    assert missing == [], f"ratchet files whose rule selection the reader did not resolve: {missing}"


def test_every_select_occurrence_resolves(table):
    assert table.unresolved == [], f"--select arguments the reader could not resolve: {table.unresolved}"


@pytest.mark.parametrize(("ratchet", "rule"), [
    ("tests/test_pt012_raises_block_ratchet_s144p184.py", "PT012"),
    ("tests/test_yoda_condition_test_code_ratchet_s144p166.py", "SIM300"),
    ("tests/test_ruf005_core_ratchet_s144p271.py", "RUF005"),
    ("tests/test_tests_unused_import_ratchet_s144q200.py", "F401"),
    ("tests/test_regex_match_and_implicit_optional_ratchet_s144p113.py", "RUF043"),
    ("tests/test_bug_class_lint_bundle_zero_ratchet_s144p319.py", "PLC0414"),
    ("tests/test_bugbear_gap_and_pie790_ratchet_s144p111.py", "B"),
    ("tests/test_bugbear_gap_and_pie790_ratchet_s144p111.py", "PIE790"),
    ("tests/test_a001_test_code_idiom_ratchet_s144p182.py", "A001"),
    ("tests/test_a001_test_code_idiom_ratchet_s144p182.py", "SIM110"),
])
def test_known_holder_is_read(table, ratchet, rule):
    assert (REPO_ROOT / ratchet).is_file(), ratchet
    holders = {f for rules in table.groups.values() for f in rules.get(rule, ())}
    assert ratchet in holders


def test_p111_ignores_stay_with_its_bugbear_selection(table):
    groups = [g for g, rules in table.groups.items()
              if "tests/test_bugbear_gap_and_pie790_ratchet_s144p111.py" in rules.get("B", ())]
    assert groups
    assert all({"B006", "B007", "B008", "B027", "B904"} <= set(g.ignore) for g in groups)


def test_flags_follow_the_ratchet(table):
    p184 = [g for g, rules in table.groups.items()
            if "tests/test_pt012_raises_block_ratchet_s144p184.py" in rules.get("PT012", ())]
    assert [g.line_length for g in p184] == [120]
    previews = [g for g in table.groups if g.preview]
    assert previews, "26 ratchet files pass --preview; the reader dropped the flag"


@pytest.mark.parametrize("rule", sorted(_ESCAPED_PROBES))
def test_escaped_rule_probe_is_caught_and_net_new(table, rule):
    source = _ESCAPED_PROBES[rule]
    found = rru.lint_source(source, _PROBE_NAME, table, REPO_ROOT)
    assert rule in {f.code for f in found}
    fresh = rru.net_new(source, "", _PROBE_NAME, table, REPO_ROOT)
    assert rule in {f.code for f in fresh}
    hit = next(f for f in fresh if f.code == rule)
    assert hit.holders, "a finding must name the ratchet test that holds its rule"


@pytest.mark.parametrize("rule", sorted(_ESCAPED_PROBES))
def test_a_finding_already_on_the_base_is_not_net_new(table, rule):
    source = _ESCAPED_PROBES[rule]
    assert rru.net_new(source, source, _PROBE_NAME, table, REPO_ROOT) == []


def test_preview_only_rule_runs_with_preview(table):
    preview_only = rru.preview_only_rules(table)
    assert preview_only, "no preview-only rule in the union; pick another probe"
    rule = min(preview_only)
    assert any(rule in rules for g, rules in table.groups.items() if g.preview)
    assert not any(rule in rules for g, rules in table.groups.items() if not g.preview)


def test_preview_only_probe_is_caught(table):
    # PLW1514 (open without encoding) is a preview rule in the pinned ruff; held only by --preview ratchets.
    assert "PLW1514" in rru.preview_only_rules(table)
    source = 'def f():\n    with open("x") as fh:\n        return fh.read()\n'
    assert "PLW1514" in {f.code for f in rru.lint_source(source, "pkg/mod.py", table, REPO_ROOT)}


def test_extract_reads_dict_keys_join_params_and_call_args(tmp_path):
    source = (
        "import subprocess, sys\n"
        "_PROBES = {'PT012': 'x', 'SIM300': 'y'}\n"
        "_RULES = ','.join(_PROBES)\n"
        "_IGN = 'B008'\n"
        "def _ruff(rules, args):\n"
        "    return subprocess.run([sys.executable, '-m', 'ruff', 'check', '--isolated', '--preview',\n"
        "                           '--line-length', '120', '--select', rules, *args])\n"
        "def _plain(args):\n"
        "    return subprocess.run(['ruff', 'check', '--isolated', *args])\n"
        "def test_a():\n"
        "    _ruff(_RULES, ['.'])\n"
        "    _ruff('F401', ['.'])\n"
        "    _plain(['--select', 'B', '--ignore', _IGN, '.'])\n"
        "    _plain(['--select=RUF005', '.'])\n"
    )
    occurrences, unresolved = rru.extract_source(source, rru.known_codes())
    assert unresolved == []
    by_rule = {}
    for group, rules in occurrences:
        for rule in rules:
            by_rule.setdefault(rule, set()).add(group)
    assert set(by_rule) == {"PT012", "SIM300", "F401", "B", "RUF005"}
    assert all(g.preview and g.line_length == 120 for r in ("PT012", "SIM300", "F401") for g in by_rule[r])
    assert {g.ignore for g in by_rule["B"]} == {("B008",)}


def test_extract_reports_an_unresolvable_select():
    source = (
        "import subprocess\n"
        "def _ruff(rules):\n"
        "    return subprocess.run(['ruff', 'check', '--isolated', '--select', rules])\n"
        "def test_a(rules_from_somewhere):\n"
        "    _ruff(rules_from_somewhere)\n"
    )
    _, unresolved = rru.extract_source(source, rru.known_codes())
    assert unresolved


def _git(repo: Path, *args: str, env: dict | None = None) -> str:
    # Never inherit a hook's GIT_DIR / GIT_WORK_TREE / GIT_INDEX_FILE: they would point these calls at the real repo.
    clean = {k: v for k, v in (os.environ if env is None else env).items() if k not in rru._GIT_SCOPE_VARS}
    proc = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True, timeout=60,
                          env=clean, creationflags=_NO_WINDOW)
    return proc.stdout.strip()


def _commit_base(repo: Path, files: dict[str, str]) -> None:
    """Commit FILES as refs/heads/main with plumbing only (no hooks, no config write)."""
    _git(repo, "init", "-q")
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_bytes(text.encode("ascii"))
        _git(repo, "add", name)
    tree = _git(repo, "write-tree")
    env = dict(os.environ, GIT_AUTHOR_NAME="probe", GIT_AUTHOR_EMAIL="probe@example.invalid",
               GIT_COMMITTER_NAME="probe", GIT_COMMITTER_EMAIL="probe@example.invalid")
    sha = _git(repo, "commit-tree", tree, "-m", "base", env=env)
    _git(repo, "symbolic-ref", "HEAD", "refs/heads/main")
    _git(repo, "update-ref", "refs/heads/main", sha)


def test_cli_reports_net_new_against_the_base(tmp_path, capsys):
    _commit_base(tmp_path, {"pkg/mod.py": "X = 1\n"})
    (tmp_path / "pkg" / "mod.py").write_bytes(b"import os\n\nX = 1\n")
    (tmp_path / "pkg" / "new.py").write_bytes(b"def f(x):\n    return 1 == x\n")
    rc = rru.main(["--repo", str(tmp_path), "--base", "main"])
    out = capsys.readouterr().out
    assert rc == 1
    assert "pkg/mod.py:1:" in out
    assert "F401" in out
    assert "pkg/new.py:2:" in out
    assert "SIM300" in out
    assert "tests/test_tests_unused_import_ratchet_s144q200.py" in out
    confirm = [line for line in out.splitlines() if line.startswith("confirm: python -m pytest ")]
    assert len(confirm) == 1
    assert "tests/test_tests_unused_import_ratchet_s144q200.py" in confirm[0].split()
    assert "tests/test_yoda_condition_test_code_ratchet_s144p166.py" in confirm[0].split()


def test_cli_passes_when_findings_were_already_on_the_base(tmp_path, capsys):
    _commit_base(tmp_path, {"pkg/mod.py": "import os\n\nX = 1\n"})
    (tmp_path / "pkg" / "mod.py").write_bytes(b"import os\n\nX = 2\n")
    rc = rru.main(["--repo", str(tmp_path), "--base", "main"])
    out = capsys.readouterr().out
    assert rc == 0, out
    assert "0 net-new" in out


def test_cli_explicit_path_and_all_mode(tmp_path, capsys):
    _commit_base(tmp_path, {"pkg/mod.py": "import os\n"})
    rc = rru.main(["--repo", str(tmp_path), "--base", "main", "--all", "pkg/mod.py"])
    out = capsys.readouterr().out
    assert rc == 1
    assert "F401" in out


def test_cli_unknown_base_is_a_usage_error(tmp_path, capsys):
    _commit_base(tmp_path, {"pkg/mod.py": "X = 1\n"})
    rc = rru.main(["--repo", str(tmp_path), "--base", "no-such-ref-q238"])
    assert rc == 2
    assert "no-such-ref-q238" in capsys.readouterr().err
