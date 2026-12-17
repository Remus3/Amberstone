"""S144-U-789: no synthetic probe page under tests/ sets its own body zoom.

Why
---
S144-U-788 found a geometry probe (tests/test_overlay_callouts_ui_audit.py)
that scaled its page with a bare ``body { zoom: <scale> }`` rule while it also
loaded web/css/overlay.css under ``data-shell="overlay"``. overlay.css's own
``body[data-shell="overlay"] { zoom: var(--rc-overlay-scale, 1) }`` outranks a
bare ``body`` rule, so the 0.8 / 1.0 / 1.6 band measured scale 1.0 three times
and stayed green. That file now carries its own local pin; this guard sweeps
EVERY test module, so the next probe page that reaches for a body zoom fails
here instead of measuring a scale it never applied.

The sanctioned knobs are the real ones: ``?ovscale=`` (the renderer writes
``--rc-overlay-scale`` on body) and ``--ovx-scale`` on a widget (the knob
web/js/lib/overlay_layout.js ``_applyPos`` writes). A probe that needs a
scale uses one of those and asserts the computed zoom it claims.

What counts as a probe page
---------------------------
The scan reads every non-docstring string literal (f-string constant parts
joined, each placeholder replaced by ``0``) of every ``tests/**/*.py`` module
and flags three shapes:

- a CSS rule whose selector list holds ``body`` (optionally qualified, e.g.
  ``body.x`` / ``body[data-shell]``, never a descendant) declaring ``zoom:``;
- an inline ``<body ... style="...zoom: ...">``;
- a script write ``body.style.zoom = ...``, ``body.style['zoom'] = ...``,
  ``body.style.setProperty('zoom', ...)`` or a ``body.style.cssText``
  assignment that sets ``zoom:``.

Out of scope: a string built at run time by concatenation, and a zoom on
``documentElement`` (not a body zoom).

Docstrings and comments are prose about the trap and are not read. Reading a
zoom (``getComputedStyle(document.body).zoom``) is not a write and is not
flagged.

Empty is never clean: the scan must reach a floor of modules, must reach the
file whose page carried the original defect, and the detector is proven red
on that page's pre-fix shape (commit 0404b3afbc^) and green on its fix.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
THIS_FILE = Path(__file__).resolve()

# `body` (optionally qualified), then optionally more selectors of the same
# list (`body, .x { ... }`), then a declaration block that sets zoom.
_BODY_RULE = re.compile(
    r"(?<![\w.#-])body(?:[.#\[:][^\s{},]*)?\s*(?:,[^{};]*)?\{[^}]*\bzoom\s*:",
    re.IGNORECASE,
)
_BODY_INLINE = re.compile(r"<body\b[^>]*\bstyle\s*=\s*[\"'][^\"']*\bzoom\s*:", re.IGNORECASE)
_BODY_SCRIPT = re.compile(
    r"\bbody\.style(?:\.zoom\s*=(?!=)"
    r"|\[\s*[\"']zoom[\"']\s*\]\s*=(?!=)"
    r"|\.setProperty\(\s*[\"']zoom[\"']"
    r"|\.cssText\s*\+?=[^\n]*?\bzoom\s*:)",
    re.IGNORECASE,
)
_PATTERNS = (_BODY_RULE, _BODY_INLINE, _BODY_SCRIPT)

# The pre-S144-U-788 page shape, copied from
# `git show 0404b3afbc^:tests/test_overlay_callouts_ui_audit.py` (_measure),
# reduced to the lines the detector reads. Kept as a red anchor so a
# loosened pattern cannot go vacuous.
_PRE_FIX_PAGE = (
    '<style>\nhtml, body { margin: 0; }\nbody { zoom: 0.8; }\n</style>\n<body data-shell="overlay" class="ovx-ready">\n'
)
# The fixed shape: the scale rides the widget's own knob.
_POST_FIX_PAGE = (
    "<style>\n"
    "html, body { margin: 0; }\n"
    "</style>\n"
    '<body data-shell="overlay" class="ovx-ready">\n'
    '<div id="rn-lead" class="ovx-widget" style="--ovx-scale:0.8;left:786px">\n'
)


def _docstring_ids(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", None) or []
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                ids.add(id(body[0].value))
    return ids


def _strings(tree: ast.AST) -> list[tuple[int, str]]:
    """Every non-docstring string literal, f-strings joined, with its line."""
    docs = _docstring_ids(tree)
    inner: set[int] = set()
    out: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            parts = []
            for v in node.values:
                inner.add(id(v))
                if isinstance(v, ast.Constant) and isinstance(v.value, str):
                    parts.append(v.value)
                else:
                    parts.append("0")
            out.append((node.lineno, "".join(parts)))
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in docs
            and id(node) not in inner
        ):
            out.append((node.lineno, node.value))
    return out


def body_zoom_hits(text: str) -> list[str]:
    """The body-zoom writes in one page / script string."""
    return [m.group(0) for pat in _PATTERNS for m in pat.finditer(text)]


def _scan(source: str) -> list[tuple[int, str]]:
    tree = ast.parse(source)
    hits: list[tuple[int, str]] = []
    for line, text in _strings(tree):
        for h in body_zoom_hits(text):
            hits.append((line, " ".join(h.split())[:80]))
    return hits


def _modules() -> list[Path]:
    return sorted(
        p
        for p in TESTS_DIR.rglob("*.py")
        if "__pycache__" not in p.relative_to(TESTS_DIR).parts and p.resolve() != THIS_FILE
    )


def test_detector_is_red_on_the_pre_fix_page_and_green_on_the_fix():
    assert body_zoom_hits(_PRE_FIX_PAGE), "the detector misses the S144-U-788 page shape"
    assert body_zoom_hits(_POST_FIX_PAGE) == [], body_zoom_hits(_POST_FIX_PAGE)


def test_detector_reads_f_string_pages_and_skips_docstrings_and_reads():
    src = (
        "def probe(scale):\n"
        '    """A docstring that names the trap: body { zoom: 2 }."""\n'
        '    page = f"""<style>body {{ zoom: {scale}; }}</style>"""\n'
        '    js = "getComputedStyle(document.body).zoom"\n'
        "    return page, js\n"
    )
    hits = _scan(src)
    assert [line for line, _ in hits] == [3], hits


def test_detector_flags_inline_and_script_body_zoom_writes():
    assert body_zoom_hits('<body data-shell="overlay" style="zoom: 1.5">')
    assert body_zoom_hits("document.body.style.zoom = '1.5';")
    assert body_zoom_hits("document.body.style.setProperty('zoom', '1.5')")
    assert body_zoom_hits('body[data-shell="overlay"] { zoom: 1.5 }')
    assert body_zoom_hits("html, body { zoom: 2 }")
    assert body_zoom_hits("body, .x { zoom: 2 }")
    assert body_zoom_hits("document.body.style['zoom'] = '2';")
    assert body_zoom_hits("document.body.style.cssText = 'margin:0;zoom:2';")
    # Not writes, or not body: left alone.
    assert body_zoom_hits("document.body.style.zoom === '1'") == []
    assert body_zoom_hits(".ovx-widget { zoom: var(--ovx-scale, 1) }") == []
    assert body_zoom_hits("tbody { zoom: 2 }") == []
    assert body_zoom_hits("body .panel { zoom: 2 }") == []


def test_no_probe_page_under_tests_sets_a_body_zoom():
    mods = _modules()
    rel = {p.relative_to(TESTS_DIR).as_posix() for p in mods}
    # Empty is never clean: the sweep reaches the tree and the original file.
    assert len(mods) > 500, len(mods)
    assert "test_overlay_callouts_ui_audit.py" in rel
    assert any(r.startswith("snapshot_panels/") for r in rel)
    offenders = []
    for p in mods:
        source = p.read_text(encoding="utf-8")
        if "zoom" not in source.lower():
            continue  # cheap pre-filter; the AST parse is the slow part
        for line, snippet in _scan(source):
            offenders.append(f"{p.relative_to(TESTS_DIR).as_posix()}:{line}: {snippet}")
    assert offenders == [], (
        "a probe page sets its own body zoom; overlay.css "
        "body[data-shell=overlay] outranks a bare body rule, so the page "
        "measures a scale it never applied. Scale through ?ovscale= or "
        "--ovx-scale and assert the computed zoom instead:\n" + "\n".join(offenders)
    )
