"""
tests/snapshot_panels/test_status_triangles_spoken_s144u968.py
S144-U-968 (s144 uiux; filed by cycle 904 as the follow-up of
S144-U-967): the last six triangle content rules in web/css. Each draws
U+25B2 (up) or U+25BC (down) as a ::before, and Chromium puts ::before
text into the accessible text, so a screen reader reads the glyph's
Unicode name ("black up-pointing triangle") as a word.

THE RULING (each triangle is a picture or a word, never a Unicode name):
  - SPOKEN: the Champ Select enemy win-rate slot
    (champ_select_view.css .csv-enemy-wr-slot.is-good / .is-bad). The
    slot's only words are a percent ("62%"); the band (favoured >= 55,
    unfavoured < 45, even between) is hue plus the triangle. So the
    triangle speaks the band: alt text "Favoured " / "Unfavoured ". The
    even band has no triangle and reads the bare percent.
  - SILENT: the Build Insights WPA value (build_insights.css
    .bi-wpa-val.bi-pos / .bi-neg). Its painted value is already
    aria-hidden beside a visually hidden "plus 9.56 percentage points,
    high confidence" run (S144-U-406), so the triangle is drawn only.
    Alt text "" keeps it silent even if the aria-hidden ever goes.
  - SILENT: the opt-in status tokens (tokens.css .status-good /
    .status-bad, and .status-warn's U+26A0 warning sign with them). The
    token's contract is that the element's own words carry the status;
    its old comment said generated content is "already ignored by most
    screen readers", which is false in Chromium (measured here). No web/
    source uses the classes today; the alt text makes the contract true
    for the first one that does.
Each rule keeps its plain `content:` and adds the alt form after it, so
an engine without the alt syntax drops that one declaration and still
draws the glyph.

WHAT IS MEASURED (headless Chromium, the real index.html with every
stylesheet it loads):
  - each rule family as a minimal element matching its selector: the
    computed ::before content still holds the glyph (it is drawn), the
    accessibility snapshot holds no glyph, and the spoken family reads
    its word before the percent;
  - live: /?ui_mock=1&mode=sr#champ-select with /api/personal-vs routed
    to synthetic records (RM-906) in each band, and
    /?ui_mock=1#build-insights WPA cells;
  - the source: every web/css rule block whose content is a triangle
    carries the alt form (no file is left unruled).
"""
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_UP = "\u25b2"
_DOWN = "\u25bc"
_WARN = "\u26a0"
_GLYPHS = (_UP, _DOWN, _WARN)
_REPO = Path(__file__).resolve().parents[2]

# (family, markup with data-u968 on the ::before host, glyph, the words
# the element holds, the word the glyph must speak or "" for silent).
_FAMILIES = [
    ("champ_select_view.css .csv-enemy-wr-slot.is-good",
     '<ul><li><span class="csv-enemy-wr-slot is-good" data-u968>62%'
     '</span><span>Darius</span></li></ul>', _UP, "62%", "Favoured"),
    ("champ_select_view.css .csv-enemy-wr-slot.is-bad",
     '<ul><li><span class="csv-enemy-wr-slot is-bad" data-u968>38%'
     '</span><span>Yasuo</span></li></ul>', _DOWN, "38%", "Unfavoured"),
    ("build_insights.css .bi-wpa-val.bi-pos",
     '<p><span class="bi-wpa-val bi-pos" data-u968>+9.56</span></p>',
     _UP, "+9.56", ""),
    ("build_insights.css .bi-wpa-val.bi-neg",
     '<p><span class="bi-wpa-val bi-neg" data-u968>-7.56</span></p>',
     _DOWN, "-7.56", ""),
    ("tokens.css .status-good",
     '<p><span class="status-good" data-u968>rising</span></p>',
     _UP, "rising", ""),
    ("tokens.css .status-bad",
     '<p><span class="status-bad" data-u968>falling</span></p>',
     _DOWN, "falling", ""),
    ("tokens.css .status-warn",
     '<p><span class="status-warn" data-u968>stale</span></p>',
     _WARN, "stale", ""),
]

