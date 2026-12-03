"""The claims in ``docs/BOUNCE_POLICY.md`` are pinned against ``tools/inbox_responder_runner.py`` (S144-P-931).

The policy says of itself "Every claim about the code carries a file:line that was read to write it".
Measured 2026-11-14 against the tracked tree, that did not survive: the document carried 11
``tools/inbox_responder_runner.py:NNN`` cites plus 24 bare ``:NNN`` follow-ons, and the runner had moved
under them. ``NOTE_NAME_RE`` is cited at ``:171`` and defined at ``:175``; ``bounce_filename`` is cited at
``:753-762`` and defined at ``:988``; the bounce constants are cited at ``:218-228`` and live at ``:314``
onward; ``budget_consumed`` is cited at ``:628-639`` and defined at ``:820``; and the nine guard tests
cited at ``tests/test_inbox_responder_runner.py:2585`` ... ``:2839`` live at ``:3685`` ... ``:3939``. The
document is now cited by SYMBOL (``docs/CITE_BY_SYMBOL.md``), and what it says is pinned here:

  * no ``file:line`` cite and no bare ``:NNN`` cite remains, and the text is 7-bit ASCII and LF;
  * every backticked repo file token is tracked, and every runner symbol it names is defined in the runner
    (AST, not substring) and every guard test it names is a def in ``tests/test_inbox_responder_runner.py``;
  * a bounce fires on exactly ``exhausted`` and ``refused``; its name is ``BOUNCE-<cycle>-re-<stem>.txt`` and
    cannot parse as a note; its allowance key is ``<agreement_id>:<note_sha12>``;
  * ``_emit_bounce`` spends the allowance (``_record_bounce``) BEFORE it writes the file, and fails closed
    when ``bounces_of`` returns ``None``; ``_finish`` calls ``_emit_bounce`` before ``build_row``;
  * ``bounce_target`` is set before the ``note_shape_ok`` call (gate 6);
  * ``budget_consumed`` counts only ``attempted`` and ``delivered`` entries, ``delivered_count`` only
    ``delivered``, and ``metrics_row_ok`` refuses a bounce filename that parses as a note.

Not pinned: the 21 of 176 refusal count (a dated measurement, stamped as one in the document).
"""
from __future__ import annotations

import ast
import re
import subprocess

import tools.inbox_responder_runner as runner
from tests._repo_walk import REPO_ROOT

_DOC = "docs/BOUNCE_POLICY.md"
_RUNNER = "tools/inbox_responder_runner.py"
_RUNNER_TESTS = "tests/test_inbox_responder_runner.py"
_TEXT = (REPO_ROOT / _DOC).read_text(encoding="utf-8")
_RAW = (REPO_ROOT / _DOC).read_bytes()
_FILE_TOKEN = re.compile(r"`((?:[\w.-]+/)*[\w.-]+\.(?:py|md|txt|json|ps1|yml|jsonl))`")
_TICK = re.compile(r"`([A-Za-z_][A-Za-z0-9_]*)`")
# A line number in any citation shape: `x.py:12`, `x.py:12-30`, and a bare backticked `:12` follow-on.
_LINE_CITE = re.compile(r"\.(?:py|md|txt|json|ps1|jsonl):[0-9]+|`:[0-9]+(?:-[0-9]+)?`")


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _tracked() -> set[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=REPO_ROOT, capture_output=True, check=True,
    ).stdout.decode("utf-8")
    return {p for p in out.split("\0") if p}


