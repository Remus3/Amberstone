"""S144-P-1233 - every key a vision_state.json reader reads is a key core/vision_tracker.py writes.

``core/vision_tracker.py`` ``VisionTracker._write_atomic`` is the one writer of ``data/vision_state.json`` (the fog
model). Its readers all read it fail-soft: ``.get`` on a dict that may be empty, a missing key read as None,
False or 0. So a key renamed in the producer (or misspelled in a reader) fails nothing and silently turns a
feature off: the SR coach prompt loses its enemy-location line, the decision detector stops seeing missing
enemies and the jungler-gank read, the laning CV overrides never fire, the objective playbook never upgrades a
call, the macro tree reads every enemy as visible, and the MIA rings never draw.

The producer keys are MEASURED, not restated: the test runs a real ``VisionTracker`` over a synthetic snapshot,
writes the file to tmp_path and reads its keys at four levels (top, ``summary``, each ``enemies`` row, and the
row's ``last_seen_pos``). Each entry of ``_READERS`` names a function, the level it reads, and either the local
name bound to that level (``<name>.get("k")``, ``<name>["k"]``, ``"k" in <name>``, also through a one-argument
wrapper call such as ``_as_dict(<name>).get("k")``) or a helper whose string-constant argument is the key
(``_count(vision_summary, "dead_count")``). Measured 2026-12-16 on lane/repo: every read key is written.

Not entries: ``dashboard/routes_diag.py`` ``_serve_vision_state`` relays the whole document; the
``core/live_session_recorder.py`` attaches it whole; ``core/laning_verdicts.py`` reads the dict
``enemy_cv_status`` builds, whose own reads are pinned here; ``dashboard/_state_builder.py`` ``build_state``
reads the in-process ``state()["enemies"]`` and hands the rows to ``core/mia_reachability.py`` ``_ring_for``,
pinned here. The browser reader (``web/js/panels/active_match.js``, via ``/api/vision-state``) is not covered.
"""

from __future__ import annotations

import ast
import json

import pytest

from tests._repo_walk import REPO_ROOT

TOP, SUMMARY, ENEMY, POS = "top", "summary", "enemy", "last_seen_pos"

# (repo-relative path, function, level, binding). A binding is a local name, or ("call", helper, arg index).
_READERS: tuple[tuple[str, str, str, object], ...] = (
    ("coach_integration/_sr_prompt.py", "_vision_tracker_locs", TOP, "d"),
    ("coach_integration/_sr_prompt.py", "_vision_tracker_locs", ENEMY, "e"),
    ("core/decision_detector.py", "_enemies", TOP, "vision_state"),
    ("core/decision_detector.py", "detect_objective_contest_with_missing", ENEMY, "e"),
    ("core/decision_detector.py", "detect_lane_roam_window", ENEMY, "e"),
    ("core/decision_detector.py", "detect_jungler_gank_likely", ENEMY, "e"),
    ("core/decision_detector.py", "detect_jungler_gank_likely", ENEMY, "jg"),
    ("core/laning_cv_overrides.py", "enemy_cv_status", TOP, "vision_state"),
    ("core/laning_cv_overrides.py", "enemy_cv_status", ENEMY, "val"),
    ("dashboard/_deterministic_coaching.py", "_stamp_vision_summary", TOP, "vs"),
    ("dashboard/_deterministic_coaching.py", "_stamp_vision_summary", ENEMY, "entry"),
    ("dashboard/_deterministic_coaching.py", "_vision_sig", SUMMARY, ("call", "_vc", 0)),
    ("core/objective_playbook.py", "playbook_callout", SUMMARY, ("call", "_count", 1)),
    ("core/macro_context.py", "_enemy_fog", ENEMY, "entry"),
    ("core/mia_reachability.py", "_ring_for", ENEMY, "track"),
    ("core/mia_reachability.py", "_ring_for", POS, "pos"),
)

# The module constant each file reads the document through; it must be the path the producer writes.
_READ_PATHS: tuple[tuple[str, str], ...] = (
    ("coach_integration._sr_prompt", "_VISION_STATE_PATH"),
    ("core.decision_detector", "_VISION_STATE"),
    ("core.laning_cv_overrides", "_VISION_STATE_PATH"),
    ("core.live_session_recorder", "_VISION_STATE_PATH"),
)


