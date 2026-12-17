"""Pin the ui_mock Lobby PARTY MAINS half to the lobby fixture.

tests/snapshot_panels/test_lobby_party_mains_ui_mock_fixture_s144u798.py
S144-U-798 (a) + (c) (s144 uiux). S144-U-797 made the ?ui_mock=1 Lobby
YOUR MAINS card paint lobby.json, but the rest of the Mains card still read
only state.latest.lcu (web/js/main.js):
  - _mainsTabState took the party size from the live envelope, so on the
    mock page (a party of 3 in lobby.json) the default tab was YOUR MAINS,
    where the live dashboard, for the same lobby, opens PARTY MAINS (the
    "party > 1 -> PARTY" rule the function itself states);
  - _renderPartyMains read lcu.party_mains and lcu.lobby from the envelope,
    so PARTY MAINS painted four dashed placeholders beside a party panel
    showing two members;
  - _selfShortName / _partyOtherShortName read the envelope's members, so
    the YOUR MAINS Copy text named "-" for the mock self.
  - (c) _renderPartyMains rebuilt the list by innerHTML on every state poll,
    so a focused PARTY MAINS Copy button lost keyboard focus to <body>
    within one poll, and the click-to-select highlight was wiped by the next
    poll (the innerHTML-repaint trap S144-U-797 fixed on YOUR MAINS).

Contract pinned here:
  - lobby.json carries "party_mains" in the served card shape
    (dashboard/_party_mains.py _member_top_main: name, player,
    mastery_level, mastery_points), one card per non-self member in lobby
    order, the player label being that member's summoner_name; no puuid;
  - on ?ui_mock=1#lobby with an empty envelope the default tab is PARTY
    MAINS, its first rows are the fixture cards (player, champion, mastery)
    and the remaining slots are placeholders;
  - the mock page never asks /api/mains;
  - the YOUR MAINS and PARTY MAINS Copy texts name the fixture's players;
  - a focused PARTY MAINS Copy button keeps focus across state polls, and a
    selected PARTY MAINS card keeps its highlight.
"""
from __future__ import annotations

import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

VIEWPORT = {"width": 1920, "height": 920}
_FIXTURE = (Path(__file__).resolve().parents[2]
            / "web" / "data" / "ui_mock" / "lobby.json")
_CARD_KEYS = {"name", "player", "mastery_level", "mastery_points"}

# Record every clipboard write instead of touching the real clipboard.
_CLIP_STUB = """
(() => {
  window.__clip = [];
  try {
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: { writeText: (t) => { window.__clip.push(String(t));
                                   return Promise.resolve(); } },
    });
  } catch (_) {}
})();
"""

_ROWS = """() => {
  const list = document.getElementById('lv-mainchamps-list');
  if (!list) return null;
  return [...list.querySelectorAll('li')].map((li) => {
    const pick = (sel) => {
      const el = li.querySelector(sel);
      return el ? el.textContent.trim() : null;
    };
    return {
      cls: li.className,
      idx: li.dataset.memberIdx || null,
      player: pick('.lv-mc-summoner-name'),
      champ: pick('.lv-mc-party-champ'),
      level: pick('.lv-mc-mastery-level'),
      points: pick('.lv-mc-mastery-points'),
    };
  });
}"""


def solo_mock_lobby() -> dict:
    """lobby.json cut to a solo lobby: the self member only, party_size 1,
    no party_mains. For pins that measure the solo states (YOUR MAINS by
    default, four PARTY MAINS placeholders) on the ?ui_mock=1 page.

    S144-U-800: no top8 either, so MY TOP 8 keeps the live path and a pin
    seeds it through a routed /api/top8 (lcu.top8 > lobby.json top8 > the
    /api/top8 store; a lobby.json without "top8" keeps the live path)."""
    fx = _fixture()
    lobby = dict(fx["lobby"])
    lobby["members"] = [m for m in lobby["members"] if m.get("is_self")]
    lobby["party_size"] = 1
    fx["lobby"] = lobby
    fx.pop("party_mains", None)
    fx.pop("top8", None)
    return fx


