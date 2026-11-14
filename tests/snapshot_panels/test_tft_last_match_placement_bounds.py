"""
tests/snapshot_panels/test_tft_last_match_placement_bounds.py
S144-U-450 (s144 uiux): the TFT Post Game Review hero names the player's
placement, and each lobby row its player's placement, only when the value is
a whole number a TFT lobby can hold (1..8); anything else reads "Placement
unknown" in the hero (never tinted a top-four finish) and "?" in the lobby
row. "of <n>" is added only when the lobby size is itself honest: a whole
number 2..8 no smaller than the placement.

WHY. web/js/panels/last_match.js _renderTftLastMatch read the hero
placement as Number(m.placement) || 0 and the lobby size as
Number(m.lobby_size) || 8, so "abc" read "Placement unknown" by luck but
true painted "1st of 8" tinted as a top-four finish, "3" (a string) painted
"3rd", 2.5 "2.5th", 9 / 12 "9th of 8" / "12th of 8", a lobby size of "abc"
or 0 a guessed "of 8", and a lobby size smaller than the placement (the
store counts lobby_size as the players it could parse) "8th of 7". The
lobby row painted any truthy placement through _ordinal, so true read
"1st", "abc" "0th", 9 "9th" and 2.5 "2.5th". S144-U-449 closed the same
class for the vitals.

Bounds (the game's own, as RC already applies them): tft/tft_placement.py
_placement keeps a placement only when 1 <= p <= _MAX_LOBBY (8). A value
must be a JSON number holding a whole number: a numeric string, a bool, an
object or a fraction is not a placement. The real stored game (the merged
fixture) keeps "3rd of 8", its top-four tint and every lobby ordinal.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_MOCK = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"
_STOCK = _MOCK / "last_match_tft.json"
_MERGED = _MOCK / "last_match_tft_merged.json"

_READ = """() => {
  const host = document.getElementById('lm-tft');
  const hero = host.querySelector('.lm-tft-hero');
  return {
    place: host.querySelector('.lm-tft-place').textContent,
    top: hero.dataset.top,
    lobby: [...host.querySelectorAll('.lm-tft-lobby > li')].map((li) => li.textContent),
  };
}"""


def _render(mock_server, pw_browser, body, mode):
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
    try:
        page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "!!document.querySelector('#lm-tft .lm-tft-hero .lm-tft-place')",
            timeout=10_000,
        )
        out = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return out


def _with(**fields):
    body = json.loads(_STOCK.read_text(encoding="utf-8"))
    body["match"].update(fields)
    return body


def test_the_stored_game_keeps_its_real_placement(mock_server, pw_browser):
    """The merged fixture (the real game RC stored) is untouched by the bounds."""
    body = json.loads(_MERGED.read_text(encoding="utf-8"))
    m = body["match"]
    assert (m["placement"], m["lobby_size"]) == (3, 8)
    out = _render(mock_server, pw_browser, body, "tft_merged")
    assert out["place"] == "3rd of 8", out
    assert out["top"] == "1", out
    ords = ["1st", "2nd", "3rd", "4th", "5th", "6th", "7th", "8th"]
    assert [p["placement"] for p in m["lobby"]] == list(range(1, 9))
    for want, text in zip(ords, out["lobby"]):
        assert text.startswith(want), (want, text)


_HONEST = [
    (1, 8, "1st of 8", "1"), (4, 8, "4th of 8", "1"), (5, 8, "5th of 8", "0"),
    (8, 8, "8th of 8", "0"), (2, 2, "2nd of 2", "0"), (3, 6, "3rd of 6", "1"),
]


@pytest.mark.parametrize(("place", "lobby", "text", "top"), _HONEST)
def test_an_honest_placement_and_lobby_are_painted(
        mock_server, pw_browser, place, lobby, text, top):
    out = _render(mock_server, pw_browser,
                  _with(placement=place, lobby_size=lobby), "tft")
    assert (out["place"], out["top"]) == (text, top), (place, lobby, out)


_JUNK_PLACE = [0, 9, 12, -1, 2.5, "3", "abc", True, False, {"p": 3}, [3], None]


@pytest.mark.parametrize("junk", _JUNK_PLACE)
def test_a_placement_that_is_no_placement_reads_unknown_and_untinted(
        mock_server, pw_browser, junk):
    out = _render(mock_server, pw_browser, _with(placement=junk, lobby_size=8), "tft")
    assert out["place"] == "Placement unknown", (junk, out)
    assert out["top"] == "0", (junk, out)


_JUNK_LOBBY = [0, 1, 9, -8, 7.5, "8", "abc", True, {"n": 8}, None]


@pytest.mark.parametrize("junk", _JUNK_LOBBY)
def test_a_lobby_size_that_is_no_lobby_drops_the_of_clause(
        mock_server, pw_browser, junk):
    out = _render(mock_server, pw_browser, _with(placement=3, lobby_size=junk), "tft")
    assert out["place"] == "3rd", (junk, out)
    # A top-four finish is still a top-four finish (the 8-player rule).
    assert out["top"] == "1", (junk, out)


def test_a_lobby_size_below_the_placement_drops_the_of_clause(mock_server, pw_browser):
    out = _render(mock_server, pw_browser, _with(placement=8, lobby_size=7), "tft")
    assert out["place"] == "8th", out
    assert out["top"] == "0", out


def _lobby_with_placement(value):
    body = json.loads(_MERGED.read_text(encoding="utf-8"))
    body["match"]["lobby"][0]["placement"] = value
    return body


@pytest.mark.parametrize("junk", [0, 9, -1, 2.5, "1", "abc", True, {"p": 1}, None])
def test_a_lobby_placement_that_is_no_placement_reads_a_question_mark(
        mock_server, pw_browser, junk):
    out = _render(mock_server, pw_browser, _lobby_with_placement(junk), "tft_merged")
    row = out["lobby"][0]
    assert row.startswith("? - L"), (junk, row)
    for bad in ("true", "object", "0th", "9th", "2.5", "-1"):
        assert bad not in row, (junk, bad, row)
    # The other rows keep their honest ordinals.
    assert out["lobby"][1].startswith("2nd"), out["lobby"]


def test_an_honest_lobby_placement_is_painted(mock_server, pw_browser):
    out = _render(mock_server, pw_browser, _lobby_with_placement(8), "tft_merged")
    assert out["lobby"][0].startswith("8th - L"), out["lobby"][0]
