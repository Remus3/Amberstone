"""Pin the League Post Game Review lists as named by their own heads.

tests/snapshot_panels/test_pgr_list_names_s144u774.py
S144-U-774 (s144 uiux), the League sibling of S144-U-773 (the TFT card).
The League Post Game Review (web/index.html #lm-body) paints three Quick
Review columns, each a <ul> under its own h3 ("What went right", "What went
wrong as a team", "What you fail most at"), the "Phases that mattered" <ol>
under its h3, and the "Decision branches" <ol> under its h3. Measured on the
parent (headless Chromium, CDP Accessibility, 1920x920, ?ui_mock=1 with
mode sr / aram / arena / brawl): every one of those lists is an UNNAMED
list, so a screen reader moving by list hears "list, 3 items" with no word
for which column it is (WCAG 1.3.1, 2.4.6). The Decision branches list was
also exposed EMPTY ("list, 0 items") beside its own "No branch capture for
this match." line.

Ruling pinned here (the S144-U-773 rule, name the list by its own head):
  - each list is aria-labelledby the h3 of its own column / card, by a
    static id in web/index.html (lm-qr-h-right / -wrong / -chronic,
    lm-wpa-h, lm-br-h), so the name is the visible head word;
  - not regions: the S144-U-770 outline already reaches each head;
  - an empty Decision branches list is hidden, so the card's empty line is
    the one thing it says (web/js/panels/branch_review.js);
  - paint unchanged: ids, aria-labelledby and an empty list's hidden only.
"""
from __future__ import annotations

import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

VIEWPORT = {"width": 1920, "height": 920}

_QR = [
    ("lm-qr-right", "lm-qr-h-right", "What went right"),
    ("lm-qr-wrong", "lm-qr-h-wrong", "What went wrong as a team"),
    ("lm-qr-chronic", "lm-qr-h-chronic", "What you fail most at"),
]
_WPA = ("lm-wpa-list", "lm-wpa-h", "Phases that mattered")
_BR = ("lm-br-list", "lm-br-h", "Decision branches")

_BRANCHES = {
    "my_champion": "Jinx", "enemy": "Caitlyn", "mode": "sr",
    "branches": [
        {"game_time_s": 312, "band": "even", "item_count": 2,
         "choices": [{"key": "A", "label": "Hold the wave",
                      "confidence": "high"}]},
        {"game_time_s": 905, "band": "ahead", "item_count": 3,
         "choices": [{"key": "A", "label": "Take the drake",
                      "confidence": "mid"}]},
    ],
}

_STATIC = """(rows) => rows.map(([listId, headId]) => {
  const list = document.getElementById(listId);
  const head = document.getElementById(headId);
  const ids = list ? (list.getAttribute('aria-labelledby') || '')
    .split(/\\s+/).filter(Boolean) : [];
  const box = list ? list.closest('.lm-qr-col, .lm-wpa-wrap, .lm-br-wrap')
    : null;
  return {
    listId, ids,
    headTag: head ? head.tagName : null,
    headText: head ? head.textContent.trim() : null,
    sameBox: !!(box && head && box.contains(head)),
    unique: document.querySelectorAll('[id="' + headId + '"]').length,
  };
})"""


def _ax_list(ctx, page, list_id):
    """Chromium's node for #list_id: (role, name, listitem count), or None
    when the accessibility tree ignores it (hidden)."""
    cdp = ctx.new_cdp_session(page)
    obj = cdp.send("Runtime.evaluate", {
        "expression": f"document.getElementById({list_id!r})",
    })["result"]
    node = cdp.send("Accessibility.getPartialAXTree", {
        "objectId": obj["objectId"], "fetchRelatives": False,
    })["nodes"][0]
    full = {n["nodeId"]: n for n in cdp.send("Accessibility.getFullAXTree")["nodes"]}
    cdp.detach()
    if node.get("ignored"):
        return None
    kids = [full.get(c, {}) for c in node.get("childIds") or []]
    items = sum(1 for k in kids
                if (k.get("role") or {}).get("value") == "listitem")
    return ((node.get("role") or {}).get("value"),
            ((node.get("name") or {}).get("value") or "").strip(), items)


