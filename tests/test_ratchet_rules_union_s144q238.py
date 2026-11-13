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

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

from tools import ratchet_rules_union as rru

REPO_ROOT = Path(__file__).resolve().parent.parent
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# A ruff command list in a ratchet test spells "--isolated" as a list element. An independent text read (not the
# module's AST walk) so an extraction miss cannot hide by shrinking both sides. Either quote, and any position in the
# list, the last included (S144-Q-240 (b): the old pattern needed a double quote and a following comma).
_ISOLATED_ELEMENT = re.compile(r"""(["'])--isolated\1\s*[,\])]""")
# This file's own synthetic ratchet sources are string constants, not command lists; they match the text read but
# hold no rule, so the scan skips this file.
_SELF = Path(__file__).resolve().relative_to(REPO_ROOT).as_posix()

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
        rel = path.relative_to(REPO_ROOT).as_posix()
        if rel != _SELF and _ISOLATED_ELEMENT.search(path.read_text(encoding="utf-8")):
            found.add(rel)
    return found


@pytest.mark.parametrize(("text", "hit"), [
    ('["ruff", "check", "--isolated", "--select", "F"]', True),
    ("['ruff', 'check', '--isolated', '--select', 'F']", True),
    ('["ruff", "check", "--select", "F", "--isolated"]', True),
    ("('ruff', 'check', '--select', 'F', '--isolated')", True),
    ('["ruff", "check", "--isolated" ,"--select", "F"]', True),
    ('assert "--isolated" in cmd', False),
    ("""["ruff", "--isolated']""", False),
])
def test_isolated_element_pattern_reads_both_quotes_and_last_position(text, hit):
    # S144-Q-240 (b): the old r'"--isolated"\s*,' missed the single-quoted and last-in-list rows above.
    assert bool(_ISOLATED_ELEMENT.search(text)) is hit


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


def _groups_by_rule(source: str) -> dict[str, set]:
    occurrences, unresolved = rru.extract_source(source, rru.known_codes())
    assert unresolved == []
    by_rule: dict[str, set] = {}
    for group, rules in occurrences:
        for rule in rules:
            by_rule.setdefault(rule, set()).add(group)
    return by_rule


def test_select_passed_to_a_helper_takes_that_helpers_flags():
    # S144-Q-240 (c): two helpers, one with --preview / --line-length / --ignore and one plain. The old reader gave a
    # select list outside the isolated list the file-wide OR / union, so F401 (passed to the plain helper) ran
    # under --preview, line length 120 and ignore B008, flags its ratchet never passes.
    source = (
        "import subprocess\n"
        "def _plain(args):\n"
        "    return subprocess.run(['ruff', 'check', '--isolated', *args])\n"
        "def _wide(args):\n"
        "    return subprocess.run(['ruff', 'check', '--isolated', '--preview', '--line-length', '120',\n"
        "                           '--ignore', 'B008', *args])\n"
        "def test_a():\n"
        "    _plain(['--select', 'F401', '.'])\n"
        "    _wide(['--select', 'B', '.'])\n"
        "    _plain(args=['--select=SIM300', '.'])\n"
    )
    by_rule = _groups_by_rule(source)
    assert by_rule["F401"] == {rru.Group(False, None, ())}
    assert by_rule["SIM300"] == {rru.Group(False, None, ())}
    assert by_rule["B"] == {rru.Group(True, 120, ("B008",))}