def _defined_names(rel: str) -> set[str]:
    """Module-level defs, classes and assignment targets, plus class-body names (AST)."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(_read(rel))):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    return names


def _function(rel: str, name: str) -> ast.FunctionDef:
    for node in ast.walk(ast.parse(_read(rel))):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"{name} is not defined in {rel}")


def _call_lines(fn: ast.FunctionDef, callee: str) -> list[int]:
    return sorted(
        n.lineno for n in ast.walk(fn)
        if isinstance(n, ast.Call) and (
            (isinstance(n.func, ast.Name) and n.func.id == callee)
            or (isinstance(n.func, ast.Attribute) and n.func.attr == callee))
    )


def test_reader_is_live():
    assert len(_TEXT) > 10_000
    assert len(set(_FILE_TOKEN.findall(_TEXT))) >= 5
    assert len(set(_TICK.findall(_TEXT))) >= 40


def test_no_line_cite_remains_and_the_text_is_ascii_lf():
    assert not _LINE_CITE.findall(_TEXT), _LINE_CITE.findall(_TEXT)
    _RAW.decode("ascii")
    assert b"\r" not in _RAW


def test_every_backticked_file_token_is_tracked():
    tracked = _tracked()
    runtime_only = {"inbox_responder_bounces.json", "inbox_responder_deliveries.jsonl"}
    tokens = set(_FILE_TOKEN.findall(_TEXT)) - runtime_only
    assert tokens, "reader found nothing"
    assert not {t for t in tokens if t not in tracked}, sorted(t for t in tokens if t not in tracked)


def test_every_runner_symbol_the_document_names_is_defined_in_the_runner():
    cited = {
        "BOUNCES_NAME", "BOUNCE_CLOSING", "BOUNCE_HEADLINE", "BOUNCE_PREFIX", "BOUNCE_SUFFIX",
        "BOUNCE_TERMINATIONS", "LABEL_A5_TEMPLATE", "NOTE_NAME_RE", "_emit_bounce", "_finish",
        "_record_bounce", "bounce_body", "bounce_filename", "bounce_key", "bounce_target",
        "bounces_of", "budget_consumed", "build_row", "delivered_count", "fallback_row",
        "metrics_row_ok", "name_grammar_bad", "note_shape_ok", "safe_name",
    }
    ticked = set(_TICK.findall(_TEXT))
    assert cited <= ticked, f"the document stopped naming {sorted(cited - ticked)}"
    defined = _defined_names(_RUNNER)
    # `bounce_target` is a CycleResult field (annotated class attribute), covered by _defined_names.
    assert not (cited - defined), sorted(cited - defined)
    assert "bounce" in {n.target.id for n in ast.walk(ast.parse(_read(_RUNNER)))
                        if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name)}


def test_every_guard_test_the_document_names_is_a_def_in_the_runner_tests():
    named = {t for t in _TICK.findall(_TEXT) if t.startswith("test_")}
    assert len(named) == 9, sorted(named)
    assert named <= _defined_names(_RUNNER_TESTS), sorted(named - _defined_names(_RUNNER_TESTS))


def test_a_bounce_fires_on_exactly_exhausted_and_refused():
    assert frozenset({"exhausted", "refused"}) == runner.BOUNCE_TERMINATIONS
    assert "`exhausted` and `refused`" in _TEXT
    body = ast.get_source_segment(_read(_RUNNER), _function(_RUNNER, "_emit_bounce"))
    assert "if result.termination not in BOUNCE_TERMINATIONS:" in body


def test_the_bounce_name_and_allowance_key_are_what_the_document_says():
    name = runner.bounce_filename("cyc1", "2026-01-02-0304-from-ZZ-topic.md")
    assert name == "BOUNCE-cyc1-re-2026-01-02-0304-from-ZZ-topic.md.txt"
    assert name.startswith("BOUNCE-") and name.endswith(".txt")
    assert not runner.NOTE_NAME_RE.fullmatch(name)
    assert runner.bounce_key("agr", "abc123") == "agr:abc123"
    assert "`BOUNCE-<cycle_id>-re-<projected note name>.txt`" in _TEXT
    assert "`<agreement_id>:<note_sha12>`" in _TEXT


def test_the_allowance_is_spent_before_the_write_and_an_unreadable_record_suppresses():
    fn = _function(_RUNNER, "_emit_bounce")
    record = _call_lines(fn, "_record_bounce")
    write = [n.lineno for n in ast.walk(fn)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "open"]
    assert len(record) == 1 and len(write) == 1, (record, write)
    assert record[0] < write[0]
    body = ast.get_source_segment(_read(_RUNNER), fn)
    assert "if seen is None or key in seen:" in body
    assert "None means FAIL CLOSED" in (ast.get_docstring(_function(_RUNNER, "bounces_of")) or "")


def test_finish_emits_the_bounce_before_it_builds_the_row():
    fn = _function(_RUNNER, "_finish")
    emit, build = _call_lines(fn, "_emit_bounce"), _call_lines(fn, "build_row")
    assert len(emit) == 1 and len(build) == 1, (emit, build)
    assert emit[0] < build[0]
    assert "The bounce is emitted FIRST" in (ast.get_docstring(fn) or "")


def test_bounce_target_is_set_before_the_name_grammar_gate():
    src = _read(_RUNNER)
    target = src.index("result.bounce_target = participants.get(result.sender)")
    gate = src.index("note_shape_ok(note_path, name, sink=note_sink)  # GATE:note-shape")
    assert target < gate
    shape = _function(_RUNNER, "note_shape_ok")
    assert _call_lines(shape, "name_grammar_bad")
    assert '"name-grammar"' in ast.get_source_segment(src, shape)


def test_the_counters_a_bounce_must_not_touch_count_what_the_document_says():
    src = _read(_RUNNER)
    consumed = ast.get_source_segment(src, _function(_RUNNER, "budget_consumed"))
    delivered = ast.get_source_segment(src, _function(_RUNNER, "delivered_count"))
    assert 'e.get("status") in ("attempted", "delivered")' in consumed
    assert 'e.get("status") == "delivered"' in delivered
    emit = ast.get_source_segment(src, _function(_RUNNER, "_emit_bounce"))
    assert "_delivery_entries" not in emit and "budget_consumed" not in emit.split('"""')[2]
    assert "m1.hops exceeds the delivered entries" in src
    assert "a bounce filename must not parse as a note" in src


def test_probe_line_cite_pattern_sees_a_citation_and_ignores_a_symbol():
    assert _LINE_CITE.findall("see tools/x.py:765-767 for it")
    assert _LINE_CITE.findall("raised at `:467-468`")
    assert _LINE_CITE.findall("a.md:12")
    assert not _LINE_CITE.findall("`bounce_key` in `tools/x.py` and `NOTE_NAME_RE`, section 4:1")
