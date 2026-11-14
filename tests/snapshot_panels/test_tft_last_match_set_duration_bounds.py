"""
tests/snapshot_panels/test_tft_last_match_set_duration_bounds.py
S144-U-454 (s144 uiux): the TFT Post Game Review hero sub-line names a set
only when it is an honest set number, and the Duration fact paints a game
length only when it is an honest whole number of seconds.

WHY. web/js/panels/last_match.js _tftSetLabel returned `Set ${set_number}`
for ANY truthy value, so true read "TFT - Set true", an object "TFT - Set
[object Object]", a list "TFT - Set 1,2", -3 "TFT - Set -3", 2.5 "TFT - Set
2.5" and a numeric string "18" passed as a set. A set_core_name that was not
text painted "[object Object]" (String() of it), and a client token whose
number is no set ("TFTSet0") printed "Set 0". The Duration fact went
through the shared _fmtDuration, which reads Number(s) || 0, so true read
"0:01", a numeric string "2169" passed as a length, Infinity painted
"Infinity:NaN" and 1e9 "16666666:40". S144-U-449 / -450 / -452 / -453
closed the same class for the vitals, placements, board and traits.

Bound. A set number is a JSON whole number 1..999, the bound
tft/tft_set.py parse_set_id (the TFT lane's own set-id reader) applies.
Anything else falls through to the set_core_name client token (read the
same way: "TFTSet<n>" with n in 1..999 reads "Set <n>"); a core name that
is text but not a set token shows as given, trimmed; one that is not text
or is a set token with no honest number is left out, so the sub-line reads
"TFT" alone. A game length is a JSON whole number of seconds 1..10800
(dashboard/builders_last_match.py writes int(game_length_s) and 0 for a
missing one; no TFT game runs three hours). Anything else reads "-" (the
fact row speaks it "not recorded"). Both stored games keep "TFT - Set 18"
and "36:09".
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
  const facts = {};
  host.querySelectorAll('.lm-tft-fact').forEach((f) => {
    const dd = f.querySelector('dd');
    const sr = dd.querySelector('.lm-tft-sr');
    facts[f.querySelector('dt').textContent.trim()] = {
      text: [...dd.childNodes].filter((n) => n !== sr)
        .map((n) => n.textContent).join('').trim(),
      empty: dd.dataset.empty, sr: sr ? sr.textContent : '',
    };
  });
  return {
    sub: host.querySelector('.lm-tft-sub').textContent,
    facts,
    board: host.querySelectorAll('.lm-tft-board > li.lm-tft-unit').length,
  };
}"""


def _render(mock_server, pw_browser, body, mode="tft_merged"):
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
    body = json.loads(_MERGED.read_text(encoding="utf-8"))
    body["match"].update(fields)
    return body


@pytest.mark.parametrize(("fixture", "mode"), [(_STOCK, "tft"), (_MERGED, "tft_merged")])
def test_the_stored_games_keep_set_and_duration(mock_server, pw_browser, fixture, mode):
    body = json.loads(fixture.read_text(encoding="utf-8"))
    out = _render(mock_server, pw_browser, body, mode)
    assert out["sub"] == "TFT - Set 18", out["sub"]
    assert out["facts"]["Duration"] == {"text": "36:09", "empty": "", "sr": ""}, out["facts"]
    assert out["board"] == 9, out


@pytest.mark.parametrize("n", [1, 9, 18, 999])
def test_an_honest_set_number_is_named(mock_server, pw_browser, n):
    out = _render(mock_server, pw_browser, _with(set_number=n, set_core_name=""))
    assert out["sub"] == f"TFT - Set {n}", out["sub"]


_JUNK_SET = [0, -3, 1000, 2.5, "18", "abc", True, {"n": 18}, [1, 2]]


@pytest.mark.parametrize("junk", _JUNK_SET)
def test_a_set_number_that_is_no_set_falls_through_to_the_core_name(
        mock_server, pw_browser, junk):
    out = _render(mock_server, pw_browser,
                  _with(set_number=junk, set_core_name="TFTSet18"))
    assert out["sub"] == "TFT - Set 18", (junk, out["sub"])
    out = _render(mock_server, pw_browser, _with(set_number=junk, set_core_name=""))
    assert out["sub"] == "TFT", (junk, out["sub"])


@pytest.mark.parametrize(("core", "want"), [
    ("TFTSet18", "TFT - Set 18"),
    ("TFTSet17_PAIRS", "TFT - Set 17"),
    ("tftset9", "TFT - Set 9"),
    ("  Remix Rumble  ", "TFT - Remix Rumble"),
    ("TFTSet0", "TFT"),
    ("TFTSet1000", "TFT"),
    ("   ", "TFT"),
    ({"n": "TFTSet18"}, "TFT"),
    (18, "TFT"),
    (True, "TFT"),
    (["TFTSet18"], "TFT"),
])
def test_the_core_name_is_read_only_when_it_is_text(mock_server, pw_browser, core, want):
    out = _render(mock_server, pw_browser, _with(set_number=None, set_core_name=core))
    assert out["sub"] == want, (core, out["sub"])


@pytest.mark.parametrize(("secs", "want"), [(1, "0:01"), (59, "0:59"), (60, "1:00"),
                                            (2169, "36:09"), (10800, "180:00")])
def test_an_honest_duration_is_painted(mock_server, pw_browser, secs, want):
    out = _render(mock_server, pw_browser, _with(duration_s=secs))
    assert out["facts"]["Duration"] == {"text": want, "empty": "", "sr": ""}, (secs, out["facts"])


_JUNK_DUR = [0, -5, 10801, 1e9, 2169.5, "2169", "", True, False, {"s": 2169}, [2169], None]


@pytest.mark.parametrize("junk", _JUNK_DUR)
def test_a_duration_that_is_no_length_reads_dash(mock_server, pw_browser, junk):
    out = _render(mock_server, pw_browser, _with(duration_s=junk))
    assert out["facts"]["Duration"] == {"text": "-", "empty": "1", "sr": "not recorded"}, (junk, out["facts"])
    assert out["sub"] == "TFT - Set 18", out["sub"]
