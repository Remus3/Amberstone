"""Pin that the Pre-Game Lobby SAYS what a copy button did.

tests/snapshot_panels/test_lobby_copy_outcome_is_said_s144u956.py
S144-U-956 (s144 lane uiux, cycle 893).

S144-U-955 made the three Lobby copy buttons (YOUR MAINS row copy, PARTY
MAINS row copy, PARTY row "Copy username") mark is-copied only once the
clipboard took the text, and is-copy-failed when it refused. That outcome
was COLOUR ONLY (--good / --bad ink on a 22-26 px glyph button): the
button's accessible name never changes, so a screen reader heard nothing
after the click and could not tell a copy that worked from one that did
not (WCAG 4.1.3 status messages). MEASURED headless before the fix
(?ui_mock=1#lobby, 1920x920): the Lobby view held no role=status /
aria-live element at all outside the duo-synergy line, and a click
changed no text anywhere in the view.

Contract pinned here:
  - the Lobby view holds ONE polite status line (role=status,
    aria-live=polite, aria-atomic=true), visually hidden, and OUTSIDE the
    MAINS / PARTY lists the lobby repaint rebuilds (a line inside them
    would be destroyed with the button it speaks for);
  - after each of the three buttons, the line says the outcome in the
    button's own words: its name "Copy summary of X" becomes "Copied
    summary of X." on a resolved write and "Not copied: summary of X.
    Try again." on a refused write or with no clipboard API;
  - a write still pending says nothing; the line speaks once it resolves;
  - the same outcome twice is two changes (the line is emptied, then
    written), since a screen reader skips a write that leaves the text as
    it was;
  - the line survives the lobby's own repaint.
Every name here comes from web/data/ui_mock/lobby.json (synthetic, RM-906).
"""
from __future__ import annotations

import pytest

from tests.snapshot_panels.test_lobby_copy_buttons_tell_the_truth_s144u955 import (
    _BUTTONS,
    _open,
    _target,
)

_SAY = "#view-lobby .lv-copy-say"

_SAY_TEXT = (
    "() => { const s = document.querySelector('" + _SAY + "');"
    " return s ? s.textContent : null; }"
)

# Records every text the line takes, so "emptied then written" is visible.
_RECORD = """() => {
  window.__says = [];
  const s = document.querySelector('""" + _SAY + """');
  new MutationObserver(() => window.__says.push(s.textContent))
    .observe(s, {childList: true, characterData: true, subtree: true});
}"""


def _spoken(page, sel, ok):
    """The line the button's own name says for this outcome."""
    name = page.evaluate(
        "(s) => document.querySelector(s).getAttribute('aria-label')", sel)
    assert name and name.startswith("Copy "), name
    subject = name[len("Copy "):]
    return f"Copied {subject}." if ok else f"Not copied: {subject}. Try again."


def _wait_said(page, text):
    page.wait_for_function(
        "(t) => { const s = document.querySelector('" + _SAY + "');"
        " return s && s.textContent === t; }", arg=text, timeout=3_000)


def test_the_lobby_holds_one_polite_hidden_status_line(pw_browser,
                                                       mock_server):
    ctx, page, errors = _open(pw_browser, mock_server, "ok")
    try:
        got = page.evaluate("""(sel) => {
          const all = document.querySelectorAll(sel);
          const s = all[0];
          if (!s) return {n: 0};
          const r = s.getBoundingClientRect();
          const cs = getComputedStyle(s);
          return {n: all.length,
                  role: s.getAttribute('role'),
                  live: s.getAttribute('aria-live'),
                  atomic: s.getAttribute('aria-atomic'),
                  w: r.width, h: r.height, clip: cs.clipPath,
                  pos: cs.position,
                  inLists: !!s.closest('#lv-mainchamps-list, #lv-members-list'),
                  text: s.textContent};
        }""", _SAY)
        assert got["n"] == 1, got
        assert got["role"] == "status", got
        assert got["live"] == "polite", got
        assert got["atomic"] == "true", got
        assert got["w"] <= 1 and got["h"] <= 1, got
        assert got["clip"] == "inset(50%)", got
        assert got["pos"] == "absolute", got
        assert got["inLists"] is False, got
        assert got["text"] == "", got
        lobby = page.locator("#view-lobby")
        assert lobby.get_by_role("status").count() >= 1
        assert errors == []
    finally:
        ctx.close()


@pytest.mark.parametrize("which", _BUTTONS)
def test_a_resolved_write_is_said(which, pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server, "ok")
    try:
        sel, _line = _target(page, which)
        want = _spoken(page, sel, ok=True)
        page.click(sel)
        _wait_said(page, want)
        assert page.evaluate("() => window.__unhandled") == []
        assert errors == []
    finally:
        ctx.close()


@pytest.mark.parametrize("mode", ["reject", "absent"])
@pytest.mark.parametrize("which", _BUTTONS)
def test_a_refused_write_is_said(which, mode, pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server, mode)
    try:
        sel, _line = _target(page, which)
        want = _spoken(page, sel, ok=False)
        page.click(sel)
        _wait_said(page, want)
        assert "Copied" not in page.evaluate(_SAY_TEXT)
        assert page.evaluate("() => window.__unhandled") == []
        assert errors == []
    finally:
        ctx.close()


@pytest.mark.parametrize("which", _BUTTONS)
def test_a_pending_write_says_nothing_yet(which, pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server, "hold")
    try:
        sel, _line = _target(page, which)
        want = _spoken(page, sel, ok=True)
        page.click(sel)
        page.wait_for_timeout(250)
        assert page.evaluate("() => window.__clip.length") == 1
        assert page.evaluate(_SAY_TEXT) == "", (
            f"{which}: spoke before the clipboard write finished")
        page.evaluate("() => window.__clipRelease()")
        _wait_said(page, want)
        assert errors == []
    finally:
        ctx.close()


def test_the_same_outcome_twice_is_two_changes(pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server, "ok")
    try:
        sel, _line = _target(page, "party_username")
        want = _spoken(page, sel, ok=True)
        page.evaluate(_RECORD)
        page.click(sel)
        _wait_said(page, want)
        page.click(sel)
        page.wait_for_function(
            "(t) => window.__says.filter((x) => x === t).length === 2",
            arg=want, timeout=3_000)
        says = page.evaluate("() => window.__says")
        # Each write is preceded by an emptied line.
        assert says.count(want) == 2, says
        second = len(says) - 1 - says[::-1].index(want)
        assert "" in says[:second], says
        assert errors == []
    finally:
        ctx.close()


def test_the_line_survives_the_lobby_repaint(pw_browser, mock_server):
    """The lobby view re-renders on every state envelope; the spoken line
    lives outside the rebuilt lists, so it is the same node after it."""
    ctx, page, errors = _open(pw_browser, mock_server, "reject")
    try:
        sel, _line = _target(page, "party_mains")
        want = _spoken(page, sel, ok=False)
        page.evaluate("() => { window.__sayNode ="
                      " document.querySelector('" + _SAY + "'); }")
        page.click(sel)
        _wait_said(page, want)
        page.wait_for_timeout(2_500)
        assert page.evaluate(
            "() => window.__sayNode === document.querySelector('"
            + _SAY + "') && window.__sayNode.isConnected") is True
        assert page.evaluate(_SAY_TEXT) == want
        assert errors == []
    finally:
        ctx.close()