_MOUNT = """(html) => {
  const old = document.getElementById('u968-host');
  if (old) old.remove();
  const host = document.createElement('section');
  host.id = 'u968-host';
  host.setAttribute('aria-label', 'u968 probe');
  host.style.cssText = 'position:fixed;left:0;top:0;width:600px;'
    + 'z-index:2147483647;background:#000';
  host.innerHTML = html;
  document.body.appendChild(host);
  const el = host.querySelector('[data-u968]');
  const b = getComputedStyle(el, '::before');
  return {content: b.content, display: b.display,
          text: el.textContent.trim()};
}"""


def _open(pw_browser, mock_server, path, width=1920, height=920,
          route=None):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True,
                                 viewport={"width": width,
                                           "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    if route:
        tail, handler = route
        page.route(f"**{tail}", handler)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + path, wait_until="domcontentloaded",
              timeout=15_000)
    return ctx, page, errors


def _no_glyph(text: str) -> bool:
    return not any(g in text for g in _GLYPHS)


def _live_ax(page, selector, tries=3):
    # S144-U-971 (cause measured in s144 uiux cycle 909): a live read of
    # a node the page re-renders. Playwright's Locator.aria_snapshot
    # (1.59) takes two round trips: it resolves the selector to a
    # handle, then snapshots that handle, and nothing between them
    # re-checks that the node is still in the document. The SR Champ
    # Select view rebuilds #csv-enemies-list (`innerHTML = ""`) three
    # times in about the first 150 ms of a ?ui_mock=1 boot, and the
    # slots are painted (from the first fetch) before the last rebuild.
    # When that rebuild lands between the two round trips, the snapshot
    # is of the detached old slot and reads '' while the new slot in
    # the document reads "62%". Measured: 8 of 24 first reads taken
    # right after the paint wait were '', each with a rebuild in the
    # window (one boot traced for 6 s: no rebuild after the third). The
    # new slot is painted in the same task from the settled cache, so a
    # retake (the locator resolves afresh) reads it. An empty read is
    # never the state under
    # test here (every caller asserts on the node's words), so it is
    # retaken at most tries - 1 times; a last '' is returned as it is
    # and fails the caller's assertion loudly.
    loc = page.locator(selector)
    ax = ""
    for i in range(tries):
        if i:
            page.wait_for_timeout(100)
        ax = loc.aria_snapshot(timeout=10_000)
        if ax.strip():
            break
    return ax


def test_every_family_draws_the_glyph_and_reads_a_word_or_nothing(
        mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, "/#user-builds")
    try:
        page.wait_for_function(
            "document.body.dataset.view === 'user-builds'",
            timeout=10_000)
        bad = []
        for name, html, glyph, words, spoken in _FAMILIES:
            st = page.evaluate(_MOUNT, html)
            ax = page.locator("#u968-host").aria_snapshot()
            assert st["text"] == words, (name, st)
            assert glyph in st["content"], (
                f"{name}: the glyph is no longer drawn: {st}")
            assert st["display"] != "none", (name, st)
            assert words in ax, (name, ax)
            if not _no_glyph(ax):
                bad.append(f"{name}: reads the glyph: {ax!r}")
                continue
            if spoken:
                if not re.search(rf"\b{spoken}\s+{re.escape(words)}", ax):
                    bad.append(f"{name}: does not read {spoken!r} before"
                               f" {words!r}: {ax!r}")
            elif re.search(r"\b(Favoured|Unfavoured|Win|Loss)\b", ax):
                bad.append(f"{name}: speaks a word where the element's"
                           f" own words carry it: {ax!r}")
        assert not bad, (
            "a status glyph reads wrong to assistive tech:\n"
            + "\n".join(bad))
        assert errors == [], errors
    finally:
        ctx.close()


