"""
tests/snapshot_panels/test_player_snapshot_tag_count_s144u1002.py
S144-U-1002 (s144 uiux) - a graded player-snapshot card with one or two
tags is as tall as one with three, and as the empty card's reserve
(S144-U-689), at every width, so a grade landing after the empty paint
never moves the column.

THE DEFECT. The route emits 1 to 3 tags (dashboard/routes_player_snapshot
_derive_snapshot_tags: a FLAT profile drops the strong and the weak slot,
leaving the neutral one; a weakest axis that is a shape axis drops the
weak slot). Below the wide layout .ps-tags is a grid of fixed 11em columns
(S144-U-732), so its ROW count is ceil(tags / columns). The empty card's
reserve always lays out three "-" chips; a graded card with fewer tags
laid out fewer rows wherever the row holds fewer than three columns
(a card under about 544 px; the Home card below about 620 px of window).
Measured before the fix in headless Chromium: a 1-tag card 74 px shorter
than a 3-tag one at a 240 to 360 px card and 37 px at 420 to 560 px; the
Home card at a 400 px window 527.5 px graded with 1 tag against 601.5 px
empty, so the grade pulled everything below it up 74 px.

THE FIX (web/js/panels/player_snapshot.js _tagsHtml, player_snapshot.css).
A graded card pads its tag row to three cells with invisible, aria-hidden
.ps-tag-pad slots shaped like a chip, so the row count is the reserve's at
every width. The pads are not .ps-tag (no tone, never read, never counted
as a tag) and take no room in the wide layout's wrapping side column
(display:none there), where the tag count never sized a row.

Contract:
  - bare card, real route tag sets of 1, 2 and 3 tags, plus the empty
    card: one height at card widths 240 to 813 px;
  - the Home card at a 400 px window: a 1-tag graded card is the empty
    card's height;
  - pads are invisible, aria-hidden, not .ps-tag and never in the wide
    layout; the visible tag count is the model's.
"""

from __future__ import annotations

import json

from dashboard.routes_player_snapshot import _derive_snapshot_tags
from tests.snapshot_panels.test_home_snapshot_card import (
    _SNAPSHOT_MODEL as _HOME_MODEL,
)
from tests.snapshot_panels.test_home_snapshot_card import _open_home
from tests.snapshot_panels.test_player_snapshot_reserved_height_s144u689 import (
    _TOL_PX,
)
from tests.snapshot_panels.test_player_snapshot_view import (
    _EMPTY_MODEL,
    _FULL_MODEL,
)


def _gpi(strong: str, weak: str) -> dict:
    return {
        "strongest_axis": strong,
        "weakest_axis": weak,
        "axes": [{"key": "versatility", "score": 40.0}, {"key": "consistency", "score": 70.0}],
    }


# Real route output, not hand-written tag lists.
_TAGS_1 = _derive_snapshot_tags(_gpi("vision", "vision"))
_TAGS_2 = _derive_snapshot_tags(_gpi("objectives", "versatility"))
_TAGS_3 = _derive_snapshot_tags(_gpi("objectives", "tempo"))


def _model(tags) -> dict:
    m = json.loads(json.dumps(_FULL_MODEL))
    m["tags"] = tags
    return m


def test_route_tag_sets_are_one_two_and_three_long():
    # Anchor: without this a route change could make the contract vacuous.
    assert [len(_TAGS_1), len(_TAGS_2), len(_TAGS_3)] == [1, 2, 3], (_TAGS_1, _TAGS_2, _TAGS_3)


