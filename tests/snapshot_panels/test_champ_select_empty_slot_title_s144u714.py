"""
tests/snapshot_panels/test_champ_select_empty_slot_title_s144u714.py
S144-U-714: an empty champ select PICK / BAN slot says in its tooltip why
it is empty, in words, and a filled slot never reads "undefined".

_csvRenderPickBan (web/js/panels/champ_select.js) pads a short
/api/champ-select/pickban-recs payload with empty slots (champId 0, the
"-" sentinel name). Each cell's title was built as if it held a champion:
  - a padded pick rank slot read "- - [no data]";
  - the padded last-in-queue slot read "- - no recent history in this
    queue";
  - a padded counter ban and the padded struggle ban read a bare "-".
Hovering an empty slot therefore showed a dash, or a dash glued to a dash.
And a served pick without a "reason" string titled itself "<name> -
undefined" and wrote "<name>: undefined (performance)" into WHY THESE.

Contract pinned here (headless Chromium, the champ_select_sr ui_mock
fixture in a ban round so both rows are open, a synthetic pickban-recs
payload):
  - one served pick, nothing else: the two padded rank slots read "No pick
    recommendation for this slot", the padded last slot "No last-in-queue
    pick for this slot", the three padded counter bans "No ban
    recommendation for this slot", the padded struggle ban "No struggle
    ban for this slot"; no empty-slot title starts with "-";
  - a served pick whose reason is missing titles itself with its name
    alone, and neither the PICK row nor WHY THESE carries "undefined";
  - control: a full payload keeps every "<name> - <reason>" title.
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_champ_select_pickban_display_names import (
    _NO_MOTION,
    _fixture,
    _recs,
)

_PICK_PAD = "No pick recommendation for this slot"
_LAST_PAD = "No last-in-queue pick for this slot"
_BAN_PAD = "No ban recommendation for this slot"
_STRUGGLE_PAD = "No struggle ban for this slot"

# A served pick lands before the rows are read (before the payload lands
# every pick cell is a "-" pad), so a read never races the fetch.
_READY = (
    "() => [...document.querySelectorAll("
    "'#csv-picks-target .csv-pb168-pick .csv-pb168-name')]"
    ".some((n) => n.textContent !== '-')"
    " && document.querySelectorAll("
    "'#csv-pickban-body .csv-pb168-ban').length === 4")

_READ = r"""() => {
  const cells = (sel) => [...document.querySelectorAll(sel)].map((c) => ({
    id: c.dataset.pickId || c.dataset.banId || null,
    name: (c.querySelector('.csv-pb168-name') || {}).textContent || null,
    title: c.title,
  }));
  const expl = document.querySelector('#csv-pickban-body .csv-pb168-expl-body');
  const picksHost = document.getElementById('csv-picks-target');
  return {
    picks: cells('#csv-picks-target .csv-pb168-pick'),
    bans: cells('#csv-pickban-body .csv-pb168-ban'),
    expl: expl ? expl.textContent : '',
    pickHtml: picksHost ? picksHost.innerHTML : '',
  };
}"""


def _open_read(mock_server, pw_browser, recs):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_NO_MOTION)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    doc = _fixture()
    # A ban round, so the BAN row is open (RC2 E4 collapses it in a pick
    # round); the PICK row renders in either round.
    doc["champ_select"]["active_round"] = {"type": "ban", "cell_ids": [2]}
    page.route("**/data/ui_mock/champ_select_sr.json*",
               lambda r: r.fulfill(status=200, body=json.dumps(doc),
                                   content_type="application/json"))
    body = json.dumps(recs)
    page.route("**/api/champ-select/pickban-recs*",
               lambda r: r.fulfill(status=200, body=body,
                                   content_type="application/json"))
    page.route("**/api/minimap-crop*", lambda r: r.fulfill(status=404, body=""))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(_READY, timeout=12_000)
        page.wait_for_timeout(400)
        out = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    return out


def _one_pick(reason=True):
    doc = _recs()
    pick = dict(doc["performance_picks"][0])
    if not reason:
        pick.pop("reason", None)
    doc["performance_picks"] = [pick]
    doc["performance_bans"] = []
    doc["last_in_queue"] = None
    doc["struggle_ban"] = None
    return doc


def test_empty_slots_say_why_they_are_empty(mock_server, pw_browser):
    out = _open_read(mock_server, pw_browser, _one_pick())
    picks, bans = out["picks"], out["bans"]
    assert len(picks) == 4 and len(bans) == 4, out
    assert picks[0]["name"] != "-" and picks[0]["title"].startswith(
        picks[0]["name"] + " - "), picks[0]
    assert [p["title"] for p in picks[1:]] == [
        _PICK_PAD, _PICK_PAD, _LAST_PAD], picks
    assert [b["title"] for b in bans] == [
        _BAN_PAD, _BAN_PAD, _BAN_PAD, _STRUGGLE_PAD], bans
    for c in picks[1:] + bans:
        assert c["name"] == "-", c
        assert c["id"] is None, c
        assert not c["title"].startswith("-"), c


def test_pick_without_a_reason_never_reads_undefined(mock_server,
                                                     pw_browser):
    out = _open_read(mock_server, pw_browser, _one_pick(reason=False))
    first = out["picks"][0]
    assert first["name"] and first["name"] != "-", first
    assert first["title"] == first["name"], first
    assert "undefined" not in out["pickHtml"], out["pickHtml"]
    assert "undefined" not in out["expl"], out["expl"]
    assert "null" not in out["expl"], out["expl"]


@pytest.mark.parametrize("row", ["picks", "bans"])
def test_control_full_payload_keeps_named_titles(row, mock_server,
                                                 pw_browser):
    out = _open_read(mock_server, pw_browser, _recs())
    cells = out[row]
    assert len(cells) == 4, cells
    for c in cells:
        assert c["name"] and c["name"] != "-", c
        assert c["title"].startswith(c["name"] + " - "), c
        assert "undefined" not in c["title"], c