def test_select_reaching_its_isolated_list_through_a_wrapper_takes_the_inner_flags():
    # The followed lists are PLAIN while another helper is wide, so the file-wide OR / union (--preview, ignore E501)
    # cannot pass for them: F401 reaches the plain list one hop through _scan, PLW1514 two hops through _deep, so a
    # reader that stops after one hop falls back to the OR for PLW1514 and fails.
    source = (
        "import subprocess\n"
        "def _ruff(args):\n"
        "    return subprocess.run(['ruff', 'check', '--isolated', *args])\n"
        "def _scan(args):\n"
        "    return _ruff([*args, 'tests'])\n"
        "def _mid(args):\n"
        "    return _ruff(args)\n"
        "def _deep(args):\n"
        "    return _mid([*args, 'tests'])\n"
        "def _wide(args):\n"
        "    return subprocess.run(['ruff', 'check', '--isolated', '--preview', '--ignore', 'E501', *args])\n"
        "def test_a():\n"
        "    _scan(['--select', 'F401'])\n"
        "    _deep(['--select', 'PLW1514'])\n"
        "    _wide(['--select', 'B'])\n"
    )
    by_rule = _groups_by_rule(source)
    assert by_rule["F401"] == {rru.Group(False, None, ())}
    assert by_rule["PLW1514"] == {rru.Group(False, None, ())}
    assert by_rule["B"] == {rru.Group(True, None, ("E501",))}


def test_an_attribute_call_is_not_bound_to_a_same_named_in_file_function():
    # S144-Q-242 (a): `audit.run(args)` is not the in-file `def run`. The old reader matched calls by bare name, so
    # _scan followed audit.run into the wide `run` and F401 took --preview and ignore B008 on top of _ruff's plain list.
    source = (
        "import subprocess\n"
        "def run(args):\n"
        "    return subprocess.run(['ruff', 'check', '--isolated', '--preview', '--ignore', 'B008', *args])\n"
        "def _ruff(args):\n"
        "    return subprocess.run(['ruff', 'check', '--isolated', *args])\n"
        "def _scan(args, audit):\n"
        "    audit.run(args)\n"
        "    return _ruff([*args, 'tests'])\n"
        "def test_a(audit):\n"
        "    _scan(['--select', 'F401'], audit)\n"
        "    run(['--select', 'B'])\n"
    )
    by_rule = _groups_by_rule(source)
    assert by_rule["F401"] == {rru.Group(False, None, ())}
    assert by_rule["B"] == {rru.Group(True, None, ("B008",))}


def test_a_self_method_helper_is_followed_with_self_skipped():
    # A `self.` call is the one attribute form that names an in-file function; its first parameter is self, so the
    # select binds to the parameter after it.
    source = (
        "import subprocess\n"
        "class TestRatchet:\n"
        "    def _ruff(self, args):\n"
        "        return subprocess.run(['ruff', 'check', '--isolated', *args])\n"
        "    def _scan(self, args):\n"
        "        return self._ruff([*args, 'tests'])\n"
        "    def _wide(self, args):\n"
        "        return subprocess.run(['ruff', 'check', '--isolated', '--preview', *args])\n"
        "    def test_a(self):\n"
        "        self._scan(['--select', 'F401'])\n"
        "        self._wide(['--select', 'B'])\n"
    )
    by_rule = _groups_by_rule(source)
    assert by_rule["F401"] == {rru.Group(False, None, ())}
    assert by_rule["B"] == {rru.Group(True, None, ())}


def test_param_values_bind_past_self_and_ignore_other_objects_calls():
    # The same-root sibling in _param_values: the old binder zipped `self` with a method call's first argument (so
    # `rules` got nothing and the select read as unresolved) and bound `other._plain(...)` to the in-file `_plain`,
    # adding SIM300 to a select its ratchet never passes.
    source = (
        "import subprocess\n"
        "def _plain(rules):\n"
        "    return subprocess.run(['ruff', 'check', '--isolated', '--select', rules, '.'])\n"
        "class TestRatchet:\n"
        "    def ruff(self, rules):\n"
        "        return subprocess.run(['ruff', 'check', '--isolated', '--select', rules, '.'])\n"
        "    def test_a(self, other):\n"
        "        self.ruff('F401')\n"
        "        _plain('B')\n"
        "        other._plain('SIM300')\n"
    )
    assert set(_groups_by_rule(source)) == {"F401", "B"}