def _bare(mock_server, pw_browser, width, models, host_class="", viewport_w=1920):
    from tests.snapshot_panels.conftest import _WS_STUB

    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport={"width": viewport_w, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    try:
        page.goto(mock_server.url + "/?ui_mock=1", wait_until="domcontentloaded", timeout=15_000)
        return page.evaluate(
            """async ([models, width, hostClass]) => {
              const m = await import('/js/panels/player_snapshot.js');
              const out = [];
              for (const model of models) {
                const el = document.createElement('div');
                if (hostClass) el.className = hostClass;
                el.style.cssText =
                  'position:absolute;top:0;left:0;width:' + width + 'px';
                document.body.appendChild(el);
                m.renderPlayerSnapshot(el, model);
                const row = el.querySelector(':scope > .ps-tags');
                const pads = row ? [...row.querySelectorAll('.ps-tag-pad')]
                  : [];
                out.push({
                  h: el.getBoundingClientRect().height,
                  tags: row ? row.querySelectorAll('.ps-tag').length : 0,
                  rowText: row ? row.innerText.trim() : '',
                  pads: pads.map((p) => {
                    const cs = getComputedStyle(p);
                    return {
                      vis: cs.visibility, disp: cs.display,
                      aria: p.getAttribute('aria-hidden'),
                      isTag: p.classList.contains('ps-tag'),
                      h: p.getBoundingClientRect().height,
                    };
                  }),
                  chipH: row && row.querySelector('.ps-tag')
                    ? row.querySelector('.ps-tag')
                      .getBoundingClientRect().height : 0,
                });
                el.remove();
              }
              return out;
            }""",
            [models, width, host_class],
        )
    finally:
        ctx.close()


def test_card_height_follows_the_width_never_the_tag_count(mock_server, pw_browser):
    bad = []
    for width in (240, 300, 360, 420, 560, 813):
        r1, r2, r3, re_ = _bare(
            mock_server, pw_browser, width, [_model(_TAGS_1), _model(_TAGS_2), _model(_TAGS_3), _EMPTY_MODEL]
        )
        h3 = r3["h"]
        assert h3 > 300, (width, h3)
        for name, r in (("1 tag", r1), ("2 tags", r2), ("empty", re_)):
            if abs(r["h"] - h3) > _TOL_PX:
                bad.append(f"{width}: {name} {r['h']:.1f} vs 3 tags {h3:.1f}")
    assert not bad, "a grade with fewer tags than the reserve reflows the column: " + "; ".join(bad)


def test_pads_are_invisible_unread_slots_never_tags(mock_server, pw_browser):
    r1, r2, r3 = _bare(mock_server, pw_browser, 360, [_model(_TAGS_1), _model(_TAGS_2), _model(_TAGS_3)])
    assert [r1["tags"], r2["tags"], r3["tags"]] == [1, 2, 3]
    assert [len(r1["pads"]), len(r2["pads"]), len(r3["pads"])] == [2, 1, 0]
    for r in (r1, r2):
        for p in r["pads"]:
            assert p["vis"] == "hidden", p
            assert p["aria"] == "true", p
            assert p["isTag"] is False, p
            # Shaped like a chip, so a pad alone on a row is a chip tall.
            assert abs(p["h"] - r["chipH"]) <= _TOL_PX, (p, r["chipH"])
    # innerText skips visibility:hidden text: only the model's words read.
    assert r1["rowText"] == _TAGS_1[0]["label"], r1["rowText"]


def test_wide_layout_draws_no_pads(mock_server, pw_browser):
    (r1,) = _bare(mock_server, pw_browser, 1800, [_model(_TAGS_1)], host_class="ps-wide-host", viewport_w=1920)
    assert r1["tags"] == 1
    assert all(p["disp"] == "none" for p in r1["pads"]), r1["pads"]


def _home_card_height(mock_server, pw_browser, model, w):
    ctx, page, errors = _open_home(pw_browser, mock_server, w=w, h=1080, start_tab=None)
    try:
        page.route(
            "**/api/player-snapshot*",
            lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(model)),
        )
        page.locator('.home-mode-tab[data-hmode="SR"]').click()
        if model.get("empty"):
            want = "(document.querySelector('#home-snapshot-card .ps-empty-msg') || {}).textContent === " + json.dumps(
                model["dial"]["label"]
            )
        else:
            want = "(document.querySelector('#home-snapshot-card .ps-dial-value') || {}).textContent === " + json.dumps(
                str(model["dial"]["value"])
            )
        page.wait_for_function(want, timeout=10_000)
        h = page.eval_on_selector("#home-snapshot-card", "el => el.getBoundingClientRect().height")
        assert errors == [], errors
        return h
    finally:
        ctx.close()


def test_home_one_tag_grade_holds_the_empty_card_height(mock_server, pw_browser):
    one = json.loads(json.dumps(_HOME_MODEL))
    one["tags"] = _TAGS_1
    graded = _home_card_height(mock_server, pw_browser, one, 400)
    empty = _home_card_height(mock_server, pw_browser, _EMPTY_MODEL, 400)
    assert graded > 300, graded
    assert abs(graded - empty) <= _TOL_PX, (
        f"Home at 400 px: 1-tag graded {graded:.1f} px, empty {empty:.1f} px - the grade moves the column"
    )
