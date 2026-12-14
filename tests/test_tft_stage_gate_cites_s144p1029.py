"""S144-P-1029: tests/test_tft_stage_gate_rm615.py names its producers by symbol.

Slice 22 of the S144-P-998 series (position cites in test files).

The RM-615 stage-gate test located the reader and worker code it leans on by bare
``name.py:NNN`` positions (``tft/tft_state_reader.py:21`` / ``:33`` / ``:127`` /
``:84`` / ``:56`` / ``:81`` / ``:145``, ``lcu/snapshot_shape.py:74-78``,
``core/tft_worker.py:44``). Measured against HEAD most had drifted (the OCR loop's
2 s sleep is in ``TftStateReader._ocr_loop``, not at :84; ``gameTime`` defaults to 0
inside ``TftStateReader._parse``, not at :145). Each cite now names the symbol.

This guard pins the repair:

  1. no ``name.ext:NNN``, bare ``:NNN`` or ``line N`` position cite in the file (a
     regex positive control proves the patterns still match the old shapes and still
     ignore ports);
  2. the replacement prose is present;
  3. every symbol the prose now names still resolves, read from the AST of the real
     source (never a text search a comment could satisfy);
  4. the two constants the test mirrors (``POLL`` and ``OCR_PERIOD``) still equal the
     producers' values, read from the AST;
  5. the file is ASCII and LF and still parses.

Tier-1, read-only.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "tests" / "test_tft_stage_gate_rm615.py"

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")
# A bare ``(:660`` / `` :20-25`` / ``):24-177`` position; a port is not one.
_BARE_CITE = re.compile(r"[\s()]:(?!(?:2999|8\d{3})\b)\d{2,4}(?:-\d+)?\b")
_LINE_CITE = re.compile(r"\bline[- ]\d+\b")

_REPLACEMENT_PROSE = (
    "calibrated round table `_TIME_TO_ROUND` (in tft/tft_state_reader.py, fitted",
    "`_estimate_round` - the stage stream production publishes",
    "lcu/snapshot_shape.py  `_LOBBY_QUEUE_NAMES` (the TFT queue names: 1090 Normal, "
    "1100",
    "tft/tft_state_reader.py  `_TIME_TO_ROUND`, `_estimate_round`, the state's",
    "(`TftStateReader.detect_variant`, set in `_parse`)",
    "core/tft_worker.py  POLL_INTERVAL_S = 1.5; `TftStateReader._ocr_loop`",
    "POLL = 1.5           # core/tft_worker.POLL_INTERVAL_S",
    "OCR_PERIOD = 2.0     # the sleep in TftStateReader._ocr_loop",
    "# lcu/snapshot_shape._LOBBY_QUEUE_NAMES names these four TFT queues.",
    "(the reader's OCR cache, `TftStateReader._ocr_cache`, outlives the game)",
    "(`TftStateReader._parse`), so a",
)

# (file, qualname): a function, method or module-level name the prose names.
_SYMBOLS = (
    ("tft/tft_state_reader.py", "_TIME_TO_ROUND"),
    ("tft/tft_state_reader.py", "_estimate_round"),
    ("tft/tft_state_reader.py", "TftStateReader.detect_variant"),
    ("tft/tft_state_reader.py", "TftStateReader._parse"),
    ("tft/tft_state_reader.py", "TftStateReader._ocr_loop"),
    ("core/tft_worker.py", "POLL_INTERVAL_S"),
    ("lcu/snapshot_shape.py", "_LOBBY_QUEUE_NAMES"),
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


def _module_constant(rel: str, name: str):
    tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
    for node in tree.body:
        if (isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name)
                and node.target.id == name):
            return ast.literal_eval(node.value)
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id == name:
                    return ast.literal_eval(node.value)
    raise AssertionError(f"{name} not bound at module level of {rel}")


def _ocr_loop_sleep() -> float:
    """The literal ``time.sleep(<n>)`` argument of ``TftStateReader._ocr_loop``."""
    tree = ast.parse((ROOT / "tft/tft_state_reader.py").read_text(encoding="utf-8"))
    cls = next(n for n in tree.body
               if isinstance(n, ast.ClassDef) and n.name == "TftStateReader")
    fn = next(n for n in cls.body
              if isinstance(n, _FUNCS) and n.name == "_ocr_loop")
    sleeps = [ast.literal_eval(c.args[0]) for c in ast.walk(fn)
              if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
              and c.func.attr == "sleep" and c.args]
    assert len(sleeps) == 1, sleeps
    return float(sleeps[0])


def test_target_carries_no_position_cite():
    found = _cites(_text(TARGET))
    assert not found, f"position cites came back in {TARGET.name}: {found}"


def test_position_cite_patterns_match_the_old_shapes():
    """Positive control: the patterns must catch every shape that was there."""
    for old in (
        "table `_TIME_TO_ROUND` (tft/tft_state_reader.py:21, fitted",
        "`_estimate_round` (:33) - the stage stream",
        "lcu/snapshot_shape.py:74-78  the TFT queue names",
        "`_TIME_TO_ROUND` :21, `_estimate_round` :33,",
        "(detect_variant :127, set in `_parse`).",
        "cache outlives the game, tft/tft_state_reader.py:56 / :81) is held.",
        "POLL = 1.5           # core/tft_worker.py:44",
        "gameTime to 0 (tft/tft_state_reader.py:145), so",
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


def test_every_named_symbol_resolves_in_its_file():
    bad = [(r, n) for r, n in _SYMBOLS if not _resolves(r, n)]
    assert not bad, f"symbols the target names no longer resolve: {bad}"


def test_every_symbol_is_actually_named_by_the_target():
    """The table must not list a symbol the target does not name (no dead rows)."""
    text = _text(TARGET)
    unnamed = [n for _r, n in _SYMBOLS if n.rsplit(".", 1)[-1] not in text]
    assert not unnamed, f"table rows the target never names: {unnamed}"


def test_mirrored_constants_equal_their_producers():
    """POLL and OCR_PERIOD in the target are copies; the producers decide."""
    tree = ast.parse(_text(TARGET))
    mirrored = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            t = node.targets[0]
            if isinstance(t, ast.Name) and t.id in ("POLL", "OCR_PERIOD"):
                mirrored[t.id] = ast.literal_eval(node.value)
    assert mirrored == {
        "POLL": _module_constant("core/tft_worker.py", "POLL_INTERVAL_S"),
        "OCR_PERIOD": _ocr_loop_sleep(),
    }


def test_symbol_resolver_rejects_a_missing_name():
    """Positive control: the resolver is not vacuously true."""
    assert _resolves("tft/tft_state_reader.py", "TftStateReader._ocr_loop")
    assert _resolves("core/tft_worker.py", "POLL_INTERVAL_S")
    assert not _resolves("tft/tft_state_reader.py", "no_such_fn")
    assert not _resolves("tft/tft_state_reader.py", "_ocr_loop")
    assert not _resolves("tft/tft_state_reader.py", "NoSuchClass._ocr_loop")
    assert not _resolves("lcu/snapshot_shape.py", "_LOBBY_QUEUE_NAMES.inner")


def test_target_is_ascii_lf_and_parses():
    raw = TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    ast.parse(raw.decode("ascii"))
