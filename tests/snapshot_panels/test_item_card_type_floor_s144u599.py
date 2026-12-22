"""
tests/snapshot_panels/test_item_card_type_floor_s144u599.py
S144-U-599 (s144 uiux): the WP-D1 item card keeps the dashboard type floor
on the dashboard, and the documented overlay chip scale on the overlay.

THE DEFECT. web/js/lib/overlay_tooltip.js _renderInto sizes the card body
(the S144-U-598 note, the stats lines and the passive prose) with
``var(--fs-ov-chip,13px)``. RM-139 declares --fs-ov-chip ONLY on
``:root:has(> body[data-shell="overlay"])`` (web/css/overlay.css), so the
item-184 sub-floor exception is overlay-only, and overlay.css says "On the
dashboard the :has never matches, so the floor still holds there". But on
the dashboard the var() is unset there and takes its own literal fallback,
13px: the card shown on every Active Match build icon renders its whole body
at 13px, under the 16px --fs-xs floor (web/css/tokens.css), with no
exception documented for the dashboard. Measured headless on HEAD (sr,
1920x920, keyboard focus on a DEFENSE tile, the real DDragon descriptions
below): note 13px, every stats row 13px, passive 13px. RM-139's own
dashboard test only proved the TOKEN is absent, never what the card then
renders.

THE RULING (docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md, S144-U-599). The card
body falls back to the dashboard floor token, not to a literal:
``var(--fs-ov-chip,var(--fs-xs,16px))``. On the overlay --fs-ov-chip is set
and the documented 13px chip scale is unchanged; on the dashboard the body
reads --fs-xs and tracks a re-tune of it. The name stays 16px bold white, so
it is never smaller than its body on either surface.

The three items are the DEFENSE picks of the S144-U-283 /api/ds-preview
payload; their names and descriptions are the real DDragon item.json rows
(data/meta/ddragon_items.json), not invented.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels._repaint_clock import RepaintClock
from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_overlay_build_grown_fit import (
    _BUILD_PLAN,
    _DS_PREVIEW,
)

_REPO = Path(__file__).resolve().parents[2]
TILE = "#am-build-body [data-def-item]"
_PICKS = _DS_PREVIEW["defensive"]

_ITEMS = {"data": {
    "3156": {"name": "Maw of Malmortius", "description": (
        "<mainText><stats><attention>60</attention> Attack Damage<br>"
        "<attention>15</attention> Ability Haste<br><attention>40</attention>"
        " Magic Resist</stats><br><br><passive>Lifeline</passive><br>Taking"
        " magic damage that would reduce your Health below 30% grants a"
        " <shield>magic damage Shield</shield> for 3 seconds and <lifeSteal>"
        "10% Omnivamp</lifeSteal> until end of combat.</mainText>")},
    "3053": {"name": "Sterak's Gage", "description": (
        "<mainText><stats><attention>400</attention> Health<br><attention>"
        "20%</attention> Tenacity</stats><br><br><passive>The Claws that"
        " Catch</passive><br>Gain <scaleAD>bonus Attack Damage</scaleAD>."
        "<br><br><passive>Lifeline</passive><br>Taking damage that would"
        " reduce your Health below 30% grants a <shield>decaying Shield"
        "</shield> for 4.5 seconds.</mainText>")},
    "3102": {"name": "Banshee's Veil", "description": (
        "<mainText><stats><attention>105</attention> Ability Power<br>"
        "<attention>40</attention> Magic Resist</stats><br><br><passive>"
        "Annul</passive><br>Grants a Spell Shield that blocks the next enemy"
        " Ability.</mainText>")},
}}

# Every row of the shown card: the name (first child), then each body row
# with its own text (the note, every stats line, the passive block).
_CARD = """() => {
  const t = document.querySelector('#rc-item-tip');
  if (!t || getComputedStyle(t).visibility !== 'visible') return null;
  const fs = (el) => parseFloat(getComputedStyle(el).fontSize);
  const name = t.firstElementChild;
  const body = [];
  [...t.children].slice(1).forEach((blk) => {
    const rows = blk.children.length ? [...blk.children] : [blk];
    rows.forEach((r) => body.push({text: r.textContent, fs: fs(r)}));
  });
  const r = t.getBoundingClientRect();
  return {
    name: name.textContent, nameFs: fs(name),
    nameWeight: getComputedStyle(name).fontWeight,
    note: (t.querySelector('[data-tip-note]') || {}).textContent || null,
    body,
    floor: parseFloat(getComputedStyle(document.documentElement)
      .getPropertyValue('--fs-xs')),
    chip: getComputedStyle(document.documentElement)
      .getPropertyValue('--fs-ov-chip').trim(),
    inView: r.left >= 0 && r.top >= 0 && r.right <= innerWidth
      && r.bottom <= innerHeight,
  };
}"""


def _fulfil_with(body):
    def handler(route, _request):
        route.fulfill(status=200, content_type="application/json", body=body)
    return handler


def _open(pw_browser, mock_server, size, query):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": size[0], "height": size[1]})
    page = ctx.new_page()
    page.set_default_timeout(5_000)
    page.add_init_script(_WS_STUB)
    clock = RepaintClock(page)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/ds-preview", _fulfil_with(json.dumps(_DS_PREVIEW)))
    page.route("**/api/build-plan", _fulfil_with(json.dumps(_BUILD_PLAN)))
    page.route("**/api/dictionary/items", _fulfil_with(json.dumps(_ITEMS)))
    try:
        page.goto(mock_server.url + f"/?ui_mock=1&mode=sr{query}#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        clock.wait(
            """() => [...document.querySelectorAll('#am-build-body > *')]
                 .some((k) => (k.textContent || '').trim()
                   .startsWith('DEFENSE'))""", timeout=20_000)
        page.wait_for_timeout(600)
        page.mouse.move(0, 0)
    except Exception:
        page.close()
        ctx.close()
        raise
    return ctx, page, errors


# The overlay case runs at 1920x1080, where the overlay fit keeps the DEFENSE
# row (S144-U-283 / S144-U-597); the dashboard at the 1920x920 baseline.
@pytest.fixture(params=[((1920, 920), ""), ((1920, 1080), "&overlay=1")],
                ids=["dashboard", "overlay"])
def am(request, mock_server, pw_browser):
    size, query = request.param
    ctx, page, errors = _open(pw_browser, mock_server, size, query)
    yield ("overlay" if query else "dashboard"), page, errors
    page.close()
    ctx.close()


def _show_card(page, n):
    """Keyboard focus on DEFENSE tile n; wait for its full card."""
    pick = _PICKS[n]
    page.locator(TILE).nth(n).focus()
    page.wait_for_function(
        "([nm, nt]) => { const t = document.querySelector('#rc-item-tip');"
        " if (!t || getComputedStyle(t).visibility !== 'visible') return false;"
        " const n = t.querySelector('[data-tip-note]');"
        " return t.firstElementChild.textContent === nm"
        " && !!n && n.textContent === nt && t.children.length >= 4; }",
        arg=[pick["name"], pick["reason"]], timeout=3_000)
    return page.evaluate(_CARD)


@pytest.mark.parametrize("n", [0, 1, 2])
def test_card_body_type_per_surface(am, n):
    surface, page, errors = am
    card = _show_card(page, n)
    assert card and card["note"] == _PICKS[n]["reason"], card
    texts = [b["text"] for b in card["body"]]
    # The real card: note, every stats line, the passive block.
    assert len(texts) >= 4, texts
    assert texts[0] == _PICKS[n]["reason"], texts
    if surface == "dashboard":
        assert card["chip"] == "", card["chip"]
        assert card["floor"] == 16.0, card["floor"]
        low = [b for b in card["body"] if b["fs"] < card["floor"]]
        assert not low, f"card rows under the --fs-xs floor: {low}"
    else:
        assert card["chip"] == "13px", card["chip"]
        assert {b["fs"] for b in card["body"]} == {13.0}, card["body"]
    # Hierarchy: the name is never smaller than its body, and stays bold.
    assert card["nameFs"] == 16.0, card
    assert card["nameFs"] >= max(b["fs"] for b in card["body"]), card
    assert card["nameWeight"] == "700", card
    assert card["inView"], card
    assert not errors, errors[:3]


def test_dashboard_card_body_tracks_the_floor_token(mock_server, pw_browser):
    """The dashboard body reads --fs-xs itself, not a literal that equals it."""
    ctx, page, errors = _open(pw_browser, mock_server, (1920, 920), "")
    try:
        page.add_style_tag(content=":root { --fs-xs: 17px; }")
        card = _show_card(page, 0)
        assert card["floor"] == 17.0, card["floor"]
        assert {b["fs"] for b in card["body"]} == {17.0}, card["body"]
        assert not errors, errors[:3]
    finally:
        page.close()
        ctx.close()


def test_no_literal_sub_floor_fallback_left_in_the_card():
    src = (_REPO / "web/js/lib/overlay_tooltip.js").read_text(encoding="utf-8")
    assert "var(--fs-ov-chip,13px)" not in src
    assert "var(--fs-ov-chip, 13px)" not in src
    assert "var(--fs-ov-chip,var(--fs-xs,16px))" in src


@pytest.mark.parametrize("rel", [
    "web/js/lib/overlay_tooltip.js",
    "tests/snapshot_panels/test_item_card_type_floor_s144u599.py",
    "tests/test_overlay_d1_item_tooltip.py",
])
def test_touched_files_are_ascii_lf(rel):
    raw = (_REPO / rel).read_bytes()
    assert all(b < 128 for b in raw), rel
    assert b"\r" not in raw, rel
