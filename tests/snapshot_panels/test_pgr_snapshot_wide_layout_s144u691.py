"""
tests/snapshot_panels/test_pgr_snapshot_wide_layout_s144u691.py
S144-U-691 (s144 uiux) - on a wide Post Game Review the player-snapshot
card lays its dial, stats and tags side by side, as Home's does
(S144-U-690), instead of stretching one column across the page.

THE DEFECT. MEASURED in headless Chromium under /?ui_mock=1&mode=sr
#last-match with a graded rubric, before the fix. The card
(#pgr-snapshot-card, first child of #lm-body) is one flex column at every
width. At 1920x920 it was 1810 px wide and 529 px tall: a 162 px dial
centred alone in a 1766 px row, 1766 px mini tiles and bars, and a 1766 px
wide View Profile button. It filled 118-647 of a 920 px window, so the
Takeaway started at 660, the hero row at 724, and the build / WPA strip
(854) was cut at the fold.

THE FIX. The S144-U-690 wide grid moved out of home.css into the component
(web/css/panels/player_snapshot.css) as an opt-in host class,
.ps-wide-host, which both mounts in web/index.html carry. From 1200 px of
window up the card is header across, dial left over two rows, minis over
bars in the middle, tags over View Profile in a 13em column on the right.
The empty card's invisible reserve takes the same grid, so empty and graded
stay one height. Narrower windows (the 923x1280 companion) keep the column.
"""
import json

import pytest

ROOT_SEL = "pgr-snapshot-card"

_GEOM = """
(id) => {
  const card = document.getElementById(id);
  const q = (s) => {
    const el = card.querySelector(':scope > ' + s)
      || card.querySelector(':scope > .ps-reserve > ' + s);
    if (!el) return null;
    const b = el.getBoundingClientRect();
    return {top: b.top, bottom: b.bottom, left: b.left, right: b.right,
            w: b.width, h: b.height};
  };
  const box = (sel) => {
    const el = document.querySelector(sel);
    if (!el || !el.getClientRects().length) return null;
    const b = el.getBoundingClientRect();
    return {top: b.top, bottom: b.bottom};
  };
  const cb = card.getBoundingClientRect();
  const outside = [];
  for (const el of card.querySelectorAll('*')) {
    if (!el.getClientRects().length) continue;
    const b = el.getBoundingClientRect();
    if (b.left < cb.left - 0.5 || b.right > cb.right + 0.5
        || b.top < cb.top - 0.5 || b.bottom > cb.bottom + 0.5) {
      outside.push(String(el.className && el.className.baseVal !== undefined
        ? el.className.baseVal : el.className).slice(0, 40));
    }
  }
  return {
    card: {top: cb.top, bottom: cb.bottom, left: cb.left, right: cb.right,
           w: cb.width, h: cb.height},
    scrollW: card.scrollWidth, clientW: card.clientWidth,
    empty: card.classList.contains('ps-is-empty'),
    header: q('.ps-header'), dial: q('.ps-dial'), minis: q('.ps-minis'),
    bars: q('.ps-bars'), tags: q('.ps-tags'), prof: q('.ps-viewprofile'),
    outside: outside.slice(0, 8),
    hero: box('#lm-body .lm-hero'),
    bwpa: box('#pgr-build-wpa-mount'),
    vh: window.innerHeight,
  };
}
"""

_RUBRIC = {
    "ok": True, "match_id": "MOCK_9003", "role": "MIDDLE",
    "total_score": 61.0, "percentile_grade": "B",
    "components": {"kda": 2.0, "cs_per_min": 1.0, "obj_participation": 0.5,
                   "vision": 0.4, "dpm": 1.5},
    "weights_used": {"kda": 1.5, "cs_per_min": 1.2, "obj_participation": 0.8,
                     "vision_score": 0.5, "damage_per_min": 1.0},
}

_LANDED = (
    "document.querySelector('#lm-mode-tag') && "
    "document.querySelector('#lm-mode-tag').textContent.trim() !== '-' && "
    "document.querySelector('#lm-mode-tag').textContent.trim() !== ''"
)

# Career rows for the mock review (Mid Ahri, champion 103): two of its build
# items and the three max orders, the shape /api/item-wpa and /api/skill-wpa
# answer (test_last_match_build_wpa_contrast.py uses the same rows).
_CAREER_ITEMS = [
    {"item_id": 3157, "name": "Zhonya's Hourglass", "wpa": 0.031, "n": 42},
    {"item_id": 3089, "name": "Rabadon's Deathcap", "wpa": -0.024, "n": 31},
]
_CAREER_SKILLS = [
    {"champion_id": 103, "skill": "Q", "wpa": 0.018, "n": 64},
    {"champion_id": 103, "skill": "W", "wpa": -0.011, "n": 22},
    {"champion_id": 103, "skill": "E", "wpa": 0.004, "n": 25},
]


def _answer(rows):
    body = json.dumps({"ok": True, "items": rows})
    return lambda route: route.fulfill(
        status=200, content_type="application/json", body=body)


_WIDE = [(1920, 920), (1366, 768), (1280, 720)]
_NARROW = [(923, 1280), (1024, 600)]