def route_solo_mock_lobby(page) -> None:
    """Serve solo_mock_lobby() for the page's /data/ui_mock/lobby.json."""
    body = json.dumps(solo_mock_lobby())
    page.route("**/data/ui_mock/lobby.json*", lambda route: route.fulfill(
        status=200, content_type="application/json", body=body))


def route_mock_lobby_without_top8(target) -> None:
    """Serve lobby.json with its "top8" key dropped (party unchanged), on a
    page or a browser context. S144-U-800: the ?ui_mock=1 page paints
    lobby.json top8 when the key is there; a pin that seeds MY TOP 8
    through a routed /api/top8 store routes this first."""
    fx = _fixture()
    fx.pop("top8", None)
    body = json.dumps(fx)
    target.route("**/data/ui_mock/lobby.json*", lambda route: route.fulfill(
        status=200, content_type="application/json", body=body))


def _is_state_poll(url: str) -> bool:
    return url.split("?", maxsplit=1)[0].endswith("/api/state")


def _fixture() -> dict:
    return json.loads(_FIXTURE.read_text(encoding="utf-8"))


def _others(fx: dict) -> list:
    return [m for m in fx["lobby"]["members"] if not m.get("is_self")]


def _points(n: int) -> str:
    # web/js/main.js _fmtMasteryPoints, for the values the fixture uses
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}".rstrip("0").rstrip(".") + " M points"
    if n >= 1000:
        return f"{round(n / 1000)} K points"
    return f"{n} points"


