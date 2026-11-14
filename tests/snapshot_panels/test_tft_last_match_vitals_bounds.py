"""
tests/snapshot_panels/test_tft_last_match_vitals_bounds.py
S144-U-449 (s144 uiux): the TFT Post Game Review paints Final HP, Level and
Gold left, and each lobby row's level, only when the value is a whole number
inside the bounds the game itself has; anything else is the row's "-" spoken
"not recorded" (S144-U-382), and a lobby row with no honest level leaves its
" - L<n>" clause out instead of painting a false one.

WHY. web/js/panels/last_match.js _renderTftLastMatch passed hp_final, level
and gold_left through _tftNum, which only maps null / undefined / "" to "-"
and paints every other value with String(): true read "true", an object
"[object Object]", -3 gold "-3", 150 HP "150", level 0 or 11 a level the
game has no such thing as, and 8.5 a fractional level. The lobby row painted
" - L" + p.level for any value that was not null / undefined, so true read
"L true" and an object "L[object Object]". S144-U-448 closed the same class
for the Last round fact.

Bounds (the game's own, as RC already applies them): HP 0..100
(tft/tft_placement.py keeps local_hp only when 0 <= hp <= 100), level 1..10
(tft/tft_state_reader.py and tft/tft_coach_engine.py _known_vital accept
1..10), gold 0..999 (gold is never negative; 999 is a generous ceiling no
real game reaches). A value must be a JSON number holding a whole number:
a numeric string, a bool, an object or a fraction is not recorded. The real
stored game (the merged fixture) keeps HP 0, level 9, gold 2 and every
lobby level.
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
  const vis = (el) => {
    const c = el.cloneNode(true);
    c.querySelectorAll('.lm-tft-sr').forEach((n) => n.remove());
    return c.textContent.trim();
  };
  const facts = [...host.querySelectorAll('.lm-tft-facts .lm-tft-fact')].map((f) => {
    const val = f.querySelector('.lm-tft-fact-value');
    const sr = val.querySelector('.lm-tft-sr');
    return {
      label: vis(f.querySelector('.lm-tft-fact-label')),
      value: vis(val),
      empty: val.dataset.empty || '',
      sr: sr ? sr.textContent : null,
    };
  });
  const lobby = [...host.querySelectorAll('.lm-tft-lobby > li')].map((li) => li.textContent);
  return {facts, lobby};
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
            "!!document.querySelector('#lm-tft .lm-tft-facts .lm-tft-fact')",
            timeout=10_000,
        )
        out = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return out


def _with(field, value, mode="tft"):
    src = _STOCK if mode == "tft" else _MERGED
    body = json.loads(src.read_text(encoding="utf-8"))
    body["match"][field] = value
    return body


_LABELS = ["Final HP", "Level", "Gold left", "Last round", "Duration"]
_INDEX = {"hp_final": 0, "level": 1, "gold_left": 2}


def _fact(out, field):
    assert [f["label"] for f in out["facts"]] == _LABELS, out["facts"]
    return out["facts"][_INDEX[field]]


def test_the_stored_game_keeps_its_real_vitals(mock_server, pw_browser):
    """The merged fixture (the real game RC stored) is untouched by the bounds."""
    body = json.loads(_MERGED.read_text(encoding="utf-8"))
    m = body["match"]
    assert (m["hp_final"], m["level"], m["gold_left"]) == (0, 9, 2)
    out = _render(mock_server, pw_browser, body, "tft_merged")
    assert [f["value"] for f in out["facts"][:3]] == ["0", "9", "2"], out["facts"]
    assert all(f["empty"] == "" for f in out["facts"][:3]), out["facts"]
    for p, text in zip(m["lobby"], out["lobby"]):
        assert f" - L{p['level']} - " in text, (p, text)


_HONEST = [("hp_final", 0), ("hp_final", 73), ("hp_final", 100),
           ("level", 1), ("level", 10),
           ("gold_left", 0), ("gold_left", 51), ("gold_left", 999)]


@pytest.mark.parametrize(("field", "value"), _HONEST)
def test_an_in_bounds_whole_number_is_painted(mock_server, pw_browser, field, value):
    fact = _fact(_render(mock_server, pw_browser, _with(field, value), "tft"), field)
    assert fact["value"] == str(value), (field, value, fact)
    assert fact["empty"] == "" and fact["sr"] is None, (field, value, fact)


_JUNK = [
    ("hp_final", -1), ("hp_final", 101), ("hp_final", 150), ("hp_final", 50.5),
    ("hp_final", "73"), ("hp_final", True), ("hp_final", {"hp": 73}),
    ("level", 0), ("level", 11), ("level", 8.5), ("level", "9"),
    ("level", True), ("level", [9]),
    ("gold_left", -3), ("gold_left", 1000), ("gold_left", 2.5),
    ("gold_left", "12"), ("gold_left", False), ("gold_left", {"g": 12}),
]


@pytest.mark.parametrize(("field", "value"), _JUNK)
def test_a_value_out_of_bounds_or_not_a_whole_number_reads_not_recorded(
        mock_server, pw_browser, field, value):
    fact = _fact(_render(mock_server, pw_browser, _with(field, value), "tft"), field)
    assert fact["value"] == "-", (field, value, fact)
    assert fact["empty"] == "1" and fact["sr"] == "not recorded", (field, value, fact)


def _lobby_with_level(level):
    body = json.loads(_MERGED.read_text(encoding="utf-8"))
    body["match"]["lobby"][0]["level"] = level
    return body


def test_an_honest_lobby_level_is_painted(mock_server, pw_browser):
    out = _render(mock_server, pw_browser, _lobby_with_level(6), "tft_merged")
    assert " - L6 - " in out["lobby"][0], out["lobby"][0]


@pytest.mark.parametrize("junk", [0, 11, 7.5, "9", True, {"l": 9}, -2])
def test_a_lobby_level_that_is_no_level_is_left_out(mock_server, pw_browser, junk):
    out = _render(mock_server, pw_browser, _lobby_with_level(junk), "tft_merged")
    row = out["lobby"][0]
    assert " - L" not in row, (junk, row)
    assert "true" not in row and "object" not in row, (junk, row)
    # The rest of the row is intact: placement first, the board after.
    assert row.startswith("1st"), (junk, row)
    # The other rows keep their honest levels.
    assert all(" - L" in r for r in out["lobby"][1:]), out["lobby"]
