"""
tests/snapshot_panels/test_tft_last_match_last_round_stage.py
S144-U-448 (s144 uiux): the TFT Post Game Review names the round the game
ended on as the TFT HUD does ("6-1"), under "Last round", instead of the
client's raw match-history round counter ("Rounds 33").

WHY. web/js/panels/last_match.js _renderTftLastMatch painted the record's
last_round as given under the label "Rounds". The match-history last_round
is a 1-based round COUNTER, not a count of rounds a player reads anywhere:
the in-game HUD, the overlay STAGE cell and the Active Match STAGE cell all
name a round by stage-round. So the merged-record fixture (the real game
RC stored, ?ui_mock=1&mode=tft_merged) read "ROUNDS 33" for a game the
player left at 6-1, and nothing on screen says what 33 means. A junk value
was also painted verbatim: true read "true", an object "[object Object]",
a negative or fractional counter its own number.

The counter maps to stage-round by the rule tft/tft_final_board.py
stage_from_last_round already applies: stage 1 holds four rounds
(1-1..1-4), every later stage seven. Measured on three recorded QA games
(ops/runtime/tft_qa, read-only): last_round 33 = 6-1, 35 = 6-3 (QA
20261025-153652, "eliminated during 6-3"), 41 = 7-2 (QA 20261025-131926,
"last_round 41 = 7-2; the TFT.log round clock agrees").

Fix: the fact reads "Last round" and its value is the stage-round of a
whole-number counter in 1..60 (through 9-7), or a "S-R" string kept as
given (stage 1..9, round 1..7, stage 1 at most 1-4); anything else is the
row's "-" spoken "not recorded" (S144-U-382), never a false round.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tft.tft_final_board import stage_from_last_round

_MOCK = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"
_STOCK = _MOCK / "last_match_tft.json"
_MERGED = _MOCK / "last_match_tft_merged.json"

_READ = """() => {
  const host = document.getElementById('lm-tft');
  const vis = (el) => {
    const c = el.cloneNode(true);
    c.querySelectorAll('.lm-tft-sr').forEach((n) => n.remove());
    return c.textContent.trim();
  };
  return [...host.querySelectorAll('.lm-tft-facts .lm-tft-fact')].map((f) => {
    const val = f.querySelector('.lm-tft-fact-value');
    const sr = val.querySelector('.lm-tft-sr');
    return {
      label: vis(f.querySelector('.lm-tft-fact-label')),
      value: vis(val),
      empty: val.dataset.empty || '',
      sr: sr ? sr.textContent : null,
    };
  });
}"""


def _open(mock_server, pw_browser, body, mode="tft"):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    name = "last_match_tft.json" if mode == "tft" else "last_match_tft_merged.json"
    page.route(
        f"**/data/ui_mock/{name}",
        lambda route: route.fulfill(status=200, content_type="application/json",
                                    body=json.dumps(body)),
    )
    page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#last-match",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "!!document.querySelector('#lm-tft .lm-tft-facts .lm-tft-fact')",
        timeout=10_000,
    )
    return ctx, page, errors


def _facts(mock_server, pw_browser, last_round, mode="tft"):
    src = _STOCK if mode == "tft" else _MERGED
    body = json.loads(src.read_text(encoding="utf-8"))
    if last_round is not _KEEP:
        body["match"]["last_round"] = last_round
    ctx, page, errors = _open(mock_server, pw_browser, body, mode)
    try:
        facts = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return facts


_KEEP = object()


def _round_fact(facts):
    assert [f["label"] for f in facts] == [
        "Final HP", "Level", "Gold left", "Last round", "Duration"], facts
    return facts[3]


def test_the_merged_fixture_reads_the_stage_round_it_ended_on(mock_server, pw_browser):
    """The real stored game (last_round 33) reads 6-1, not 33."""
    stored = json.loads(_MERGED.read_text(encoding="utf-8"))["match"]["last_round"]
    assert stored == 33
    fact = _round_fact(_facts(mock_server, pw_browser, _KEEP, mode="tft_merged"))
    assert fact["value"] == "6-1", fact
    assert fact["empty"] == "" and fact["sr"] is None, fact


# (counter, stage-round): the three QA anchors, both stage-1 ends, the first
# and last round of a seven-round stage, and the 9-7 ceiling.
_COUNTERS = [(33, "6-1"), (35, "6-3"), (41, "7-2"), (1, "1-1"), (4, "1-4"),
             (5, "2-1"), (11, "2-7"), (12, "3-1"), (60, "9-7")]


@pytest.mark.parametrize(("counter", "want"), _COUNTERS)
def test_a_round_counter_reads_its_stage_round(mock_server, pw_browser, counter, want):
    fact = _round_fact(_facts(mock_server, pw_browser, counter))
    assert fact["value"] == want, fact
    assert fact["empty"] == "", fact
    # The same stage as the backend's own rule (tft_final_board).
    assert int(want.split("-")[0]) == stage_from_last_round(counter)


@pytest.mark.parametrize("junk", [0, -3, 61, 33.5, "33", True, None, {"r": 33},
                                  "abc", "0-3", "6-9", "1-5", ""])
def test_a_value_that_is_no_round_reads_not_recorded(mock_server, pw_browser, junk):
    fact = _round_fact(_facts(mock_server, pw_browser, junk))
    assert fact["value"] == "-", (junk, fact)
    assert fact["empty"] == "1" and fact["sr"] == "not recorded", (junk, fact)


def test_a_stage_round_string_is_kept(mock_server, pw_browser):
    fact = _round_fact(_facts(mock_server, pw_browser, " 5-6 "))
    assert fact["value"] == "5-6", fact
    assert fact["empty"] == "", fact
