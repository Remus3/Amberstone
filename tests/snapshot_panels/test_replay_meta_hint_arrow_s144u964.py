"""
tests/snapshot_panels/test_replay_meta_hint_arrow_s144u964.py
S144-U-964 (s144 uiux; the cycle 900 NEXT CANDIDATE): the Replay meta
line's at-rest hint keeps its "<-" pointer as a picture only. A screen
reader never reads it out, and the pointer is not drawn where the list
is not to its left.

THE DEFECT. MEASURED headless on the prior tree (?ui_mock=1#replay):
#replay-meta (web/index.html) opens as "Select a match from the list <-",
and the "<-" is part of the text node. Two faults:
  - Chromium's accessibility tree exposes the whole string as the status
    line's text, so a screen reader reading the pane hears the pointer
    as punctuation ("less than, dash" or similar, by verbosity setting)
    after the sentence. It is a picture of an arrow, not words.
  - At 720 px and under the Replay panes stack (RM-1785,
    test_replay_narrow_reflow.py): the match list sits ABOVE the main
    pane, yet the hint still points LEFT, at empty space.

THE FIX. The pointer is its own aria-hidden span
(.replay-meta-arrow), so the text exposed to assistive tech is
"Select a match from the list". primitives.css hides the span in the
same 720 px stacked-layout rule that stacks the panes, so the pointer is
drawn only beside a list that is to its left. dev.js rewrites the meta
line with textContent on a pick, which drops the span, as before.

WHAT IS MEASURED (headless Chromium, ?ui_mock=1#replay at rest):
  - 1920x920 (side by side): the list pane ends left of the meta line,
    the rendered text (innerText) still ends in the "<-" pointer, and the
    accessibility snapshot of the line reads the sentence with no "<";
  - 640x900, 480x800 and 360x740 (stacked): the list pane ends above the
    meta line, the rendered text is the sentence with no pointer, and the
    accessibility snapshot reads the same sentence;
  - control: after a pick loads, the meta line holds no pointer span and
    no "<-" (dev.js still owns the whole line).
"""
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

_SENTENCE = "Select a match from the list"
_ROWS = "#replay-match-list .replay-match-row"
_A = "MOCK_NORMAL_DRAFT_WIN"

_GEOM = """() => {
  const m = document.getElementById('replay-meta');
  const l = document.querySelector('.replay-list-pane');
  const mr = m.getBoundingClientRect();
  const lr = l.getBoundingClientRect();
  return {text: m.innerText.trim(), raw: m.textContent,
          spans: m.querySelectorAll('.replay-meta-arrow').length,
          listRight: lr.right, listBottom: lr.bottom,
          metaLeft: mr.left, metaTop: mr.top};
}"""


def _open(pw_browser, mock_server, width, height):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True,
                                 viewport={"width": width,
                                           "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/?ui_mock=1#replay",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector(_ROWS, timeout=10_000)
    return ctx, page, errors


def _ax_text(page):
    return page.locator("#replay-meta").aria_snapshot()


# --- 1. side by side: the pointer is drawn, never read -----------------------

def test_baseline_pointer_drawn_but_not_exposed(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, 1920, 920)
    try:
        g = page.evaluate(_GEOM)
        ax = _ax_text(page)
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    # Anchor: the list really is to the left of the line it points from.
    assert g["listRight"] <= g["metaLeft"], g
    assert g["text"].startswith(_SENTENCE), g
    assert g["text"].endswith("<-"), g
    assert _SENTENCE in ax, ax
    assert "<" not in ax, f"the pointer is exposed to assistive tech: {ax!r}"


# --- 2. stacked: no pointer at empty space -----------------------------------

def _stacked(mock_server, pw_browser, width, height):
    ctx, page, errors = _open(pw_browser, mock_server, width, height)
    try:
        g = page.evaluate(_GEOM)
        ax = _ax_text(page)
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    # Anchor: the panes are stacked, the list above the meta line.
    assert g["listBottom"] <= g["metaTop"], g
    assert g["text"] == _SENTENCE, (
        f"a stacked layout still draws the left pointer: {g['text']!r}")
    assert _SENTENCE in ax and "<" not in ax, ax


def test_stacked_640_draws_no_left_pointer(mock_server, pw_browser):
    _stacked(mock_server, pw_browser, 640, 900)


def test_stacked_480_draws_no_left_pointer(mock_server, pw_browser):
    _stacked(mock_server, pw_browser, 480, 800)


def test_stacked_360_draws_no_left_pointer(mock_server, pw_browser):
    _stacked(mock_server, pw_browser, 360, 740)


# --- 3. control: a pick still owns the whole line ---------------------------

def test_pick_line_holds_no_pointer(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, 1920, 920)
    try:
        page.locator(f'{_ROWS}[data-match-id="{_A}"]').click()
        page.wait_for_function(
            "(id) => document.getElementById('replay-meta')"
            ".textContent.startsWith(id + ' - ')",
            arg=_A, timeout=10_000)
        g = page.evaluate(_GEOM)
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    assert g["spans"] == 0, g
    assert "<-" not in g["raw"], g


def test_ascii():
    raw = Path(__file__).read_bytes()
    assert all(b < 128 for b in raw), "non-ASCII byte in test file"
    assert b"\r" not in raw
