"""
tests/snapshot_panels/test_active_match_defense_tile_s144u597.py
S144-U-597 (s144 uiux): the Active Match DEFENSE row tile names its pick's
category at the type floor, and a tile whose icon cannot load is titled by
its reason, not by a damage delta it does not have.

THE DEFECT. web/js/panels/active_match.js _defIcon (s171.6) draws one tile
per defensive pick from /api/ds-preview `defensive` (core/defensive_picks.py
recommend_defensive_items: item_id / name / category / reason / score). The
category caption under the icon ("lifeline" / "armor" / "mr" / "sustain" /
"tenacity") was an inline `font-size:10px` in a fixed 62 px tile, under
--fs-xs (web/css/tokens.css, 16 px) with no documented exception; it is the
one word saying what kind of defense the pick is. When the icon failed both
the local and the CDN source, the tile fell back to _dsIconFallback(name, id,
0), whose title is "<name> (+0dps)": a defensive pick carries no delta, and
the icon's own title was "<name> - <reason>". Measured headless before the fix
(sr, dashboard 1920x920 and overlay 1920x1080, the S144-U-283 payload):
caption computed 10px; fallback titles "Maw of Malmortius (+0dps)",
"Sterak's Gage (+0dps)", "Banshee's Veil (+0dps)".

THE FIX. The caption carries the class .bm-def-cap (web/css/panels/
build_module.css, font-size var(--fs-xs), nowrap) and the tile is at least
62 px wide, growing to its caption; the fallback tile takes the icon's title.

The /api/ds-preview payload is the S144-U-283 one (the real producers for the
sr fixture's enemy roster), injected with page.route; the mock server answers
every POST with {} otherwise. A 404 on every item image drives the fallback.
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
_SHEET = "*, *::before, *::after { transition: none !important; }"

# (surface, viewport, query)
_CASES = [
    ("dash", (1920, 920), "/?ui_mock=1&mode=sr#active-match"),
    ("dash", (1920, 1080), "/?ui_mock=1&mode=sr#active-match"),
    ("overlay", (1920, 1080), "/?ui_mock=1&mode=sr&overlay=1"),
    ("overlay", (2560, 1440), "/?ui_mock=1&mode=sr&overlay=1&ovscale=1.333"),
]
_IDS = [f"{s}-{v[0]}x{v[1]}" for s, v, _ in _CASES]

_READ = """() => {
  const fsxs = parseFloat(getComputedStyle(document.documentElement)
    .getPropertyValue('--fs-xs')) || 0;
  const box = (r) => ({left: r.left, right: r.right, top: r.top,
                       bottom: r.bottom, width: r.width});
  for (const b of document.querySelectorAll('#am-build-body')) {
    const kids = [...b.children];
    const i = kids.findIndex(
      (k) => (k.textContent || '').trim().startsWith('DEFENSE'));
    if (i < 0) continue;
    const strip = kids[i + 1];
    const tiles = [...strip.children].map((t) => {
      const cap = t.querySelector('.bm-def-cap') || t.lastElementChild;
      const first = t.firstElementChild;
      return {box: box(t.getBoundingClientRect()),
              capBox: box(cap.getBoundingClientRect()),
              capClass: String(cap.className || ''),
              capFs: parseFloat(getComputedStyle(cap).fontSize),
              capText: cap.textContent,
              capSW: cap.scrollWidth, capCW: cap.clientWidth,
              firstTag: first.tagName, firstTitle: first.title || '',
              firstAlt: first.getAttribute('alt')};
    });
    return {fsxs: fsxs, dropped: strip.hasAttribute('data-ovx-dropped'),
            strip: box(strip.getBoundingClientRect()),
            stripSW: strip.scrollWidth, stripCW: strip.clientWidth,
            tiles: tiles};
  }
  return null;
}"""


def _fulfil_with(body, status=200, ctype="application/json"):
    # Playwright calls a route handler with (route, request).
    def handler(route, _request):
        route.fulfill(status=status, content_type=ctype, body=body)
    return handler


@pytest.fixture(scope="module")
def measured():
    return {}


def _measure(mock_server, pw_browser, case, fail_img):
    _surface, vp, query = case
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": vp[0], "height": vp[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    clock = RepaintClock(page)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    # String-glob matchers, one call each (RM-1506).
    page.route("**/api/ds-preview", _fulfil_with(json.dumps(_DS_PREVIEW)))
    page.route("**/api/build-plan", _fulfil_with(json.dumps(_BUILD_PLAN)))
    if fail_img:
        page.route("**/img/item/**", _fulfil_with("", 404, "text/plain"))
    try:
        page.goto(mock_server.url + query, wait_until="domcontentloaded",
                  timeout=15_000)
        clock.wait(
            """() => [...document.querySelectorAll('#am-build-body > *')]
                 .some((k) => (k.textContent || '').trim()
                   .startsWith('DEFENSE'))""", timeout=20_000)
        page.add_style_tag(content=_SHEET)
        if fail_img:
            # Both sources 404, so every tile ends on the fallback.
            page.wait_for_function(
                """() => {
                  const b = [...document.querySelectorAll('#am-build-body > *')];
                  const i = b.findIndex((k) => (k.textContent || '').trim()
                    .startsWith('DEFENSE'));
                  if (i < 0 || !b[i + 1]) return false;
                  return [...b[i + 1].children].every(
                    (t) => t.firstElementChild
                      && t.firstElementChild.tagName === 'DIV');
                }""", timeout=15_000)
        # The overlay layout observer re-places the field 150 ms after a render.
        page.wait_for_timeout(500)
        got = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert got, "no DEFENSE row rendered"
    return got


def _get(measured, mock_server, pw_browser, case, fail_img=False):
    key = (case[0], case[1], fail_img)
    if key not in measured:
        measured[key] = _measure(mock_server, pw_browser, case, fail_img)
    return measured[key]


def _picks():
    return _DS_PREVIEW["defensive"][:3]


def test_premise_the_payload_is_the_producer_shape():
    keys = {"item_id", "name", "category", "reason", "score"}
    for p in _picks():
        assert set(p) == keys, p
    assert all(p["category"] in {"armor", "mr", "lifeline", "sustain",
                                 "tenacity"} for p in _picks())


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_category_caption_reads_at_the_type_floor(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    assert got["fsxs"] >= 16, got["fsxs"]
    assert not got["dropped"], "the DEFENSE row was dropped; case is moot"
    assert [t["capText"] for t in got["tiles"]] == [
        p["category"] for p in _picks()]
    for t in got["tiles"]:
        assert "bm-def-cap" in t["capClass"].split(), t
        assert t["capFs"] >= got["fsxs"] - 0.01, (
            f"{case[0]} {case[1]}: caption {t['capText']!r} computes"
            f" {t['capFs']}px under --fs-xs {got['fsxs']}px")


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_caption_reads_whole_inside_its_tile_on_one_line(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    tops = {round(t["box"]["top"]) for t in got["tiles"]}
    assert len(tops) == 1, f"the three tiles wrap: tops {sorted(tops)}"
    for t in got["tiles"]:
        assert t["capSW"] <= t["capCW"], t
        assert t["capBox"]["left"] >= t["box"]["left"] - 0.5, t
        assert t["capBox"]["right"] <= t["box"]["right"] + 0.5, t
        # The tile never narrows below the 62 design px it had.
        assert t["box"]["width"] >= 62 * (case[1][0] / 1920) - 0.5, t
    assert got["stripSW"] <= got["stripCW"], got
    assert got["tiles"][-1]["box"]["right"] <= got["strip"]["right"] + 0.5


@pytest.mark.parametrize("case", _CASES[:1] + _CASES[2:3],
                         ids=[_IDS[0], _IDS[2]])
def test_the_icon_title_names_the_pick_and_its_reason(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    for t, p in zip(got["tiles"], _picks(), strict=True):
        assert t["firstTag"] == "IMG", t
        assert t["firstAlt"] == p["name"], t
        assert t["firstTitle"] == f"{p['name']} - {p['reason']}", t


@pytest.mark.parametrize("case", _CASES[:1] + _CASES[2:3],
                         ids=[_IDS[0], _IDS[2]])
def test_a_fallback_tile_is_titled_by_its_reason_not_a_delta(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case, fail_img=True)
    for t, p in zip(got["tiles"], _picks(), strict=True):
        assert t["firstTag"] == "DIV", t
        assert "dps" not in t["firstTitle"], t
        assert t["firstTitle"] == f"{p['name']} - {p['reason']}", t
        assert t["capText"] == p["category"], t


def test_touched_files_are_ascii_and_lf():
    for rel in ("web/js/panels/active_match.js",
                "web/css/panels/build_module.css",
                "tests/snapshot_panels/test_active_match_defense_tile_s144u597.py"):
        raw = (_REPO / rel).read_bytes()
        assert all(b < 128 for b in raw), rel
        assert b"\r" not in raw, rel
