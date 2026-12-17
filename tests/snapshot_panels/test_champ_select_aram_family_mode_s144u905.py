"""
tests/snapshot_panels/test_champ_select_aram_family_mode_s144u905.py
S144-U-905: champ select lays out every ARAM-family queue as ARAM, and names
the operator's role for it the way it names 450 and 2400.

web/js/panels/champ_select.js _csvDetectMode classified a champ select as
ARAM only for cs.is_aram or queue 450 / 920 / 2400, and _csvResolveRole
named the role "ARAM" only for 450 / 920 and "MAYHEM" only for 2400 (with a
strict ===, so a digit-string id named neither). core/queue_modes.py maps
720 (ARAM Clash) and the Mayhem variants 2401 / 2403 / 2405 / 2410 / 2450 to
"aram" too, and so does the dashboard's own core-pinned copy
(web/js/lib/cs_adaptation.js CS_ADAPT_MODE). An envelope for one of those queues
without is_aram (an older agent, a replayed envelope, a fixture) got the SR
draft layout: data-cs-mode "sr", the sub-line "SR DRAFT . ARAM Mayhem", the
Pick & Ban panel, and an SR role read from an ARAM cell (no position, so
"-"), so the build row never asked /api/champ-select/adaptive-summoners.

MEASURED headless before the fix (/?ui_mock=1&mode=aram#champ-select, the
champ_select_aram fixture with is_aram removed): queue 2401 / 2403 / 2405 /
2410 / 2450 / "2401" / 720 all read data-cs-mode "sr", the sub-line read
"SR DRAFT . ARAM Mayhem . Finalizing . 28s" (720: "... ARAM Clash ..."), and
no adaptive-summoners request carried a role; the seven controls passed.

Contract pinned here (headless Chromium, the champ_select_aram ui_mock
fixture, is_aram removed so the queue id alone decides):
  - 720 and every Mayhem variant read data-cs-mode "aram", the sub-line
    leads "ARAM . <queue name>", and the adaptive-summoners request carries
    role ARAM (720) or MAYHEM (the Mayhem set), never "-";
  - a digit-string Mayhem id ("2401") reads the same as the number;
  - controls: 450 / 920 / 2400 keep what they read before (ARAM / ARAM /
    MAYHEM), is_aram true on an unknown queue stays ARAM, a rotating queue
    (900 ARURF, 1900 URF) and 420 stay on the SR layout.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_champ_select_pickban_display_names import (
    _NO_MOTION,
)

_MOCK = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"

_READY = (
    "() => { const s = document.getElementById('view-champ-select');"
    " const sub = document.getElementById('csv-sub');"
    " return !!(s && s.dataset.csMode && sub"
    " && /\\S/.test(sub.textContent) && !/waiting/.test(sub.textContent)); }")

_READ = r"""() => {
  const s = document.getElementById('view-champ-select');
  return {
    mode: s.dataset.csMode,
    sub: document.getElementById('csv-sub').textContent,
    bench: [...s.querySelectorAll('.csv-bench-cell')]
      .filter((c) => c.getBoundingClientRect().height > 0).length,
    pickban: (document.getElementById('csv-pickban-body') || {}).innerHTML,
  };
}"""


def _fixture():
    return json.loads((_MOCK / "champ_select_aram.json")
                      .read_text(encoding="utf-8"))


def _open_read(mock_server, pw_browser, queue_id, is_aram=None):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_NO_MOTION)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    doc = _fixture()
    cs = doc["champ_select"]
    cs["queue_id"] = queue_id
    cs.pop("is_aram", None)
    if is_aram is not None:
        cs["is_aram"] = is_aram
    body = json.dumps(doc)
    roles: list[str] = []

    def _adapt(route):
        from urllib.parse import parse_qs, urlparse
        q = parse_qs(urlparse(route.request.url).query,
                     keep_blank_values=True)
        roles.extend(q.get("role", []))
        route.fulfill(status=200, body="{}", content_type="application/json")

    page.route("**/data/ui_mock/champ_select_aram.json*",
               lambda r: r.fulfill(status=200, body=body,
                                   content_type="application/json"))
    page.route("**/api/champ-select/adaptive-summoners*", _adapt)
    page.route("**/api/minimap-crop*", lambda r: r.fulfill(status=404, body=""))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=aram#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(_READY, timeout=12_000)
        page.wait_for_timeout(600)
        out = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    out["roles"] = sorted(set(roles))
    return out


_MAYHEM_SET = (2401, 2403, 2405, 2410, 2450, "2401")


@pytest.mark.parametrize("queue_id", _MAYHEM_SET)
def test_mayhem_variant_lays_out_as_aram(queue_id, mock_server, pw_browser):
    out = _open_read(mock_server, pw_browser, queue_id)
    assert out["mode"] == "aram", out
    assert out["sub"].startswith("ARAM . ARAM Mayhem"), out
    assert "SR DRAFT" not in out["sub"], out
    assert out["roles"] == ["MAYHEM"], out
    # The ARAM layout: the bench draws, the SR Pick & Ban body stays empty.
    assert out["bench"] > 0 and out["pickban"] == "", out


def test_aram_clash_lays_out_as_aram(mock_server, pw_browser):
    out = _open_read(mock_server, pw_browser, 720)
    assert out["mode"] == "aram", out
    assert out["sub"].startswith("ARAM . ARAM Clash"), out
    assert out["roles"] == ["ARAM"], out
    assert out["bench"] > 0 and out["pickban"] == "", out


@pytest.mark.parametrize(("queue_id", "role"), [
    (450, "ARAM"), (920, "ARAM"), (2400, "MAYHEM"),
])
def test_control_classic_aram_queues_unchanged(queue_id, role, mock_server,
                                               pw_browser):
    out = _open_read(mock_server, pw_browser, queue_id)
    assert out["mode"] == "aram", out
    assert out["sub"].startswith("ARAM . "), out
    assert out["roles"] == [role], out
    assert out["bench"] > 0 and out["pickban"] == "", out


def test_control_is_aram_flag_still_wins_on_unknown_queue(mock_server,
                                                          pw_browser):
    out = _open_read(mock_server, pw_browser, 9999, is_aram=True)
    assert out["mode"] == "aram", out
    assert out["sub"].startswith("ARAM . queue 9999"), out


@pytest.mark.parametrize("queue_id", [420, 900, 1900])
def test_control_sr_and_rotating_queues_stay_sr(queue_id, mock_server,
                                                 pw_browser):
    out = _open_read(mock_server, pw_browser, queue_id)
    assert out["mode"] == "sr", out
    # S144-U-904: the word says DRAFT only for a draft queue; the rotating
    # 900 / 1900 read "SR . ", the layout stays SR either way.
    want = "SR DRAFT . " if queue_id == 420 else "SR . "
    assert out["sub"].startswith(want), out
    assert out["bench"] == 0 and out["pickban"] != "", out
