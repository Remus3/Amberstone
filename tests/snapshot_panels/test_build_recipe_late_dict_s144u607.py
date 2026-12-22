"""
tests/snapshot_panels/test_build_recipe_late_dict_s144u607.py
S144-U-607 (s144 uiux): the Daemon Slayer row's recipe count shows when the
item dictionary lands after the row's last render.

THE DEFECT. web/js/panels/active_match.js _dsIcon (WP-B3, S144-U-603) reads
the owned-component count ("1/2") from componentProgress, which reads the
recipe table web/js/lib/items_index.js loads ASYNC from /api/dictionary/items
and announces with rc:recipes-ready. _renderAmBuildBody short-circuits on an
idempotency signature (data-am-build-sig) that holds no recipe input, and
active_match.js had no rc:recipes-ready listener (next_buy.js and
overlay_tooltip.js have one). So a row rendered before the dictionary
landed, with no later input change, kept its pre-dictionary paint: no count,
no ring, no "components owned" in the icon's accessible name, until some
unrelated input moved the signature (S144-U-603 FUTURE (d)). A dictionary
that failed and landed on a later re-ask (S144-U-446) hit the same gap.

THE FIX. active_match.js listens once for rc:recipes-ready and repaints every
BUILD pane on the page from its newest inputs (_AM_BUILD_LATEST), clearing
the signature first. The repaint is the ordinary render path, so a focused
item icon keeps its focus (S144-U-361).

Headless: the S144-U-603 setup (sr ui_mock fixture plus B. F. Sword and Last
Whisper owned, the real DDragon recipes, an /api/build-plan marking the
picks next / swap / partial / future), with the /api/dictionary/items
request HELD until the row has rendered and its signature has stayed
unchanged for a while, then answered. The Lord Dominik's Regards icon is
focused before the answer.
"""
import json
import time

import pytest

from tests._timing_budget import fleet_test_guard
from tests.snapshot_panels._repaint_clock import RepaintClock
from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_build_recipe_pip_s144u603 import (
    _DS_PREVIEW,
    _EXPECT,
    _ITEMS,
    _PLAN,
    _fixture_body,
    _fulfil_with,
)

_CASES = [
    ("dash", (1920, 920), "/?ui_mock=1&mode=sr#active-match"),
    ("overlay", (1920, 1080), "/?ui_mock=1&mode=sr&overlay=1"),
]
_IDS = [f"{s}-{v[0]}x{v[1]}" for s, v, _ in _CASES]

# The row is steady when its signature has not moved for this long.
_STEADY_MS = 2500
# items_index.js aborts a dictionary request after 15 s; answer well before.
_RELEASE_BY_S = 12.0

_SIG = """() => {
  const b = document.querySelector('#am-build-body');
  return b ? (b.dataset.amBuildSig || '') : null;
}"""

_READ = """() => {
  const strip = document.querySelector('#am-build-body .bm-live .bm-strip');
  if (!strip) return null;
  const a = document.activeElement;
  return {
    cells: [...strip.children].map((c) => {
      const band = c.querySelector('.bm-state');
      const pip = c.querySelector('.bm-pip');
      return {aria: c.getAttribute('aria-label') || '',
              band: band ? (band.textContent || '').trim() : null,
              pip: pip ? (pip.textContent || '').trim() : null,
              ring: !!c.querySelector('.bm-ring'),
              has_pip_class: c.classList.contains('bm-has-pip')};
    }),
    focus: (a && a !== document.body)
      ? (a.getAttribute('aria-label') || a.tagName) : null,
  };
}"""

_FOCUS_LDR = """() => {
  const strip = document.querySelector('#am-build-body .bm-live .bm-strip');
  if (!strip) return false;
  const c = [...strip.children].find((k) =>
    (k.getAttribute('aria-label') || '').startsWith("Lord Dominik"));
  if (!c) return false;
  c.focus();
  return document.activeElement === c;
}"""

_ROW_READY = """() => {
  const s = document.querySelector('#am-build-body .bm-live .bm-strip');
  if (!s) return false;
  const kids = [...s.querySelectorAll(':scope > * > *')];
  return kids.some((k) => (k.textContent || '').trim() === 'SWAP');
}"""

_PIPS_SHOWN = """() => document.querySelectorAll(
  '#am-build-body .bm-live .bm-strip .bm-pip').length >= 3"""


@pytest.fixture(scope="module")
def measured():
    return {}


