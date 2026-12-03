"""S144-P-999: tests/test_web_view_registry_rm340.py names its code by symbol.

That file once cited web/index.html and web/js/main.js by line (``index.html:119``,
``main.js:796``, ``:926``, ``:922``, ``:776``, ``:611``, ``:614``, ``index.html:36``,
``index.html:73``) in its docstrings and in the two ``reason`` strings that its own
``*_are_live_and_reasoned`` tests demanded to match ``file:line``. Every cite had
drifted (the home overlay is declared on a later line, ``applyView`` moved down by
dozens of lines), and a reason that must carry a line number is a reason that
goes stale on the next edit above it.

Now each reason names a file and a symbol, and an evidence table in that file
proves the symbol is still in the file. This guard pins the repair so it does
not slide back:

  1. no ``name.ext:NNN`` position cite anywhere in the file (a regex positive
     control proves the pattern still matches the old shapes);
  2. the replacement prose is present;
  3. every named symbol resolves in its target, and ``if (viewId === "home")``
     sits inside ``function applyView``;
  4. the file is ASCII and LF, and its source still parses.

Tier-1, read-only. Part of the S144-P-998 slice series.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "tests" / "test_web_view_registry_rm340.py"

# What the old cites looked like: a source file name, a colon, a line number.
_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json):\d+")

# The replacement prose, each phrase a place a cite used to be.
_REPLACEMENT_PROSE = (
    "(declared in ``web/index.html``) and is\nspecial-cased in ``applyView`` of ``web/js/main.js``",
    "full-bleed div#home-overlay declared in web/index.html, and ",
    "web/js/main.js special-cases `if (viewId === \"home\")` inside ",
    "data-view=\"auto\" button of web/index.html, consumed by the dedicated ",
    "branch of the .view-menu-item click handler in ",
    "`<body data-view=\"home\">` in web/index.html, which",
    "and _viewFromStorage replays it from localStorage (both web/js/main.js)",
    "click handler (web/js/main.js) reads",
    "The `<body data-view=\"home\">` tag of web/index.html is the s209",
    "symbol that makes the redirect real",
    "WITH the symbol that consumes",
)


def _text() -> str:
    return TARGET.read_bytes().decode("ascii")


def test_target_carries_no_position_cite():
    found = _POSITION_CITE.findall(_text())
    assert not found, f"position cites came back in {TARGET.name}: {found}"


def test_position_cite_pattern_matches_the_old_shapes():
    """Positive control: the pattern must have caught every shape that was there."""
    for old in (
        "web/index.html:119",
        "web/js/main.js:796",
        "main.js:926",
        "(web/js/main.js:776)",
        "web/index.html:36 is",
    ):
        assert _POSITION_CITE.search(old), old
    for fine in ("web/js/main.js and", "applyView of web/js/main.js", "index.html:", "x.py::test"):
        assert not _POSITION_CITE.search(fine), fine


def test_replacement_prose_present():
    text = _text()
    missing = [p for p in _REPLACEMENT_PROSE if p not in text]
    assert not missing, f"replacement prose lost from {TARGET.name}: {missing}"


def test_the_reason_checks_no_longer_demand_a_line_number():
    text = _text()
    assert r'r"\.(?:js|mjs|html):\d+"' not in text, "a reason check demands file:line again"
    assert "cites no file:line" not in text
    assert "_assert_reason_names_live_code" in text


def test_named_symbols_resolve_in_their_targets():
    """Each evidence needle the target pins is really in the real source."""
    index_html = (ROOT / "web" / "index.html").read_text(encoding="utf-8", errors="replace")
    main_js = (ROOT / "web" / "js" / "main.js").read_text(encoding="utf-8", errors="replace")
    assert 'id="home-overlay"' in index_html
    assert 'data-view="auto"' in index_html
    assert '<body data-view="home">' in index_html
    assert "function _viewFromHash(" in main_js
    assert "function _viewFromStorage(" in main_js
    assert 'if (v === "auto")' in main_js
    assert '".view-menu-item"' in main_js
    start = main_js.index("function applyView(")
    home = main_js.index('if (viewId === "home")')
    assert start < home, 'the home special case is no longer inside applyView'
    # The home branch must be inside applyView's own body: no other top-level
    # function declaration between the two.
    between = main_js[start + 1:home]
    assert not re.search(r"\n  function \w+\(", between), (
        "another function starts between applyView and the home branch"
    )


def test_target_is_ascii_lf_and_parses():
    raw = TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    ast.parse(raw.decode("ascii"))