def _ok(wr, wins, losses, name):
    return {"ok": True, "sample_n": wins + losses, "wr_pct": wr,
            "wins": wins, "losses": losses, "days": 30, "champ_name": name}


# Synthetic records (RM-906), one per band; every other enemy answers
# "no games" ("--", no band).
_RECORDS = {
    122: _ok(62, 5, 3, "Darius"),
    157: _ok(38, 3, 5, "Yasuo"),
    121: _ok(50, 3, 3, "Kha'Zix"),
}
_NONE = {"ok": True, "sample_n": 0, "wr_pct": 0, "wins": 0, "losses": 0,
         "days": 30}


def _route_personal_vs(route):
    cid = int(route.request.url.split("champ_id=")[1].split("&")[0])
    route.fulfill(status=200, content_type="application/json",
                  body=json.dumps(_RECORDS.get(cid, _NONE)))


def test_champ_select_enemy_slots_speak_the_band(mock_server, pw_browser):
    ctx, page, errors = _open(
        pw_browser, mock_server, "/?ui_mock=1&mode=sr#champ-select",
        width=1920, height=1080,
        route=("/api/personal-vs*", _route_personal_vs))
    try:
        page.wait_for_function(
            "(() => { const s = [...document.querySelectorAll("
            "'#view-champ-select #csv-enemies-list .csv-enemy-wr-slot')]"
            ".filter((e) => e.dataset.champId);"
            " return s.length >= 3 && ['122', '157', '121'].every((c) =>"
            " s.some((e) => e.dataset.champId === c &&"
            " /%$/.test(e.textContent.trim()))); })()",
            timeout=10_000)
        slots = page.evaluate("""() => Array.from(document.querySelectorAll(
            '#view-champ-select #csv-enemies-list .csv-enemy-wr-slot'))
            .filter((e) => e.dataset.champId).map((e) => ({
              cid: e.dataset.champId, text: e.textContent.trim(),
              cls: e.className,
              before: getComputedStyle(e, '::before').content}))""")
        by = {s["cid"]: s for s in slots}
        want = {"122": ("is-good", _UP, "Favoured"),
                "157": ("is-bad", _DOWN, "Unfavoured"),
                "121": ("is-mid", None, None)}
        for cid, (band, glyph, word) in want.items():
            s = by[cid]
            assert band in s["cls"], s
            ax = _live_ax(
                page,
                "#view-champ-select #csv-enemies-list"
                f" .csv-enemy-wr-slot[data-champ-id='{cid}']")
            assert s["text"] in ax, (s, ax)
            assert _no_glyph(ax), (s, ax)
            if glyph:
                assert glyph in s["before"], s
                assert re.search(
                    rf"\b{word}\s+{re.escape(s['text'])}", ax), (s, ax)
            else:
                # The even band has no triangle and no word.
                assert s["before"] in ("none", "normal"), s
                assert not re.search(r"\b(Favoured|Unfavoured)\b", ax), (
                    s, ax)
        assert errors == [], errors
    finally:
        ctx.close()


class _FakeLocator:
    def __init__(self, reads):
        self.reads = list(reads)
        self.calls = 0

    def aria_snapshot(self, timeout=None):
        self.calls += 1
        return self.reads.pop(0)


class _FakePage:
    def __init__(self, reads):
        self.loc = _FakeLocator(reads)
        self.selectors: list[str] = []
        self.waits = 0

    def locator(self, selector):
        self.selectors.append(selector)
        return self.loc

    def wait_for_timeout(self, _ms):
        self.waits += 1


