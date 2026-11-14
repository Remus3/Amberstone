"""S144-P-866 - seventeen pydocstyle layout and section rules are held at zero tree-wide.

None of D206, D207, D210, D211, D214, D215, D405, D406, D407, D408, D409, D410, D411, D412, D414, D416 or D418 is selected
by ruff.toml (it selects only E, F, I, UP, B and BLE) and no test named any of them. Measured 2026-11-13 with
``ruff check --isolated --target-version py39 --line-length 120 --select <rule>`` over every tracked ``.py``
(production and test code): 0 findings for each of the seventeen, one rule at a time and all together.
Their siblings are pinned elsewhere: D200 / D202 (S144-P-189), D208 (an earlier tree-wide zero ratchet), D300 and D419 (S144-P-332),
D402 (S144-P-639), D404 (S144-P-648), D413 (S144-P-661), D203 / D204 / D205 / D209 / D212 / D213 (census or
ratchet tests of this session).

The groups:
- indentation of a docstring body: D206 (tabs), D207 (under-indented), D211 (blank line before a class docstring),
  D210 (whitespace around the text);
- numpy-style section layout: D214, D215, D405, D406, D407, D408, D409, D410, D411, D412, D414, D416;
- D418 (a docstring on an ``@overload`` stub).

The baseline is empty on purpose and only shrinks: a new finding is a docstring in a layout the repo does not use,
fix the docstring. The run uses NO config (``--isolated``), so no ruff.toml ignore can hide a finding.
"""
from __future__ import annotations

import collections
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)

_RULES = (
    "D206", "D207", "D210", "D211", "D214", "D215", "D405", "D406",
    "D407", "D408", "D409", "D410", "D411", "D412", "D414", "D416", "D418",
)

# One snippet per rule that the rule MUST flag when run alone: a green tree is only evidence while the probe is live.
_BAD = {
    "D206": 'def f():\n\t"""Return one.\n\n\tMore.\n\t"""\n\treturn 1\n',
    "D207": 'def f():\n    """Return one.\n\n  More.\n    """\n    return 1\n',
    "D210": 'def f():\n    """ Return one. """\n    return 1\n',
    "D211": 'class C:\n\n    """Hold one."""\n',
    "D214": 'def f():\n    """Return one.\n\n      Returns:\n          int: one.\n    """\n    return 1\n',
    "D215": 'def f():\n    """Return one.\n\n    Returns\n      -------\n    int\n        one.\n    """\n    return 1\n',
    "D405": 'def f():\n    """Return one.\n\n    returns\n    -------\n    int\n        one.\n    """\n    return 1\n',
    "D406": 'def f():\n    """Return one.\n\n    Returns:\n    -------\n    int\n        one.\n    """\n    return 1\n',
    "D407": 'def f():\n    """Return one.\n\n    Returns\n    int\n        one.\n    """\n    return 1\n',
    "D408": 'def f():\n    """Return one.\n\n    Returns\n\n    -------\n    int\n        one.\n    """\n    return 1\n',
    "D409": 'def f():\n    """Return one.\n\n    Returns\n    ---\n    int\n        one.\n    """\n    return 1\n',
    "D410": (
        'def f():\n    """Return one.\n\n    Returns\n    -------\n    int\n        one.\n'
        "    Raises\n    ------\n    ValueError\n        no.\n    \"\"\"\n    return 1\n"
    ),
    "D411": 'def f():\n    """Return one.\n    Returns\n    -------\n    int\n        one.\n    """\n    return 1\n',
    "D412": (
        'def f():\n    """Return one.\n\n    Returns\n    -------\n\n    int\n        one.\n    """\n'
        "    return 1\n"
    ),
    "D414": 'def f():\n    """Return one.\n\n    Returns\n    -------\n    """\n    return 1\n',
    "D416": (
        'def f():\n    """Return one.\n\n    Returns\n    -------\n    int\n        one.\n\n'
        '    Args\n    ----\n    """\n    return 1\n'
    ),
    "D418": (
        "from typing import overload\n\n\n@overload\ndef f(a: int) -> int:\n    \"\"\"Return a.\"\"\"\n\n\n"
        "@overload\ndef f(a: str) -> str: ...\n\n\ndef f(a):\n    return a\n"
    ),
}

_GOOD = 'def f():\n    """Return one.\n\n    More.\n    """\n    return 1\n'


def _ruff(rules: tuple[str, ...], args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39",
         "--line-length", "120", "--no-fix", "--no-cache", "--output-format", "json",
         "--select", ",".join(rules), *args],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
    )
    # ruff exits 1 when it reports anything; 2 is a real failure.
    assert proc.returncode in (0, 1), proc.stderr[-400:]
    return json.loads(proc.stdout)


@pytest.fixture(scope="module")
def tree_findings() -> dict[str, dict[str, int]]:
    """rule -> {tracked file: count} over the whole tracked tree, one ruff run."""
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    assert len(tracked) > 100, "the tracked-file walk returned almost nothing"
    out: dict[str, collections.Counter] = {rule: collections.Counter() for rule in _RULES}
    for d in _ruff(_RULES, ["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in tracked:
            out[d["code"]][rel] += 1
    return {rule: dict(counts) for rule, counts in out.items()}


def test_every_rule_has_a_probe():
    assert set(_BAD) == set(_RULES)
    assert len(_RULES) == len(set(_RULES)) == 17


@pytest.mark.parametrize("rule", _RULES)
def test_rule_is_held_at_zero(rule, tree_findings):
    assert not tree_findings[rule], f"ruff {rule} findings, file: count: {tree_findings[rule]}"


@pytest.mark.parametrize("rule", _RULES)
def test_probe_is_live(rule):
    """The rule fires on its known-bad docstring, alone, and stays quiet on the conventional layout."""
    found = _ruff((rule,), ["--stdin-filename", "probe_mod.py", "-"], stdin=_BAD[rule])
    assert {d["code"] for d in found} == {rule}, found
    assert _ruff((rule,), ["--stdin-filename", "probe_mod.py", "-"], stdin=_GOOD) == []


def test_ruff_toml_selects_none_of_them():
    """If ruff.toml starts selecting one, ruff itself enforces it and this pin is redundant, so retire the row."""
    text = (REPO_ROOT / "ruff.toml").read_text(encoding="utf-8")
    selected = [rule for rule in _RULES if rule in text]
    assert not selected, f"ruff.toml now names {selected}: drop them from this ratchet"
    assert '"D"' not in text, "ruff.toml now selects the whole D family: retire this ratchet"
