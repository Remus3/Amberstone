"""
tests/snapshot_panels/test_pgr_lane_compare_queue_family_s144u914.py
S144-U-914 (s144 uiux): the Post Game Review LANE MATCHUP card reads a
finished game's family from the core-pinned queue table (web/js/lib/match_family.js
matchFamily, S144-U-911), so an ARAM Clash, Poro King or ARAM Mayhem-variant
game with no stored mode text, a blank game mode and no map id hides the card
instead of pairing pid +/- 5 on an ARAM roster.

WHY. web/js/panels/pgr_lane_compare.js _noLaneGame (S144-U-521) hand-kept its
own no-lane queue list, 450 / 2400 / 1700 / 1710 / 1750, and read the queue id
only as a number. S144-U-911 moved the rest of the review (result pill, Team
Comp, team chart, View Profile) onto matchFamily, which reads every ARAM and
Arena queue in core/queue_modes.py (720 / 920 / 2401 / 2403 / 2405 / 2410 /
2450 too) and a plain decimal string id the way web/js/lib/queue_names.js queueIdOf
does. So on one page a 720 game with a blank game mode read ARAM in the pill
and the chart while the Build tab drew "LANE MATCHUP" with the operator (pid 1)
against the ARAM enemy on pid 6, and a "450" string queue read ARAM above and
SR here.

Value shapes. The rosters are the committed web/data/ui_mock/last_match_*.json
fixtures (the 10-player ARAM and SR, the 12-player CHERRY enriched shapes).
The blank game mode and the zero map id are real stored shapes:
data/rewind_history.db holds a queue 830 row with game_mode '' and map_id 0
(the S144-U-911 measurement). The queue ids are the families in
core/queue_modes.py. Each case is drawn with the ui_mock flag lifted and the
stored mode text empty, so only the enriched signals decide (the store word
ARAM / ARENA already hides the card on its own, S144-U-521). No game, match or
player id is used.
"""
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_SRC = _ROOT / "web" / "js" / "panels" / "pgr_lane_compare.js"
_LANE = "pgr-lane-compare-mount"

_DRAW = """async ([id, cases]) => {
  const l = await import('/js/panels/pgr_lane_compare.js');
  const load = async (n) =>
    (await fetch('/data/ui_mock/last_match_' + n + '.json')).json();
  const fx = { sr: await load('sr'), aram: await load('aram'),
               arena: await load('arena') };
  const flag = document.body.dataset.uiMock;
  delete document.body.dataset.uiMock;
  const out = {};
  try {
    for (const [name, base, queueId, gameMode, mapId] of cases) {
      const data = JSON.parse(JSON.stringify(fx[base]));
      data.match.mode = '';
      const e = data.match.enriched;
      e.queue_id = queueId; e.game_mode = gameMode; e.map_id = mapId;
      l.renderPgrLaneCompare(data);
      const h = document.getElementById(id);
      out[name] = { hidden: h.hidden,
                    card: !!h.querySelector('.plc-card'),
                    names: Array.from(h.querySelectorAll('.plc-name'))
                      .map((n) => n.textContent.trim()) };
    }
  } finally {
    document.body.dataset.uiMock = flag;
  }
  return out;
}"""

_ARAM_QUEUES = [720, 920, 2401, 2403, 2405, 2410, 2450]

# name, fixture, queue_id, game_mode, map_id
_HIDE = (
    [[f"aram_{q}", "aram", q, "", 0] for q in _ARAM_QUEUES]
    + [
        # A plain decimal string id, read the way queueIdOf reads it.
        ["aram_720_string", "aram", "720", "", 0],
        ["aram_450_string", "aram", "450", "", 0],
        ["arena_1750_string", "arena", "1750", "", 0],
        # The store's own Arena word as the enriched game mode.
        ["arena_word", "arena", None, "ARENA", 0],
        # Lower case / padded words, as matchFamily trims and folds them.
        ["aram_kiwi_padded", "aram", None, " kiwi ", 0],
    ]
)

_DRAW_CASES = [
    # SR controls: a draft, a blind and a rotating Rift queue, a string id,
    # and no signal at all, each with the blank mode and zero map.
    ["sr_420", "sr", 420, "", 0],
    ["sr_430", "sr", 430, "", 0],
    ["sr_830", "sr", 830, "", 0],
    ["sr_420_string", "sr", "420", "", 0],
    ["sr_none", "sr", None, "", 0],
    # Junk the shared reader rejects stays no signal (queueIdOf: "450.0",
    # " 450", a list; a non-string game mode).
    ["sr_junk_450_0", "sr", "450.0", "", 0],
    ["sr_junk_padded", "sr", " 450", "", 0],
    ["sr_junk_list", "sr", [450], ["ARAM"], 0],
]


def _open(mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))

    def _empty_wpa(r):
        r.fulfill(status=200, content_type="application/json",
                  body='{"ok": true, "items": []}')

    page.route("**/api/item-wpa*", _empty_wpa)
    page.route("**/api/skill-wpa*", _empty_wpa)
    page.route("**/data/ddragon/**", lambda r: r.fulfill(status=404, body=""))
    page.route("https://ddragon.leagueoflegends.com/**",
               lambda r: r.fulfill(status=404, body=""))
    page.goto(mock_server.url + "/?ui_mock=1&mode=sr#last-match",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "(() => { const t = document.getElementById('lm-takeaway');"
        " const c = document.querySelectorAll('#lm-chart-list > .lm-chart-row');"
        " return c.length > 0 || (t && t.textContent.trim()); })()",
        timeout=10_000)
    page.wait_for_timeout(300)
    return ctx, page, errors


@pytest.fixture(scope="module")
def drawn(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser)
    try:
        out = page.evaluate(_DRAW, [_LANE, _HIDE + _DRAW_CASES])
    finally:
        page.close()
        ctx.close()
    return out, errors


def test_no_page_errors(drawn):
    out, errors = drawn
    assert errors == [], errors[:3]
    assert set(out) == {c[0] for c in _HIDE + _DRAW_CASES}, sorted(out)


@pytest.mark.parametrize("name", [c[0] for c in _HIDE])
def test_an_aram_or_arena_family_game_draws_no_lane_card(drawn, name):
    out, _ = drawn
    assert out[name] == {"hidden": True, "card": False, "names": []}, out[name]


@pytest.mark.parametrize("name", [c[0] for c in _DRAW_CASES])
def test_a_rift_game_or_junk_signal_still_draws_the_lane_card(drawn, name):
    out, _ = drawn
    # The SR mock's own pairing (S144-U-523): Ahri on pid 3 meets pid 8.
    assert out[name] == {"hidden": False, "card": True,
                         "names": ["SamplePlayer", "ShadowStep"]}, out[name]


def test_the_card_reads_the_shared_family_reader_not_a_hand_kept_list():
    src = _SRC.read_text(encoding="utf-8")
    assert 'from "../lib/match_family.js"' in src, "matchFamily import missing"
    assert "matchFamily(" in src
    assert "_NO_LANE_QUEUES" not in src
    assert "_NO_LANE_GAME_MODES" not in src
