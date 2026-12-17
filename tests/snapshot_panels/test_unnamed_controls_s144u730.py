"""
tests/snapshot_panels/test_unnamed_controls_s144u730.py
S144-U-730 (s144 lane uiux, cycle 680): two dashboard controls had no
accessible name, and the Replay scrubber spoke a frame index.

Measured headless on the parent (?ui_mock=1, 1920x920): of every visible
control on 20 ui_mock views, exactly two computed no name.

  - #lm-rank-select, the Post Game Review hero's rank-tier picker (SR and
    Arena): a bare <select> whose only description is the app tooltip
    (data-tt), which a screen reader never reads, so it announced
    "combo box, - off -" with no word of what it picks. Its twin in
    Settings (#set-pgr-rank-tier) is named "Rank-Tier" by its <label>.
  - #replay-slider, the Replay frame scrubber: a bare range input. Once a
    match was picked it announced only the frame index ("0", "1", "2"),
    while the clock beside it reads "t = 10.0min".

Contract pinned here:
  - the PGR rank select is a combobox named "Rank tier to compare this match
    against", on the SR and the Arena Post Game Review;
  - the Replay scrubber is a slider named "Match timeline"; before a match
    is picked it carries no aria-valuetext (it is disabled at 0); once a
    match loads, its aria-valuetext names the frame's minute the way the
    clock does ("10.0 min" beside "t = 10.0min"), on load, on a scrub and on
    a scrub back; a match with no frames, or one that fails to load, leaves
    no stale value text from the match before it.
"""
import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

_MOCK = (Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"
         / "replay.json")
_ROWS = "#replay-match-list .replay-match-row"
_MULTI = "MOCK_NORMAL_DRAFT_WIN"
_RANK_NAME = "Rank tier to compare this match against"
_SLIDER_NAME = "Match timeline"

_SETTLE = (
    "() => new Promise((ok) => setTimeout(() =>"
    " requestAnimationFrame(() => requestAnimationFrame(ok)), 150))"
)
_LOADED = (
    "(id) => {"
    " const m = document.getElementById('replay-meta').textContent;"
    " return m.startsWith(id + ' - ') && / - patch /.test(m); }"
)
_SCRUB = """(i) => {
  const s = document.getElementById('replay-slider');
  s.value = String(i);
  s.dispatchEvent(new Event('input', { bubbles: true }));
}"""
_SLIDER = """() => {
  const s = document.getElementById('replay-slider');
  return {
    valuetext: s.getAttribute('aria-valuetext'),
    disabled: s.disabled,
    value: s.value,
    clock: document.getElementById('replay-clock').textContent,
  };
}"""


