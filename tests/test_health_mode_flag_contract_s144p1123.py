"""S144-P-1123 - every live-game flag a health.json reader branches on is a key the producer writes, bar ``_BASELINE``.

health.json is one payload: ``ops/rc_dev_runtime.py`` ``DevRuntime._build_health_payload`` merges in the dict
``app/_health_monitor.py`` ``HealthMonitor.get_health_state`` returns (both frozen). Its readers branch on the
per-mode flags: ``core.live_game_gate.LIVE_GAME_FLAGS`` (the B4 live gate), ``dashboard._state_builder``
``_LIVE_HEALTH_FLAGS`` (the standalone-TFT mirror) and the values of its ``_PREFLIP_FLAG_MAP``, and the
``onHealth`` resolver in ``web/js/main.js``, whose ``p.<flag>`` chain picks the body mode tag.

Measured 2026-12-14 on the producer source and on the live ``ops/runtime/health.json``: the producer writes
``tft_mode``, ``aram_mode``, ``arena_mode`` and ``has_game`` but never ``brawl_mode``, although the app sets
``_brawl_mode`` for a Brawl game (``app/__init__.py``). So the ``p.brawl_mode`` branch of ``onHealth`` can never
fire: in a Brawl game ``has_game`` sends the health tag to "sr" while onState carries mode_key "brawl", the flap
the ``_state_builder`` envelope comment says the per-mode flags exist to prevent. The fix is a key in a frozen
file, so it waits for operator approval; until then the gap is held in ``_BASELINE``, which only shrinks. The
guard fails both ways: a reader flag the producer does not write, and a ``_BASELINE`` flag the producer writes.
"""
from __future__ import annotations

import ast
import re
from types import SimpleNamespace

from app._health_monitor import HealthMonitor
from core.live_game_gate import LIVE_GAME_FLAGS
from dashboard import _state_builder
from tests._census_doc_counts import beyond_kept, local_counts, running_counts, stale_counts
from tests._repo_walk import REPO_ROOT

# flag -> why the producer does not write it yet. Leaves when app/_health_monitor.py writes the flag.
_BASELINE: dict[str, str] = {
    "brawl_mode": "app/_health_monitor.py (frozen) omits it; the one-line fix awaits operator approval",
}

_DEV_RUNTIME = REPO_ROOT / "ops" / "rc_dev_runtime.py"
_MAIN_JS = REPO_ROOT / "web" / "js" / "main.js"
_JS_FLAG = re.compile(r"\bp\.(\w+)\s*\)")


def _fake_app(**flags: object) -> SimpleNamespace:
    base = {"mode": "brawl", "_tft_mode": False, "_aram_mode": False, "_arena_mode": False,
            "_brawl_mode": True, "_was_in_game": True, "_sr_aram_worker": None,
            "_overlay_visible": False}
    base.update(flags)
    return SimpleNamespace(**base)


def _monitor_keys() -> set[str]:
    """The keys HealthMonitor.get_health_state really returns, for a live Brawl game."""
    return set(HealthMonitor(_fake_app()).get_health_state())


def _dev_runtime_keys() -> set[str]:
    """String keys DevRuntime._build_health_payload writes itself: its dict literal and payload[...] stores."""
    tree = ast.parse(_DEV_RUNTIME.read_text(encoding="utf-8"))
    funcs = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_build_health_payload"]
    assert len(funcs) == 1, "DevRuntime._build_health_payload moved or was renamed"
    keys: set[str] = set()
    for node in ast.walk(funcs[0]):
        if isinstance(node, ast.Dict):
            keys |= {k.value for k in node.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)}
        elif (isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store)
              and isinstance(node.value, ast.Name) and node.value.id == "payload"
              and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str)):
            keys.add(node.slice.value)
    return keys


def _producer_keys() -> set[str]:
    return _monitor_keys() | _dev_runtime_keys()