def test_wrapper_search_follows_only_the_callee_that_receives_the_select():
    # S144-Q-242 (b): _scan calls _setup (an unrelated isolated list, passed an argument but not the select) and
    # _ruff (which gets the select). The old reader merged every callee at one depth, so F401 took _setup's
    # --preview and ignore E501.
    # _scan2 reaches _ruff through a local name, which must still be followed.
    source = (
        "import subprocess\n"
        "def _ruff(args):\n"
        "    return subprocess.run(['ruff', 'check', '--isolated', *args])\n"
        "def _setup(path):\n"
        "    return subprocess.run(['ruff', 'check', '--isolated', '--preview', '--ignore', 'E501', '--select', 'B',\n"
        "                           path])\n"
        "def _scan(args):\n"
        "    _setup('.')\n"
        "    return _ruff([*args, 'tests'])\n"
        "def _scan2(args):\n"
        "    _setup('.')\n"
        "    cmd = [*args, 'tests']\n"
        "    return _ruff(cmd)\n"
        "def test_a():\n"
        "    _scan(['--select', 'F401'])\n"
        "    _scan2(['--select', 'SIM300'])\n"
    )
    by_rule = _groups_by_rule(source)
    assert by_rule["F401"] == {rru.Group(False, None, ())}
    assert by_rule["SIM300"] == {rru.Group(False, None, ())}
    assert by_rule["B"] == {rru.Group(True, None, ("E501",))}


_PLAIN_AND_WIDE = (
    "import contextlib\n"
    "import subprocess\n"
    "def _ruff(args):\n"
    "    return subprocess.run(['ruff', 'check', '--isolated', *args])\n"
    "def _wide(args):\n"
    "    return subprocess.run(['ruff', 'check', '--isolated', '--preview', '--ignore', 'E501', *args])\n"
)


@pytest.mark.parametrize("wrapper", [
    "def _scan(args):\n    for cmd in (args, [*args, '--fix']):\n        _ruff(cmd)\n",
    "def _scan(args):\n    return [_ruff(cmd) for cmd in (args, [*args, '--fix'])]\n",
    "def _scan(args):\n    with contextlib.nullcontext(args) as cmd:\n        return _ruff(cmd)\n",
], ids=["for", "comprehension", "with-as"])
def test_wrapper_search_follows_names_bound_by_for_comprehension_and_with(wrapper):
    # S144-Q-243 (a): `cmd` is bound from the carried `args` by a for / comprehension / with-as target, not an
    # assignment. The old _derived_names read assignments only, so _scan's call of _ruff did not "receive" the select,
    # the search found no list and F401 fell back to the file-wide OR (--preview, ignore E501 from _wide).
    source = _PLAIN_AND_WIDE + wrapper + (
        "def test_a():\n"
        "    _scan(['--select', 'F401'])\n"
        "    _wide(['--select', 'B'])\n"
    )
    by_rule = _groups_by_rule(source)
    assert by_rule["F401"] == {rru.Group(False, None, ())}
    assert by_rule["B"] == {rru.Group(True, None, ("E501",))}


def test_a_class_qualified_method_call_is_followed_with_self_passed_explicitly():
    # S144-Q-243 (b): `TestRatchet._ruff(self, ...)` names the in-file class's method; self is an explicit argument,
    # so the select binds to the parameter after it. The old reader resolved only bare and self. calls, so F401 fell
    # back to the file-wide OR and the `rules` select (a value passed through TestRatchet.ruff) read as unresolved.
    source = (
        "import subprocess\n"
        "class TestRatchet:\n"
        "    def _ruff(self, args):\n"
        "        return subprocess.run(['ruff', 'check', '--isolated', *args])\n"
        "    def ruff(self, rules):\n"
        "        return subprocess.run(['ruff', 'check', '--isolated', '--select', rules, '.'])\n"
        "    def _scan(self, args):\n"
        "        return TestRatchet._ruff(self, [*args, 'tests'])\n"
        "    def _wide(self, args):\n"
        "        return subprocess.run(['ruff', 'check', '--isolated', '--preview', *args])\n"
        "    def test_a(self):\n"
        "        TestRatchet._ruff(self, ['--select', 'F401'])\n"
        "        TestRatchet._scan(self, ['--select', 'SIM300'])\n"
        "        TestRatchet.ruff(self, 'PLW1514')\n"
        "        self._wide(['--select', 'B'])\n"
    )
    by_rule = _groups_by_rule(source)
    assert by_rule["F401"] == {rru.Group(False, None, ())}
    assert by_rule["SIM300"] == {rru.Group(False, None, ())}
    assert by_rule["PLW1514"] == {rru.Group(False, None, ())}
    assert by_rule["B"] == {rru.Group(True, None, ())}


