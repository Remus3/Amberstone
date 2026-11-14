"""
tests/snapshot_panels/test_build_insights_header_acronyms.py
S144-U-407 (s144 uiux): the Build Insights WPA tables' "WPA" and
"Expected WP" column headers say what the acronyms mean, to a screen reader
and to the mouse.

WHY. web/js/panels/build_insights.js _tableHtml painted the two headers as
bare acronyms. MEASURED on the prior tree (Playwright accessibility tree,
/?ui_mock=1#build-insights, 1920x920, all four WPA tabs): the sortable
column header and its button were named "WPA" (spelled "W P A") and the
plain column header "Expected WP" ("Expected W P"). Nothing on the page
defines either: the tab captions say "Win Rate minus Expected WP" and never
expand WPA, and neither header carried a title, so a sighted user had no
way to learn the term either. Every WPA cell is announced under its column
header, so the spelled acronym was read before each value.

Fix: the painted acronym stays drawn as an aria-hidden <abbr> whose title is
the expansion (the mouse hover; the UA's dotted underline marks it), beside
ONE visually hidden run (the U-406 .bi-sr clip box): the sort button is named
"Win probability added (WPA)" (the visible label stays inside the name, WCAG
2.5.3 label in name, so a speech user can still say "click WPA") and the
plain header "Expected win probability". The sort arrow stays aria-hidden,
so a sort does not change either name.

The dotted underline is pinned in build_insights.css (`.bi-table thead
abbr`): the UA draws it only for abbr[title], and the app tooltip (main.js
initTooltips) moves title to data-tt on the first hover, so without the rule
the cue vanished after one look (measured; the hover case is red with the
rule removed). The app tooltip shows the expansion on hover.

Positive controls: the "Win Rate" header and the tab's own count header
(Buys / Games / Picks) keep their names; the header row's paint box is
pinned against the prior geometry by the unchanged header height floor and
the narrow-scroll guard (test_build_insights_narrow_table_scroll).

Drive path: the test_build_insights_wpa_spoken recipe (each tab opened
through its real tab button).
"""
import pytest

from tests.snapshot_panels.test_build_insights_wpa_spoken import _TABS, _open

_WPA = "Win probability added (WPA)"
_EXP = "Expected win probability"
_COUNT = {"items": "Buys", "skills": "Games", "runes": "Picks",
          "spells": "Picks"}

_HEAD = """(mount) => {
  const th = (cls) => document.querySelector(
    '#' + mount + ' table.bi-table thead th.' + cls);
  const one = (cls) => {
    const t = th(cls);
    const ab = t.querySelector('abbr');
    const sr = t.querySelector('.bi-sr');
    const b = sr ? sr.getBoundingClientRect() : null;
    const c = t.cloneNode(true);
    c.querySelectorAll('.bi-sr').forEach((n) => n.remove());
    return {
      painted: c.textContent.replace(/\\s+/g, ' ').trim(),
      abbr: ab ? {text: ab.textContent, title: ab.getAttribute('title'),
                  hidden: ab.getAttribute('aria-hidden')} : null,
      sr: sr ? sr.textContent : null,
      srBox: b ? [b.width, b.height, getComputedStyle(sr).position] : null,
      h: Math.round(t.getBoundingClientRect().height),
    };
  };
  return {wpa: one('bi-c-wpa'), exp: one('bi-c-exp')};
}"""


def _table(page, key):
    return page.locator(f"#{_TABS[key][0]} table.bi-table")


