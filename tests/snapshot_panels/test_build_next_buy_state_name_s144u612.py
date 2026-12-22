"""
tests/snapshot_panels/test_build_next_buy_state_name_s144u612.py
S144-U-612 (s144 uiux): the Daemon Slayer row's next buy keeps its
build-plan state word in its accessible name.

THE DEFECT. web/js/panels/active_match.js _dsIcon names a LIVE-row icon
for the keyboard radial (S144-U-361) from what the eye reads off the cell:
"<item>, +<delta> <unit>[, owned | next buy | <state>][, <n> of <m>
components owned]". The three channels were an else-if chain, so the
first unowned pick (the next buy, .bm-next outline) never carried its
/api/build-plan state word. When the plan marks that pick swap or partial
(the coach's plan order and the DS pick order differ, or an override
reordered the row), the eye reads the SWAP / PART band over the icon
while the name says only "next buy" (S144-U-611 NEXT CANDIDATE).

THE FIX. The next-buy channel and the band word are independent: the
next buy says "next buy", then any band's full word follows, except the
band word "next" on the next buy itself (the same fact twice). An owned
item carries no band, as before.

Headless: the sr ui_mock fixture (coach picks 3031, 3046, 3036, 3072,
3094, none owned) with /api/build-plan live[] states set per plan below.
"""
import json

import pytest

from tests.snapshot_panels._repaint_clock import RepaintClock
from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_overlay_build_grown_fit import (
    _BUILD_PLAN,
    _DS_PREVIEW,
)


def _plan(states):
    plan = dict(_BUILD_PLAN)
    live = []
    for i, (iid, st) in enumerate(states):
        row = {"item_id": iid, "item_name": "", "state": st,
               "order_idx": 3 + i, "component_pips": 0}
        if st == "swap":
            row["swap_from"] = "3006"
        live.append(row)
    plan["live"] = live
    return plan


# plan key -> (states for 3031, 3046, 3036, 3072; band word to wait for)
_PLANS = {
    # The next buy (3031, first unowned) is the plan's swap; the plan's
    # next is the second pick.
    "swap-first": (_plan([("3031", "swap"), ("3046", "next"),
                          ("3036", "partial"), ("3072", "future")]),
                   "SWAP"),
    # The next buy is the plan's partial.
    "partial-first": (_plan([("3031", "partial"), ("3046", "swap"),
                             ("3036", "next"), ("3072", "future")]),
                      "PART"),
    # The S144-U-602 plan: the next buy is also the plan's next.
    "next-first": (_plan([("3031", "next"), ("3046", "swap"),
                          ("3036", "partial"), ("3072", "future")]),
                   "NEXT"),
}

_VIEWS = [
    ("dash", (1920, 920), "/?ui_mock=1&mode=sr#active-match"),
    ("dash", (923, 1280), "/?ui_mock=1&mode=sr#active-match"),
    ("overlay", (1920, 1080), "/?ui_mock=1&mode=sr&overlay=1"),
    ("overlay", (2560, 1440), "/?ui_mock=1&mode=sr&overlay=1&ovscale=1.333"),
]
_CASES = [(p, v) for p in _PLANS for v in range(len(_VIEWS))]
_IDS = [f"{p}-{_VIEWS[v][0]}-{_VIEWS[v][1][0]}x{_VIEWS[v][1][1]}"
        for p, v in _CASES]

_READ = """() => {
  const strip = document.querySelector('#am-build-body .bm-live .bm-strip');
  if (!strip) return null;
  return [...strip.children].map((c) => {
    const band = c.querySelector('[data-bm-state]');
    return {aria: c.getAttribute('aria-label') || '',
            next: c.classList.contains('bm-next'),
            owned: c.classList.contains('bm-owned'),
            band: band ? (band.textContent || '').trim() : null,
            state: band ? band.getAttribute('data-bm-state') : null};
  });
}"""

_WAIT = """(word) => [...document.querySelectorAll(
  '#am-build-body .bm-live .bm-strip [data-bm-state]')]
  .some((k) => (k.textContent || '').trim() === word)"""


def _fulfil_with(body):
    # Playwright calls a route handler with (route, request).
    def handler(route, _request):
        route.fulfill(status=200, content_type="application/json", body=body)
    return handler


@pytest.fixture(scope="module")
def measured():
    return {}


def _measure(mock_server, pw_browser, plan_key, view):
    plan, word = _PLANS[plan_key]
    _surface, vp, query = _VIEWS[view]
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
    page.route("**/api/build-plan", _fulfil_with(json.dumps(plan)))
    try:
        page.goto(mock_server.url + query, wait_until="domcontentloaded",
                  timeout=15_000)
        # The plan lands asynchronously: wait for the next buy's band word.
        clock.wait(_WAIT, arg=word, timeout=20_000)
        page.wait_for_timeout(300)
        got = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert got, "no Daemon Slayer row rendered"
    return got


def _get(measured, mock_server, pw_browser, case):
    if case not in measured:
        measured[case] = _measure(mock_server, pw_browser, *case)
    return measured[case]


def _tokens(cell):
    # "<item>, +<d> <unit>, ..., build order options"
    return cell["aria"].split(", ")


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_premise_the_next_buy_is_the_first_pick_and_banded(
        case, measured, mock_server, pw_browser):
    cells = _get(measured, mock_server, pw_browser, case)
    assert len(cells) >= 4, cells
    # Never vacuous: nothing owned, so the first pick is the next buy, it
    # carries the plan's band, and every LIVE cell is a named radial button.
    assert not any(c["owned"] for c in cells), cells
    assert cells[0]["next"], cells[0]
    assert [c["next"] for c in cells].count(True) == 1, cells
    want = _PLANS[case[0]][1]
    assert cells[0]["band"] == want, cells[0]
    assert all(c["aria"].endswith(", build order options") for c in cells), \
        cells


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_next_buy_name_carries_its_band_word(
        case, measured, mock_server, pw_browser):
    cells = _get(measured, mock_server, pw_browser, case)
    first = _tokens(cells[0])
    assert "next buy" in first, cells[0]
    state = cells[0]["state"]
    if state == "next":
        # The plan's next on the next buy is one fact: named once.
        assert "next" not in first, cells[0]
    else:
        # The band reads SWAP / PART; the name carries the full word,
        # after the next-buy channel.
        assert state in first, cells[0]
        assert first.index(state) == first.index("next buy") + 1, cells[0]


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_every_other_banded_pick_keeps_its_state_word(
        case, measured, mock_server, pw_browser):
    cells = _get(measured, mock_server, pw_browser, case)
    banded = [c for c in cells[1:] if c["state"]]
    # next / swap / partial minus the next buy's own: two more bands.
    assert len(banded) == 2, cells
    for c in banded:
        toks = _tokens(c)
        assert c["state"] in toks, c
        assert "next buy" not in toks, c
    # An unbanded pick (the future one, the unplanned one) names no state.
    for c in cells[1:]:
        if not c["state"]:
            toks = _tokens(c)
            assert not {"next", "swap", "partial", "next buy"} & set(toks), c