def test_a_qualified_call_of_a_name_that_is_not_an_in_file_class_stays_unbound():
    # Positive control for (b): `other._ruff(...)` and `Unknown._ruff(...)` are not in-file class methods, so they
    # still bind nothing (S144-Q-242 (a)) and the wide helper's flags reach no select through them.
    source = (
        "import subprocess\n"
        "class TestRatchet:\n"
        "    def _ruff(self, rules):\n"
        "        return subprocess.run(['ruff', 'check', '--isolated', '--preview', '--select', rules, '.'])\n"
        "    def test_a(self, other):\n"
        "        self._ruff('F401')\n"
        "        other._ruff('SIM300')\n"
        "        Unknown._ruff(self, 'B')\n"
    )
    assert set(_groups_by_rule(source)) == {"F401"}


def _slots(call_src: str, def_src: str) -> dict[str, set[str]]:
    import ast

    call = ast.parse(call_src, mode="eval").body
    fn = ast.parse(def_src).body[0]
    out: dict[str, set[str]] = {}
    for name, arg in rru._arg_slots(call, fn):
        out.setdefault(name, set()).add(ast.unparse(arg))
    return out


@pytest.mark.parametrize(("call_src", "expected"), [
    # x may land in p, q or *r: *a can expand to nothing.
    ("f(*a, x)", {"p": {"*a", "x"}, "q": {"*a", "x"}, "r": {"*a", "x"}}),
    # *b may land in p as well when *a is empty.
    ("f(*a, *b)", {"p": {"*a", "*b"}, "q": {"*a", "*b"}, "r": {"*a", "*b"}}),
    # y follows one plain argument, so it can never land in p.
    ("f(x, *a, y)", {"p": {"x"}, "q": {"*a", "y"}, "r": {"*a", "y"}}),
    # Positive control: no star, raw index binding.
    ("f(x, y, z)", {"p": {"x"}, "q": {"y"}, "r": {"z"}}),
], ids=["plain-after-star", "star-after-star", "plain-star-plain", "no-star"])
def test_arg_slots_after_a_starred_argument_bind_from_their_least_position(call_src, expected):
    # S144-Q-243 (c): an argument after a starred one was bound by its raw index (x at index 1 went to q only), but a
    # star can expand to zero items, so x can land in any parameter from the count of plain arguments before it.
    assert _slots(call_src, "def f(p, q, *r):\n    pass\n") == expected


def test_a_select_after_a_starred_argument_resolves_through_its_parameter():
    # (c) end to end: `_run(*extra, 'F401')` against `def _run(rules, *more)`. The raw index (1) is past the one
    # positional parameter, so the old binder sent 'F401' to *more only and the `rules` select read as unresolved.
    source = (
        "import subprocess\n"
        "def _run(rules, *more):\n"
        "    return subprocess.run(['ruff', 'check', '--isolated', '--select', rules, *more, '.'])\n"
        "def test_a():\n"
        "    extra = []\n"
        "    _run(*extra, 'F401')\n"
    )
    assert set(_groups_by_rule(source)) == {"F401"}


