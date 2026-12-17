"""
tests/snapshot_panels/test_result_triangles_spoken_s144u967.py
S144-U-967 (s144 uiux; filed by cycle 903 as its next candidate): the
win / loss triangles (U+25B2 up, U+25BC down) are CSS generated content
on a ::before, and Chromium puts ::before text into the element's
accessible name. A screen reader then reads the picture's Unicode name
("black up-pointing triangle", by voice) as a word.

THE RULING (each triangle is either a picture or a word, never a
Unicode name):
  - SILENT where a word beside it already says the result: the Post
    Game Review hero badge (.lm-hero-result, "VICTORY" / "DEFEAT") and
    the team-comp group pills (.lm-tc-group-result, "VICTORY" /
    "DEFEAT", or an Arena "#p OF n" whose result the team label below
    it speaks). Alt text "" - drawn, never read.
  - SPOKEN where the triangle is the ONLY non-hue result cue: the
    History match row (.history-match-row.result-win / .result-loss,
    whose text is grade, champion, mode, KDA, time) and the Arena
    team label (.lm-tc-team-label, "#p OF n"). Alt text "Win " /
    "Loss " - drawn, and read as that word.
Each rule keeps its plain `content:` and adds the alt form after it, so
an engine without the alt syntax drops that one declaration and still
draws the triangle.

WHAT IS MEASURED (headless Chromium, real index.html with every
stylesheet it loads):
  - each rule family as a minimal element matching its selector: the
    computed ::before content still holds the triangle (it is drawn),
    and the accessibility snapshot holds no triangle, and the spoken
    families read "Win" / "Loss" before the element's words;
  - live surfaces: the /?ui_mock=1#history match rows, and the
    /?ui_mock=1&mode=sr#last-match hero badge and group pills;
  - the source: every web/css rule block whose content is a triangle
    either carries the alt form or is named in _NOT_YET_RULED (the
    surfaces this unit did not measure; each is a filed follow-up).
"""
import re
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

_UP = "\u25b2"
_DOWN = "\u25bc"
_REPO = Path(__file__).resolve().parents[2]

# (family, markup with data-u967 on the ::before host, glyph, the words
# the element holds, the word the triangle must speak or "" for silent).
_FAMILIES = [
    ("header.css .history-match-row.result-win",
     '<ul><li><div class="history-match-row result-win" role="button"'
     ' tabindex="0" data-u967><span class="hmr-name">Ahri</span></div>'
     '</li></ul>', _UP, "Ahri", "Win"),
    ("header.css .history-match-row.result-loss",
     '<ul><li><div class="history-match-row result-loss" role="button"'
     ' tabindex="0" data-u967><span class="hmr-name">Ahri</span></div>'
     '</li></ul>', _DOWN, "Ahri", "Loss"),
    ("last_match.css .lm-hero-result win",
     '<div class="lm-hero-result" data-result="win" data-u967>VICTORY'
     '</div>', _UP, "VICTORY", ""),
    ("last_match.css .lm-hero-result loss",
     '<div class="lm-hero-result" data-result="loss" data-u967>DEFEAT'
     '</div>', _DOWN, "DEFEAT", ""),
    ("last_match.css .lm-tc-group-result win",
     '<span class="lm-tc-group-result" data-result="win" data-u967>'
     'VICTORY</span>', _UP, "VICTORY", ""),
    ("last_match.css .lm-tc-group-result loss",
     '<span class="lm-tc-group-result" data-result="loss" data-u967>'
     'DEFEAT</span>', _DOWN, "DEFEAT", ""),
    ("last_match.css .lm-tc-team-label win",
     '<ul><li class="lm-tc-team-label" data-result="win" data-u967>'
     '#2 OF 8</li></ul>', _UP, "#2 OF 8", "Win"),
    ("last_match.css .lm-tc-team-label loss",
     '<ul><li class="lm-tc-team-label" data-result="loss" data-u967>'
     '#6 OF 8</li></ul>', _DOWN, "#6 OF 8", "Loss"),
]

