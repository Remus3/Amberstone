"""
tests/snapshot_panels/test_empty_sigil_not_read_s144u966.py
S144-U-966 (s144 uiux; filed by cycle 902): the four-pointed hextech
sigil drawn above every empty-state line is a picture only. A screen
reader reads the line's words, never the sigil.

THE DEFECT. MEASURED headless on the prior tree (/#user-builds, live
path, no champion picked): the accessibility snapshot of #ub-build-list
read "listitem: <U+2756> pick a champion above". The sigil is CSS
generated content (`content: "\\2756"` on a ::before), and Chromium puts
::before text into the element's accessible name, so a screen reader
announces "black diamond minus white X" (or similar, by voice) as the
first word of every empty list, panel and note. The same declaration
sits in 10 rules across 8 stylesheets (the empty-state family:
.hx-empty, .bi-empty, .csv-empty, .home-empty and its session /
history / replay scopes, .lm-empty, .replay-grid-note,
.replay-events-empty).

THE FIX. Each rule keeps its plain `content: "\\2756";` and adds CSS alt
text right after it, `content: "\\2756" / "";` - the glyph is still
drawn, and its accessible text is the empty string. An engine that
does not parse the alt form drops that declaration and keeps the plain
one, so the sigil never disappears.

WHAT IS MEASURED (headless Chromium, real index.html with every
stylesheet it loads):
  - each of the 10 rule families, built as a minimal element that
    matches its selector: the accessibility snapshot carries the line's
    words and no U+2756, and the computed ::before content still holds
    U+2756 at the --fs-xl size (it is still drawn);
  - live surfaces: the User Builds no-champion row (/#user-builds) and
    the Replay grid note (?ui_mock=1#replay, "no match selected");
  - the source: every web/css rule block with a `content: "\\2756"`
    declaration carries the alt-text form too, so a new empty-state
    rule cannot bring the read-out back.
"""
import re
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

_SIGIL = "\u2756"
_REPO = Path(__file__).resolve().parents[2]

# (selector family, markup that matches it, the line's words). Each
# markup carries data-u966 on the element whose ::before is the sigil.
_FAMILIES = [
    ("hextech.css .hx-empty",
     '<div class="hx-empty" data-u966>no data yet</div>', "no data yet"),
    ("build_insights.css .bi-empty",
     '<div class="bi-empty" data-u966>no builds yet</div>',
     "no builds yet"),
    ("champ_select_view.css .csv-empty",
     '<div class="csv-empty" data-u966>no picks yet</div>',
     "no picks yet"),
    ("header.css .session-champ-list .home-empty",
     '<ul class="session-champ-list"><li class="home-empty" data-u966>'
     'no champions yet</li></ul>', "no champions yet"),
    ("header.css .history-match-list .home-empty",
     '<ul class="history-match-list"><li class="home-empty" data-u966>'
     'no matches yet</li></ul>', "no matches yet"),
    ("home.css .home-empty",
     '<ul><li class="home-empty" data-u966>nothing here yet</li></ul>',
     "nothing here yet"),
    ("last_match.css .lm-empty",
     '<div class="lm-empty" data-u966>no last match</div>',
     "no last match"),
    ("primitives.css .replay-match-list .home-empty",
     '<ul class="replay-match-list"><li class="home-empty" data-u966>'
     'no replays yet</li></ul>', "no replays yet"),
    ("primitives.css .replay-grid-note",
     '<div class="replay-grid-note" data-u966>no frames yet</div>',
     "no frames yet"),
    ("replay_events.css .replay-events-empty",
     '<div class="replay-events-empty" data-u966>no events yet</div>',
     "no events yet"),
]

_MOUNT = """(html) => {
  const old = document.getElementById('u966-host');
  if (old) old.remove();
  const host = document.createElement('section');
  host.id = 'u966-host';
  host.setAttribute('aria-label', 'u966 probe');
  host.style.cssText = 'position:fixed;left:0;top:0;width:600px;'
    + 'z-index:2147483647;background:#000';
  host.innerHTML = html;
  document.body.appendChild(host);
  const el = host.querySelector('[data-u966]');
  const b = getComputedStyle(el, '::before');
  const root = getComputedStyle(document.documentElement);
  return {content: b.content, display: b.display,
          fontSize: parseFloat(b.fontSize),
          fsXl: parseFloat(root.getPropertyValue('--fs-xl')) || null,
          text: el.textContent.trim()};
}"""