def _on_health_flags() -> set[str]:
    """The ``p.<flag>`` names the ``if`` / ``else if`` chain of web/js/main.js onHealth tests."""
    src = _MAIN_JS.read_text(encoding="utf-8")
    start = src.index("function onHealth(")
    end = src.index('else                   tag = (p.mode', start)
    return set(_JS_FLAG.findall(src[start:end]))


def _reader_flags() -> dict[str, set[str]]:
    return {
        "core.live_game_gate.LIVE_GAME_FLAGS": set(LIVE_GAME_FLAGS),
        "dashboard._state_builder._LIVE_HEALTH_FLAGS": set(_state_builder._LIVE_HEALTH_FLAGS),
        "dashboard._state_builder._PREFLIP_FLAG_MAP": set(_state_builder._PREFLIP_FLAG_MAP.values()),
        "web/js/main.js onHealth": _on_health_flags(),
    }


def test_every_reader_flag_is_written_bar_the_baseline() -> None:
    written = _producer_keys()
    unwritten = {flag: sorted(name for name, flags in _reader_flags().items() if flag in flags)
                 for flags in _reader_flags().values() for flag in flags if flag not in written}
    new = {flag: readers for flag, readers in unwritten.items() if flag not in _BASELINE}
    assert not new, f"health.json readers branch on flags its producer never writes: {new}"
    fixed = sorted(set(_BASELINE) - set(unwritten))
    assert not fixed, f"the producer writes (or no reader reads) these now; drop them from _BASELINE: {fixed}"


def test_the_reads_are_anchored() -> None:
    """An empty read would pass the contract check, so every reader must name the flags it is known to test."""
    for name, flags in _reader_flags().items():
        assert {"has_game", "aram_mode", "tft_mode"} <= flags, f"{name} read {sorted(flags)}"
    assert {"has_game", "tft_mode", "aram_mode", "arena_mode"} <= _monitor_keys()
    assert {"pid", "alive", "last_reload_ok"} <= _dev_runtime_keys()


def test_a_brawl_game_reaches_the_producer_but_not_the_payload() -> None:
    """The gap is the producer's, not the app's: the app sets the flag, get_health_state drops it."""
    app_src = (REPO_ROOT / "app" / "__init__.py").read_text(encoding="utf-8")
    assert "self._brawl_mode = (mode == MODE_BRAWL)" in app_src
    state = HealthMonitor(_fake_app()).get_health_state()
    assert state["has_game"] is True
    assert ("brawl_mode" in state) is ("brawl_mode" not in _BASELINE)


def test_the_js_reader_sees_a_flag_added_to_the_chain() -> None:
    """Positive control for the onHealth reader: the pattern takes each ``p.<flag>)`` test, not ``p.mode``."""
    chain = 'if (p.aram_mode)     tag = "aram";\n    else if (p.new_mode) tag = "new";\n    tag = (p.mode || "x")'
    assert set(_JS_FLAG.findall(chain)) == {"aram_mode", "new_mode"}


def test_the_docstring_restates_no_count_of_the_baseline() -> None:
    """The docstring names ``_BASELINE`` and restates no count of it (S144-Q-194 shape).

    Read through the shared detector, and through ``local_counts`` for the ratchet's own nouns
    (findings, hits, modules, rows), so any other count fails.
    """
    doc = __doc__ or ""
    qualifiers = ("production", "test")
    assert "``_BASELINE``" in doc, "the docstring must point at the dict that holds the baseline"
    stale = beyond_kept(stale_counts(doc, qualifiers=qualifiers), ())
    assert not stale, f"the docstring restates a count (drop it, name the dict): {stale}"
    running = running_counts(doc)
    assert not running, f"the docstring carries a running count parenthetical (drop it, name the dict): {running}"
    nouns = ("findings?", "hits?", "modules?", "rows?", "flags?")
    local = beyond_kept(local_counts(doc, nouns, qualifiers), ())
    assert not local, f"the docstring restates a count of findings, hits, modules, rows or flags: {local}"
