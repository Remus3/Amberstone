r"""RM-2195: RC's own web/css sources are 7-bit ASCII.

The stylesheet half of RM-2191 (tests/test_web_js_ascii_rm2191.py). Three
stylesheets kept 18 raw glyph bytes in `content` strings because
tests/test_ascii_source_sweep.py is a ratchet and their rows sat on its frozen
baseline. This guard is flat for web/css: a glyph that must render is a CSS
escape inside its string, never a raw byte.

A CSS escape swallows ONE whitespace character after it, so a glyph followed
by a space needs TWO in the source ("\26A0  "). The rendered text of the five
converted rules is pinned in a real browser by
tests/snapshot_panels/test_css_glyph_escapes_rm2195.py.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent


def _tracked_css() -> list[str]:
    proc = subprocess.run(
        ["git", "ls-files", "--", "web/*.css"], cwd=str(_REPO),
        capture_output=True, text=True, encoding="utf-8", check=False)
    assert proc.returncode == 0, proc.stderr
    return [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]


def test_enumeration_is_anchored():
    files = _tracked_css()
    assert "web/css/panels/header.css" in files
    assert "web/css/tokens.css" in files
    assert all((_REPO / rel).is_file() for rel in files)
    assert len(files) > 20


def test_web_css_has_no_non_ascii_bytes():
    bad = {}
    for rel in _tracked_css():
        n = sum(1 for b in (_REPO / rel).read_bytes() if b > 127)
        if n:
            bad[rel] = n
    assert not bad, f"non-ASCII bytes in web/css (use CSS escapes): {bad}"