def _measure(mock_server, pw_browser, case):
    _surface, vp, query = case
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": vp[0], "height": vp[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    clock = RepaintClock(page)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    held: list = []
    # String-glob matchers, one call each (RM-1506).
    page.route("**/api/ds-preview", _fulfil_with(json.dumps(_DS_PREVIEW)))
    page.route("**/api/build-plan", _fulfil_with(json.dumps(_PLAN)))
    # Held: answered below, once the row is steady.
    page.route("**/api/dictionary/items",
               lambda route, _request: held.append(route))
    page.route("**/data/ui_mock/active_match_sr.json*",
               _fulfil_with(_fixture_body()))
    out = {}
    try:
        t0 = time.monotonic()
        page.goto(mock_server.url + query, wait_until="domcontentloaded",
                  timeout=15_000)
        clock.wait(_ROW_READY, timeout=10_000, held=("/api/dictionary/items",))
        # The page's own request limit counts page time, moved time included.
        t0 -= clock.moved_ms / 1000
        # Steady: the signature has not moved for _STEADY_MS.
        last, since = page.evaluate(_SIG), time.monotonic()
        while (time.monotonic() - since) * 1000 < _STEADY_MS:
            assert time.monotonic() - t0 < min(
                    fleet_test_guard.budget(_RELEASE_BY_S - 1), _RELEASE_BY_S - 1), (
                "the row never went steady before the dictionary deadline")
            page.wait_for_timeout(250)
            cur = page.evaluate(_SIG)
            if cur != last:
                last, since = cur, time.monotonic()
        out["requests_held"] = len(held)
        out["focused"] = page.evaluate(_FOCUS_LDR)
        out["before"] = page.evaluate(_READ)
        out["sig_before"] = last
        out["released_at_s"] = time.monotonic() - t0
        for route in held:
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(_ITEMS))
        try:
            page.wait_for_function(_PIPS_SHOWN, timeout=6_000)
        except Exception:  # noqa: BLE001 - read below; the tests judge it
            pass
        page.wait_for_timeout(300)
        out["after"] = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return out


def _get(measured, mock_server, pw_browser, case):
    # A failed measurement is kept too, so a red case costs one page load,
    # not one wait per test.
    if case not in measured:
        try:
            measured[case] = _measure(mock_server, pw_browser, case)
        except Exception as exc:  # noqa: BLE001 - re-raised per test below
            measured[case] = exc
    if isinstance(measured[case], Exception):
        raise measured[case]
    return measured[case]


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_premise_the_row_rendered_steady_before_the_dictionary(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    # The dictionary was asked for and held, and answered before the
    # loader's own 15 s abort.
    assert got["requests_held"] >= 1, got
    assert got["released_at_s"] < _RELEASE_BY_S, got["released_at_s"]
    before = got["before"]
    assert before and len(before["cells"]) == 5, before
    # Never vacuous: the plan bands are already on the row, the counts are
    # not (they need the dictionary).
    assert [c["band"] for c in before["cells"]] == [
        b for b, _p, _a in _EXPECT], before["cells"]
    assert not any(c["pip"] or c["ring"] for c in before["cells"]), before
    assert not any("components owned" in c["aria"]
                   for c in before["cells"]), before
    assert got["focused"] is True, got


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_count_and_ring_show_once_the_dictionary_lands(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    after = got["after"]
    assert after and len(after["cells"]) == 5, after
    pips = [c["pip"] for c in after["cells"]]
    assert pips == [p for _b, p, _a in _EXPECT], (
        f"{case[0]}: counts after the dictionary landed {pips}")
    assert [c["ring"] for c in after["cells"]] == [
        p is not None for _b, p, _a in _EXPECT], after["cells"]
    assert [c["has_pip_class"] for c in after["cells"]] == [
        p is not None for _b, p, _a in _EXPECT], after["cells"]
    # The bands stay where they were.
    assert [c["band"] for c in after["cells"]] == [
        b for b, _p, _a in _EXPECT], after["cells"]


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_accessible_name_gains_the_count(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    for c, (_b, _p, words) in zip(got["after"]["cells"], _EXPECT):
        if words:
            assert words in c["aria"], c["aria"]
        else:
            assert "components owned" not in c["aria"], c["aria"]


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_a_focused_icon_keeps_focus_across_the_recipe_repaint(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    focus = got["after"]["focus"]
    assert focus, "focus fell to <body> when the dictionary landed"
    assert focus.startswith("Lord Dominik"), focus
    # Focus moved to the REPAINTED icon, the one that names its count.
    assert "1 of 2 components owned" in focus, focus


def test_source_active_match_listens_for_the_recipe_table():
    from pathlib import Path
    js = (Path(__file__).resolve().parents[2] / "web" / "js" / "panels"
          / "active_match.js").read_text(encoding="utf-8")
    assert 'addEventListener("rc:recipes-ready"' in js
