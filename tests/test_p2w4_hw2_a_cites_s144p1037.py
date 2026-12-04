"""S144-P-1037: tests/test_p2w4_hw2_a.py names its producers by symbol.

Slice 25 of the S144-P-998 series (position cites in test files); the carry
filed by cycles 153 and 154 (``tft/tft_live_analysis.py:477`` was an RM-615 comment).

The slice-A regression test's module docstring located the code it pins by
``tft/tft_live_analysis.py:477``, ``rc_self_monitor.py:331`` and eight
``rc_state_validator.py:NN-NN`` positions. Measured against HEAD every one had
drifted (``StateValidator.run_once`` starts about 35 lines lower than the cited 70, and
the hp read sits in its ``if live:`` block, not at the cited 107). The tft writer also gained ``_coerce_hp`` since,
so the "writer can emit a non-numeric token" claim now says so. Each cite names its
symbol.

This guard pins the repair:

  1. no ``name.ext:NNN``, bare ``:NNN`` or ``line N`` position cite in the file (a
     regex positive control proves the patterns still match the old shapes and still
     ignore ports);
  2. the replacement prose is present;
  3. every symbol the prose names still resolves, read from the AST of the real
     source (never a text search a comment could satisfy), including the two
     ``StateValidator`` instance attributes the prose names;
  4. the file is ASCII and LF and still parses.

Tier-1, read-only.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "tests" / "test_p2w4_hw2_a.py"

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")
# A bare ``(:660`` / `` :20-25`` / ``):24-177`` position; a port is not one.
_BARE_CITE = re.compile(r"[\s()]:(?!(?:2999|8\d{3})\b)\d{2,4}(?:-\d+)?\b")
_LINE_CITE = re.compile(r"\bline[- ]\d+\b")

_REPLACEMENT_PROSE = (
    "``TftLiveAnalysis._write`` in ``tft/tft_live_analysis.py``",
    "it has since gained ``_coerce_hp``",
    "``StateValidator.run_once`` did ``float(hp)``",
    "the ``state_validator.maybe_run()`` call in ``ops/rc_self_monitor.py``",
    "``_last_run`` was already advanced inside ``StateValidator.maybe_run``",
    "the guarded ``_as_finite_float``",
    "each named by symbol, so it survives an edit above it",
    "(``_tft_live_file``)",
    "(``_health_file``)",
)

# (file, qualname): a function, method or module-level name the prose names.
_SYMBOLS = (
    ("ops/rc_state_validator.py", "StateValidator"),
    ("ops/rc_state_validator.py", "StateValidator.__init__"),
    ("ops/rc_state_validator.py", "StateValidator.run_once"),
    ("ops/rc_state_validator.py", "StateValidator.maybe_run"),
    ("ops/rc_state_validator.py", "StateValidator._mismatch"),
    ("ops/rc_state_validator.py", "_as_finite_float"),
    ("tft/tft_live_analysis.py", "TftLiveAnalysis"),
    ("tft/tft_live_analysis.py", "TftLiveAnalysis._write"),
    ("tft/tft_live_analysis.py", "_coerce_hp"),
)

# (file, class, attribute): an instance attribute the prose names.
_ATTRS = (
    ("ops/rc_state_validator.py", "StateValidator", "_tft_live_file"),
    ("ops/rc_state_validator.py", "StateValidator", "_health_file"),
    ("ops/rc_state_validator.py", "StateValidator", "_last_run"),
)

_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _text(path: Path) -> str:
    return path.read_bytes().decode("ascii")


def _binds(node: ast.AST, name: str) -> bool:
    if isinstance(node, (*_FUNCS, ast.ClassDef)):
        return node.name == name
    if isinstance(node, ast.AnnAssign):
        return isinstance(node.target, ast.Name) and node.target.id == name
    if isinstance(node, ast.Assign):
        return any(isinstance(t, ast.Name) and t.id == name for t in node.targets)
    return False


def _body_of(rel: str, qualname: str, root: Path = ROOT):
    """Return (the node list that binds the leaf, the leaf name) or (None, leaf)."""
    tree = ast.parse((root / rel).read_text(encoding="utf-8"))
    body = tree.body
    *owners, leaf = qualname.split(".")
    for owner in owners:
        scope = [n for n in body if isinstance(n, ast.ClassDef) and n.name == owner]
        if not scope:
            return None, leaf
        body = scope[0].body
    return body, leaf


def _resolves(rel: str, qualname: str, root: Path = ROOT) -> bool:
    body, leaf = _body_of(rel, qualname, root)
    return body is not None and any(_binds(n, leaf) for n in body)


def _flat(text: str) -> str:
    """Fold whitespace so prose may wrap across docstring lines."""
    return re.sub(r"\s+", " ", text)


def _cites(text: str) -> list[str]:
    return (_POSITION_CITE.findall(text) + _BARE_CITE.findall(text)
            + _LINE_CITE.findall(text))


def test_target_carries_no_position_cite():
    found = _cites(_text(TARGET))
    assert not found, f"position cites came back in {TARGET.name}: {found}"


def test_position_cite_patterns_match_the_old_shapes():
    """Positive control: the patterns must catch every shape that was there."""
    for old in (
        "(tft/tft_live_analysis.py:477 -> vs.get(\"hp\"))",
        "(rc_self_monitor.py:331 try/except pass) AND _last_run",
        "ocr_enabled=)  -> rc_state_validator.py:38-45",
        "reads project_root/\"data\" -> rc_state_validator.py:53",
        "float(hp) at -> rc_state_validator.py:107-108",
        "action=, result=, detail=) -> rc_state_validator.py:170-177",
        "the writer (:336-337) caches",
        "sentinel ``is not None`` at :397",
        "see the schedule at line 164 of the reader",
    ):
        assert _cites(old), old
    for fine in ("the :8889 relay", "whenever :2999 is down",
                 "real GETs to :8889/latest-lcu", "x.py::test", "02:54 to 20:44",
                 "INTERVAL = 1.0s", "a :8860 restart"):
        assert not _cites(fine), fine


def test_replacement_prose_present():
    flat = _flat(_text(TARGET))
    missing = [s for s in _REPLACEMENT_PROSE if _flat(s) not in flat]
    assert not missing, f"replacement prose lost in {TARGET.name}: {missing}"


def _self_attrs(rel: str, cls: str, root: Path = ROOT) -> set[str]:
    tree = ast.parse((root / rel).read_text(encoding="utf-8"))
    out: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == cls:
            for sub in ast.walk(node):
                if isinstance(sub, ast.Attribute) and isinstance(sub.ctx, ast.Store):
                    if isinstance(sub.value, ast.Name) and sub.value.id == "self":
                        out.add(sub.attr)
    return out


def test_every_named_symbol_resolves_in_its_file():
    bad = [(r, n) for r, n in _SYMBOLS if not _resolves(r, n)]
    assert not bad, f"symbols the target names no longer resolve: {bad}"


def test_every_named_attribute_is_assigned_on_its_class():
    bad = [(r, c, a) for r, c, a in _ATTRS if a not in _self_attrs(r, c)]
    assert not bad, f"instance attributes the target names are gone: {bad}"


def test_every_symbol_is_actually_named_by_the_target():
    """The tables must not list a name the target does not name (no dead rows)."""
    text = _text(TARGET)
    unnamed = [n for _r, n in _SYMBOLS if n.rsplit(".", 1)[-1] not in text]
    unnamed += [a for _r, _c, a in _ATTRS if a not in text and a != "_last_run"]
    assert not unnamed, f"table rows the target never names: {unnamed}"


def test_symbol_resolver_rejects_a_missing_name():
    """Positive control: the resolver is not vacuously true."""
    assert _resolves("ops/rc_state_validator.py", "StateValidator.run_once")
    assert _resolves("ops/rc_state_validator.py", "_as_finite_float")
    assert not _resolves("ops/rc_state_validator.py", "no_such_fn")
    assert not _resolves("ops/rc_state_validator.py", "NoSuchClass.run_once")
    assert not _resolves("ops/rc_state_validator.py", "StateValidator.no_such")
    assert "_tft_live_file" in _self_attrs("ops/rc_state_validator.py", "StateValidator")
    assert "no_such_attr" not in _self_attrs("ops/rc_state_validator.py", "StateValidator")


def test_target_is_ascii_lf_and_parses():
    raw = TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    ast.parse(raw.decode("ascii"))
