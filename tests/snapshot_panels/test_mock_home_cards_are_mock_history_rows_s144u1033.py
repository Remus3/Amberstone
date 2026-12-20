"""S144-U-1033: under ?ui_mock=1 every Home card is a match the mock History holds.

tests/snapshot_panels/test_mock_home_cards_are_mock_history_rows_s144u1033.py

The server builds both pages from one match store: a Home card is one of the
store's three newest rows, and History lists those rows first. The two mock
fixtures were written apart, so none of the three cards in home.json was a row
in history.json, and a click on any of them opened History on "that match is
not in History".

Pinned here: the mock Home cards are the three newest mock History rows, the
mock Home "today" block is the tally of the newest History session, and a click
on each card lands on its own row. Values are synthetic.
"""

from __future__ import annotations

import json
from collections import Counter

import pytest

from tests.snapshot_panels.conftest import _WS_STUB, WEB_DIR

_MOCK = WEB_DIR / "data" / "ui_mock"
_SCOPES = ("14d", "season", "prior_season", "all")
# The keys dashboard/builders.py and dashboard/builders_home.py both send.
_SHARED = ("timestamp", "mode", "champion", "grade", "kda", "duration_s", "label", "win")
# dashboard/builders_home.py _QUEUE_SUBTYPE, against the stored gameMode token.
_SUBTYPE = {"ARAM": "Classic", "KIWI": "Mayhem"}


def _fixture(name):
    return json.loads((_MOCK / f"{name}.json").read_text(encoding="utf-8"))


_CARDS = _fixture("home")["recent"]


def _sessions(scope="14d"):
    return _fixture("history")["scopes"][scope]["sessions"]


def test_the_home_cards_are_the_newest_history_rows():
    assert len(_CARDS) == 3
    for scope in ("14d", "season", "all"):
        rows = [m for s in _sessions(scope) for m in s["matches"]][:3]
        assert [{k: r[k] for k in _SHARED} for r in rows] == [{k: c[k] for k in _SHARED} for c in _CARDS], scope
        assert [_SUBTYPE.get(r["game_mode"]) for r in rows] == [c["mode_subtype"] for c in _CARDS], scope


def test_the_home_today_block_is_the_newest_history_session():
    today = _fixture("home")["today"]
    newest = _sessions()[0]
    assert {m["timestamp"][:10] for m in newest["matches"]} == {newest["date"]}, "premise: a one-day session"
    for key in ("games", "total_kda", "grades", "modes"):
        assert today[key] == newest[key], key
    assert today["modes"] == dict(Counter(m["mode"] for m in newest["matches"]))


@pytest.mark.parametrize("card", _CARDS, ids=[c["champion"] for c in _CARDS])
def test_a_click_on_a_mock_home_card_lands_on_its_row(card, pw_browser, mock_server):
    mock_server._store["data"] = {}
    stamp = card["timestamp"]
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    try:
        ctx.set_default_timeout(10_000)
        page = ctx.new_page()
        page.add_init_script(_WS_STUB)
        errors: list[str] = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto(f"{mock_server.url}/?ui_mock=1#home", wait_until="domcontentloaded")
        page.locator(f"#home-recent-list [role='button'][data-match-ts='{stamp}']").click()
        # Either the rows or the line that says the match is missing.
        page.wait_for_function(
            "document.body.dataset.view === 'history'"
            " && (document.activeElement.dataset.matchTs"
            " || document.getElementById('history-match-list').textContent.includes('not in History'))"
        )
        got = page.evaluate(
            """() => {
              const row = document.activeElement.dataset;
              const tab = document.querySelector('#history-scope-tabs .view-tab.active');
              return {
                row: [row.matchTs, row.champion, row.mode, row.grade, row.result],
                list: document.getElementById('history-match-list').textContent,
                scope: tab.dataset.scope,
              };
            }"""
        )
    finally:
        ctx.close()
    want = [stamp, card["champion"], card["mode"], card["grade"], "win" if card["win"] else "loss"]
    assert got["row"] == want, got
    assert card["kda"] in got["list"], got
    assert got["scope"] == "14d", got
    assert not errors, errors[:3]
