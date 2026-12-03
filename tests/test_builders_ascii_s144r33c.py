"""S144-R-33 (c): dashboard/builders.py emits 7-bit ASCII text.

Two f-strings in `dashboard/builders.py` wrote non-ASCII glyphs as source
escapes, so the source bytes were ASCII but the rendered text was not:

- `_build_session_summary()["window_label"]` (shown in `#session-window` by
  `web/js/main.js`) joined its parts with a U+00B7 middot and a U+2192 arrow;
- the `_build_diagnostics()` "RC supervisor" connection `detail` (served on
  `/api/diagnostics`) joined its three fields with two U+00B7 middots.

House style (P3 item 427, `tests/test_last_match_ascii_item427.py`): " - " for
the middot, "->" for the arrow. The db, the health file, the two loopback
probes and the log tail are stubbed; nothing live is read.
"""
from __future__ import annotations

import ast
import pathlib
import urllib.error

import pytest

from dashboard import builders
from tests._module_view import bind_urlopen

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _row(ts: str) -> dict:
    return {
        "timestamp": ts, "mode": "ARAM", "champion": "Annie", "grade": "A",
        "kda": "5/2/9", "duration_s": 1200, "kills": 5, "deaths": 2,
        "assists": 9, "label": "", "win": True, "result": "win",
    }


def test_window_label_is_ascii(monkeypatch):
    # Newest first, as the loader returns them; 30 min apart = one session.
    rows = [_row("2026-01-02 21:30:00"), _row("2026-01-02 21:00:00")]
    monkeypatch.setattr(builders, "_load_match_rows", lambda limit=None: rows)
    out = builders._build_session_summary()
    label = out["window_label"]
    assert label.isascii(), repr(label)
    assert label == (
        "current session - 2026-01-02 21:00:00 -> 2026-01-02 21:30:00"
    )


def test_window_label_no_matches_unchanged(monkeypatch):
    monkeypatch.setattr(builders, "_load_match_rows", lambda limit=None: [])
    assert builders._build_session_summary() == {
        "games": 0, "window_label": "no matches",
    }


def _refuse(*_a, **_k):
    raise urllib.error.URLError("stubbed: no loopback probe in a test")


@pytest.mark.parametrize("health, want", [
    ({"alive": True, "pid": 4242, "mode": "dev", "last_reload_ok": True},
     "pid 4242 - mode dev - reload_ok True"),
    ({}, "pid ? - mode ? - reload_ok None"),
])
def test_diagnostics_details_are_ascii(monkeypatch, tmp_path, health, want):
    monkeypatch.setattr(builders, "_read_json", lambda _rel: dict(health))
    monkeypatch.setattr(builders, "_live_metrics_enabled", lambda: False)
    monkeypatch.setattr(builders, "_APP_DIR", tmp_path)  # no log tail
    bind_urlopen(monkeypatch, builders, _refuse)
    out = builders._build_diagnostics()
    conns = out["connections"]
    assert next(c["name"] for c in conns) == "RC supervisor"
    assert conns[0]["detail"] == want
    for c in conns:
        assert c["detail"].isascii(), (c["name"], c["detail"])


def _str_constants(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            yield node.lineno, node.value


def test_builders_string_constants_are_ascii():
    # Source bytes were already ASCII (the glyphs were escapes), so the guard
    # reads the PARSED constants, which is where the escapes become glyphs.
    src = (ROOT / "dashboard" / "builders.py").read_bytes()
    assert src.isascii()
    tree = ast.parse(src.decode("ascii"))
    bad = [(ln, s) for ln, s in _str_constants(tree) if not s.isascii()]
    assert bad == []
