"""Pin the ?ui_mock=1 Lobby MY TOP 8 card to the lobby fixture's top8.

S144-U-800 (s144 uiux; the read half of S144-U-798 (b)). The data half
(test_lobby_top8_ui_mock_fixture_s144u798b.py) put lobby.json "top8" in the
served /api/top8 row shape, but the page did not read it (web/js/main.js):
  - _top8Load read only state.latest.lcu.top8 and then the /api/top8 store,
    so on the mock page MY TOP 8 painted eight empty slots against a static
    server, or the operator's REAL list on the live dashboard, beside a mock
    party;
  - _renderTop8 took its in-party keys from the envelope, so a fixture party
    member never read in-party on MY TOP 8.

Ruling: lcu.top8 (envelope) > lobby.json "top8" > the /api/top8 store; a
lobby.json without a "top8" key keeps the live path.

Contract pinned here:
  - on ?ui_mock=1#lobby with an empty envelope MY TOP 8 paints the fixture
    rows in order (name, games, role, rank, tag, online dot), the rest as
    placeholders, the lobby members' rows tinted in-party, and the PARTY
    rows of those members tinted is-top8-mate;
  - the mock page never asks /api/top8 (no GET, no POST) and never writes
    localStorage rc-top8-list, even when a row is reordered;
  - Invite on a mock row sends no LCU command and says so in an alert;
  - an envelope lcu.top8 list still wins on the mock page.
"""
from __future__ import annotations

import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

VIEWPORT = {"width": 1920, "height": 920}
_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = _ROOT / "web" / "data" / "ui_mock" / "lobby.json"
_ROLE_SHORT = {"JUNGLE": "JNG", "UTILITY": "SUP", "MIDDLE": "MID",
               "BOTTOM": "BOT"}

_ROWS = """() => {
  const ul = document.getElementById('lv-top8-list');
  if (!ul) return null;
  return [...ul.querySelectorAll('li')].map((li) => {
    const pick = (sel) => {
      const el = li.querySelector(sel);
      return el ? el.textContent.trim() : null;
    };
    const dot = li.querySelector('.lv-top8-dot');
    return {
      cls: li.className,
      name: pick('.lv-top8-name'),
      games: pick('.lv-top8-games'),
      role: pick('.lv-top8-role'),
      rank: pick('.lv-top8-rank'),
      tag: pick('.lv-top8-tag-text'),
      dot: dot ? dot.getAttribute('aria-label') : null,
    };
  });
}"""


def _fixture() -> dict:
    return json.loads(_FIXTURE.read_text(encoding="utf-8"))


def _expected_row(e: dict) -> dict:
    rank = e.get("rank")
    if rank and rank.get("tier"):
        rank_txt = f"{rank['tier']} {rank['division']} {rank['lp']} LP"
    else:
        rank_txt = f"LVL {e.get('summoner_level', '-')} : Unranked"
    return {
        "name": e["riot_id"].split("#")[0],
        "games": f"{e['games_with_me']} G",
        "role": _ROLE_SHORT.get(e["preferred_role"], e["preferred_role"]),
        "rank": rank_txt,
        "tag": e["user_tag"] or "+ tag",
        "dot": "Online" if e["is_online"] else "Offline",
    }


def _open(pw_browser, mock_server, state):
    mock_server._store["data"] = state
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport=VIEWPORT)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    asked: list[tuple[str, str]] = []
    page.on("request", lambda r: asked.append((r.method, r.url)))
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/?ui_mock=1#lobby",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function("document.body.dataset.view === 'lobby'",
                           timeout=10_000)
    return ctx, page, asked, errors


def _wait_names(page, names):
    page.wait_for_function(
        "(want) => { const ul = document.getElementById('lv-top8-list');"
        " if (!ul) return false;"
        " const got = [...ul.querySelectorAll('.lv-top8-name')]"
        ".map((e) => e.textContent.trim());"
        " return JSON.stringify(got) === JSON.stringify(want); }",
        arg=names, timeout=10_000)


def _top8_asks(asked):
    return [(m, u) for m, u in asked if "/api/top8" in u]


def test_ui_mock_top8_paints_the_fixture_rows(pw_browser, mock_server):
    """Empty envelope: MY TOP 8 paints lobby.json top8, nothing else."""
    fx = _fixture()
    rows = fx["top8"]
    members = {m["riot_id"] for m in fx["lobby"]["members"]}
    ctx, page, asked, errors = _open(pw_browser, mock_server, {})
    try:
        _wait_names(page, [e["riot_id"].split("#")[0] for e in rows])
        page.wait_for_timeout(1500)   # let a state poll land first
        got = page.evaluate(_ROWS)
        assert len(got) == 8, got
        for e, row in zip(rows, got):
            want = _expected_row(e)
            assert {k: row[k] for k in want} == want, (e, row)
            in_party = e["riot_id"] in members
            assert ("is-in-party" in row["cls"]) == in_party, (e, row)
            if not in_party:
                assert ("is-offline" in row["cls"]) == (not e["is_online"])
        for row in got[len(rows):]:
            assert "is-placeholder" in row["cls"], row
        # the PARTY panel marks the same members as Top 8 mates
        mates = page.evaluate(
            "() => [...document.querySelectorAll('.is-top8-mate')]"
            ".length")
        both = [e for e in rows if e["riot_id"] in members]
        assert both and mates >= len(both), (mates, both)
        assert _top8_asks(asked) == [], _top8_asks(asked)
        assert errors == []
    finally:
        ctx.close()


def test_ui_mock_top8_edits_stay_on_the_page(pw_browser, mock_server):
    """A reorder and an Invite on the mock list reach no server."""
    fx = _fixture()
    names = [e["riot_id"].split("#")[0] for e in fx["top8"]]
    ctx, page, asked, errors = _open(pw_browser, mock_server, {})
    try:
        dialogs: list[str] = []
        page.on("dialog", lambda d: (dialogs.append(d.message), d.accept()))
        _wait_names(page, names)
        page.click("#lv-top8-list .lv-top8-reorder-btn[data-action='down']"
                   "[data-idx='0']")
        _wait_names(page, [names[1], names[0]] + names[2:])
        page.click("#lv-top8-list .lv-member-action[data-action='invite']"
                   "[data-idx='0']")
        page.wait_for_timeout(800)
        assert _top8_asks(asked) == [], _top8_asks(asked)
        lcu_asks = [(m, u) for m, u in asked if "/api/lcu-cmd" in u]
        assert lcu_asks == [], lcu_asks
        stored = page.evaluate("() => localStorage.getItem('rc-top8-list')")
        assert stored is None, stored
        # the Invite says it sent nothing, naming the moved row's player
        assert len(dialogs) == 1, dialogs
        assert "not sent" in dialogs[0] and names[1] in dialogs[0], dialogs
        assert errors == []
    finally:
        ctx.close()


def test_envelope_top8_still_wins_on_the_mock_page(pw_browser, mock_server):
    """An envelope lcu.top8 list keeps precedence over the fixture."""
    env_rows = [{"riot_id": "SamplePlayer Sock#NA1",
                 "summoner_name": "SamplePlayer Sock", "is_online": True,
                 "games_with_me": 3, "preferred_role": "TOP",
                 "rank": {"tier": "IRON", "division": "IV", "lp": 1},
                 "user_tag": ""}]
    ctx, page, _asked, errors = _open(
        pw_browser, mock_server, {"lcu": {"phase": "Lobby", "top8": env_rows}})
    try:
        _wait_names(page, ["SamplePlayer Sock"])
        assert errors == []
    finally:
        ctx.close()