def test_a_classmethod_skips_cls_on_a_class_qualified_and_a_self_call():
    # S144-Q-244 (a): `T._run('F401')` against `@classmethod def _run(cls, rules)` passes cls implicitly. The old
    # binder skipped nothing on a class-qualified call, so 'F401' went to cls and the `rules` select read as
    # unresolved. The same root on a self. call: a classmethod whose first parameter is not named self / cls
    # (`klass`) was not skipped either. A staticmethod skips nothing either way (positive control).
    source = (
        "import subprocess\n"
        "class T:\n"
        "    @classmethod\n"
        "    def _run(cls, rules):\n"
        "        return subprocess.run(['ruff', 'check', '--isolated', '--select', rules, '.'])\n"
        "    @classmethod\n"
        "    def _k(klass, rules):\n"
        "        return subprocess.run(['ruff', 'check', '--isolated', '--select', rules, '.'])\n"
        "    @staticmethod\n"
        "    def _s(rules):\n"
        "        return subprocess.run(['ruff', 'check', '--isolated', '--select', rules, '.'])\n"
        "    @staticmethod\n"
        "    def _c(cls):\n"
        "        return subprocess.run(['ruff', 'check', '--isolated', '--select', cls, '.'])\n"
        "    def test_a(self):\n"
        "        T._run('F401')\n"
        "        self._k('B')\n"
        "        T._s('SIM300')\n"
        "        self._s('PLW1514')\n"
        "        self._c('RUF005')\n"
    )
    # _c's only parameter is NAMED cls but a staticmethod receives nothing implicitly, so 'RUF005' binds to it.
    assert set(_groups_by_rule(source)) == {"F401", "B", "SIM300", "PLW1514", "RUF005"}


def test_a_class_qualified_call_resolves_the_class_in_its_own_scope():
    # S144-Q-244 (b): two test functions each define a class T. The old method index was keyed by the short class
    # name, so both `T._run(...)` calls reached the LAST T and PLR0402 lost the --preview of the T beside it.
    source = (
        "import subprocess\n"
        "def test_a():\n"
        "    class T:\n"
        "        def _run(self, args):\n"
        "            return subprocess.run(['ruff', 'check', '--isolated', '--preview', *args])\n"
        "    T._run(T(), ['--select', 'PLR0402'])\n"
        "def test_b():\n"
        "    class T:\n"
        "        def _run(self, args):\n"
        "            return subprocess.run(['ruff', 'check', '--isolated', *args])\n"
        "    T._run(T(), ['--select', 'F401'])\n"
    )
    by_rule = _groups_by_rule(source)
    assert by_rule["PLR0402"] == {rru.Group(True, None, ())}
    assert by_rule["F401"] == {rru.Group(False, None, ())}


def test_self_calls_and_bare_names_resolve_in_their_own_scope():
    # The same-root siblings of (b): `self._ruff` and a bare `run(...)` were looked up by short name over the whole
    # file (last wins), so a second class's `_ruff` and a second test's nested `run` captured the first one's select.
    source = (
        "import subprocess\n"
        "class TestA:\n"
        "    def _ruff(self, args):\n"
        "        return subprocess.run(['ruff', 'check', '--isolated', '--preview', *args])\n"
        "    def test_a(self):\n"
        "        self._ruff(['--select', 'PLR0402'])\n"
        "class TestB:\n"
        "    def _ruff(self, args):\n"
        "        return subprocess.run(['ruff', 'check', '--isolated', *args])\n"
        "    def test_b(self):\n"
        "        self._ruff(['--select', 'F401'])\n"
        "def test_c():\n"
        "    def run(args):\n"
        "        return subprocess.run(['ruff', 'check', '--isolated', '--ignore', 'E501', *args])\n"
        "    run(['--select', 'SIM300'])\n"
        "def test_d():\n"
        "    def run(args):\n"
        "        return subprocess.run(['ruff', 'check', '--isolated', *args])\n"
        "    run(['--select', 'B'])\n"
    )
    by_rule = _groups_by_rule(source)
    assert by_rule["PLR0402"] == {rru.Group(True, None, ())}
    assert by_rule["F401"] == {rru.Group(False, None, ())}
    assert by_rule["SIM300"] == {rru.Group(False, None, ("E501",))}
    assert by_rule["B"] == {rru.Group(False, None, ())}