def _open_pgr(mock_server, pw_browser, w, h, *, graded=True):
    from tests.snapshot_panels.conftest import _WS_STUB

    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": w, "height": h})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    body = _RUBRIC if graded else {"ok": False}
    page.route("**/api/post-game-rubric**", lambda r: r.fulfill(
        status=200, content_type="application/json", body=json.dumps(body)))
    page.route("**/api/post-game-wpa**", lambda r: r.fulfill(
        status=404, content_type="application/json",
        body=json.dumps({"ok": False})))
    # S144-T-2966: the build / WPA strip paints only from its career routes'
    # answers (an unanswered route leaves its row out, with neither the strip
    # hides), and the mock server answers neither. So both answer here.
    for route, rows in (("item", _CAREER_ITEMS), ("skill", _CAREER_SKILLS)):
        page.route(f"**/api/{route}-wpa*", _answer(rows))
    page.goto(mock_server.url + "/?ui_mock=1&mode=sr#last-match",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(_LANDED, timeout=10_000)
    page.wait_for_selector(
        "#pgr-build-wpa-mount:not([aria-busy]) .pbw-skill-row", timeout=10_000)
    want = ("#pgr-snapshot-card:not(.ps-is-empty) .ps-dial-value" if graded
            else "#pgr-snapshot-card.ps-is-empty .ps-empty-msg")
    page.wait_for_selector(want, timeout=10_000)
    return ctx, page, errors


def _geom(mock_server, pw_browser, vp, *, graded=True):
    ctx, page, errors = _open_pgr(mock_server, pw_browser, *vp, graded=graded)
    try:
        g = page.evaluate(_GEOM, ROOT_SEL)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    return g


@pytest.mark.parametrize("vp", _WIDE, ids=lambda v: f"{v[0]}x{v[1]}")
def test_wide_pgr_card_sets_dial_stats_and_tags_side_by_side(
        mock_server, pw_browser, vp):
    g = _geom(mock_server, pw_browser, vp)
    assert not g["empty"], g
    d, mi, ba, ta, pr, hd = (g["dial"], g["minis"], g["bars"], g["tags"],
                             g["prof"], g["header"])
    # Header across the top.
    assert hd["bottom"] <= min(d["top"], mi["top"], ta["top"]) + 0.5, g
    assert hd["w"] >= g["card"]["w"] - 2 * 20 - 4 - 1, g
    # Dial left; minis over bars in the middle; tags over View Profile right.
    assert d["right"] <= mi["left"] - 8, g
    assert abs(mi["left"] - ba["left"]) <= 0.5, g
    assert mi["bottom"] <= ba["top"], g
    assert mi["right"] <= ta["left"] - 8 and ba["right"] <= pr["left"] - 8, g
    assert ta["bottom"] <= pr["top"], g
    assert abs(d["top"] - mi["top"]) <= 0.5, g
    assert d["bottom"] <= ba["bottom"] + 0.5, g
    # View Profile keeps the hit floor and is no longer a full-width bar.
    assert pr["h"] >= 42 - 0.5, g
    assert pr["w"] <= 0.4 * g["card"]["w"], g
    assert ba["w"] >= 400, g
    # Nothing escapes the card; it is far shorter than the 529 px column.
    assert g["outside"] == [] and g["scrollW"] <= g["clientW"], g
    assert g["card"]["h"] <= 300, g


def test_1920x920_brings_the_hero_and_build_strip_above_the_fold(
        mock_server, pw_browser):
    """At the design baseline the hero row and the build / WPA strip were
    at 724-840 and 854 (strip cut at the fold); both now sit inside the
    first screen."""
    g = _geom(mock_server, pw_browser, (1920, 920))
    assert g["hero"] and g["bwpa"], g
    assert g["hero"]["bottom"] <= 620, g
    assert g["bwpa"]["bottom"] <= g["vh"], g


@pytest.mark.parametrize("vp", _NARROW, ids=lambda v: f"{v[0]}x{v[1]}")
def test_narrow_pgr_card_keeps_one_column(mock_server, pw_browser, vp):
    g = _geom(mock_server, pw_browser, vp)
    d, mi, ba, ta, pr = g["dial"], g["minis"], g["bars"], g["tags"], g["prof"]
    assert d["bottom"] <= mi["top"] and mi["bottom"] <= ba["top"], g
    assert ba["bottom"] <= ta["top"] and ta["bottom"] <= pr["top"], g
    assert abs(mi["w"] - ba["w"]) <= 0.5, g
    assert g["outside"] == [] and g["scrollW"] <= g["clientW"], g


@pytest.mark.parametrize("vp", [(1920, 920), (1280, 720), (923, 1280)],
                         ids=lambda v: f"{v[0]}x{v[1]}")
def test_empty_pgr_card_takes_the_graded_layout_and_height(
        mock_server, pw_browser, vp):
    graded = _geom(mock_server, pw_browser, vp)
    empty = _geom(mock_server, pw_browser, vp, graded=False)
    assert empty["empty"] and not graded["empty"]
    assert abs(empty["card"]["h"] - graded["card"]["h"]) <= 1, (graded, empty)
    for k in ("dial", "minis", "bars", "tags", "prof"):
        for edge in ("left", "w"):
            assert abs(empty[k][edge] - graded[k][edge]) <= 1, (k, graded, empty)
