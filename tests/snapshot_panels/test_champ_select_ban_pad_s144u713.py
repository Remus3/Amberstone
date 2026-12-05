"""
tests/snapshot_panels/test_champ_select_ban_pad_s144u713.py
S144-U-713: the champ select BAN row pads a short pickban-recs payload with
an EMPTY slot, never with a champion it has no data for.

/api/champ-select/pickban-recs serves at most three counter bans
(dashboard/routes_pickban.py _query_loss_matchups). When it served fewer -
a thin rewind store, a fresh install, a role the operator rarely plays, or
a route that did not answer - _csvRenderPickBan filled the gap from the
hard-coded _PB_PLACEHOLDERS table: Draven / Lucian / Pyke, the BOT-lane
table, whatever the operator's role. Each padded cell was a clickable BAN
button (data-ban-id, role=button, "Ban Draven") wired to set_ban_intent,
and it ignored the draft: an enemy who had already locked Draven still
drew "Ban Draven". The 2026-07-20 provenance fix had already stopped the
PICK row borrowing that table; the ban row was the half it left.

Contract pinned here (headless Chromium, the champ_select_sr ui_mock
fixture in a ban round so the BAN row is open, a synthetic pickban-recs
payload):
  - no served counter ban: the three counter cells and the struggle cell
    read the "-" sentinel, carry no data-ban-id, role, tabindex or
    aria-label (they are not controls), and no placeholder champion name
    appears anywhere in the BAN section, for a BOTTOM and a TOP operator;
  - one served ban: it keeps its name, id and "beats you" title; the two
    cells after it are empty and inert;
  - a route that does not answer pads the same way, with no page error;
  - control: three served bans and a struggle ban still draw four named
    controls (the pad changed nothing for a full payload).
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_champ_select_pickban_display_names import (
    _NO_MOTION,
    _fixture,
    _recs,
)

_BAN = "#csv-pickban-body .csv-pb168-ban"
# The names the retired placeholder table carried (performance and
# mastery bans of its BOT entry).
_PLACEHOLDER_NAMES = ("Draven", "Lucian", "Pyke", "Caitlyn", "Ezreal")
_DRAVEN = 119

# A served pick lands before the ban row is read, so a read never races
# the fetch: a named pick cell is the landing signal (before the payload
# lands every pick cell is a "-" pad; in a ban round no pick cell is a
# control, so the name, not data-pick-id, is what to wait on).
_READY = (
    "() => [...document.querySelectorAll("
    "'#csv-picks-target .csv-pb168-pick .csv-pb168-name')]"
    ".some((n) => n.textContent !== '-')"
    " && document.querySelectorAll("
    "'#csv-pickban-body .csv-pb168-ban').length === 4")
_READY_NO_ROUTE = (
    "() => document.querySelectorAll("
    "'#csv-pickban-body .csv-pb168-ban').length === 4")

_READ = r"""(sel) => {
  const cells = [...document.querySelectorAll(sel)].map((c) => ({
    id: c.dataset.banId || null,
    name: (c.querySelector('.csv-pb168-name') || {}).textContent || null,
    title: c.title,
    role: c.getAttribute('role'),
    tab: c.tabIndex,
    label: c.getAttribute('aria-label'),
    clickable: c.classList.contains('is-clickable'),
    shown: c.getBoundingClientRect().height > 0,
  }));
  const sect = document.querySelector('#csv-pickban-body .csv-pb168-bans');
  return { cells, text: sect ? sect.textContent : '' };
}"""


def _thin(bans=0):
    doc = _recs()
    doc["performance_bans"] = doc["performance_bans"][:bans]
    doc["struggle_ban"] = None
    return doc


def _open_read(mock_server, pw_browser, recs, role="bottom", route=True):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_NO_MOTION)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    doc = _fixture()
    cs = doc["champ_select"]
    # A ban round, so the BAN row is open (RC2 E4 collapses it in a pick
    # round). The LCU sends assignedPosition in lower case.
    cs["active_round"] = {"type": "ban", "cell_ids": [2]}
    for p in cs["my_team"]:
        p["assignedPosition"] = p["assignedPosition"].lower()
    mine = next(p for p in cs["my_team"] if p["cellId"] == cs["my_cell_id"])
    if role != mine["assignedPosition"]:
        other = next(p for p in cs["my_team"]
                     if p["assignedPosition"] == role)
        other["assignedPosition"] = mine["assignedPosition"]
        mine["assignedPosition"] = role
    # The enemy bot laner has already locked Draven.
    enemy_bot = next(p for p in cs["their_team"]
                     if p["assignedPosition"] == "BOTTOM")
    enemy_bot["championId"] = _DRAVEN
    enemy_bot["champion_locked"] = _DRAVEN
    page.route("**/data/ui_mock/champ_select_sr.json*",
               lambda r: r.fulfill(status=200, body=json.dumps(doc),
                                   content_type="application/json"))
    if route:
        body = json.dumps(recs)
        page.route("**/api/champ-select/pickban-recs*",
                   lambda r: r.fulfill(status=200, body=body,
                                       content_type="application/json"))
    else:
        page.route("**/api/champ-select/pickban-recs*",
                   lambda r: r.fulfill(status=503, body="",
                                       content_type="application/json"))
    page.route("**/api/minimap-crop*", lambda r: r.fulfill(status=404, body=""))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(_READY if route else _READY_NO_ROUTE,
                               timeout=12_000)
        page.wait_for_timeout(400)
        out = page.evaluate(_READ, _BAN)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    return out


def _assert_empty(cell):
    assert cell["name"] == "-", cell
    assert cell["id"] is None, cell
    assert not cell["clickable"], cell
    assert cell["role"] is None and cell["tab"] == -1, cell
    assert cell["label"] is None, cell
    # S144-U-714: an empty slot's title says why it is empty, in words.
    assert cell["title"] in ("No ban recommendation for this slot",
                             "No struggle ban for this slot"), cell


@pytest.mark.parametrize("role", ["bottom", "top"])
def test_no_served_ban_pads_with_empty_slots(role, mock_server, pw_browser):
    out = _open_read(mock_server, pw_browser, _thin(0), role=role)
    cells = out["cells"]
    assert len(cells) == 4, cells
    assert all(c["shown"] for c in cells), cells
    for c in cells:
        _assert_empty(c)
    for nm in _PLACEHOLDER_NAMES:
        assert nm not in out["text"], (nm, out["text"])


def test_one_served_ban_keeps_it_and_pads_the_rest(mock_server, pw_browser):
    out = _open_read(mock_server, pw_browser, _thin(1))
    cells = out["cells"]
    assert len(cells) == 4, cells
    first = cells[0]
    assert first["id"] == "96" and first["clickable"], first
    assert first["role"] == "button" and first["tab"] == 0, first
    assert first["title"].endswith(" - beats you 67% (4/6)"), first
    for c in cells[1:]:
        _assert_empty(c)
    for nm in _PLACEHOLDER_NAMES:
        assert nm not in out["text"], (nm, out["text"])


def test_route_that_does_not_answer_pads_the_same(mock_server, pw_browser):
    out = _open_read(mock_server, pw_browser, None, route=False)
    cells = out["cells"]
    assert len(cells) == 4, cells
    for c in cells:
        _assert_empty(c)
    assert str(_DRAVEN) not in [c["id"] for c in cells], cells
    for nm in _PLACEHOLDER_NAMES:
        assert nm not in out["text"], (nm, out["text"])


def test_control_full_payload_draws_four_named_controls(mock_server,
                                                        pw_browser):
    out = _open_read(mock_server, pw_browser, _recs())
    cells = out["cells"]
    assert [c["id"] for c in cells] == ["96", "421", "36", "99998"], cells
    assert all(c["clickable"] and c["role"] == "button" for c in cells), cells
    assert all(c["name"] and c["name"] != "-" for c in cells), cells
