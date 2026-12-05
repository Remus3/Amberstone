"""
tests/snapshot_panels/test_aram_served_ds_row_family_s144u669.py
S144-U-669 (lane uiux, s144): on a served ARAM row, the Active Match
"Daemon Slayer" row draws one item per unique-passive family when it falls
back to the coach's own picks.

The new fixture tests/snapshot_panels/fixtures/aram_served.json is the
recorded ARAM Mayhem coach row (data/aram_coaching_data.json: KIWI,
Caitlyn, 17:07, level 18, kda 13/13/15, five daemon_slayer_picks) as
/api/state serves it while the game is live: the B4 fields
dashboard/_state_builder.py LIVE_SUPPRESSED_FIELDS blanks are null
(choices []), game_id is dropped, and the lcu block is cut to the phase
and queue (2400). Its one change from the recorded bytes: each pick
carries the engine's unique_passive_key, under that name and as
``family``, which is what coach_integration/archetype_dispatch.py
_build_display_rows emits after S144-U-669 (pinned below against the
producer and agents/daemon_slayer ITEM_EFFECTS, so no value is invented).

MEASURED headless at 1920x920 on #active-match before the fix, on the
recorded picks: the row read Lord Dominik's Regards, Runaan's Hurricane,
Mortal Reminder, Terminus, Serylda's Grudge - three Last Whisper items.
The dedupe (_bmFamilyDedupe) reads ``family`` off each pick, and the
coach picks carried none; the client holds no family-literal map
(core/build_order.py no-double rule, Settled). The control case below
serves the picks without the family keys and still reads five tiles, so
the pin depends on the field, not on a page quirk.

Every build-pane route answers as the DS engine does when it is down
(503 from /api/ds-preview, nothing from /api/build-order or
/api/build-plan), the state in which the row shows the coach picks.
"""
import copy
import json
from pathlib import Path

from agents.daemon_slayer.effects import ITEM_EFFECTS
from coach_integration.archetype_dispatch import _build_display_rows
from tests.snapshot_panels.conftest import _WS_STUB

_FIXTURE = Path(__file__).parent / "fixtures" / "aram_served.json"

# dashboard/_state_builder.py LIVE_SUPPRESSED_FIELDS, as served live.
_B4 = ("action", "immediate", "fight_rule", "next", "risk",
       "target_priority", "round_strategy", "choices")

_LDR, _RUNAAN, _MORTAL, _TERMINUS, _SERYLDA = (
    "3036", "3085", "3033", "3302", "6694")


def _load() -> dict:
    return json.loads(_FIXTURE.read_text(encoding="utf-8"))


def _keys(o):
    if isinstance(o, dict):
        for k, v in o.items():
            yield k
            yield from _keys(v)
    elif isinstance(o, list):
        for v in o:
            yield from _keys(v)


def test_fixture_is_ascii_lf():
    raw = _FIXTURE.read_bytes()
    assert all(b < 128 for b in raw), "non-ASCII byte in aram_served.json"
    assert b"\r" not in raw, "CR in aram_served.json"


def test_fixture_is_the_served_live_aram_mayhem_row():
    d = _load()
    assert d["mode_key"] == "aram"
    assert d["health"]["has_game"] is True
    assert d["lcu"] == {"phase": "InProgress", "game_queue_id": 2400}
    c = d["coach"]
    assert (c["mode"], c["champion"]) == ("aram", "Caitlyn")
    assert (c["game_mode"], c["mayhem"]) == ("KIWI", True)
    assert (c["game_time"], c["level"]) == ("17:07", 18)
    assert (c["kda"], c["gold"]) == ("13/13/15", 219)
    for k in _B4:
        if k == "choices":
            assert c[k] == []
        elif k in c:
            assert c[k] is None, k
    assert [p["id"] for p in c["daemon_slayer_picks"]] == [
        _LDR, _RUNAAN, _MORTAL, _TERMINUS, _SERYLDA]


