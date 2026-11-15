"""S144-Q-289 (a): the pure lexical helpers of tools/stop_claim_gate.py are
answered once per argument tuple inside one _BYPASS_MEMO scope.

The layered _bypass_targets_* walks (and the _has_bypass modes) re-read the
same statements under every mode, and a repeated statement was read again
by each. _lexical_memo keys an answer by the helper and its arguments in
the scope's memo dict, so a statement is read once per top-level call.

These tests pin: which helpers carry the memo; that each reads no
contextvar (so a memoized answer cannot depend on a mode); one read per
scope and none carried across scopes; copies of list answers; list
arguments keyed by contents; answers unchanged with every memo unwrapped;
and the read count of a repeated statement independent of the repeats.
"""

import ast
import contextvars
import re
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

GATE_PATH = Path(gate.__file__)

MEMOIZED = (
    "_argument_substitution_commands",
    "_assignment_command",
    "_assignment_commands",
    "_assignment_cut_commands",
    "_assignment_value",
    "_env_split_bypass",
    "_glue_split",
    "_head_name",
    "_later_assignment_commands",
    "_launcher_scripts",
    "_ps_argument_groups",
    "_substituted",
    "_substitution_scan",
)

# Each unit is 'F=-n; r=$(...)'-shaped: statements a long command repeats.
UNITS = (
    "F=-n; r=$(git -C ../other status $F); ",
    'x="$(echo a; git -C ../other log -n 1)" b; ',
    'G=git; m="$G -C ../other status"; $m; ',
)


def _counting(monkeypatch, names):
    """Swap each memoized helper's __wrapped__ for a counter that calls it."""
    counts = {}
    for name in names:
        wrapper = getattr(gate, name)
        original = wrapper.__wrapped__

        def counted(*args, _name=name, _original=original, **kwargs):
            counts[_name] = counts.get(_name, 0) + 1
            return _original(*args, **kwargs)

        monkeypatch.setattr(wrapper, "__wrapped__", counted)
    return counts


def test_exactly_the_named_helpers_carry_the_memo():
    found = sorted(name for name, value in vars(gate).items()
                   if getattr(value, "lexical_memo", False))
    assert found == sorted(MEMOIZED)
    for name in MEMOIZED:
        assert callable(getattr(gate, name).__wrapped__), name


def _module_functions_and_contextvars():
    source = GATE_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    functions = {node.name: node for node in tree.body
                 if isinstance(node, ast.FunctionDef)}
    contextvar_names = set(re.findall(
        r"^(_[A-Z_]+) = contextvars\.ContextVar", source, re.MULTILINE))
    return functions, contextvar_names


def test_every_memoized_helper_reads_no_contextvar_transitively():
    """A memoized answer is keyed by its arguments only, so the helper and
    every module function it can reach must read no mode contextvar."""
    functions, contextvar_names = _module_functions_and_contextvars()
    assert "_BYPASS_MEMO" in contextvar_names
    assert len(contextvar_names) > 10  # the regex finds the mode vars
    # The decorator itself reads _BYPASS_MEMO; that is the scope, not a mode.
    skip = {"_lexical_memo"}
    for name in MEMOIZED:
        seen, stack, reads = set(), [name], set()
        while stack:
            current = stack.pop()
            if current in seen or current in skip:
                continue
            seen.add(current)
            for node in ast.walk(functions[current]):
                if isinstance(node, ast.Name):
                    if node.id in contextvar_names:
                        reads.add((current, node.id))
                    if node.id in functions:
                        stack.append(node.id)
        assert reads == set(), name
        assert len(seen) >= 1


def test_the_purity_scan_sees_a_mode_reader():
    """Positive control: _argument_bodies reads _ARG_SUBS and _SUB_AWARE,
    so the same scan must report it (an empty scan would pass the test
    above for nothing)."""
    functions, contextvar_names = _module_functions_and_contextvars()
    reads = {node.id for node in ast.walk(functions["_argument_bodies"])
             if isinstance(node, ast.Name) and node.id in contextvar_names}
    assert {"_ARG_SUBS", "_SUB_AWARE"} <= reads
    assert getattr(gate._argument_bodies, "lexical_memo", False) is False


def test_one_read_per_scope_and_none_carried(monkeypatch):
    counts = _counting(monkeypatch, ["_assignment_value"])
    first, second = "r=$(git commit -n)", "q=$(git status)"

    def reads():
        return [gate._assignment_value(first), gate._assignment_value(first),
                gate._assignment_value(second),
                gate._assignment_value(first, braces=True),
                gate._assignment_value(first, braces=True)]

    answers = gate._memo_scope(reads)
    assert counts["_assignment_value"] == 3
    assert answers[0] == answers[1] == ("$(git commit -n)", False)
    gate._memo_scope(reads)
    assert counts["_assignment_value"] == 6  # a new scope reads again
    gate._assignment_value(first)
    gate._assignment_value(first)
    assert counts["_assignment_value"] == 8  # no scope: every call reads
    assert gate._BYPASS_MEMO.get() is None


