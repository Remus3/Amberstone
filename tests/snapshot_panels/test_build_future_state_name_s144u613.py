"""
tests/snapshot_panels/test_build_future_state_name_s144u613.py
S144-U-613 (s144 uiux): a Daemon Slayer pick the build plan holds for
later names its dim in its accessible name.

THE DEFECT. web/js/panels/active_match.js _dsIcon dims a LIVE-row pick
whose /api/build-plan state is "future": the icon at opacity 0.45, the
fallback tile by its border and monogram ink (.bm-future, S144-U-606).
The dim is the eye's only cue that the plan holds the pick for later; an
unplanned pick is not dimmed. The keyboard radial's name (S144-U-361,
S144-U-612) names the next buy, owned and the next / swap / partial band,
but not the dim, so a future pick and an unplanned pick read the same.
This was S144-U-612 FUTURE (a).

THE FIX. An unowned future pick adds "later" to its name, after the
next-buy channel (when the pick is also the next buy) and before the
component count. An owned pick has no dim and no "later". An unplanned
pick keeps no state word. Ruling: the word is "later" and not the data
key "future", because the name is read to a person; the band words
(next / swap / partial) stay as they are.

Headless: the sr ui_mock fixture (coach picks 3031, 3046, 3036, 3072,
3094, none owned) with /api/build-plan live[] states set per plan below;
3094 has no plan row (unplanned).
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


# plan key -> plan; every plan has one NEXT band to wait for.
_PLANS = {
    # The next buy is the plan's next; two later picks are future.
    "next-first": _plan([("3031", "next"), ("3046", "future"),
                         ("3036", "future"), ("3072", "swap")]),
    # The next buy (first unowned) is one the plan holds for later.
    "future-first": _plan([("3031", "future"), ("3046", "next"),
                           ("3036", "swap"), ("3072", "future")]),
}
_FUTURE = {
    "next-first": {"3046", "3036"},
    "future-first": {"3031", "3072"},
}
_ORDER = ["3031", "3046", "3036", "3072", "3094"]

_VIEWS = [
    ("dash", (1920, 920), "/?ui_mock=1&mode=sr#active-match"),
    ("overlay", (1920, 1080), "/?ui_mock=1&mode=sr&overlay=1"),
]
_CASES = [(p, v) for p in _PLANS for v in range(len(_VIEWS))]
_IDS = [f"{p}-{_VIEWS[v][0]}-{_VIEWS[v][1][0]}x{_VIEWS[v][1][1]}"
        for p, v in _CASES]

_READ = """() => {
  const strip = document.querySelector('#am-build-body .bm-live .bm-strip');
  if (!strip) return null;
  return [...strip.children].map((c) => {
    const band = c.querySelector('[data-bm-state]');
    const img = c.querySelector('img');
    return {aria: c.getAttribute('aria-label') || '',
            next: c.classList.contains('bm-next'),
            owned: c.classList.contains('bm-owned'),
            future: c.classList.contains('bm-future'),
            img_opacity: img ? getComputedStyle(img).opacity : null,
            state: band ? band.getAttribute('data-bm-state') : null};
  });
}"""

_WAIT = """() => [...document.querySelectorAll(
  '#am-build-body .bm-live .bm-strip [data-bm-state]')]
  .some((k) => (k.textContent || '').trim() === 'NEXT')"""


def _fulfil_with(body):
    # Playwright calls a route handler with (route, request).
    def handler(route, _request):
        route.fulfill(status=200, content_type="application/json", body=body)
    return handler


@pytest.fixture(scope="module")
def measured():
    return {}


def _measure(mock_server, pw_browser, plan_key, view):
    plan = _PLANS[plan_key]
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
        # The plan lands asynchronously: wait for its NEXT band.
        clock.wait(_WAIT, timeout=20_000)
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
def test_premise_the_plan_future_picks_are_the_dimmed_ones(
        case, measured, mock_server, pw_browser):
    cells = _get(measured, mock_server, pw_browser, case)
    assert len(cells) == len(_ORDER), cells
    # Never vacuous: nothing owned, the first pick is the one next buy, and
    # exactly the plan's future picks carry the dim (the class on every cell,
    # and the 0.45 opacity on an icon where one rendered).
    assert not any(c["owned"] for c in cells), cells
    assert [c["next"] for c in cells] == [True] + [False] * 4, cells
    future = _FUTURE[case[0]]
    for iid, c in zip(_ORDER, cells):
        assert c["future"] == (iid in future), (iid, c)
        if c["img_opacity"] is not None:
            assert (float(c["img_opacity"]) < 0.5) == (iid in future), \
                (iid, c)
    assert all(c["aria"].endswith(", build order options") for c in cells), \
        cells


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_a_future_pick_names_its_dim(
        case, measured, mock_server, pw_browser):
    cells = _get(measured, mock_server, pw_browser, case)
    for iid, c in zip(_ORDER, cells):
        if iid not in _FUTURE[case[0]]:
            continue
        toks = _tokens(c)
        assert "later" in toks, c
        # A future pick has no band, so no band word.
        assert not {"next", "swap", "partial"} & set(toks), c
        if c["next"]:
            # Both channels, the next buy first (the S144-U-612 order).
            assert toks.index("later") == toks.index("next buy") + 1, c
        else:
            # Right after "+<d> <unit>".
            assert toks.index("later") == 2, c


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_an_undimmed_pick_does_not_say_later(
        case, measured, mock_server, pw_browser):
    cells = _get(measured, mock_server, pw_browser, case)
    for iid, c in zip(_ORDER, cells):
        if iid in _FUTURE[case[0]]:
            continue
        # The banded picks and the unplanned 3094 carry no dim.
        assert "later" not in _tokens(c), c
    # The unplanned pick names no plan state at all.
    last = _tokens(cells[-1])
    assert not {"next", "swap", "partial", "later"} & set(last), cells[-1]