@pytest.mark.parametrize(("reads", "want", "calls", "waits"), [
    # A first read that is not empty is taken as it is: no retake.
    (["- text: Favoured 62%"], "- text: Favoured 62%", 1, 0),
    # A detached-node '' (S144-U-971) is retaken; the retake reads it.
    (["", "- text: Favoured 62%"], "- text: Favoured 62%", 2, 1),
    (["", " \n", "- text: 50%"], "- text: 50%", 3, 2),
    # Bounded: a node that keeps reading '' is never retaken a fourth
    # time, and the '' is returned so the caller's assertion fails.
    (["", "", "", "- text: late"], "", 3, 2),
])
def test_live_ax_retakes_only_an_empty_read(reads, want, calls, waits):
    page = _FakePage(reads)
    assert _live_ax(page, "#x") == want
    assert page.loc.calls == calls
    assert page.waits == waits
    # One lazy locator: each retake resolves the selector afresh.
    assert page.selectors == ["#x"]


def test_build_insights_wpa_cells_never_read_the_triangle(
        mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server,
                              "/?ui_mock=1#build-insights")
    try:
        page.wait_for_function(
            "document.querySelectorAll('#bi-table-mount td.bi-c-wpa"
            " .bi-wpa-val.bi-pos, #bi-table-mount td.bi-c-wpa"
            " .bi-wpa-val.bi-neg').length >= 2", timeout=10_000)
        cells = page.evaluate("""() => Array.from(document.querySelectorAll(
            '#bi-table-mount td.bi-c-wpa')).map((td, i) => {
              td.setAttribute('data-u968-cell', String(i));
              const v = td.querySelector('.bi-wpa-val');
              return {i, cls: v ? v.className : '',
                      before: v ? getComputedStyle(v, '::before').content
                                : ''};
            })""")
        signed = [c for c in cells
                  if "bi-pos" in c["cls"] or "bi-neg" in c["cls"]]
        assert any("bi-pos" in c["cls"] for c in signed), cells
        assert any("bi-neg" in c["cls"] for c in signed), cells
        for c in signed:
            glyph = _UP if "bi-pos" in c["cls"] else _DOWN
            assert glyph in c["before"], c
            ax = page.locator(
                f"[data-u968-cell='{c['i']}']").aria_snapshot()
            assert _no_glyph(ax), (c, ax)
            assert "percentage points" in ax, (c, ax)
        assert errors == [], errors
    finally:
        ctx.close()


_RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")
_TRI_CONTENT = re.compile(r'content:\s*"\\25B[2C]\s?"\s*;', re.I)
_ALT = re.compile(r'content:\s*"\\25B[2C]\s?"\s*/\s*"[^"]*"\s*;', re.I)


def _strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def test_no_triangle_rule_in_web_css_is_left_unruled():
    css_files = sorted((_REPO / "web" / "css").rglob("*.css"))
    assert len(css_files) >= 20, css_files
    missing = []
    seen = {}
    for path in css_files:
        rel = path.relative_to(_REPO).as_posix()
        css = _strip_comments(path.read_text(encoding="utf-8"))
        for sel, body in _RULE.findall(css):
            if not _TRI_CONTENT.search(body):
                continue
            seen[rel] = seen.get(rel, 0) + 1
            if not _ALT.search(body):
                missing.append(f"{rel}: {sel.strip()}")
    # S144-U-967's 8 rules plus this unit's 6, in five files; an empty
    # walk or a regex that matches nothing cannot pass.
    assert sum(seen.values()) >= 14, seen
    for rel in ("web/css/panels/champ_select_view.css",
                "web/css/panels/build_insights.css", "web/css/tokens.css"):
        assert seen.get(rel, 0) >= 2, (rel, seen)
    assert not missing, (
        "a triangle content rule has no CSS alt text (add"
        ' `content: "\\25B2" / "";` or a spoken word after it):\n'
        + "\n".join(missing))


def test_status_warn_glyph_is_silent_in_source():
    css = _strip_comments(
        (_REPO / "web" / "css" / "tokens.css").read_text(encoding="utf-8"))
    bodies = [b for s, b in _RULE.findall(css)
              if s.strip() == ".status-warn::before"]
    assert len(bodies) == 1, bodies
    assert re.search(r'content:\s*"\\26A0\s?"\s*/\s*""\s*;', bodies[0]), (
        bodies[0])