def test_a_self_call_of_an_inherited_method_still_resolves_by_name():
    # Positive control for the scoped lookup: TestC inherits _ruff from an in-file base, so the enclosing class has
    # no _ruff and the call falls back to the name lookup. Without that fallback F401 would take the file-wide OR
    # (--preview from _wide) instead of Base._ruff's plain list.
    source = (
        "import subprocess\n"
        "class Base:\n"
        "    def _ruff(self, args):\n"
        "        return subprocess.run(['ruff', 'check', '--isolated', *args])\n"
        "def _wide(args):\n"
        "    return subprocess.run(['ruff', 'check', '--isolated', '--preview', *args])\n"
        "class TestC(Base):\n"
        "    def test_c(self):\n"
        "        self._ruff(['--select', 'F401'])\n"
        "        _wide(['--select', 'B'])\n"
    )
    by_rule = _groups_by_rule(source)
    assert by_rule["F401"] == {rru.Group(False, None, ())}
    assert by_rule["B"] == {rru.Group(True, None, ())}


@pytest.mark.parametrize("tail", [
    "def _scan(args, key):\n"
    "    d = {}\n"
    "    d[key] = args\n"
    "    _wide(key)\n"
    "    return _ruff(d[key])\n"
    "def test_a():\n"
    "    _scan(['--select', 'F401'], 'k')\n"
    "    _wide(['--select', 'B'])\n",
    "class TestS:\n"
    "    def _scan(self, args):\n"
    "        self.cmd = args\n"
    "        _wide(self.path)\n"
    "        return _ruff(self.cmd)\n"
    "    def test_a(self):\n"
    "        self._scan(['--select', 'F401'])\n"
    "        _wide(['--select', 'B'])\n",
], ids=["subscript-index", "attribute-owner"])
def test_wrapper_search_does_not_carry_a_subscript_index_or_a_sibling_attribute(tail):
    # S144-Q-244 (c): `d[key] = args` puts the select in d, not in key, and `self.cmd = args` puts it in self.cmd,
    # not in self.path. The old _derived_names carried every name inside the target (key; self), so the call of
    # _wide "received" the select and F401 took _wide's --preview and ignore E501 on top of _ruff's plain list.
    by_rule = _groups_by_rule(_PLAIN_AND_WIDE + tail)
    assert by_rule["F401"] == {rru.Group(False, None, ())}
    assert by_rule["B"] == {rru.Group(True, None, ("E501",))}


def test_wrapper_search_follows_the_object_that_holds_a_carried_attribute():
    # Positive control for (c): `opts.cmd = args` then `_ruff(opts)` passes the select inside opts, so the call is
    # still followed (a whole-object pass of a carried attribute's owner) and F401 keeps _ruff's plain list instead
    # of the file-wide OR.
    source = (
        "import subprocess\n"
        "import types\n"
        "def _ruff(o):\n"
        "    return subprocess.run(['ruff', 'check', '--isolated', *o.cmd])\n"
        "def _wide(args):\n"
        "    return subprocess.run(['ruff', 'check', '--isolated', '--preview', *args])\n"
        "def _scan(args):\n"
        "    opts = types.SimpleNamespace()\n"
        "    opts.cmd = args\n"
        "    return _ruff(opts)\n"
        "def test_a():\n"
        "    _scan(['--select', 'F401'])\n"
        "    _wide(['--select', 'B'])\n"
    )
    by_rule = _groups_by_rule(source)
    assert by_rule["F401"] == {rru.Group(False, None, ())}
    assert by_rule["B"] == {rru.Group(True, None, ())}


def test_select_not_passed_to_a_known_helper_keeps_the_file_wide_flags():
    # No helper to follow (the list is bound to a name first): the file-wide OR / union stays the fallback.
    source = (
        "import subprocess\n"
        "def test_a():\n"
        "    extra = ['--select', 'F401', '.']\n"
        "    subprocess.run(['ruff', 'check', '--isolated', '--preview', *extra])\n"
    )
    assert _groups_by_rule(source)["F401"] == {rru.Group(True, None, ())}


def _inert_rule() -> str:
    """A rule the RUNNING ruff marks preview, so selecting it without --preview has no effect."""
    preview = rru._rule_index()[1]
    # Every ruff the tree has run (0.15.x, 0.17.x) marks rules preview; an empty set means the index read broke, so
    # fail rather than skip (tests/test_skip_condition_hygiene.py: a skip must gate on an absent capability).
    assert preview, "ruff rule --all listed no preview rule; the index read is broken"
    return min(preview)


