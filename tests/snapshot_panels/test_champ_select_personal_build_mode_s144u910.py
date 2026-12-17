"""
tests/snapshot_panels/test_champ_select_personal_build_mode_s144u910.py
S144-U-910: the Champ Select "Your best build" card asks /api/personal-build
for the mode champ select lays the draft out as, from the one core-pinned
queue table, never from a hand-kept copy.

web/js/panels/personal_build.js pbwModeForQueue read its own 13-id table
(_PBW_MODE_MAP: "aram" for 450 / 920 / 2400, "arena" for 1700 / 1710 /
1750) through `queueId | 0`. The card lives in the Suggestions panel, which
champ select renders on the SR layout only (_csvRenderSuggestions, mode
"sr"), and the layout reads the queue through web/js/lib/queue_names.js queueIdOf,
where " 450", "0450", "450.0", "0x1c2" or "2400 " is no queue (S144-U-907).
`| 0` read every one of those as 450 / 2400, so on an SR draft the card
asked the route for the operator's ARAM item win rates (and " 1750" for
Arena) and painted them under an SR pick. The table was also a third copy
of the queue families that already disagreed with core/queue_modes.py
(no 720, no Mayhem variants). Now the card asks _csvDetectMode(cs), the
layout's own read, which is the route's sr | aram | arena vocabulary.

MEASURED headless before the fix (this file on the prior tree): every
junk-id case asked aram (or arena for " 1750") while the section read
data-cs-mode "sr"; the controls passed.

Contract pinned here (headless Chromium, the shipped champ_select_sr /
champ_select_aram / champ_select_arena ui_mock fixtures with the queue id
swapped):
  - on the SR layout every /api/personal-build request asks sr, the mode
    the section reads as data-cs-mode, junk ids included;
  - controls: 420 / "420" / 400 / 900 ARURF / 1900 URF / 9999 ask sr;
  - the card stays SR-only: an ARAM-family or Arena draft asks nothing.
Text-first: request query strings and a dataset value. No pixels.
Synthetic payloads only (RM-906).
"""
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from tests.snapshot_panels.conftest import _PERSONAL_BUILD_FIXTURE, _WS_STUB
from tests.snapshot_panels.test_champ_select_pickban_display_names import (
    _NO_MOTION,
)

_MOCK = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"

_READY = (
    "() => { const s = document.getElementById('view-champ-select');"
    " return !!(s && s.dataset.csMode); }")


def _open_read(mock_server, pw_browser, fixture, queue_id,
               wait_for_ask=True):
    """Open champ select on the `fixture` ui_mock file ("sr" | "aram" |
    "arena")
    with its queue id set to `queue_id`. Returns (cs_mode, modes): the
    section's data-cs-mode and every mode /api/personal-build was asked."""
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_NO_MOTION)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    name = "champ_select_" + fixture + ".json"
    doc = json.loads((_MOCK / name).read_text(encoding="utf-8"))
    cs = doc["champ_select"]
    cs["queue_id"] = queue_id
    body = json.dumps(doc)
    modes: list[str] = []

    def _pbw(route):
        q = parse_qs(urlparse(route.request.url).query,
                     keep_blank_values=True)
        modes.extend(q.get("mode", []))
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(_PERSONAL_BUILD_FIXTURE))

    page.route("**/data/ui_mock/" + name + "*",
               lambda r: r.fulfill(status=200, body=body,
                                   content_type="application/json"))
    page.route("**/api/personal-build**", _pbw)
    page.route("**/api/minimap-crop*", lambda r: r.fulfill(status=404, body=""))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=" + fixture
                  + "#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(_READY, timeout=12_000)
        for _ in range(100 if wait_for_ask else 0):
            if modes:
                break
            page.wait_for_timeout(100)
        page.wait_for_timeout(400 if wait_for_ask else 2500)
        cs_mode = page.evaluate(
            "() => document.getElementById('view-champ-select')"
            ".dataset.csMode")
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    return cs_mode, sorted(set(modes))


_JUNK_IDS = (" 450", "0450", "450.0", "0x1c2", "2400 ", " 1750")


@pytest.mark.parametrize("queue_id", _JUNK_IDS)
def test_junk_id_on_sr_layout_asks_sr(queue_id, mock_server, pw_browser):
    cs_mode, modes = _open_read(mock_server, pw_browser, "sr", queue_id)
    assert cs_mode == "sr", (cs_mode, modes)
    assert modes == ["sr"], (cs_mode, modes)


@pytest.mark.parametrize("queue_id", [420, "420", 400, 900, 1900, 9999])
def test_control_sr_queue_asks_sr(queue_id, mock_server, pw_browser):
    cs_mode, modes = _open_read(mock_server, pw_browser, "sr", queue_id)
    assert cs_mode == "sr", (cs_mode, modes)
    assert modes == ["sr"], (cs_mode, modes)


@pytest.mark.parametrize(("fixture", "queue_id", "want"), [
    ("aram", 450, "aram"), ("aram", 720, "aram"), ("aram", 2401, "aram"),
    ("arena", 1750, "arena"),
])
def test_card_stays_sr_only(fixture, queue_id, want, mock_server,
                            pw_browser):
    cs_mode, modes = _open_read(mock_server, pw_browser, fixture, queue_id,
                                wait_for_ask=False)
    assert cs_mode == want, (cs_mode, modes)
    assert modes == [], (cs_mode, modes)
