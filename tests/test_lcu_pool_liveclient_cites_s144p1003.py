"""S144-P-1003: two test docstrings name their producers by symbol, not by line.

Slice 5 of the S144-P-998 series (position cites in test files).

  * tests/test_rm345_lcu_pool_retry_idempotency.py cited core/lcu_pool.py by line
    (``:43``, ``:68``, ``:93``, ``:101``, ``:127``-``:135``) and lcu/lcu_client.py
    ``:186-190``. Every cite had drifted (the pool gained the RM-366 sentinel, the
    H1-H6 hardening and the write-idle check, so ``conn.request`` is no longer
    near line 127), and ``lcu/lcu_client.py:186-190`` is a header dict now.
  * tests/test_liveclient_cache_envelope_validation.py cited eight consumers of
    ``Snapshot.age_s`` by line, three of them in files that no longer hold an age
    gate there (``dashboard/routes_state.py:243,906,991`` are an env read, a
    comment and a tuple).

Each cite now names the file and the class, method or function. This guard pins
the repair:

  1. no ``name.ext:NNN`` position cite in either file (a regex positive control
     proves the pattern still matches the old shapes);
  2. the replacement prose is present;
  3. every named symbol still resolves in its file, read from the AST of the real
     source (never a text search a comment could satisfy), and each named
     liveclient consumer still reads ``age_s`` inside the function named for it;
  4. both files are ASCII and LF and still parse.

Tier-1, read-only.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGETS = (
    ROOT / "tests" / "test_rm345_lcu_pool_retry_idempotency.py",
    ROOT / "tests" / "test_liveclient_cache_envelope_validation.py",
)

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")

# (target file name, prose it must still carry)
_REPLACEMENT_PROSE = (
    ("test_rm345_lcu_pool_retry_idempotency.py", "core/lcu_pool.py pool_enabled defaults RC_LCU_POOL"),
    ("test_rm345_lcu_pool_retry_idempotency.py", "the pooled branch of lcu/lcu_client.py _request"),
    ("test_rm345_lcu_pool_retry_idempotency.py", "named by symbol"),
    ("test_rm345_lcu_pool_retry_idempotency.py", "HttpsConnectionPool._get_conn conn = self._factory"),
    ("test_rm345_lcu_pool_retry_idempotency.py", "HttpsConnectionPool.request   trailing return None"),
    ("test_rm345_lcu_pool_retry_idempotency.py", "Response stand-in - HttpsConnectionPool.request reads"),
    ("test_rm345_lcu_pool_retry_idempotency.py", "connection_factory per HttpsConnectionPool.__init__"),
    ("test_liveclient_cache_envelope_validation.py", "`_capgap_shadow_log`, `_resolve_enemy_champions`"),
    ("test_liveclient_cache_envelope_validation.py", "`liveclient_summary`"),
    ("test_liveclient_cache_envelope_validation.py", "`BaseCoach._fetch_game_data`"),
    ("test_liveclient_cache_envelope_validation.py", "`DecisionLoop._fetch_snapshot`"),
    ("test_liveclient_cache_envelope_validation.py", "`VisionTracker._fetch_snapshot`"),
    ("test_liveclient_cache_envelope_validation.py", "BaseCoach._fetch_game_data in"),
    ("test_liveclient_cache_envelope_validation.py", "liveclient_summary in"),
    ("test_liveclient_cache_envelope_validation.py", "test_warm_cache_does_not_round_trip_urlopen in"),
)

# (file, kind, name): kind is "func" (module-level def), "method" (Class.name) or "class".
_SYMBOLS = (
    ("core/lcu_pool.py", "func", "pool_enabled"),
    ("core/lcu_pool.py", "method", "HttpsConnectionPool.__init__"),
    ("core/lcu_pool.py", "method", "HttpsConnectionPool._get_conn"),
    ("core/lcu_pool.py", "method", "HttpsConnectionPool._drop"),
    ("core/lcu_pool.py", "method", "HttpsConnectionPool.request"),
    ("lcu/lcu_client.py", "method", "LcuClient._request"),
    ("dashboard/routes_state.py", "func", "_capgap_shadow_log"),
    ("dashboard/routes_state.py", "func", "_resolve_enemy_champions"),
    ("dashboard/routes_state.py", "func", "_resolve_ds_target_stats"),
    ("dashboard/_liveclient.py", "func", "liveclient_summary"),
    ("coaches/_base_coach.py", "method", "BaseCoach._fetch_game_data"),
    ("modes/shared_vision.py", "func", "_log_fusion_shadow"),
    ("core/decision_detector.py", "method", "DecisionLoop._fetch_snapshot"),
    ("core/vision_tracker.py", "method", "VisionTracker._fetch_snapshot"),
)

# (file, function node name as resolved by _find) that must read ``.age_s`` inside its own body.
_AGE_READERS = (
    ("dashboard/routes_state.py", "_capgap_shadow_log"),
    ("dashboard/routes_state.py", "_resolve_enemy_champions"),
    ("dashboard/routes_state.py", "_resolve_ds_target_stats"),
    ("dashboard/_liveclient.py", "liveclient_summary"),
    ("coaches/_base_coach.py", "BaseCoach._fetch_game_data"),
    ("modes/shared_vision.py", "_log_fusion_shadow"),
    ("core/decision_detector.py", "DecisionLoop._fetch_snapshot"),
    ("core/vision_tracker.py", "VisionTracker._fetch_snapshot"),
)

_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _text(path: Path) -> str:
    return path.read_bytes().decode("ascii")


def _find(rel: str, kind: str, name: str):
    """The AST node for a module-level func, class or Class.method; None if absent."""
    tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
    if kind == "func":
        return next((n for n in tree.body if isinstance(n, _FUNCS) and n.name == name), None)
    if kind == "class":
        return next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == name), None)
    cls_name, meth = name.split(".")
    for c in tree.body:
        if isinstance(c, ast.ClassDef) and c.name == cls_name:
            for m in c.body:
                if isinstance(m, _FUNCS) and m.name == meth:
                    return m
    return None


def _reads_age_s(node) -> bool:
    """True for ``snap.age_s`` and for ``getattr(snap, "age_s", ...)`` inside ``node``."""
    for n in ast.walk(node):
        if isinstance(n, ast.Attribute) and n.attr == "age_s":
            return True
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "getattr"
                and len(n.args) >= 2 and isinstance(n.args[1], ast.Constant) and n.args[1].value == "age_s"):
            return True
    return False


def test_targets_carry_no_position_cite():
    for path in TARGETS:
        found = _POSITION_CITE.findall(_text(path))
        assert not found, f"position cites came back in {path.name}: {found}"


def test_position_cite_pattern_matches_the_old_shapes():
    """Positive control: the pattern must have caught every shape that was there."""
    for old in (
        "core/lcu_pool.py:43 defaults RC_LCU_POOL",
        "and lcu/lcu_client.py:186-190 routes EVERY method",
        "core/lcu_pool.py:127 conn.request(method, path, body, hdrs)",
        "`dashboard/routes_state.py:243,906,991`",
        "(coaches/_base_coach.py:689);",
        "core/vision_tracker.py:279 return",
        "stays 0.0 so tests/test_liveclient_cache_reuse_hot02.py:89 holds.",
    ):
        assert _POSITION_CITE.search(old), old
    for fine in ("core/lcu_pool.py pool_enabled", "x.py::test", "index.html:", "HttpsConnectionPool.request"):
        assert not _POSITION_CITE.search(fine), fine


def test_replacement_prose_present():
    by_name = {p.name: _text(p) for p in TARGETS}
    missing = [(f, s) for f, s in _REPLACEMENT_PROSE if s not in by_name[f]]
    assert not missing, f"replacement prose lost: {missing}"


def test_every_named_symbol_resolves_in_its_file():
    assert len(_SYMBOLS) == 14
    bad = [s for s in _SYMBOLS if _find(*s) is None]
    assert not bad, f"symbols the docstrings name no longer resolve: {bad}"


def test_symbol_resolver_rejects_a_missing_name():
    """Positive control: the resolver is not vacuously true."""
    assert _find("core/lcu_pool.py", "method", "HttpsConnectionPool.request") is not None
    assert _find("core/lcu_pool.py", "method", "HttpsConnectionPool._no_such") is None
    assert _find("core/lcu_pool.py", "func", "_no_such") is None
    assert _find("core/lcu_pool.py", "method", "NoSuchClass.request") is None


def test_named_liveclient_consumers_still_read_age_s():
    assert len(_AGE_READERS) == 8
    bad = []
    for rel, name in _AGE_READERS:
        kind = "method" if "." in name else "func"
        node = _find(rel, kind, name)
        if node is None or not _reads_age_s(node):
            bad.append((rel, name))
    assert not bad, f"named consumers no longer read Snapshot.age_s: {bad}"


def test_age_reader_check_rejects_a_function_that_does_not_read_it():
    """Positive control: a real function with no age_s read fails the predicate."""
    assert not _reads_age_s(_find("core/lcu_pool.py", "func", "pool_enabled"))


def test_targets_are_ascii_lf_and_parse():
    for path in TARGETS:
        raw = path.read_bytes()
        raw.decode("ascii")
        assert b"\r" not in raw, path.name
        ast.parse(raw.decode("ascii"))
