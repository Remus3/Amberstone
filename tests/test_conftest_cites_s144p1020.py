"""S144-P-1020: tests/conftest.py names its producers by symbol, not by line snapshot.

Slice 17 of the S144-P-998 series (position cites in test files); it acts on the
S144-P-1019 NEXT CANDIDATE (tests/conftest.py carried 15+ position cites in comments
and docstrings).

The root conftest located the writers its fixtures redirect by ``name.ext:NNN``
(``core/hot_reload.py:176``, ``core/cost_tracker.py:120`` / ``:543`` / ``:563``,
``coaches/_base_coach.py:713`` / ``:660`` / ``:362`` / ``:488``, ``core/match_db.py:177``
/ ``:170``, ``tft/tft_state_reader.py:60-68``, ``app/_game_lifecycle.py:34`` / ``:112`` /
``:178``, ``core/tft_worker.py:157-158`` and so on) and by bare ``(:NNN)`` / ``line-5``
positions. Measured against HEAD every one had drifted (line 176 of hot_reload is the
``GAME_PROCESS_NAMES`` set, line 177 of match_db is a ``CREATE INDEX``, line 713 of
``_base_coach`` is a docstring). Each now names the file and the function, class or
constant that does the work.

This guard pins the repair:

  1. no ``name.ext:NNN`` and no paren- or space-led ``:NNN`` / ``line N`` position cite
     in the file (a regex positive control proves the patterns still match the old
     shapes and still ignore ports such as ``:8888``);
  2. the replacement prose is present;
  3. every symbol the prose now names still resolves, read from the AST of the real
     source (never a text search a comment could satisfy); a dotted name must sit in
     that class body; a ``local`` name must be bound somewhere in the file;
  4. the file is ASCII and LF and still parses.

Tier-1, read-only.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "tests" / "conftest.py"

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")
# A bare ``(:660`` / `` :20-25`` position; a port (:8888, :8889, :2999, :8860) is not one.
_BARE_CITE = re.compile(r"[\s(]:(?!(?:2999|8\d{3})\b)\d{2,4}(?:-\d+)?\b")
_LINE_CITE = re.compile(r"\bline[- ]\d+\b")

_REPLACEMENT_PROSE = (
    "(`HotReloadWatcher` in `core/hot_reload.py`, via `atomic_write_text(self.trigger, ...)`)",
    "autouse `clean_table` fixture of test_loop_control_idempotency.py",
    "via write_disabled_placeholder\n",
    "mkdir target of update_heatmap\n",
    "`tft_data_file` / `live_data_file` in core/tft_worker.py",
    "(performance_tracker.py) builds",
    "the `save_tft_rating(SCRIPT_DIR, ...)` call in `app/_game_lifecycle.py`",
    "`core/cost_tracker.py` resolves `_SPEND_DIR`",
    "`get_tracker()` memoizes ONE",
    "`coaches/_base_coach.py` `_record_coach_call`",
    "`core.cost_tracker.record_anthropic_response`, so any",
    "`MatchDB._note_match_boundary` in `core/match_db.py` fires",
    "`MatchDB.save_match` in `core/match_db.py` logs",
    "is a module-docstring mention",
    "(the `_tracker` helper)",
    "the `TftOcr` thread start in `tft/tft_state_reader.py` starts a daemon thread",
    "(`_trace_coach_tick`, the measured leak)",
    "(the `_force_file` read)",
)

# (file, symbol, kind): kind "mod" = module-level binding, "Class.member" = a member of
# that class body, "local" = a name bound anywhere in the file (function local / attr).
_SYMBOLS = (
    ("core/hot_reload.py", "HotReloadWatcher", "mod"),
    ("tests/test_loop_control_idempotency.py", "clean_table", "mod"),
    ("core/coaching_timestamps.py", "_RUNTIME_DIR", "mod"),
    ("core/feature_policy.py", "_DATA_DIR", "mod"),
    ("core/feature_policy.py", "write_disabled_placeholder", "mod"),
    ("tft/placement_aggregator.py", "_RATINGS_DIR", "mod"),
    ("tft/placement_aggregator.py", "_HEATMAP_FILE", "mod"),
    ("tft/placement_aggregator.py", "update_heatmap", "mod"),
    ("app/_game_lifecycle.py", "SCRIPT_DIR", "mod"),
    ("core/tft_worker.py", "tft_data_file", "local"),
    ("core/tft_worker.py", "live_data_file", "local"),
    ("performance_tracker.py", "_ratings_dir", "mod"),
    ("core/cost_tracker.py", "_SPEND_DIR", "mod"),
    ("core/cost_tracker.py", "get_tracker", "mod"),
    ("core/cost_tracker.py", "record_anthropic_response", "mod"),
    ("coaches/_base_coach.py", "_force_file", "local"),
    ("core/match_db.py", "MatchDB._note_match_boundary", "member"),
    ("core/match_db.py", "MatchDB.save_match", "member"),
    ("tft/tft_state_reader.py", "TftStateReader.__init__", "member"),
    ("tests/test_spend_gates_cutoff.py", "_tracker", "mod"),
)

_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _text(path: Path) -> str:
    return path.read_bytes().decode("ascii")


def _binds(node: ast.AST, name: str) -> bool:
    if isinstance(node, (*_FUNCS, ast.ClassDef)) and node.name == name:
        return True
    if isinstance(node, ast.AnnAssign):
        return isinstance(node.target, ast.Name) and node.target.id == name
    if isinstance(node, ast.Assign):
        return any(isinstance(t, ast.Name) and t.id == name for t in node.targets)
    return False


def _tree(rel: str, root: Path) -> ast.Module:
    return ast.parse((root / rel).read_text(encoding="utf-8"))


def _resolves(rel: str, name: str, kind: str, root: Path = ROOT) -> bool:
    tree = _tree(rel, root)
    if kind == "mod":
        return any(_binds(n, name) for n in tree.body)
    if kind == "local":
        return any(_binds(n, name) for n in ast.walk(tree))
    if kind == "member":
        cls, _, member = name.partition(".")
        owner = next((n for n in tree.body
                      if isinstance(n, ast.ClassDef) and n.name == cls), None)
        return owner is not None and any(_binds(n, member) for n in owner.body)
    raise ValueError(kind)


def test_target_carries_no_position_cite():
    text = _text(TARGET)
    found = (_POSITION_CITE.findall(text) + _BARE_CITE.findall(text)
             + _LINE_CITE.findall(text))
    assert not found, f"position cites came back in {TARGET.name}: {found}"


def test_position_cite_patterns_match_the_old_shapes():
    """Positive control: the patterns must catch every shape that was there."""
    for old in (
        "(`core/hot_reload.py:176`). That file is the supervisor's reload signal",
        "`coaches/_base_coach.py:713 _record_coach_call` and every non-coach",
        "``tft/tft_state_reader.py:60-68`` starts a daemon thread in",
        "(:660, the measured leak) it also feeds `read_api_key(_APP_DIR)` (:362)",
        "a `CostTracker(spend_dir=tmp_path)` (:20-25); nothing",
        "is a line-5 docstring mention; the file",
    ):
        assert (_POSITION_CITE.search(old) or _BARE_CITE.search(old)
                or _LINE_CITE.search(old)), old
    for fine in ("the :8888 TFT routes resolve", "whenever :2999 is down",
                 "real GETs to :8889/latest-lcu", "x.py::test", "02:54 to 20:44",
                 "a :8860 restart"):
        assert not _POSITION_CITE.search(fine), fine
        assert not _BARE_CITE.search(fine), fine
        assert not _LINE_CITE.search(fine), fine


def test_replacement_prose_present():
    folded = re.sub(r"[ \t]+", " ", _text(TARGET))
    folded_nl = folded.replace("\n#  ", "\n").replace("\n    ", "\n")
    missing = []
    for s in _REPLACEMENT_PROSE:
        flat = re.sub(r"\s+", " ", folded)
        if re.sub(r"\s+", " ", s) not in flat and s not in folded_nl:
            missing.append(s)
    assert not missing, f"replacement prose lost in {TARGET.name}: {missing}"


def test_every_named_symbol_resolves_in_its_file():
    bad = [(r, n) for r, n, k in _SYMBOLS if not _resolves(r, n, k)]
    assert not bad, f"symbols the target names no longer resolve: {bad}"


def test_every_symbol_is_actually_named_by_the_target():
    """The table must not list a symbol the conftest does not name (no dead rows)."""
    text = _text(TARGET)
    unnamed = []
    for _rel, name, _kind in _SYMBOLS:
        if name.rsplit(".", 1)[-1] not in text or (name.endswith(".__init__") and "TftStateReader" not in text):
            unnamed.append(name)
    assert not unnamed, f"table rows the conftest never names: {unnamed}"


def test_symbol_resolver_rejects_a_missing_name():
    """Positive control: the resolver is not vacuously true."""
    assert _resolves("core/match_db.py", "MatchDB.save_match", "member")
    assert _resolves("core/cost_tracker.py", "get_tracker", "mod")
    assert _resolves("core/tft_worker.py", "tft_data_file", "local")
    assert not _resolves("core/match_db.py", "MatchDB.no_such", "member")
    assert not _resolves("core/match_db.py", "NoSuch.save_match", "member")
    assert not _resolves("core/match_db.py", "save_match", "mod")  # a method is not module level
    assert not _resolves("core/cost_tracker.py", "_NO_SUCH", "mod")
    assert not _resolves("core/cost_tracker.py", "tft_data_file", "local")


def test_target_is_ascii_lf_and_parses():
    raw = TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    ast.parse(raw.decode("ascii"))
