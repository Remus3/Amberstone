"""Pin the TFT Post Game Review lists as named by their own section heads.

tests/snapshot_panels/test_tft_pgr_list_names_s144u773.py
S144-U-773 (s144 uiux), the NEXT CANDIDATE of cycle 719. The TFT card
(web/js/panels/last_match.js _renderTftLastMatch) paints five sections,
each under an h3: Final board, Traits, Augments, HP curve, Lobby. Measured
on the parent (headless Chromium, CDP Accessibility, 1920x920, ?ui_mock=1
&mode=tft and &mode=tft_merged): the h3 outline is right, but every list
under it (ul.lm-tft-board, ul.lm-tft-traits, ul.lm-tft-lobby, and the
augment chips when the client recorded any) is an UNNAMED list. A screen
reader moving by list (the list quick key) lands on "list, 8 items" with no
word for whose list it is - the board, the traits or the lobby - because
the heading it skipped is not part of the list (WCAG 1.3.1, 2.4.6).

Ruling pinned here (name the list by its own head, not a landmark):
  - each list inside a .lm-tft-section is aria-labelledby the h3 of that
    same section (ids lm-tft-h-board / -traits / -augments / -lobby), so
    the list's name is the visible head word, "Traits (unit counts)"
    included when the tier state is unknown;
  - not regions: five named <section> landmarks on one card is landmark
    noise, and the S144-U-770 outline already reaches each section by its
    h3; the S144-U-772 roster precedent names the widget, not the page;
  - the HP curve section holds no list (a note only), so it gets no id;
  - paint unchanged: ids and aria-labelledby only, no CSS selects either.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
TFT_FIXTURE = ROOT / "web" / "data" / "ui_mock" / "last_match_tft.json"
VIEWPORT = {"width": 1920, "height": 920}

# (case id, ?mode=, augments injected into the payload or None)
_CASES = [
    ("eog", "tft", None),
    ("merged", "tft_merged", None),
    # The real payloads carry no augments (the client recorded none), so
    # the recorded-augments branch is driven by the same real payload with
    # three augment names added and augments_recorded true.
    ("augments", "tft", ["Pandora's Items", "Featherweights", "Level Up!"]),
]

_HEADS = {
    "eog": ["Final board", "Traits (unit counts)", "Lobby"],
    "merged": ["Final board", "Traits", "Lobby"],
    "augments": ["Final board", "Traits (unit counts)", "Augments", "Lobby"],
}

_STATIC = """() => [...document.querySelectorAll('#lm-tft ul')].map((ul) => {
  const ids = (ul.getAttribute('aria-labelledby') || '').split(/\\s+/)
    .filter(Boolean);
  const sec = ul.closest('.lm-tft-section');
  const head = sec ? sec.querySelector('h3') : null;
  return {
    cls: ul.className,
    items: ul.children.length,
    ids,
    ownHead: ids.length === 1 && !!head
      && document.getElementById(ids[0]) === head,
    unique: ids.every((id) => document.querySelectorAll(
      '[id="' + id + '"]').length === 1),
    headText: head ? head.textContent.trim() : null,
  };
})"""


def _ax_lists(ctx, page):
    """Chromium's accessibility tree under #lm-tft: every non-ignored list
    as (name, number of listitem children)."""
    cdp = ctx.new_cdp_session(page)
    obj = cdp.send("Runtime.evaluate", {
        "expression": "document.getElementById('lm-tft')",
    })["result"]
    part = cdp.send("Accessibility.getPartialAXTree", {
        "objectId": obj["objectId"], "fetchRelatives": False,
    })["nodes"]
    root = part[0]["nodeId"] if part else None
    full = cdp.send("Accessibility.getFullAXTree")["nodes"]
    cdp.detach()
    by_id = {n["nodeId"]: n for n in full}

    def role(n):
        return (n.get("role") or {}).get("value")

    out: list[tuple[str, int]] = []

    def walk(nid):
        n = by_id.get(nid)
        if n is None:
            return
        if not n.get("ignored") and role(n) == "list":
            name = ((n.get("name") or {}).get("value") or "").strip()
            out.append((name, sum(
                1 for c in n.get("childIds") or []
                if role(by_id.get(c, {})) == "listitem")))
        for c in n.get("childIds") or []:
            walk(c)

    if root is not None:
        walk(root)
    return out


@pytest.fixture(scope="module", params=_CASES, ids=[c[0] for c in _CASES])
def measured(request, mock_server, pw_browser):
    case, mode, augments = request.param
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport=VIEWPORT)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if augments is not None:
        doc = json.loads(TFT_FIXTURE.read_text(encoding="utf-8"))
        doc["match"]["augments"] = augments
        doc["match"]["augments_recorded"] = True
        body = json.dumps(doc)
        page.route("**/data/ui_mock/last_match_tft.json",
                   lambda route: route.fulfill(
                       status=200, content_type="application/json",
                       body=body))
    try:
        page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(() => { const h = document.getElementById('lm-tft');"
            " return !!(h && !h.hidden && h.querySelector('.lm-tft-place')); })()",
            timeout=10_000,
        )
        static = page.evaluate(_STATIC)
        heads = page.evaluate(
            "() => [...document.querySelectorAll('#lm-tft h3')]"
            ".map((h) => [h.textContent.trim(), h.id])")
        lists = _ax_lists(ctx, page)
    finally:
        page.close()
        ctx.close()
    return case, static, lists, errors, heads


def test_each_list_is_labelled_by_its_own_section_head(measured):
    case, static, _lists, errors, _heads = measured
    assert errors == [], errors
    # Anchor: the card really rendered its lists (an empty card would pass
    # the per-list checks vacuously).
    assert [s["headText"] for s in static] == _HEADS[case], static
    for s in static:
        assert s["items"] >= 1, s
        assert s["ownHead"] is True, s
        assert s["unique"] is True, s


def test_accessibility_tree_names_every_list_by_its_head(measured):
    case, _static, lists, errors, _heads = measured
    assert errors == [], errors
    # The h3 paints uppercase (text-transform), and Chromium's name carries
    # the painted case, so the comparison is case-folded.
    assert [name.casefold() for name, _ in lists] == [
        h.casefold() for h in _HEADS[case]], (case, lists)
    for name, n in lists:
        assert n >= 1, (case, name, n)
    lobby = [n for name, n in lists if name.casefold() == "lobby"]
    assert lobby == [8], (case, lists)


def test_only_a_head_over_a_list_carries_an_id(measured):
    """Every section head is still painted; a head over a list carries its
    lm-tft-h-<topic> id, the HP curve head (a note only) carries none."""
    case, _static, _lists, _errors, heads = measured
    want_ids = {
        "Final board": "lm-tft-h-board",
        "Traits": "lm-tft-h-traits",
        "Traits (unit counts)": "lm-tft-h-traits",
        "Augments": "lm-tft-h-augments" if case == "augments" else "",
        "HP curve": "",
        "Lobby": "lm-tft-h-lobby",
    }
    assert [t for t, _ in heads] == [
        _HEADS[case][0], _HEADS[case][1], "Augments", "HP curve", "Lobby"], (
        case, heads)
    for text, hid in heads:
        assert hid == want_ids[text], (case, text, hid)