def _open(pw_browser, mock_server, mode, branches):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport=VIEWPORT)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if branches is not None:
        body = json.dumps(branches)
        page.route("**/api/branch-review*", lambda route: route.fulfill(
            status=200, content_type="application/json", body=body))
    page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#last-match",
              wait_until="domcontentloaded", timeout=15_000)
    # The Quick Review columns have left their "loading..." placeholder and
    # the Decision branches card has painted (empty line or rows).
    page.wait_for_function(
        "(() => { const r = document.getElementById('lm-qr-right');"
        " const w = document.getElementById('lm-branch-review');"
        " const e = document.getElementById('lm-br-empty');"
        " const l = document.getElementById('lm-br-list');"
        " return !!(r && r.children.length"
        "   && !/loading/.test(r.textContent) && w && !w.hidden"
        "   && (!e.hidden || l.children.length)); })()",
        timeout=10_000)
    page.wait_for_timeout(200)
    return ctx, page, errors


@pytest.fixture(scope="module", params=["sr", "aram", "arena", "brawl"])
def measured(request, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, request.param, None)
    try:
        static = page.evaluate(_STATIC, [[a, b] for a, b, _ in (*_QR, _WPA, _BR)])
        qr = [_ax_list(ctx, page, lid) for lid, _, _ in _QR]
        br_empty_shown = page.evaluate(
            "!document.getElementById('lm-br-empty').hidden")
        br = _ax_list(ctx, page, _BR[0])
        # The phases card stays hidden while the mock carries no phases; drive
        # it with two rows so its list is in the tree.
        page.evaluate(
            "(() => { document.getElementById('lm-wpa-wrap').hidden = false;"
            " document.getElementById('lm-wpa-list').innerHTML ="
            " '<li>a</li><li>b</li>'; })()")
        wpa = _ax_list(ctx, page, _WPA[0])
    finally:
        page.close()
        ctx.close()
    return request.param, static, qr, br_empty_shown, br, wpa, errors


def test_each_list_is_labelled_by_its_own_head(measured):
    mode, static, *_rest, errors = measured
    assert errors == [], errors
    want = [*_QR, _WPA, _BR]
    assert [s["listId"] for s in static] == [w[0] for w in want]
    for s, (_lid, hid, text) in zip(static, want):
        assert s["ids"] == [hid], (mode, s)
        assert s["headTag"] == "H3", (mode, s)
        assert s["headText"] == text, (mode, s)
        assert s["sameBox"] is True, (mode, s)
        assert s["unique"] == 1, (mode, s)


def test_quick_review_lists_are_named_in_the_tree(measured):
    mode, _static, qr, *_rest, errors = measured
    assert errors == [], errors
    for got, (_lid, _hid, text) in zip(qr, _QR):
        assert got is not None, (mode, text)
        role, name, items = got
        assert role == "list", (mode, got)
        # The h3 paints uppercase; Chromium's name keeps the source case or
        # the painted one, so compare case-folded.
        assert name.casefold() == text.casefold(), (mode, got)
        assert items >= 1, (mode, got)


def test_phases_list_is_named_in_the_tree(measured):
    mode, *_rest, wpa, errors = measured
    assert errors == [], errors
    assert wpa is not None, mode
    assert wpa[0] == "list" and wpa[2] == 2, (mode, wpa)
    assert wpa[1].casefold() == _WPA[2].casefold(), (mode, wpa)


def test_empty_branch_list_is_not_exposed(measured):
    mode, _static, _qr, br_empty_shown, br, _wpa, errors = measured
    assert errors == [], errors
    # Anchor: the mock payload has no branches, so the empty line shows.
    assert br_empty_shown is True, mode
    assert br is None, (mode, br)


def test_branch_rows_list_is_named_in_the_tree(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, "sr", _BRANCHES)
    try:
        empty_shown = page.evaluate(
            "!document.getElementById('lm-br-empty').hidden")
        br = _ax_list(ctx, page, _BR[0])
    finally:
        page.close()
        ctx.close()
    assert errors == [], errors
    assert empty_shown is False
    assert br is not None
    assert br[0] == "list" and br[2] == 2, br
    assert br[1].casefold() == _BR[2].casefold(), br