def test_lint_source_surfaces_a_selection_ruff_ignored():
    # S144-Q-240 (a): ruff prints "Selection `X` has no effect because preview is not enabled" on stderr and runs
    # nothing for X; the old lint_source dropped stderr, so an inert rule read as "0 net-new".
    rule = _inert_rule()
    table = rru.Table(groups={rru.Group(False, None, ()): {rule: {"tests/x.py"}, "F401": {"tests/y.py"}}})
    warnings: set[str] = set()
    found = rru.lint_source("import os\n", "pkg/mod.py", table, REPO_ROOT, warnings=warnings)
    assert "F401" in {f.code for f in found}
    assert any(rule in w for w in warnings), warnings
    assert rru.inert_rules(warnings) == {rule}


def test_lint_source_with_preview_reports_no_inert_rule():
    rule = _inert_rule()
    table = rru.Table(groups={rru.Group(True, None, ()): {rule: {"tests/x.py"}}})
    warnings: set[str] = set()
    rru.lint_source("X = 1\n", "pkg/mod.py", table, REPO_ROOT, warnings=warnings)
    assert rru.inert_rules(warnings) == set()


def test_rule_index_skips_rules_ruff_lists_without_a_code(monkeypatch):
    # S144-Q-240: ruff 0.17.2 `rule --all` carries two rows with "code": null; a None in known_codes() crashed
    # _is_rule (None.startswith) and with it every extraction, lint and CLI run under the CI-pinned ruff line.
    rows = [
        {"code": "F401", "preview": False},
        {"code": None, "name": "pytest-fixture-autouse", "preview": True},
        {"code": "PLW1514", "preview": True},
        {"name": "no-code-key", "preview": True},
    ]
    fake = subprocess.CompletedProcess([], 0, stdout=json.dumps(rows), stderr="")
    monkeypatch.setattr(rru, "_run", lambda *a, **k: fake)
    rru._rule_index.cache_clear()
    try:
        codes, preview = rru._rule_index()
        assert codes == {"F401", "PLW1514"}
        assert preview == {"PLW1514"}
        for _ in range(3):
            assert not rru._is_rule("ZZZ", codes)
        assert rru._is_rule("F", codes)
    finally:
        rru._rule_index.cache_clear()


def test_inert_rules_parses_ruff_warning_lines():
    lines = {
        "warning: Selection `PLE0304` has no effect because preview is not enabled.",
        "warning: Selection `RUF036` has no effect because preview is not enabled.",
        "warning: Rule `X999` is deprecated.",
    }
    assert rru.inert_rules(lines) == {"PLE0304", "RUF036"}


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


def test_cli_prints_ruff_warnings_and_names_the_inert_rules(tmp_path, capsys, monkeypatch):
    rule = _inert_rule()
    table = rru.Table(groups={rru.Group(False, None, ()): {rule: {"tests/x.py"}, "F401": {"tests/y.py"}}})
    monkeypatch.setattr(rru, "collect", lambda root=rru.ROOT, codes=None: table)
    _commit_base(tmp_path, {"pkg/mod.py": "X = 1\n"})
    (tmp_path / "pkg" / "mod.py").write_bytes(b"X = 2\n")
    rc = rru.main(["--repo", str(tmp_path), "--base", "main"])
    captured = capsys.readouterr()
    assert rc == 0, captured.out
    assert f"Selection `{rule}` has no effect" in captured.err
    assert f"ruff ran 1 selected rule(s) as no-ops: {rule}" in captured.err


def test_cli_unknown_base_is_a_usage_error(tmp_path, capsys):
    _commit_base(tmp_path, {"pkg/mod.py": "X = 1\n"})
    rc = rru.main(["--repo", str(tmp_path), "--base", "no-such-ref-q238"])
    assert rc == 2
    assert "no-such-ref-q238" in capsys.readouterr().err