_MOUNT = """(html) => {
  const old = document.getElementById('u967-host');
  if (old) old.remove();
  const host = document.createElement('section');
  host.id = 'u967-host';
  host.setAttribute('aria-label', 'u967 probe');
  host.style.cssText = 'position:fixed;left:0;top:0;width:600px;'
    + 'z-index:2147483647;background:#000';
  host.innerHTML = html;
  document.body.appendChild(host);
  const el = host.querySelector('[data-u967]');
  const b = getComputedStyle(el, '::before');
  return {content: b.content, display: b.display,
          text: el.textContent.trim()};
}"""

# Triangle content rules this unit did not measure. Each is a filed
# follow-up (S144-U-968): the meaning of the triangle there is not yet
# ruled (spoken or silent), so the source sweep names them instead of
# guessing. Remove a row when its rule gains the alt form.
_NOT_YET_RULED = {
    "web/css/panels/build_insights.css",       # WPA delta (own spoken test)
    "web/css/panels/champ_select_view.css",    # enemy WR slot is-good/bad
    "web/css/tokens.css",                      # .status-good / .status-bad
}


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


def _no_triangle(text: str) -> bool:
    return _UP not in text and _DOWN not in text


def test_every_family_draws_the_triangle_and_reads_a_word_or_nothing(
        mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, "/#user-builds")
    try:
        page.wait_for_function(
            "document.body.dataset.view === 'user-builds'",
            timeout=10_000)
        bad = []
        for name, html, glyph, words, spoken in _FAMILIES:
            st = page.evaluate(_MOUNT, html)
            ax = page.locator("#u967-host").aria_snapshot()
            assert st["text"] == words, (name, st)
            assert glyph in st["content"], (
                f"{name}: the triangle is no longer drawn: {st}")
            assert st["display"] != "none", (name, st)
            assert words in ax, (name, ax)
            if not _no_triangle(ax):
                bad.append(f"{name}: reads the triangle: {ax!r}")
                continue
            if spoken:
                if not re.search(rf"\b{spoken}\s+{re.escape(words)}", ax):
                    bad.append(f"{name}: does not read {spoken!r} before"
                               f" {words!r}: {ax!r}")
            elif re.search(r"\b(Win|Loss)\b", ax):
                bad.append(f"{name}: speaks a word where the badge already"
                           f" says it: {ax!r}")
        assert not bad, (
            "a result triangle reads wrong to assistive tech:\n"
            + "\n".join(bad))
        assert errors == [], errors
    finally:
        ctx.close()


def test_history_match_rows_speak_win_or_loss(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server,
                              "/?ui_mock=1#history")
    try:
        page.wait_for_function(
            "document.body.dataset.view === 'history' && "
            "document.querySelector('#history-session-list"
            " .history-session-row')", timeout=10_000)
        page.click("#history-session-list .history-session-row")
        page.wait_for_function(
            "document.querySelectorAll('#history-match-list"
            " .history-match-row.result-win, #history-match-list"
            " .history-match-row.result-loss').length >= 1",
            timeout=10_000)
        rows = page.evaluate("""() => Array.from(document.querySelectorAll(
            '#history-match-list .history-match-row')).map((r, i) => {
              r.setAttribute('data-u967-row', String(i));
              return {i, result: r.dataset.result || '',
                      before: getComputedStyle(r, '::before').content};
            })""")
        tinted = [r for r in rows if r["result"] in ("win", "loss")]
        assert tinted, rows
        for r in tinted:
            glyph = _UP if r["result"] == "win" else _DOWN
            word = "Win" if r["result"] == "win" else "Loss"
            assert glyph in r["before"], r
            ax = page.locator(
                f"[data-u967-row='{r['i']}']").aria_snapshot()
            assert _no_triangle(ax), (r, ax)
            assert re.search(rf'button "{word}\s', ax), (r, ax)
        assert errors == [], errors
    finally:
        ctx.close()


