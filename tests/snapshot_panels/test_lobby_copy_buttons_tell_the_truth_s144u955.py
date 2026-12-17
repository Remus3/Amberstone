"""Pin the Pre-Game Lobby copy buttons to what the clipboard really did.

tests/snapshot_panels/test_lobby_copy_buttons_tell_the_truth_s144u955.py
S144-U-955 (s144 lane uiux, cycle 892).

Three Lobby buttons copy a line for League chat (web/js/main.js):
  - YOUR MAINS row copy ("<self> - <champ> - N Games All-Time - W% WR");
  - PARTY MAINS row copy ("<player> - <champ> - Mastery N : P points");
  - PARTY row "Copy username" (the member's Riot ID).

THE DEFECTS, measured headless before the fix (?ui_mock=1#lobby, 1920x920,
navigator.clipboard stubbed):
  1. Each handler called navigator.clipboard.writeText(txt) and marked the
     button is-copied (green) on the next line. writeText returns a
     promise; it was never awaited, so a REFUSED write (the page not
     focused, the permission denied, no clipboard API) still painted the
     green "copied" state and the rejection went unhandled. A write that
     had not finished yet also read as copied.
  2. Every MAINS copy button had the accessible name "Copy" on every row
     (four identical names on PARTY MAINS, up to four on YOUR MAINS), so a
     screen reader could not tell whose line each one copies (WCAG 2.4.6 /
     4.1.2; the PARTY row actions were named per member by S144-U-352, the
     MAINS buttons were not).

Contract pinned here, for each of the three buttons:
  - a write that resolves marks the button is-copied, and the clipboard
    got the row's own line;
  - a write still pending marks nothing; is-copied lands once it resolves;
  - a write that rejects, or no clipboard API at all, never marks
    is-copied: the button reads is-copy-failed, and nothing goes to an
    unhandled rejection or a page error.
The failed mark paints the button's ink and border in --bad (never the
--good of a copy), and that ink reaches 3:1 (WCAG 1.4.11, the glyph is
the button's only content) on its resolved surface in all six themes. A
--bad-soft tint under it was tried first in this cycle and MEASURED 2.48
(arcane) to 2.87 (moonlit):1 in five themes, so the rule carries no tint;
without it the mark reads 3.89 (arcane) to 5.02 (terminal):1.
And: each filled MAINS copy button is named for what it copies -
"Copy summary of <champ>" on YOUR MAINS, "Copy summary of <player> on
<champ>" on PARTY MAINS - read through the browser's computed name.
Every name here comes from web/data/ui_mock/lobby.json (synthetic, RM-906).

S144-U-972: both copy buttons transition color, border-color and
background over 0.12s (web/css/panels/header.css), so a colour read right
after the failed mark lands would straddle the hover-to-failed fade. The
opener adds the transitions- and animations-off sheet (_NO_MOTION), and
the colour reads wait for the failed class, never a fixed sleep, as the
RM-1132 audit asks (tests/snapshot_panels/test_theme_swap_reads_settled.py).
"""
from __future__ import annotations

import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_ds_cards_muted_text_contrast import _HELPERS
from tests.snapshot_panels.test_ds_matchup_text_contrast import _ratio
from tests.snapshot_panels.test_lobby_party_mains_ui_mock_fixture_s144u798 import (
    VIEWPORT,
    _fixture,
    _points,
    _wait_party_rows,
)

# navigator.clipboard as the test wants it: "ok" resolves, "reject" rejects
# (the refused-write case), "hold" stays pending until window.__clipRelease()
# and "absent" has no clipboard API at all. Every write is recorded, and an
# unhandled rejection is recorded too.
_CLIP_STUB = """
(() => {
  window.__clip = [];
  window.__unhandled = [];
  window.addEventListener('unhandledrejection', (e) => {
    window.__unhandled.push(String(e && e.reason));
  });
  const mode = window.__clipMode || 'ok';
  let value;
  if (mode !== 'absent') {
    value = { writeText: (t) => {
      window.__clip.push(String(t));
      if (mode === 'reject')
        return Promise.reject(new DOMException('Document is not focused.',
                                               'NotAllowedError'));
      if (mode === 'hold')
        return new Promise((ok) => { window.__clipRelease = ok; });
      return Promise.resolve();
    } };
  }
  try {
    Object.defineProperty(navigator, 'clipboard',
                          { configurable: true, value });
  } catch (_) {}
})();
"""