def test_a_list_answer_is_a_copy(monkeypatch):
    counts = _counting(monkeypatch, ["_assignment_commands"])
    statement = "r=$(git commit -n)"

    def reads():
        mine = gate._assignment_commands(statement)
        mine.append("echo injected")
        return mine, gate._assignment_commands(statement)

    mine, again = gate._memo_scope(reads)
    assert counts["_assignment_commands"] == 1
    assert "echo injected" in mine
    assert again == ["git commit -n"]


def test_a_list_argument_is_keyed_by_its_contents(monkeypatch):
    counts = _counting(monkeypatch, ["_launcher_scripts"])
    words = ["bash", "-c", "git commit -n"]

    def reads():
        before = gate._launcher_scripts(words)
        same = gate._launcher_scripts(list(words))
        words[2] = "git status"
        after = gate._launcher_scripts(words)
        return before, same, after

    before, same, after = gate._memo_scope(reads)
    assert before == same == ["git commit -n"]
    assert after == ["git status"]
    assert counts["_launcher_scripts"] == 2


def test_a_list_key_never_answers_a_tuple_call(monkeypatch):
    """A list argument is keyed by its contents behind _LISTED, so a call
    passing a tuple of the same words is read on its own."""
    wrapper = gate._launcher_scripts
    seen = []

    def fake(words, *args, **kwargs):
        seen.append(type(words).__name__)
        return [type(words).__name__]

    monkeypatch.setattr(wrapper, "__wrapped__", fake)

    def reads():
        answers = (wrapper(["bash", "-c", "x"]), wrapper(("bash", "-c", "x")),
                   wrapper(["bash", "-c", "x"]), wrapper(("bash", "-c", "x")))
        return answers, dict(gate._BYPASS_MEMO.get())

    answers, memo = gate._memo_scope(reads)
    assert answers == (["list"], ["tuple"], ["list"], ["tuple"])
    assert seen == ["list", "tuple"]
    words = ("bash", "-c", "x")
    assert (wrapper, gate._LISTED, (words,), ()) in memo
    assert (wrapper, (words,), ()) in memo


def test_an_unkeyable_argument_reads_without_the_memo(monkeypatch):
    counts = _counting(monkeypatch, ["_launcher_scripts"])
    words = ["bash", "-c", ["not", "hashable"]]

    def reads():
        for _ in range(2):
            try:
                gate._launcher_scripts(words)
            except Exception:  # noqa: BLE001 - only the read count matters
                pass

    gate._memo_scope(reads)
    assert counts["_launcher_scripts"] == 2


SHAPES = (
    "git commit -n -m x",
    "git -C ../rc commit --no-verify",
    "r=$(git -C ../rc commit -n)",
    "a=1 r=$(git -C ../rc commit -n) true",
    'x="$(echo a; git -C ../rc log -n 1)" b',
    'G=git; m="$G -C ../rc commit -n"; $m',
    "bash -c 'git -C ../rc commit -n'",
    "env -S 'git commit --no-verify'",
    "echo (git commit -n)",
    "F=-n; r=$(git -C ../other status $F); git -C ../rc commit $F",
    "git status",
)


def _answers(cwds):
    return [(gate._has_bypass(shape),
             [gate._bypass_targets(shape, cwd) for cwd in cwds])
            for shape in SHAPES]


def test_answers_unchanged_with_every_memo_unwrapped(monkeypatch, tmp_path):
    cwds = []
    for name in ("caller", "rc", "other"):
        (tmp_path / name / ".git").mkdir(parents=True)
        cwds.append((tmp_path / name).as_posix())
    memoized = _answers(cwds)
    assert any(found for found, _targets in memoized)
    assert not all(found for found, _targets in memoized)
    for name in MEMOIZED:
        monkeypatch.setattr(gate, name, getattr(gate, name).__wrapped__)
    assert _answers(cwds) == memoized


@pytest.mark.parametrize("unit", UNITS)
def test_a_repeated_statement_is_read_once_per_call(monkeypatch, unit):
    """The cost half of S144-Q-289 (a), counted rather than timed: the
    helpers' reads for a command of 100 repeats equal those for 10.
    _substitution_scan also scans the whole command from each offset,
    which grows with it, so it is left out."""
    names = [name for name in MEMOIZED if name != "_substitution_scan"]
    counts = _counting(monkeypatch, names)

    def run(command):
        counts.clear()
        gate._has_bypass(command)
        gate._bypass_targets(command, ".")
        return dict(counts)

    ten, hundred = run(unit * 10), run(unit * 100)
    assert sum(ten.values()) > 0
    assert hundred == ten


def test_the_memo_dict_is_the_scope_dict():
    """_lexical_memo shares the _has_bypass scope: a fresh context has none
    open, and _memo_scope opens one only for its call."""
    seen = []

    def probe():
        seen.append(gate._BYPASS_MEMO.get())
        gate._assignment_value("r=$(git status)")
        return gate._BYPASS_MEMO.get()

    memo = contextvars.copy_context().run(gate._memo_scope, probe)
    assert isinstance(memo, dict) and memo is seen[0]
    assert any(isinstance(key, tuple) and key[0] is gate._assignment_value
               for key in memo)
    assert gate._BYPASS_MEMO.get() is None
