"""
tests/snapshot_panels/test_pgr_queue_family_s144u911.py
S144-U-911 (s144 uiux): the Post Game Review reads a finished game's family
(SR / ARAM / Arena) from the core-pinned queue table, so an ARAM Clash, Poro
King or ARAM Mayhem-variant game whose stored game mode is blank reads ARAM,
and an Arena game whose queue id is missing reads Arena.

WHY. web/js/panels/last_match.js hand-rolled the family four times
(_setHero's result pill, _tcArenaSides, _pgrInferMode, _setChart) and
web/js/panels/historical_pgr.js twice: ARAM was queue 450 / 2400 or game
mode ARAM / KIWI, Arena was queue 1700 / 1710 / 1750 (plus CHERRY, except in
the result pill). So with a blank game mode a 720 / 920 / 2401 / 2403 / 2405
/ 2410 / 2450 game was read as SR: with no map id the team compare drew the
Rift's "Dragons / Barons / Heralds / Void Grubs 0 vs 0" rows and the PGR
card's View Profile asked for the SR profile. And an Arena game with a
CHERRY game mode but no queue id got a VICTORY / DEFEAT pill, while every
other Arena read (and dashboard/builders_last_match.py _is_arena_game)
treats CHERRY as Arena.

Value shapes. The ARAM / Arena fixtures are web/data/ui_mock/last_match_*.json
(the 10-player ARAM and 12-player CHERRY enriched shapes). The blank game mode
and missing map id are real stored shapes: data/rewind_history.db holds a
queue 830 row with game_mode '' and map_id 0, and the queue 2400 KIWI row has
map_id NULL. The queue ids are the families in core/queue_modes.py.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_MOCK = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"

_PIT_LABELS = {"Dragons", "Barons", "Heralds", "Void Grubs"}

_RUBRIC = {
    "ok": True, "match_id": "MOCK_9001", "role": "ARAM",
    "total_score": 64.0, "percentile_grade": "B",
    "components": {"kda": 2.1, "cs_per_min": 0.4, "obj_participation": 0.5,
                   "vision": 0.0, "dpm": 1.6},
    "weights_used": {"kda": 1.5, "cs_per_min": 1.2, "obj_participation": 0.8,
                     "vision_score": 0.5, "damage_per_min": 1.0},
}


def _fixture(mode, match_mode=..., **enriched):
    body = json.loads((_MOCK / f"last_match_{mode}.json").read_text(encoding="utf-8"))
    body["match"]["enriched"].update(enriched)
    if match_mode is not ...:
        body["match"]["mode"] = match_mode
    return body


def _render(mock_server, pw_browser, mode, body):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(
        f"**/data/ui_mock/last_match_{mode}.json",
        lambda route: route.fulfill(status=200, content_type="application/json",
                                    body=json.dumps(body)),
    )
    page.route(
        "**/api/post-game-rubric*",
        lambda route: route.fulfill(status=200, content_type="application/json",
                                    body=json.dumps(_RUBRIC)),
    )
    champ = body["match"]["champion"]
    try:
        page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(c) => document.getElementById('lm-champion-name').textContent === c",
            arg=champ, timeout=10_000,
        )
        page.wait_for_function(
            "document.querySelector('#pgr-snapshot-card .ps-viewprofile') !== null",
            timeout=10_000,
        )
        page.wait_for_timeout(200)
        out = page.evaluate(
            """() => ({
              labels: [...document.querySelectorAll('#lm-chart-list .lm-chart-label')]
                .map((el) => el.textContent.trim()),
              result: (() => {
                const el = document.getElementById('lm-result-badge');
                return el && !el.hidden ? el.textContent.trim() : null;
              })(),
              profileMode: document.querySelector('#pgr-snapshot-card .ps-viewprofile')
                .dataset.mode,
            })"""
        )
    finally:
        page.close()
        ctx.close()
    out["errors"] = errors
    return out


_ARAM_QUEUES = [720, 920, 2401, 2403, 2405, 2410, 2450]


@pytest.mark.parametrize("queue_id", _ARAM_QUEUES)
def test_an_aram_family_game_with_no_game_mode_draws_no_rift_pit_rows(
        mock_server, pw_browser, queue_id):
    out = _render(mock_server, pw_browser, "aram",
                  _fixture("aram", queue_id=queue_id, game_mode="", map_id=None))
    assert out["errors"] == []
    assert "Kills" in out["labels"], out["labels"]
    assert not (_PIT_LABELS & set(out["labels"])), out["labels"]


@pytest.mark.parametrize("queue_id", _ARAM_QUEUES)
def test_an_aram_family_game_with_no_game_mode_asks_for_the_aram_profile(
        mock_server, pw_browser, queue_id):
    # No store-row mode either (a junk mode reads as "", S144-U-457), so the
    # queue id is the only family evidence left.
    out = _render(mock_server, pw_browser, "aram",
                  _fixture("aram", match_mode=None, queue_id=queue_id,
                           game_mode="", map_id=None))
    assert out["errors"] == []
    assert out["profileMode"] == "aram"


def test_the_rift_control_still_draws_its_pit_rows_and_sr_profile(mock_server, pw_browser):
    # Negative control: a Rift queue with no map id keeps the Rift rows, so the
    # assertions above are not passing on an empty chart.
    out = _render(mock_server, pw_browser, "aram",
                  _fixture("aram", queue_id=420, game_mode="CLASSIC", map_id=None))
    assert out["errors"] == []
    assert {"Dragons", "Barons"} <= set(out["labels"]), out["labels"]
    assert out["profileMode"] == "sr"


def test_the_shipped_aram_fixture_reads_aram(mock_server, pw_browser):
    out = _render(mock_server, pw_browser, "aram", _fixture("aram"))
    assert out["errors"] == []
    assert not (_PIT_LABELS & set(out["labels"])), out["labels"]
    assert out["profileMode"] == "aram"


@pytest.mark.parametrize("queue_id", [None, 0, "1750"])
def test_an_arena_game_reads_arena_without_a_numeric_queue(mock_server, pw_browser, queue_id):
    game_mode = "CHERRY" if queue_id != "1750" else ""
    out = _render(mock_server, pw_browser, "arena",
                  _fixture("arena", match_mode=None, queue_id=queue_id,
                           game_mode=game_mode))
    assert out["errors"] == []
    assert out["result"] == "ARENA"
    assert out["profileMode"] == "arena"


def test_the_two_reviews_read_one_family_function():
    # Source pin: no hand-rolled queue-id family check is left in either
    # review, and both import the shared read.
    root = Path(__file__).resolve().parents[2] / "web" / "js" / "panels"
    for name in ("last_match.js", "historical_pgr.js"):
        src = (root / name).read_text(encoding="utf-8")
        assert "from '../lib/match_family.js'" in src, name
        for literal in ("queueId === 450", "queueId === 2400", "queueId === 1700",
                        "queueId === 1710", "queueId === 1750"):
            assert literal not in src, f"{name}: {literal}"