_CLASSES = """(sel) => {
  const b = document.querySelector(sel);
  return b ? [...b.classList].filter(
    (c) => c === 'is-copied' || c === 'is-copy-failed') : null;
}"""

_PARTY_MAINS = "#lv-mainchamps-list .lv-mc-row[data-member-idx='0'] .lv-mc-copy"
_YOUR_MAINS = "#lv-mainchamps-list .lv-mc-row .lv-mc-copy"
_PARTY_USER = ("#lv-members-list .lv-member-action[data-action='copy']"
               "[data-ign='Brawler#NA1']")
_BUTTONS = ("party_mains", "your_mains", "party_username")

# S144-U-972: transitions and animations off, so every colour read below is
# the settled value (the buttons fade color / border / background 0.12s).
_NO_MOTION = ("*, *::before, *::after { transition: none !important;"
              " animation: none !important; }")


def _open(pw_browser, mock_server, mode, theme=None):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport=VIEWPORT)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(f"window.__clipMode = {json.dumps(mode)};")
    page.add_init_script(_CLIP_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    query = f"&theme={theme}" if theme else ""
    page.goto(mock_server.url + f"/?ui_mock=1{query}#lobby",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function("document.body.dataset.view === 'lobby'",
                           timeout=10_000)
    _wait_party_rows(page, [c["player"] for c in _fixture()["party_mains"]])
    page.add_style_tag(content=_NO_MOTION)
    return ctx, page, errors


def _wait_failed(page, sel):
    """Wait for the failed mark itself (a content wait, not a settle)."""
    page.wait_for_function(
        "(s) => document.querySelector(s).classList"
        ".contains('is-copy-failed')", arg=sel, timeout=3_000)


def _target(page, which):
    """Bring `which` on screen; return (selector, the line it copies)."""
    fx = _fixture()
    if which == "party_mains":
        card = fx["party_mains"][0]
        return _PARTY_MAINS, (
            f"{card['player']} - {card['name']} - Mastery "
            f"{card['mastery_level']} : {_points(card['mastery_points'])}")
    if which == "party_username":
        page.wait_for_selector(_PARTY_USER, timeout=10_000)
        return _PARTY_USER, "Brawler#NA1"
    page.click("#lv-mc-tab-you")
    page.wait_for_function(
        "() => { const l = document.getElementById('lv-mainchamps-list');"
        " return l && l.dataset.tab === 'you'"
        " && l.querySelector('.lv-mc-row .lv-mc-copy'); }",
        timeout=10_000)
    self_name = next(m for m in fx["lobby"]["members"]
                     if m.get("is_self"))["summoner_name"]
    top = fx["main_champs"][0]
    return _YOUR_MAINS, (f"{self_name} - {top['name']} - "
                         f"{top['overall']['games']} Games All-Time")


@pytest.mark.parametrize("which", _BUTTONS)
def test_a_resolved_write_reads_copied(which, pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server, "ok")
    try:
        sel, line = _target(page, which)
        page.click(sel)
        page.wait_for_timeout(150)
        assert page.evaluate(_CLASSES, sel) == ["is-copied"]
        clip = page.evaluate("() => window.__clip")
        assert len(clip) == 1 and clip[0].startswith(line), clip
        assert page.evaluate("() => window.__unhandled") == []
        assert errors == []
    finally:
        ctx.close()


@pytest.mark.parametrize("which", _BUTTONS)
def test_a_pending_write_does_not_read_copied_yet(which, pw_browser,
                                                  mock_server):
    ctx, page, errors = _open(pw_browser, mock_server, "hold")
    try:
        sel, _line = _target(page, which)
        page.click(sel)
        page.wait_for_timeout(150)
        assert page.evaluate("() => window.__clip.length") == 1
        assert page.evaluate(_CLASSES, sel) == [], (
            f"{which}: marked before the clipboard write finished")
        page.evaluate("() => window.__clipRelease()")
        page.wait_for_function(
            "(s) => document.querySelector(s).classList.contains('is-copied')",
            arg=sel, timeout=3_000)
        assert errors == []
    finally:
        ctx.close()


@pytest.mark.parametrize("mode", ["reject", "absent"])
@pytest.mark.parametrize("which", _BUTTONS)
def test_a_refused_write_never_reads_copied(which, mode, pw_browser,
                                            mock_server):
    ctx, page, errors = _open(pw_browser, mock_server, mode)
    try:
        sel, _line = _target(page, which)
        page.click(sel)
        page.wait_for_timeout(200)
        assert page.evaluate(_CLASSES, sel) == ["is-copy-failed"], (
            f"{which} ({mode}): {page.evaluate(_CLASSES, sel)}")
        assert page.evaluate("() => window.__unhandled") == []
        assert errors == []
    finally:
        ctx.close()


def test_the_failed_mark_reads_unlike_the_copied_one(pw_browser, mock_server):
    """The failed state paints in --bad, never the --good of a copy."""
    ctx, page, _errors = _open(pw_browser, mock_server, "reject")
    try:
        page.click(_PARTY_MAINS)
        _wait_failed(page, _PARTY_MAINS)
        got = page.evaluate("""(s) => {
          const b = document.querySelector(s);
          const probe = document.createElement('span');
          probe.style.color = 'var(--bad)';
          document.body.appendChild(probe);
          const bad = getComputedStyle(probe).color;
          probe.style.color = 'var(--good)';
          const good = getComputedStyle(probe).color;
          probe.remove();
          return {color: getComputedStyle(b).color,
                  border: getComputedStyle(b).borderTopColor, bad, good};
        }""", _PARTY_MAINS)
        assert got["color"] == got["bad"] != got["good"], got
        assert got["border"] == got["bad"], got
    finally:
        ctx.close()


_THEMES = ["hextech", "terminal", "ember", "bloodmoon", "moonlit", "arcane"]

# The button's ink (its copy glyph draws in currentColor) and its resolved
# surface, alpha layers composited, after a refused write.
_INK = """(sel) => {
""" + _HELPERS + """
  const b = document.querySelector(sel);
  const s = surface(b);
  return {cls: b.className,
          theme: document.documentElement.dataset.theme || 'hextech',
          ink: s ? over(rgba(getComputedStyle(b).color), s) : null, bg: s};
}"""


@pytest.mark.parametrize("theme", _THEMES)
def test_the_failed_mark_reads_3_to_1_on_its_surface(theme, pw_browser,
                                                     mock_server):
    """WCAG 1.4.11: the failed glyph is the button's only content, so its
    --bad ink reaches 3:1 on the surface it sits on, every theme. A --bad-soft
    tint under it measured 2.48 to 2.87:1 in five themes (cycle 892)."""
    ctx, page, _errors = _open(pw_browser, mock_server, "reject", theme)
    try:
        low = []
        for sel in (_PARTY_MAINS, _PARTY_USER):
            page.click(sel)
            _wait_failed(page, sel)
            got = page.evaluate(_INK, sel)
            assert got["theme"] == theme, got
            assert "is-copy-failed" in got["cls"].split(), got
            assert got["ink"] and got["bg"], got
            r = _ratio(got["ink"], got["bg"])
            if r < 3.0:
                low.append(f"{sel}: {r:.2f}:1")
        assert not low, f"{theme}: " + "; ".join(low)
    finally:
        ctx.close()


def test_mains_copy_buttons_name_what_they_copy(pw_browser, mock_server):
    fx = _fixture()
    ctx, page, errors = _open(pw_browser, mock_server, "ok")
    try:
        mains = page.locator("#lv-mainchamps-list")
        for card in fx["party_mains"]:
            name = f"Copy summary of {card['player']} on {card['name']}"
            assert mains.get_by_role("button", name=name,
                                     exact=True).count() == 1, name
        assert mains.get_by_role("button", name="Copy",
                                 exact=True).count() == 0
        page.click("#lv-mc-tab-you")
        page.wait_for_function(
            "() => document.getElementById('lv-mainchamps-list')"
            ".dataset.tab === 'you'", timeout=10_000)
        champs = [c["name"] for c in fx["main_champs"]]
        page.wait_for_function(
            "(n) => document.querySelectorAll("
            "'#lv-mainchamps-list .lv-mc-row .lv-mc-copy').length === n",
            arg=len(champs), timeout=10_000)
        for champ in champs:
            name = f"Copy summary of {champ}"
            assert mains.get_by_role("button", name=name,
                                     exact=True).count() == 1, name
        assert mains.get_by_role("button", name="Copy",
                                 exact=True).count() == 0
        assert errors == []
    finally:
        ctx.close()