@pytest.mark.parametrize("key", list(_TABS))
def test_the_acronym_headers_are_named_in_words(mock_server, pw_browser, key):
    ctx, page, errors = _open(mock_server, pw_browser, key=key)
    try:
        tbl = _table(page, key)
        assert tbl.get_by_role("columnheader", name=_WPA,
                               exact=True).count() == 1
        assert tbl.get_by_role("button", name=_WPA, exact=True).count() == 1
        assert tbl.get_by_role("columnheader", name=_EXP,
                               exact=True).count() == 1
        # The bare acronyms no longer name anything.
        for bare in ("WPA", "Expected WP"):
            assert tbl.get_by_role("columnheader", name=bare,
                                   exact=True).count() == 0, bare
            assert tbl.get_by_role("button", name=bare,
                                   exact=True).count() == 0, bare
        # Controls: the other headers keep their names.
        assert tbl.get_by_role("button", name="Win Rate",
                               exact=True).count() == 1
        assert tbl.get_by_role("button", name=_COUNT[key],
                               exact=True).count() == 1
        assert not errors, errors[:3]
    finally:
        page.close()
        ctx.close()


def test_the_painted_acronyms_are_unchanged_and_carry_a_title(
        mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser)
    try:
        h = page.evaluate(_HEAD, _TABS["items"][0])
        # Default sort is WPA descending, so its arrow is painted after it.
        assert h["wpa"]["painted"] == "WPA v", h
        assert h["exp"]["painted"] == "Expected WP", h
        assert h["wpa"]["abbr"] == {"text": "WPA",
                                    "title": "Win probability added",
                                    "hidden": "true"}, h
        assert h["exp"]["abbr"] == {"text": "Expected WP",
                                    "title": "Expected win probability",
                                    "hidden": "true"}, h
        assert h["wpa"]["sr"] == _WPA and h["exp"]["sr"] == _EXP, h
        for col in ("wpa", "exp"):
            w, ht, pos = h[col]["srBox"]
            assert w <= 1 and ht <= 1 and pos == "absolute", h
            assert h[col]["h"] >= 42, h
        assert not errors, errors[:3]
    finally:
        page.close()
        ctx.close()


def test_a_sort_keeps_the_header_names(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser)
    try:
        tbl = _table(page, "items")
        btn = "#bi-table-mount th.bi-c-wpa .bi-sort-btn"
        page.click(btn)  # WPA descending -> ascending
        assert page.get_attribute("#bi-table-mount th.bi-c-wpa",
                                  "aria-sort") == "ascending"
        assert tbl.get_by_role("button", name=_WPA, exact=True).count() == 1
        page.click("#bi-table-mount th.bi-c-n .bi-sort-btn")
        assert page.get_attribute("#bi-table-mount th.bi-c-wpa",
                                  "aria-sort") is None
        assert tbl.get_by_role("columnheader", name=_WPA,
                               exact=True).count() == 1
        assert tbl.get_by_role("columnheader", name=_EXP,
                               exact=True).count() == 1
        assert not errors, errors[:3]
    finally:
        page.close()
        ctx.close()


_DECO = """() => [...document.querySelectorAll('#bi-table-mount thead abbr')]
  .map((a) => [a.textContent, getComputedStyle(a).textDecorationLine,
               getComputedStyle(a).textDecorationStyle])"""


def test_the_hover_expands_and_the_underline_cue_survives_it(
        mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser)
    try:
        want = [["WPA", "underline", "dotted"],
                ["Expected WP", "underline", "dotted"]]
        assert page.evaluate(_DECO) == want
        # The app tooltip (main.js initTooltips) shows the expansion and
        # moves title to data-tt; the dotted cue must not go with it.
        page.hover("#bi-table-mount th.bi-c-exp abbr")
        page.wait_for_selector(".app-tooltip.show", timeout=5_000)
        tip = page.text_content(".app-tooltip").replace("\n", " ")
        assert tip == "Expected win probability", tip
        page.hover("#bi-table-mount th.bi-c-wpa abbr")
        page.wait_for_function(
            "document.querySelector('.app-tooltip.show') && document"
            ".querySelector('.app-tooltip').textContent"
            ".replace(/\\n/g, ' ') === 'Win probability added'",
            timeout=5_000)
        page.mouse.move(5, 5)
        assert page.evaluate(_DECO) == want
        assert not errors, errors[:3]
    finally:
        page.close()
        ctx.close()
