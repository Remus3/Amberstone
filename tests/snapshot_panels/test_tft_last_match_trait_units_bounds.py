"""
tests/snapshot_panels/test_tft_last_match_trait_units_bounds.py
S144-U-453 (s144 uiux): the TFT Post Game Review trait chips name a unit
count only when it is an honest whole number, the chip text and its spoken
label read the same count, and a trait row, lobby row or augment that is
not one is skipped instead of blanking the whole review.

WHY. web/js/panels/last_match.js _renderTftLastMatch painted each trait
chip as "<name> <units>" with _tftNum(t.units), which prints any value it
is handed: true read "Lunar true", an object "Lunar [object Object]", a
numeric string "3" passed as a count, 2.5 "Lunar 2.5", -1 "Lunar -1" and
0 (what tft/tft_placement.py _history_traits writes when num_units is
missing: `_int(...) or 0`) "Lunar 0". The chip's aria-label / title
(_tftTraitLabel) read the same value through Number(), so the visible
text and the spoken label disagreed ("Lunar true" spoken "Lunar, 1 unit,
active"). A trait name that was not text painted "[object Object]". A
trait row that was null threw a TypeError in traits.some(t.active), and a
lobby PLAYER row that was null threw at p.units (the cycle-451 verifier
note), so ONE bad row left the whole TFT review blank. A lobby row whose
is_local was a truthy non-true value ("false") was marked "(you)", and an
augment entry that was not text painted "[object Object]". S144-U-449 /
-450 / -452 closed the same class for the vitals, placements and board.

Bound. A trait's unit count is a JSON whole number 1..15: at least one
unit carries a listed trait (0 is the producer's "missing" filler), and no
board holds more than 15 units (level 10, the bound RC applies to the
level, plus every extra-slot effect). Anything else - 0, a numeric
string, a bool, an object, a fraction, a negative or a larger number - is
no count: the chip reads "<name> -" and the label leaves the count out,
as S144-U-381 already did for an absent one. The stored game (both
ui_mock fixtures) keeps every chip.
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
  return {
    traits: [...host.querySelectorAll('[data-list="traits"] > li')].map((li) => ({
      cls: li.className, text: li.textContent.trim(), act: li.dataset.active,
      label: li.getAttribute('aria-label'), title: li.getAttribute('title'),
    })),
    head: host.querySelectorAll('.lm-tft-section h3')[1].textContent.trim(),
    lobby: [...host.querySelectorAll('.lm-tft-lobby > li')].map((li) => ({
      text: li.textContent, local: li.dataset.local,
    })),
    augs: [...host.querySelectorAll('.lm-tft-traits:not([data-list]) > li')]
      .map((li) => li.textContent),
    board: host.querySelectorAll('.lm-tft-board > li.lm-tft-unit').length,
  };
}"""


def _render(mock_server, pw_browser, body, mode="tft"):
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


def _merged():
    return json.loads(_MERGED.read_text(encoding="utf-8"))


def _with_trait0(**fields):
    body = _merged()
    body["match"]["traits"][0].update(fields)
    return body


@pytest.mark.parametrize(("fixture", "mode"), [(_STOCK, "tft"), (_MERGED, "tft_merged")])
def test_the_stored_traits_keep_every_count(mock_server, pw_browser, fixture, mode):
    body = json.loads(fixture.read_text(encoding="utf-8"))
    traits = body["match"]["traits"]
    out = _render(mock_server, pw_browser, body, mode)
    assert [t["text"] for t in out["traits"]] == \
        [f"{t['name']} {t['units']}" for t in traits], out["traits"]
    assert out["board"] == 9 and len(out["lobby"]) == 8, out


@pytest.mark.parametrize("units", [1, 2, 9, 15])
def test_an_honest_count_is_painted_and_spoken(mock_server, pw_browser, units):
    out = _render(mock_server, pw_browser, _with_trait0(units=units), "tft_merged")
    chip = out["traits"][0]
    word = "unit" if units == 1 else "units"
    assert chip["text"] == f"Lunar {units}", chip
    assert chip["label"] == chip["title"] == f"Lunar, {units} {word}, active", chip


_JUNK_UNITS = [0, 16, 99, -1, 2.5, "3", "abc", "", True, False, {"n": 3}, [3]]