def test_pgr_badge_and_group_pills_say_the_word_once(
        mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server,
                              "/?ui_mock=1&mode=sr#last-match")
    try:
        page.wait_for_function(
            "(() => { const b = document.getElementById('lm-result-badge');"
            " const a = document.getElementById('lm-tc-ally-result');"
            " return b && !b.hidden && (b.dataset.result === 'win' ||"
            " b.dataset.result === 'loss') && a &&"
            " (a.dataset.result === 'win' || a.dataset.result === 'loss');"
            " })()", timeout=10_000)
        # The group pills live in the BUILD tab panel, hidden (and so
        # out of the accessibility tree) until its tab is chosen.
        page.click("#lm-tab-build")
        page.wait_for_function(
            "(() => { const p = document.getElementById('lm-panel-build');"
            " const t = document.getElementById('lm-tc-table');"
            " return p && !p.hidden && t && !t.hidden; })()",
            timeout=10_000)
        checked = 0
        for sel in ("#lm-result-badge", "#lm-tc-ally-result",
                    "#lm-tc-enemy-result"):
            st = page.evaluate("""(s) => { const e = document.querySelector(s);
                return {res: e.dataset.result || '',
                        text: e.textContent.trim(),
                        before: getComputedStyle(e, '::before').content}; }""",
                               sel)
            if st["res"] not in ("win", "loss"):
                continue
            glyph = _UP if st["res"] == "win" else _DOWN
            assert glyph in st["before"], (sel, st)
            ax = page.locator(sel).aria_snapshot()
            assert st["text"] in ax, (sel, st, ax)
            assert _no_triangle(ax), (sel, ax)
            assert not re.search(r"\b(Win|Loss)\b", ax), (sel, ax)
            checked += 1
        # the hero badge and both SR group pills carry a result here
        assert checked == 3, checked
        assert errors == [], errors
    finally:
        ctx.close()


def test_arena_team_labels_speak_win_or_loss(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server,
                              "/?ui_mock=1&mode=arena#last-match")
    try:
        page.wait_for_function(
            "(() => { const t = document.getElementById('lm-tc-table');"
            " return t && !t.hidden; })()", timeout=10_000)
        page.click("#lm-tab-build")
        page.wait_for_function(
            "document.querySelectorAll('#lm-panel-build:not([hidden])"
            " .lm-tc-team-label[data-result=\"win\"], #lm-panel-build"
            ":not([hidden]) .lm-tc-team-label[data-result=\"loss\"]')"
            ".length >= 1", timeout=10_000)
        labels = page.evaluate("""() => Array.from(document.querySelectorAll(
            '#lm-panel-build .lm-tc-team-label')).map((e, i) => {
              e.setAttribute('data-u967-lbl', String(i));
              return {i, res: e.dataset.result || '',
                      text: e.textContent.trim(),
                      before: getComputedStyle(e, '::before').content};
            })""")
        ruled = [x for x in labels if x["res"] in ("win", "loss")]
        assert ruled, labels
        for x in ruled:
            glyph = _UP if x["res"] == "win" else _DOWN
            word = "Win" if x["res"] == "win" else "Loss"
            assert glyph in x["before"], x
            ax = page.locator(f"[data-u967-lbl='{x['i']}']").aria_snapshot()
            assert _no_triangle(ax), (x, ax)
            assert re.search(rf"\b{word}\s+{re.escape(x['text'])}", ax), (
                x, ax)
        assert errors == [], errors
    finally:
        ctx.close()


_RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")
_TRI_CONTENT = re.compile(r'content:\s*"\\25B[2C]\s?"\s*;', re.I)
_ALT = re.compile(r'content:\s*"\\25B[2C]\s?"\s*/\s*"[^"]*"\s*;', re.I)


def _strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def test_every_triangle_rule_carries_alt_text_or_is_named():
    css_files = sorted((_REPO / "web" / "css").rglob("*.css"))
    assert len(css_files) >= 20, css_files
    missing = []
    seen = 0
    for path in css_files:
        rel = path.relative_to(_REPO).as_posix()
        css = _strip_comments(path.read_text(encoding="utf-8"))
        for sel, body in _RULE.findall(css):
            if not _TRI_CONTENT.search(body):
                continue
            seen += 1
            if rel in _NOT_YET_RULED:
                continue
            if not _ALT.search(body):
                missing.append(f"{rel}: {sel.strip()}")
    # 8 ruled rules here plus the not-yet-ruled ones; an empty walk or a
    # regex that matches nothing cannot pass.
    assert seen >= 8, seen
    assert not missing, (
        "a triangle content rule has no CSS alt text (add"
        ' `content: "\\25B2" / "";` or a spoken word after it):\n'
        + "\n".join(missing))
