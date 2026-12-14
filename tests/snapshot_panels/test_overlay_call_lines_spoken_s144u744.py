"""S144-U-744: the overlay Coach Call says what each line is, and the action's band.

tests/snapshot_panels/test_overlay_call_lines_spoken_s144u744.py

The overlay PRIMARY widget, the Coach Call (w-call, #am-call-body, painted by
web/js/panels/active_match.js _line), drops each line's eyebrow label for
data-ink (web/css/overlay.css: `#am-call-body > div > span:first-child` is
display:none, which also takes it out of the accessibility tree), and carries
the ACTION band (urgent / fight / good, helpers.js classifyAction) only on an
aria-hidden glyph and a colour bar. Before this pin Chromium's accessibility
tree for it (CDP Accessibility, real ?overlay=1 page) was three bare texts in
an unnamed generic: "RECALL NOW - RYZE + YI RESPAWN 47S", "Push bot to tier-2
...", "Dragon spawns 22:15 ...". Nothing said which line was the imminent cue,
which the play and which the objective, and the band was not said at all.

The contract pinned here, read from Chromium's own accessibility tree on the
real overlay page:
- the call body is one group named "Coach call";
- each painted line is read after a visually hidden .am-call-sr prefix naming
  its kind, "Right now:" / "Objective:", and the ACTION prefix names its band,
  "Action, urgent:" / "Action, caution:" / "Action, opportunity:"; a leaked
  coach table (active_match.js _parseCoachTable) keeps its headline and
  "<LABEL>:" sub-rows after the prefix;
- the painted text stays the one accessible copy of each line: nothing is read
  twice, no painted text is aria-hidden (only the band glyph, as before), and
  the painted text and tiering are unchanged; a line the overlay does not
  paint (NEXT) is not said, and the prefix paints nothing;
- the dashboard (no ?overlay=1) is untouched: no group, no .am-call-sr.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.snapshot_panels.test_overlay_fix_coach_radial import _TABLE_ACTION
from tests.snapshot_panels.test_overlay_launcher_menu_names_s144u738 import _ax

_REPO = Path(__file__).resolve().parents[2]
_SR_FIXTURE = _REPO / "web" / "data" / "ui_mock" / "active_match_sr.json"
_BODY = "#am-call-body"

_IMMEDIATE = "Recall now - Ryze + Yi respawn 47s"
_OBJECTIVE = "Dragon spawns 22:15 - establish bot vision by 21:00"
_NEXT = "Mid plate window opens at 19:30 - take 2 plates with Karma"
# The RIGHT NOW value as Chromium names it: overlay.css paints that line in CSS
# uppercase and Chromium's text node carries the transformed text.
_IMMEDIATE_AX = _IMMEDIATE.upper()

# name: (coach overrides, accessible texts in order, painted ACTION value)
_CASES = {
    "fixture_good_band": (
        {},
        ["Right now:", _IMMEDIATE_AX,
         "Action, opportunity:", "Push bot to tier-2 then rotate mid for plate gold",
         "Objective:", _OBJECTIVE],
        "\u2713 Push bot to tier-2 then rotate mid for plate gold",
    ),
    "urgent_band": (
        {"action": "Back off - Yi is missing top"},
        ["Right now:", _IMMEDIATE_AX,
         "Action, urgent:", "Back off - Yi is missing top",
         "Objective:", _OBJECTIVE],
        "\u26a0 Back off - Yi is missing top",
    ),
    "fight_band_no_immediate": (
        {"action": "Trade with Q while his W is down", "immediate": ""},
        ["Action, caution:", "Trade with Q while his W is down",
         "Objective:", _OBJECTIVE],
        "\u25ba Trade with Q while his W is down",
    ),
    "leaked_table": (
        {"action": _TABLE_ACTION},
        ["Right now:", _IMMEDIATE_AX,
         "Action, opportunity:", "DEFEND & SETUP TEAMFIGHT",
         "WAVE:", "HOLD/THIN - DO NOT PUSH, keep minions mid",
         "OBJECTIVE:", "DRAKE + BARON BOTH LIVE - contest drake first",
         "FIGHT RULE:", "ONLY TRADE IF ALL 4 ALLIES ARE VISIBLE",
         "Objective:", _OBJECTIVE],
        None,
    ),
}

_PAINTED = """
() => Array.from(document.querySelectorAll('#am-call-body > div[data-call-line]'))
  .map((r) => {
    const lbl = r.querySelector(':scope > span:first-child');
    const val = r.querySelector(':scope > span:last-child');
    const sr = r.querySelector(':scope > .am-call-sr');
    const box = sr ? sr.getBoundingClientRect() : null;
    return {
      line: r.dataset.callLine,
      label: lbl ? lbl.textContent : null,
      labelDisplay: lbl ? getComputedStyle(lbl).display : null,
      value: val ? val.textContent : null,
      srBox: box ? [box.width, box.height] : null,
      srText: sr ? sr.textContent : null,
      ariaHidden: Array.from(r.querySelectorAll('[aria-hidden]'))
        .map((e) => e.className),
    };
  })