@pytest.mark.parametrize("junk", _JUNK_UNITS)
def test_a_count_that_is_no_count_reads_dash_and_is_not_spoken(mock_server, pw_browser, junk):
    out = _render(mock_server, pw_browser, _with_trait0(units=junk), "tft_merged")
    chip = out["traits"][0]
    assert chip["text"] == "Lunar -", (junk, chip)
    assert chip["label"] == chip["title"] == "Lunar, active", (junk, chip)


def test_a_trait_name_that_is_no_text_falls_back(mock_server, pw_browser):
    out = _render(mock_server, pw_browser, _with_trait0(name={"n": "Lunar"}), "tft_merged")
    chip = out["traits"][0]
    assert chip["text"] == "DA_18_Lunar 3", chip
    assert chip["label"] == "DA_18_Lunar, 3 units, active", chip
    out = _render(mock_server, pw_browser,
                  _with_trait0(name=None, id=7), "tft_merged")
    chip = out["traits"][0]
    assert chip["text"] == "? 3", chip
    assert chip["label"] == "?, 3 units, active", chip


@pytest.mark.parametrize("junk", [None, 7, "Lunar", True, [1, 2]])
def test_a_trait_row_that_is_no_trait_is_skipped_not_fatal(mock_server, pw_browser, junk):
    body = _merged()
    traits = body["match"]["traits"]
    want = [f"{t['name']} {t['units']}" for t in traits]
    labels = [f"{t['name']}, {t['units']} {'unit' if t['units'] == 1 else 'units'}, "
              f"{'active' if t['active'] else 'inactive'}" for t in traits]
    traits.insert(2, junk)
    out = _render(mock_server, pw_browser, body, "tft_merged")
    assert [t["text"] for t in out["traits"]] == want, (junk, out["traits"])
    # Each chip keeps its OWN label (the label loop walks the painted rows).
    assert [t["label"] for t in out["traits"]] == labels, (junk, out["traits"])
    assert out["head"] == "Traits", out["head"]
    assert out["board"] == 9 and len(out["lobby"]) == 8, out


def test_a_trait_list_of_only_junk_says_no_traits_recorded(mock_server, pw_browser):
    body = _merged()
    body["match"]["traits"] = [None, 3, "x"]
    out = _render(mock_server, pw_browser, body, "tft_merged")
    assert [(t["cls"], t["text"]) for t in out["traits"]] == \
        [("lm-tft-note", "no traits recorded")], out["traits"]
    assert out["head"] == "Traits (unit counts)", out["head"]


@pytest.mark.parametrize("junk", [None, 7, "1st", True, [1, 2]])
def test_a_lobby_row_that_is_no_player_is_skipped_not_fatal(mock_server, pw_browser, junk):
    body = _merged()
    lobby = body["match"]["lobby"]
    lobby.insert(4, junk)
    out = _render(mock_server, pw_browser, body, "tft_merged")
    assert len(out["lobby"]) == 8, (junk, out["lobby"])
    assert [r["text"].split(" ")[0] for r in out["lobby"]] == \
        ["1st", "2nd", "3rd", "4th", "5th", "6th", "7th", "8th"], out["lobby"]
    assert out["board"] == 9 and len(out["traits"]) == 13, out


def test_a_lobby_of_only_junk_says_no_lobby_recorded(mock_server, pw_browser):
    body = _merged()
    body["match"]["lobby"] = [None, 3, "x"]
    out = _render(mock_server, pw_browser, body, "tft_merged")
    assert [r["text"] for r in out["lobby"]] == ["no lobby recorded"], out["lobby"]


@pytest.mark.parametrize("junk", ["false", "true", 1, {"me": True}])
def test_only_is_local_true_marks_you(mock_server, pw_browser, junk):
    body = _merged()
    lobby = body["match"]["lobby"]
    lobby[0]["is_local"] = junk
    out = _render(mock_server, pw_browser, body, "tft_merged")
    rows = out["lobby"]
    assert "(you)" not in rows[0]["text"] and rows[0]["local"] == "0", (junk, rows[0])
    assert "(you)" in rows[2]["text"] and rows[2]["local"] == "1", rows[2]


def test_an_augment_that_is_no_text_is_skipped(mock_server, pw_browser):
    body = _merged()
    body["match"]["augments_recorded"] = True
    body["match"]["augments"] = ["Augment A", None, {"a": 1}, 5, "  ", "Augment B"]
    out = _render(mock_server, pw_browser, body, "tft_merged")
    assert out["augs"] == ["Augment A", "Augment B"], out["augs"]
