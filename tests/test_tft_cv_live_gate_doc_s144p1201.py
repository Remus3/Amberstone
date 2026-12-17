"""tools/tft_cv_accuracy.py says who applies the live SHOW gate (S144-P-1201).

docs/TFT_PROGRAM.md section 3.4 sets the SHOW gate in two halves: corpus
accuracy >= 0.98 AND live accuracy >= 0.95 over 3 matches. The harness applies
the corpus half in ``verdict`` (``SHOW_ACCURACY``) and keeps the live value as
``LIVE_SHOW_ACCURACY``. Since the harness landed (8a65f1d2eb, TFT-06) its
module docstring said the live half "is measured per match elsewhere", and the
constant's comment said "measured per match, not here".

Measured at the lane base: per-match rows do reach the store's ``accuracy``
table (``accuracy_rows`` in the harness, ``tft/rounds/accuracy.py``
``write_final_accuracy`` for oracle B), but no code reads
``LIVE_SHOW_ACCURACY`` or compares any row with the live value over 3 matches.
A reader trusting the old sentence would take a harness ``show`` verdict for
the whole gate, when it is the corpus half alone.

These tests pin the gate constants to the spec sentence, and the docstring's
account of the live half to the set of production modules that read
``LIVE_SHOW_ACCURACY`` (derived with ast from the tracked tree, so the day a
reader lands the docstring has to name it).
"""
from __future__ import annotations

import ast
import re

import tools.tft_cv_accuracy as acc
from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

_SPEC = REPO_ROOT / "docs" / "TFT_PROGRAM.md"
_TOOL_REL = "tools/tft_cv_accuracy.py"
_ORACLE_B_REL = "tft/rounds/accuracy.py"
_NO_READER = "applied by no code yet"
_OLD_CLAIMS = ("measured per match elsewhere", "measured per match, not here")


def _spec_text() -> str:
    return " ".join(_SPEC.read_text(encoding="utf-8").split())


def _is_test_path(rel: str) -> bool:
    return rel.startswith("tests/") or "/tests/" in rel


def _live_gate_readers() -> list[str]:
    """Production modules that LOAD the name LIVE_SHOW_ACCURACY (a Name or an
    attribute), its own assignment excluded."""
    readers = []
    scanned = 0
    for path in repo_files(REPO_ROOT, ("*.py",)):
        rel = relative_posix(path)
        if _is_test_path(rel):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        scanned += 1
        if "LIVE_SHOW_ACCURACY" not in text:
            continue
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id == "LIVE_SHOW_ACCURACY" \
                    and isinstance(node.ctx, ast.Load):
                readers.append(rel)
                break
            if isinstance(node, ast.Attribute) and node.attr == "LIVE_SHOW_ACCURACY" \
                    and isinstance(node.ctx, ast.Load):
                readers.append(rel)
                break
    # Anchor: an empty walk would read as "no reader" and pass vacuously.
    assert scanned > 500, scanned
    return sorted(set(readers))


def _live_half_problems(doc: str, comment: str, readers: list[str]) -> list[str]:
    """What the docstring / constant comment get wrong about the live half."""
    flat = " ".join(doc.split())
    problems = [f"stale claim {claim!r}" for claim in _OLD_CLAIMS
                if claim in flat or claim in comment]
    if readers:
        problems += [f"reader {r} not named in the docstring" for r in readers
                     if r not in flat]
        if _NO_READER in flat:
            problems.append(f"docstring says {_NO_READER!r} but {readers} read it")
    else:
        if _NO_READER not in flat:
            problems.append(f"docstring does not say the live half is {_NO_READER!r}")
        if "no code" not in comment:
            problems.append("LIVE_SHOW_ACCURACY comment does not say no code applies it")
    return problems


def _constant_comment(name: str) -> str:
    src = (REPO_ROOT / _TOOL_REL).read_text(encoding="utf-8")
    for line in src.splitlines():
        if line.startswith(f"{name} ="):
            return line.partition("#")[2]
    raise AssertionError(f"{name} assignment not found in {_TOOL_REL}")


def test_gate_constants_match_the_spec_sentence():
    text = _spec_text()
    show = re.search(r"corpus accuracy >= ([0-9.]+) AND live accuracy >= ([0-9.]+) "
                     r"over (\d+) matches", text)
    hide = re.search(r"\*\*HIDE\*\* it when coverage < ([0-9]+(?:\.[0-9]+)?)", text)
    assert show and hide, "docs/TFT_PROGRAM.md 3.4 gate sentence not found"
    assert float(show.group(1)) == acc.SHOW_ACCURACY
    assert float(show.group(2)) == acc.LIVE_SHOW_ACCURACY
    assert float(hide.group(1)) == acc.HIDE_COVERAGE
    assert int(show.group(3)) == 3
    assert "3 matches" in acc.__doc__


def test_the_harness_verdict_applies_the_corpus_half_alone():
    row = {"present": 10, "coverage": 1.0, "accuracy": acc.SHOW_ACCURACY}
    assert acc.verdict(row) == "show"
    # A corpus pass is "show" whatever the live value: the live half is not
    # an input of verdict at all.
    assert acc.SHOW_ACCURACY > acc.LIVE_SHOW_ACCURACY
    row["accuracy"] = acc.LIVE_SHOW_ACCURACY
    assert acc.verdict(row) == "mark"


def test_the_docstring_says_who_applies_the_live_half():
    readers = _live_gate_readers()
    problems = _live_half_problems(acc.__doc__ or "",
                                   _constant_comment("LIVE_SHOW_ACCURACY"), readers)
    assert not problems, problems


def test_the_docstring_names_the_real_per_match_row_writers():
    flat = " ".join((acc.__doc__ or "").split())
    assert "accuracy_rows" in flat and callable(acc.accuracy_rows)
    assert _ORACLE_B_REL in flat
    oracle_b = ast.parse((REPO_ROOT / _ORACLE_B_REL).read_text(encoding="utf-8"))
    defs = {n.name for n in oracle_b.body if isinstance(n, ast.FunctionDef)}
    assert "write_final_accuracy" in defs
    assert "write_final_accuracy" in flat


def test_positive_control_the_checker_flags_both_wrong_shapes():
    old_doc = ("the live half (>= 0.95 over 3 matches) is measured per match "
               "elsewhere.")
    old_comment = " live half (3 matches), measured per match, not here"
    flagged = _live_half_problems(old_doc, old_comment, [])
    assert len(flagged) == 4, flagged
    # A reader landing while the docstring still says "no code" is caught too.
    new_doc = acc.__doc__ or ""
    flagged = _live_half_problems(new_doc, " no code applies it", ["tft/x.py"])
    assert any("tft/x.py" in p for p in flagged), flagged
    assert any(_NO_READER in p for p in flagged), flagged