def test_fixture_carries_no_real_identifier():
    banned = {"game_id", "summoner_id", "puuid", "gameName", "tagLine",
              "riot_id", "lcu_port", "matchId", "match_id"}
    found = set(_keys(_load())) & banned
    assert not found, found


def test_fixture_picks_are_what_the_producer_emits():
    """The recorded picks fed back through the fixed producer, with the
    engine's own family per item, give the fixture's picks byte for byte."""
    picks = _load()["coach"]["daemon_slayer_picks"]
    engine_rows = [{
        "item_id": p["id"], "item_name": p["name"], "delta": p["delta"],
        "delta_dps": p["delta_dps"], "gold": p["gold"],
        "unique_passive_key": ITEM_EFFECTS[p["id"]].unique_passive_key,
    } for p in picks]
    assert _build_display_rows(engine_rows, "dps") == picks
    fams = {p["id"]: p["family"] for p in picks}
    assert fams[_LDR] == fams[_MORTAL] == fams[_SERYLDA] == "last_whisper"
    assert fams[_RUNAAN] == fams[_TERMINUS] == ""


_READ = r"""() => {
  const strip = document.querySelector('#am-build-body .bm-row.bm-live .bm-strip');
  if (!strip) return null;
  return Array.from(strip.querySelectorAll('[data-radial-item]')).map((el) => ({
    id: el.getAttribute('data-radial-item'),
    next: el.classList.contains('bm-next'),
    aria: el.getAttribute('aria-label') || '',
  }));
}"""


def _engine_down(page):
    def _ds(route):
        route.fulfill(status=503, content_type="application/json",
                      body=json.dumps({"ok": False,
                                       "error": "DS engine unavailable"}))

    def _empty(route):
        route.fulfill(status=503, content_type="application/json",
                      body=json.dumps({"ok": False}))

    page.route("**/api/ds-preview", _ds)
    page.route("**/api/build-order", _empty)
    page.route("**/api/build-plan", _empty)


def _render(pw_browser, mock_server, data):
    mock_server._store["data"] = data
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    _engine_down(page)
    try:
        page.goto(mock_server.url + "/#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "document.body.dataset.mode === 'aram'"
            " && document.querySelectorAll("
            "'#am-build-body .bm-row.bm-live [data-radial-item]').length > 0",
            timeout=10_000,
        )
        # Let the 503 answers settle; the row must not change after them.
        page.wait_for_timeout(1_500)
        tiles = page.evaluate(_READ)
        visible = page.locator("#am-build-body .bm-row.bm-live").is_visible()
        sub = page.evaluate(
            "document.getElementById('am-sub').textContent.trim()")
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [aram_served]: {errors[:3]}"
    return tiles, visible, sub


def test_ds_row_draws_one_last_whisper_item(mock_server, pw_browser):
    tiles, visible, sub = _render(pw_browser, mock_server, _load())
    assert visible
    # S144-U-725: the subtitle floors 1028.0 s to the coach's own 17:07.
    assert sub == "ARAM - Caitlyn - 17:07 - phase InProgress"
    # Engine order kept; the 2nd and 3rd last_whisper items are dropped and
    # the highest-ranked member (the first one) is the one kept.
    assert [t["id"] for t in tiles] == [_LDR, _RUNAAN, _TERMINUS]
    assert [t["next"] for t in tiles] == [True, False, False]
    assert tiles[0]["aria"].startswith("Lord Dominik's Regards, +253 dps")


def test_control_picks_without_family_draw_every_item(mock_server,
                                                      pw_browser):
    """The recorded (pre-fix) pick shape: no family on any pick, so the
    fail-open dedupe passes every row through. Proves the main case turns
    on the family field."""
    data = copy.deepcopy(_load())
    for p in data["coach"]["daemon_slayer_picks"]:
        p.pop("family")
        p.pop("unique_passive_key")
    tiles, visible, _sub = _render(pw_browser, mock_server, data)
    assert visible
    assert [t["id"] for t in tiles] == [
        _LDR, _RUNAAN, _MORTAL, _TERMINUS, _SERYLDA]