def _snapshot(game_time: float) -> dict:
    """One SR tick: me on ORDER, one CHAOS enemy with a real map position, one dead CHAOS enemy."""
    return {
        "gameData": {"gameTime": game_time, "gameMode": "CLASSIC"},
        "activePlayer": {"riotIdGameName": "SyntheticMe"},
        "allPlayers": [
            {"riotIdGameName": "SyntheticMe", "team": "ORDER", "championName": "Ahri", "level": 6},
            {
                "riotIdGameName": "SyntheticEnemyA",
                "team": "CHAOS",
                "championName": "Zed",
                "level": 6,
                "position": {"x": 7400.0, "z": 3700.0},
            },
            {
                "riotIdGameName": "SyntheticEnemyB",
                "team": "CHAOS",
                "championName": "Lux",
                "level": 5,
                "isDead": True,
                "respawnTimer": 12.0,
            },
        ],
    }


@pytest.fixture(scope="module")
def written(tmp_path_factory: pytest.TempPathFactory) -> dict[str, set[str]]:
    """The keys a real VisionTracker writes to vision_state.json, per level."""
    from core.vision_tracker import VisionTracker

    out = tmp_path_factory.mktemp("vision_state") / "vision_state.json"
    vt = VisionTracker(output_path=out)
    vt.ingest(_snapshot(100.0), t_now=1.0)
    vt.ingest(_snapshot(130.0), t_now=2.0)  # the frozen position ages Zed into fog
    vt._write_atomic()
    doc = json.loads(out.read_text(encoding="utf-8"))
    rows = list(doc["enemies"].values())
    positions = [r["last_seen_pos"] for r in rows if isinstance(r.get("last_seen_pos"), dict)]
    assert len(rows) == 2, f"the synthetic tick did not produce two enemy rows: {doc}"
    assert positions, f"the synthetic tick did not produce a last_seen_pos: {doc}"
    return {
        TOP: set(doc),
        SUMMARY: set(doc["summary"]),
        ENEMY: set().union(*(set(r) for r in rows)),
        POS: set().union(*(set(p) for p in positions)),
    }


def _is_binding(node: ast.AST, name: str) -> bool:
    """``name`` itself, or a one-argument wrapper call over it (``_as_dict(name)``)."""
    if isinstance(node, ast.Name):
        return node.id == name
    return (
        isinstance(node, ast.Call)
        and len(node.args) == 1
        and not node.keywords
        and isinstance(node.args[0], ast.Name)
        and node.args[0].id == name
    )


def _str_const(node: ast.AST) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _keys_read(func: ast.AST, binding: object) -> set[str]:
    keys: set[str] = set()
    for node in ast.walk(func):
        key = None
        if isinstance(binding, tuple):
            _, helper, index = binding
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == helper
                and len(node.args) > index
            ):
                key = _str_const(node.args[index])
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and _is_binding(node.func.value, binding)
            and node.args
        ):
            key = _str_const(node.args[0])
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load) and _is_binding(node.value, binding):
            key = _str_const(node.slice)
        elif (
            isinstance(node, ast.Compare)
            and len(node.ops) == 1
            and isinstance(node.ops[0], (ast.In, ast.NotIn))
            and _is_binding(node.comparators[0], binding)
        ):
            key = _str_const(node.left)
        if key is not None:
            keys.add(key)
    return keys


def _reader_keys(source: str, func_name: str, binding: object) -> set[str]:
    funcs = [
        n
        for n in ast.walk(ast.parse(source))
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == func_name
    ]
    assert len(funcs) == 1, f"{func_name} is defined {len(funcs)} times, expected once"
    return _keys_read(funcs[0], binding)