def _open(pw_browser, mock_server, path, width=1920, height=920):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True,
                                 viewport={"width": width,
                                           "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + path, wait_until="domcontentloaded",
              timeout=15_000)
    return ctx, page, errors


def test_every_family_draws_the_sigil_but_never_reads_it(
        mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, "/#user-builds")
    try:
        page.wait_for_function(
            "document.body.dataset.view === 'user-builds'",
            timeout=10_000)
        bad = []
        for name, html, words in _FAMILIES:
            st = page.evaluate(_MOUNT, html)
            ax = page.locator("#u966-host").aria_snapshot()
            assert st["text"] == words, (name, st)
            assert _SIGIL in st["content"], (
                f"{name}: the sigil is no longer drawn: {st}")
            assert st["display"] != "none", (name, st)
            if st["fsXl"]:
                assert abs(st["fontSize"] - st["fsXl"]) <= 0.5, (
                    f"{name}: the sigil left the --fs-xl size: {st}")
            assert words in ax, (name, ax)
            if _SIGIL in ax:
                bad.append(f"{name}: {ax!r}")
        assert not bad, (
            "the empty-state sigil is read out by assistive tech:\n"
            + "\n".join(bad))
        assert errors == [], errors
    finally:
        ctx.close()


def test_user_builds_empty_row_reads_words_only(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, "/#user-builds")
    try:
        page.wait_for_function(
            "document.body.dataset.view === 'user-builds' && "
            "window.__userBuildsWired === true", timeout=10_000)
        ax = page.locator("#ub-build-list").aria_snapshot()
        assert "pick a champion above" in ax, ax
        assert _SIGIL not in ax, (
            f"the User Builds empty row reads its sigil: {ax!r}")
        content = page.evaluate(
            "getComputedStyle(document.querySelector("
            "'#ub-build-list li.home-empty'), '::before').content")
        assert _SIGIL in content, content
        assert errors == [], errors
    finally:
        ctx.close()


def test_replay_grid_note_reads_words_only(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server,
                              "/?ui_mock=1#replay", width=1920)
    try:
        page.wait_for_selector(".replay-grid-note", timeout=10_000)
        note = page.locator(".replay-grid-note").first
        assert note.inner_text().strip() == "no match selected"
        ax = note.aria_snapshot()
        assert "no match selected" in ax, ax
        assert _SIGIL not in ax, (
            f"the Replay grid note reads its sigil: {ax!r}")
        content = note.evaluate(
            "el => getComputedStyle(el, '::before').content")
        assert _SIGIL in content, content
        assert errors == [], errors
    finally:
        ctx.close()


_PLAIN = re.compile(r'content:\s*"\\2756"\s*;')
_ALT = re.compile(r'content:\s*"\\2756"\s*/\s*""\s*;')


def test_every_sigil_rule_carries_alt_text():
    """Source guard: a rule that draws the sigil also gives it empty
    alt text. Blocks are split at '}' after comments are stripped; an
    EMPTY scan (no sigil rule found) fails, so the guard cannot pass by
    reading nothing."""
    found = 0
    missing = []
    for css in sorted((_REPO / "web" / "css").rglob("*.css")):
        src = re.sub(r"/\*.*?\*/", "",
                     css.read_text(encoding="utf-8"), flags=re.S)
        for block in src.split("}"):
            if not _PLAIN.search(block) and not _ALT.search(block):
                continue
            found += 1
            head = block.split("{")[0].strip().splitlines()
            sel = head[-1] if head else "?"
            if not _ALT.search(block):
                missing.append(f"{css.relative_to(_REPO).as_posix()}: "
                               f"{sel}")
            elif not _PLAIN.search(block):
                missing.append(f"{css.relative_to(_REPO).as_posix()}: "
                               f"{sel} (alt form without plain fallback)")
    assert found >= 10, f"only {found} sigil rules found; the scan broke"
    assert not missing, "sigil rules without alt text:\n" + "\n".join(
        missing)
