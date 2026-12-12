"""RM-2191: RC's own web/js sources are 7-bit ASCII.

CLAUDE.md hard rule: 7-bit ASCII in all authored text. web/js/main.js carried
173 non-ASCII bytes (and four siblings more) because tests/test_ascii_source_sweep.py
is a RATCHET with a frozen baseline: a file listed there may keep its glyphs, so
the commit gate and the sweep both passed. This guard is flat for web/js: a glyph
that must render is a JS \\uXXXX escape inside its literal, never a raw byte.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent


def _tracked_js() -> list[str]:
    proc = subprocess.run(
        ["git", "ls-files", "--", "web/js/*.js"], cwd=str(_REPO),
        capture_output=True, text=True, encoding="utf-8", check=False)
    assert proc.returncode == 0, proc.stderr
    return [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]


def test_enumeration_is_anchored():
    files = _tracked_js()
    assert "web/js/main.js" in files
    assert (_REPO / "web/js/main.js").is_file()
    assert len(files) > 20


def test_web_js_has_no_non_ascii_bytes():
    bad = {}
    for rel in _tracked_js():
        data = (_REPO / rel).read_bytes()
        n = sum(1 for b in data if b > 127)
        if n:
            bad[rel] = n
    assert not bad, f"non-ASCII bytes in web/js (use \\uXXXX escapes): {bad}"