def _open(pw_browser, mock_server, state, clock=False):
    mock_server._store["data"] = state
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport=VIEWPORT)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_CLIP_STUB)
    asked: list[str] = []
    page.on("request", lambda r: asked.append(r.url))
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if clock:
        page.clock.install()
    page.goto(mock_server.url + "/?ui_mock=1#lobby",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function("document.body.dataset.view === 'lobby'",
                           timeout=10_000)
    return ctx, page, asked, errors


def _wait_party_rows(page, players):
    page.wait_for_function(
        "(want) => { const l = document.getElementById('lv-mainchamps-list');"
        " if (!l || l.dataset.tab !== 'party') return false;"
        " const got = [...l.querySelectorAll('.lv-mc-row[data-member-idx]"
        " .lv-mc-summoner-name')].map((e) => e.textContent.trim());"
        " return JSON.stringify(got) === JSON.stringify(want); }",
        arg=players, timeout=10_000)


def test_fixture_carries_served_party_mains_cards():
    """lobby.json speaks the served party_mains card shape."""
    fx = _fixture()
    cards = fx.get("party_mains")
    others = _others(fx)
    assert fx["lobby"]["party_size"] == len(fx["lobby"]["members"]) > 1
    assert isinstance(cards, list) and len(cards) == len(others), cards
    for card, member in zip(cards, others):
        assert set(card) == _CARD_KEYS, card
        assert isinstance(card["name"], str) and card["name"].strip()
        # _player_label: the member's summoner_name first
        assert card["player"] == member["summoner_name"], (card, member)
        lvl, pts = card["mastery_level"], card["mastery_points"]
        assert isinstance(lvl, int) and 1 <= lvl <= 10_000
        assert isinstance(pts, int) and 0 < pts <= 1_000_000_000
    assert "puuid" not in json.dumps(cards)


def test_ui_mock_default_tab_is_party_with_fixture_cards(pw_browser,
                                                         mock_server):
    """Empty envelope: PARTY MAINS opens and paints the fixture cards."""
    fx = _fixture()
    cards = fx["party_mains"]
    players = [c["player"] for c in cards]
    ctx, page, asked, errors = _open(pw_browser, mock_server, {})
    try:
        _wait_party_rows(page, players)
        page.wait_for_timeout(1500)   # let a state poll land first
        tabs = page.evaluate(
            "() => ['lv-mc-tab-you', 'lv-mc-tab-party'].map((id) =>"
            " document.getElementById(id).getAttribute('aria-selected'))")
        assert tabs == ["false", "true"], tabs
        got = page.evaluate(_ROWS)
        assert len(got) == 4, got
        for i, card in enumerate(cards):
            row = got[i]
            assert row["cls"] == "lv-mc-row", row
            assert row["idx"] == str(i), row
            assert row["player"] == card["player"], row
            assert row["champ"] == card["name"], row
            assert row["level"] == f"Mastery {card['mastery_level']}", row
            assert row["points"] == _points(card["mastery_points"]), row
        for row in got[len(cards):]:
            assert "is-placeholder" in row["cls"], row
        mains_asks = [u for u in asked if "/api/mains" in u]
        assert mains_asks == [], mains_asks
        assert errors == []
    finally:
        ctx.close()


def test_ui_mock_copy_texts_name_fixture_players(pw_browser, mock_server):
    """Both Copy buttons write the fixture's own player names."""
    fx = _fixture()
    card = fx["party_mains"][0]
    self_name = next(m for m in fx["lobby"]["members"]
                     if m.get("is_self"))["summoner_name"]
    top = fx["main_champs"][0]
    ctx, page, _asked, errors = _open(pw_browser, mock_server, {})
    try:
        _wait_party_rows(page, [c["player"] for c in fx["party_mains"]])
        page.click("#lv-mainchamps-list .lv-mc-row[data-member-idx='0']"
                   " .lv-mc-copy")
        page.click("#lv-mc-tab-you")
        page.wait_for_function(
            "() => { const l = document.getElementById('lv-mainchamps-list');"
            " return l && l.dataset.tab === 'you'"
            " && l.querySelector('.lv-mc-row .lv-mc-copy'); }",
            timeout=10_000)
        page.click("#lv-mainchamps-list .lv-mc-row .lv-mc-copy")
        clip = page.evaluate("() => window.__clip")
        assert clip[0] == (
            f"{card['player']} - {card['name']} - Mastery "
            f"{card['mastery_level']} : {_points(card['mastery_points'])}"
        ), clip
        assert clip[1].startswith(
            f"{self_name} - {top['name']} - "
            f"{top['overall']['games']} Games All-Time"), clip
        assert errors == []
    finally:
        ctx.close()


def test_party_copy_focus_and_selection_survive_state_polls(pw_browser,
                                                            mock_server):
    """A state poll leaves an unchanged PARTY MAINS list in place."""
    fx = _fixture()
    # An envelope with an lcu block: only then does a state poll reach
    # handleLcuEnvelope and repaint the lobby (an empty one never does).
    # On the mock page the cards still come from lobby.json.
    ctx, page, asked, errors = _open(pw_browser, mock_server,
                                     {"lcu": {"phase": "Lobby"}}, clock=True)
    try:
        for _ in range(6):
            page.clock.run_for(500)
            page.wait_for_timeout(100)
        _wait_party_rows(page, [c["player"] for c in fx["party_mains"]])
        page.evaluate(
            "() => { const l = document.getElementById('lv-mainchamps-list');"
            " const card = l.querySelector('.lv-mc-row[data-member-idx=\"1\"]');"
            " card.click();"
            " const b = l.querySelector('.lv-mc-row[data-member-idx=\"0\"]"
            " .lv-mc-copy');"
            " window.__mcBtn = b; window.__mcCard = card; b.focus(); }")
        polls_before = sum(_is_state_poll(u) for u in asked)
        # outlast several state polls (2 s cadence) on the page clock
        for _ in range(12):
            page.clock.run_for(1000)
            page.wait_for_timeout(30)
        page.wait_for_timeout(150)
        polls_after = sum(_is_state_poll(u) for u in asked)
        assert polls_after > polls_before, (polls_before, polls_after)
        kept = page.evaluate(
            "() => ({ connected: window.__mcBtn.isConnected,"
            " focused: document.activeElement === window.__mcBtn,"
            " selected: window.__mcCard.isConnected"
            " && window.__mcCard.classList.contains('is-selected') })")
        assert kept == {"connected": True, "focused": True,
                        "selected": True}, kept
        assert errors == []
    finally:
        ctx.close()