def _all_reads() -> dict[tuple[str, str], set[str]]:
    """(site, level) -> keys, with site = path::function::binding."""
    out: dict[tuple[str, str], set[str]] = {}
    for rel, func, level, binding in _READERS:
        label = binding if isinstance(binding, str) else f"{binding[1]}()"
        site = f"{rel}::{func}::{label}"
        out[(site, level)] = _reader_keys((REPO_ROOT / rel).read_text(encoding="utf-8"), func, binding)
    return out


def test_every_read_key_is_written(written: dict[str, set[str]]) -> None:
    unwritten = {
        f"{site} [{level}]": sorted(keys - written[level])
        for (site, level), keys in _all_reads().items()
        if keys - written[level]
    }
    assert not unwritten, f"vision_state.json readers read keys core/vision_tracker.py never writes: {unwritten}"


def test_every_reader_reads_something() -> None:
    """An empty read set would pass the contract check, so each named binding must really be read."""
    empty = sorted(f"{site} [{level}]" for (site, level), keys in _all_reads().items() if not keys)
    assert not empty, f"these readers read no vision_state.json key (function or local name moved): {empty}"


def test_the_reads_and_the_producer_are_anchored(written: dict[str, set[str]]) -> None:
    reads = _all_reads()
    assert {"is_dead", "respawn_in_s", "visible", "missing_for_s", "last_seen_zone", "champion"} <= reads[
        ("core/laning_cv_overrides.py::enemy_cv_status::val", ENEMY)
    ]
    assert {"summoner_name", "is_dead", "visible", "missing_for_s", "last_seen_zone"} <= reads[
        ("core/decision_detector.py::detect_jungler_gank_likely::e", ENEMY)
    ] | reads[("core/decision_detector.py::detect_jungler_gank_likely::jg", ENEMY)]
    assert {"visible_count", "missing_count", "dead_count"} == reads[
        ("dashboard/_deterministic_coaching.py::_vision_sig::_vc()", SUMMARY)
    ]
    assert {"summary", "enemies"} == reads[("dashboard/_deterministic_coaching.py::_stamp_vision_summary::vs", TOP)]
    assert {"enemies"} == reads[("core/decision_detector.py::_enemies::vision_state", TOP)]
    assert {"last_seen_pos", "last_seen_t", "missing_for_s"} <= reads[
        ("core/mia_reachability.py::_ring_for::track", ENEMY)
    ]
    assert {"x", "z"} == reads[("core/mia_reachability.py::_ring_for::pos", POS)]
    assert {"enemies", "summary", "game_time", "game_mode", "active_team", "t_now"} <= written[TOP]
    assert {"visible_count", "missing_count", "dead_count", "total"} <= written[SUMMARY]
    assert {"x", "z"} == written[POS]


def test_every_reader_reads_the_path_the_producer_writes() -> None:
    import importlib

    from core.vision_tracker import VisionTracker

    produced = VisionTracker()._out.resolve()
    assert produced == (REPO_ROOT / "data" / "vision_state.json").resolve()
    off = {
        f"{mod}.{attr}": str(path)
        for mod, attr in _READ_PATHS
        if (path := getattr(importlib.import_module(mod), attr)).resolve() != produced
    }
    assert not off, f"these readers read a different file than core/vision_tracker.py writes: {off}"


def test_a_read_of_an_unwritten_key_is_caught(written: dict[str, set[str]]) -> None:
    """Positive control: every read shape is seen, only on the named binding, and a renamed key is caught."""
    src = (
        "def reader(vs, other):\n"
        "    gated = 'renamed_flag' in vs, 'visible' not in vs, 'not_vs' in other, key in vs\n"
        "    n = _count(vs, 'renamed_count') + _count(other, 'dead_count') + _count('x')\n"
        "    wrapped = _as_dict(vs).get('wrapped')\n"
        "    return vs.get('is_dead'), vs['renamed_zone'], wrapped, other.get('x'), vs.get(key), n\n"
    )
    keys = _reader_keys(src, "reader", "vs")
    assert keys == {"renamed_flag", "visible", "is_dead", "renamed_zone", "wrapped"}
    assert keys - written[ENEMY] == {"renamed_flag", "renamed_zone", "wrapped"}
    assert _reader_keys(src, "reader", ("call", "_count", 1)) == {"renamed_count", "dead_count"}