"""


def _open(pw_browser, mock_server, coach, overlay=True):
    from tests.snapshot_panels.conftest import _WS_STUB

    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080})
    fx = json.loads(_SR_FIXTURE.read_text(encoding="utf-8"))
    fx["coach"].update(coach)
    body = json.dumps(fx)
    ctx.route("**/data/ui_mock/active_match_sr.json",
              lambda route: route.fulfill(
                  status=200, content_type="application/json", body=body))
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    query = "?ui_mock=1&mode=sr" + ("&overlay=1" if overlay else "")
    page.goto(mock_server.url + "/" + query + ("" if overlay else "#active-match"),
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "(document.querySelector('#am-sub')?.textContent || '')"
        ".indexOf('InProgress') >= 0"
        " && document.querySelectorAll("
        "'#am-call-body > div[data-call-line=\"objective\"]').length > 0",
        timeout=10_000)
    page.wait_for_timeout(300)
    return ctx, page, errors


@pytest.mark.parametrize("case", list(_CASES))
def test_overlay_call_lines_say_their_kind(mock_server, pw_browser, case):
    coach, spoken, action_value = _CASES[case]
    ctx, page, errors = _open(pw_browser, mock_server, coach)
    try:
        painted = page.evaluate(_PAINTED)
        cdp = ctx.new_cdp_session(page)
        node = _ax(page, cdp, _BODY)
        texts = [t["name"] for t in _ax(page, cdp, _BODY, role="StaticText")]
    finally:
        ctx.close()

    # The painted call is unchanged: every eyebrow label still drops, and the
    # value keeps its text (the ACTION value with its band glyph).
    for row in painted:
        assert row["labelDisplay"] == "none", f"a painted eyebrow showed: {row}"
    lines = [r["line"] for r in painted]
    want_lines = (["right-now"] if coach.get("immediate", _IMMEDIATE) else []) + [
        "action", "objective", "next"]
    assert lines == want_lines, painted
    by_line = {r["line"]: r for r in painted}
    if "right-now" in by_line:
        assert by_line["right-now"]["value"] == _IMMEDIATE, painted
    assert by_line["objective"]["value"] == _OBJECTIVE, painted
    assert by_line["next"]["value"] == _NEXT, painted
    if action_value is not None:
        assert by_line["action"]["value"] == action_value, painted

    assert node and node[0]["role"] == "group", f"the call body is not a group: {node}"
    assert node[0]["name"] == "Coach call", f"the call group is unnamed: {node}"
    assert texts == spoken, (
        "each painted line must be read once, after a prefix naming its kind "
        f"(and the ACTION band); got {texts}"
    )
    # The painted text stays the accessible copy: only the band glyph is
    # aria-hidden, as before this change.
    for row in painted:
        assert set(row["ariaHidden"]) <= {"am-call-glyph"}, row
    # The prefix is a clipped 1px box: it paints nothing. NEXT is hidden on
    # the overlay, so its prefix has no box at all.
    for row in painted:
        want = [0, 0] if row["line"] == "next" else [1, 1]
        assert row["srBox"] == want, f"the prefix must not paint: {row}"
    assert by_line["next"]["srText"] == "Next:", painted
    assert errors == [], errors


def test_dashboard_call_pane_is_untouched(mock_server, pw_browser):
    """Control: the dashboard paints its eyebrow labels, so it keeps its own
    rows - no prefix - and still shows label then value. Since S144-U-769 the
    call body is the same "Coach call" group on both surfaces (static in
    web/index.html; tests/snapshot_panels/test_active_match_pane_names_s144u769.py)."""
    ctx, page, errors = _open(pw_browser, mock_server, {}, overlay=False)
    try:
        group = page.evaluate(
            "[document.getElementById('am-call-body').getAttribute('role'),"
            " document.getElementById('am-call-body').getAttribute('aria-label')]")
        sr = page.evaluate(
            "document.querySelectorAll('#am-call-body .am-call-sr').length")
        painted = page.evaluate(_PAINTED)
    finally:
        ctx.close()
    assert group == ["group", "Coach call"], group
    assert sr == 0, sr
    assert [r["label"] for r in painted] == [
        "RIGHT NOW", "ACTION", "OBJECTIVE", "NEXT"], painted
    assert all(r["labelDisplay"] == "block" for r in painted), painted
    assert errors == [], errors