def _page(pw_browser):
    ctx = pw_browser.new_context(ignore_https_errors=True,
                                 viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    return ctx, page, errors


def _rank_select_named(mock_server, pw_browser, mode):
    mock_server._store["data"] = {}
    ctx, page, errors = _page(pw_browser)
    try:
        page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector("#lm-rank-select", state="visible",
                               timeout=10_000)
        named = page.get_by_role("combobox", name=_RANK_NAME, exact=True)
        count = named.count()
        ident = named.first.get_attribute("id") if count else None
        visible = named.first.is_visible() if count else False
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    assert count == 1, (
        f"{mode}: no combobox named {_RANK_NAME!r} (count {count})")
    assert ident == "lm-rank-select" and visible, (ident, visible)


def test_pgr_rank_select_is_named_sr(mock_server, pw_browser):
    _rank_select_named(mock_server, pw_browser, "sr")


def test_pgr_rank_select_is_named_arena(mock_server, pw_browser):
    _rank_select_named(mock_server, pw_browser, "arena")


def test_replay_slider_is_named_and_speaks_the_frame_minute(
        mock_server, pw_browser):
    mock_server._store["data"] = {}
    doc = json.loads(_MOCK.read_text(encoding="utf-8"))
    by_id = {m["match_id"]: m for m in doc["matches"]}
    minutes = [s["minute"] for s in by_id[_MULTI]["snapshots"]]
    # Anchor: the contract needs a match with at least three frames whose
    # minutes differ, so a scrub is observable in the value text.
    assert len(minutes) >= 3 and len(set(minutes)) == len(minutes), minutes
    ctx, page, errors = _page(pw_browser)
    try:
        page.goto(mock_server.url + "/?ui_mock=1#replay",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector(_ROWS, timeout=10_000)
        named = page.get_by_role("slider", name=_SLIDER_NAME, exact=True)
        count = named.count()
        ident = named.first.get_attribute("id") if count else None
        before = page.evaluate(_SLIDER)
        page.locator(f'{_ROWS}[data-match-id="{_MULTI}"]').click()
        page.wait_for_function(_LOADED, arg=_MULTI, timeout=10_000)
        page.evaluate(_SETTLE)
        loaded = page.evaluate(_SLIDER)
        page.evaluate(_SCRUB, 2)
        page.evaluate(_SETTLE)
        scrubbed = page.evaluate(_SLIDER)
        page.evaluate(_SCRUB, 0)
        page.evaluate(_SETTLE)
        back = page.evaluate(_SLIDER)
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    assert count == 1 and ident == "replay-slider", (
        f"no slider named {_SLIDER_NAME!r}: count {count}, id {ident}")
    assert before["disabled"] and before["valuetext"] is None, before
    want0 = f"{minutes[0]:.1f} min"
    want2 = f"{minutes[2]:.1f} min"
    assert loaded["valuetext"] == want0, loaded
    assert loaded["clock"] == f"t = {minutes[0]:.1f}min", loaded
    assert scrubbed["valuetext"] == want2, scrubbed
    assert scrubbed["clock"] == f"t = {minutes[2]:.1f}min", scrubbed
    assert back["valuetext"] == want0, back


def test_replay_slider_drops_the_last_value_text_on_a_frameless_or_failed_match(
        mock_server, pw_browser):
    mock_server._store["data"] = {}
    doc = json.loads(_MOCK.read_text(encoding="utf-8"))
    by_id = {m["match_id"]: m for m in doc["matches"]}
    frameless = json.loads(json.dumps(by_id["MOCK_RANKED_SOLO_WIN_ZERO_KDA"]))
    frameless["snapshots"] = []
    failing = "MOCK_ARAM_NEUTRAL"
    ctx, page, errors = _page(pw_browser)

    def _json(route, obj, status=200):
        route.fulfill(status=status, content_type="application/json",
                      body=json.dumps(obj))

    def on_match(route):
        mid = route.request.url.rsplit("/", 1)[-1].split("?")[0]
        if mid == failing:
            _json(route, {"error": "boom"}, status=500)
        elif mid == frameless["match_id"]:
            _json(route, frameless)
        else:
            _json(route, by_id.get(mid))

    page.route("**/api/replay/matches*",
               lambda r: _json(r, {"matches": doc["matches"]}))
    page.route("**/api/replay/match/*", on_match)
    page.route("**/api/replay/events*",
               lambda r: _json(r, {"ok": True, "events": [], "you_flagged": []}))
    page.route("**/api/recordings/*", lambda r: _json(r, {"has_video": False}))
    try:
        page.goto(mock_server.url + "/#replay", wait_until="domcontentloaded",
                  timeout=15_000)
        page.wait_for_selector(_ROWS, timeout=10_000)
        page.locator(f'{_ROWS}[data-match-id="{_MULTI}"]').click()
        page.wait_for_function(_LOADED, arg=_MULTI, timeout=10_000)
        page.evaluate(_SCRUB, 1)
        page.evaluate(_SETTLE)
        lit = page.evaluate(_SLIDER)
        page.locator(
            f'{_ROWS}[data-match-id="{frameless["match_id"]}"]').click()
        page.wait_for_function(_LOADED, arg=frameless["match_id"],
                               timeout=10_000)
        page.evaluate(_SETTLE)
        empty = page.evaluate(_SLIDER)
        page.locator(f'{_ROWS}[data-match-id="{_MULTI}"]').click()
        page.wait_for_function(_LOADED, arg=_MULTI, timeout=10_000)
        page.evaluate(_SCRUB, 1)
        page.evaluate(_SETTLE)
        relit = page.evaluate(_SLIDER)
        page.locator(f'{_ROWS}[data-match-id="{failing}"]').click()
        page.wait_for_function(
            "(id) => document.getElementById('replay-meta').textContent"
            ".startsWith('could not load ' + id)", arg=failing, timeout=10_000)
        page.evaluate(_SETTLE)
        failed = page.evaluate(_SLIDER)
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    minute1 = by_id[_MULTI]["snapshots"][1]["minute"]
    # Control: the frame-full match lights the value text.
    assert lit["valuetext"] == f"{minute1:.1f} min", lit
    assert relit["valuetext"] == f"{minute1:.1f} min", relit
    assert empty["disabled"] and empty["valuetext"] is None, (
        f"a frameless match kept the last match's value text: {empty}")
    assert failed["disabled"] and failed["valuetext"] is None, (
        f"a failed load kept the last match's value text: {failed}")
