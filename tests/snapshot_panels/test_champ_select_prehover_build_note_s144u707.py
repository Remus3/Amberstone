"""
tests/snapshot_panels/test_champ_select_prehover_build_note_s144u707.py
Before the operator hovers or locks a champion, the champ select build
chooser says so in one whole, plain note - not a clipped, clickable build row
(s144 lane uiux, S144-U-707).

MEASURED headless before the fix (/?ui_mock=1&mode=<sr|aram|arena>
#champ-select, the mode's champ select fixture with the local player's
my_champion / my_champion_intent and own my_team cell zeroed - the state of
every champ select before the first hover):
  - _csvBuildVariantsFor (web/js/panels/champ_select.js) returns one "empty"
    pseudo-variant, and _csvBuildVariantRowsHtml drew it as an ordinary build
    row: role="button", tabindex 0, aria-pressed, a checkbox, a "-" keystone
    and a "-" items cell. Its label "no champion yet - hover or lock to see
    builds" sat in the fixed 200 px .csv-build-badge pill (nowrap, ellipsis),
    so it read "no champion yet - hov..." (scrollWidth 402 against clientWidth
    198) in SR and Arena at 1920x920 and in all three modes at 920x1280.
  - The row was a Tab stop and Enter / click "picked" it (the selected fill
    and aria-pressed true) while _csvApplyLoadout returns early for "empty":
    a control that does nothing.

Contract pinned here, in each mode and size where the build pane shows:
  - the pane draws the note as the panel empty state (.csv-empty), its whole
    text visible (scrollWidth <= clientWidth, one rendered line or more but
    never elided);
  - no .csv-build-row, no build badge, no checkbox and no Tab stop stands for
    the placeholder;
  - the control: once a champion is hovered the real build rows draw as
    before (the fixture's own pick).
"""

import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_MOCK = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"
_NOTE = "no champion yet - hover or lock to see builds"
_BUILDS = "#view-champ-select .csv-builds"


def _fixture(mode: str, prehover: bool) -> dict:
    data = json.loads((_MOCK / f"champ_select_{mode}.json").read_text(encoding="utf-8"))
    if not prehover:
        return data
    cs = data["champ_select"]
    me = cs.get("my_cell_id")
    cs["my_champion"] = 0
    cs["my_champion_intent"] = 0
    cs["my_champion_locked"] = 0
    for cell in cs.get("my_team", []):
        if cell.get("cellId") == me:
            for key in ("championId", "champion_pick_intent", "champion_locked"):
                if key in cell:
                    cell[key] = 0
    return data


def _open(mock_server, pw_browser, mode: str, viewport, prehover: bool):
    mock_server.set_fixture("lobby")
    data = _fixture(mode, prehover)
    ctx = pw_browser.new_context(viewport={"width": viewport[0], "height": viewport[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.route(
        f"**/data/ui_mock/champ_select_{mode}.json*",
        lambda route: route.fulfill(
            status=200, content_type="application/json", body=json.dumps(data)),
    )
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(f"{mock_server.url}/?ui_mock=1&mode={mode}#champ-select",
              wait_until="domcontentloaded", timeout=15_000)
    return ctx, page, errors


_READ = """(sel) => {
  const host = document.querySelector(sel);
  if (!host) return null;
  const r = host.getBoundingClientRect();
  const note = Array.from(host.querySelectorAll('.csv-empty, .csv-build-badge'))
    .find((e) => e.textContent.trim().startsWith('no champion yet'));
  return {
    shown: r.width > 0 && r.height > 0,
    rows: host.querySelectorAll('.csv-build-row').length,
    badges: host.querySelectorAll('.csv-build-badge').length,
    checkboxes: host.querySelectorAll('.csv-build-checkbox').length,
    tabStops: host.querySelectorAll('[tabindex="0"], [role="button"]').length,
    note: note ? {
      cls: note.className,
      text: note.textContent.trim(),
      sw: note.scrollWidth,
      cw: note.clientWidth,
      ellipsis: getComputedStyle(note).textOverflow,
    } : null,
  };
}"""

_CASES = [
    ("sr", (1920, 920)),
    ("arena", (1920, 920)),
    ("sr", (920, 1280)),
    ("aram", (920, 1280)),
    ("arena", (920, 1280)),
]


@pytest.mark.parametrize(("mode", "viewport"), _CASES,
                         ids=[f"{m}-{w}x{h}" for m, (w, h) in _CASES])
def test_prehover_build_pane_is_one_whole_plain_note(mock_server, pw_browser, mode, viewport):
    ctx, page, errors = _open(mock_server, pw_browser, mode, viewport, prehover=True)
    try:
        page.wait_for_function(
            "(sel) => { const h = document.querySelector(sel);"
            " return !!h && h.textContent.includes('no champion yet'); }",
            arg=_BUILDS, timeout=15_000)
        got = page.evaluate(_READ, _BUILDS)
    finally:
        ctx.close()
    assert errors == []
    assert got and got["shown"], got
    note = got["note"]
    assert note is not None, got
    assert note["text"] == _NOTE, note
    assert "csv-empty" in note["cls"].split(), note
    assert note["sw"] <= note["cw"] + 1, f"note text cut: {note}"
    assert note["ellipsis"] != "ellipsis", note
    assert got["rows"] == 0, got
    assert got["badges"] == 0, got
    assert got["checkboxes"] == 0, got
    assert got["tabStops"] == 0, got


@pytest.mark.parametrize("mode", ["sr", "arena"])
def test_hovered_champion_still_draws_build_rows(mock_server, pw_browser, mode):
    ctx, page, errors = _open(mock_server, pw_browser, mode, (1920, 920), prehover=False)
    try:
        page.wait_for_function(
            "(sel) => !!document.querySelector(sel + ' .csv-build-row')",
            arg=_BUILDS, timeout=15_000)
        got = page.evaluate(_READ, _BUILDS)
    finally:
        ctx.close()
    assert errors == []
    assert got["rows"] >= 1, got
    assert got["note"] is None, got
