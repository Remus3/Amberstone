"""S144-U-1076: the Session trend line is true of the grades under it.

tests/snapshot_panels/test_session_trend_says_what_is_true_s144u1076.py

`_renderSessionTrend` (web/js/main.js) reads the session's grades, oldest to
newest. Two of its lines could be false:

- a steady session read "Holding around <last grade>", so D D D D D B read
  "Holding around B". It now names the session's average grade;
- one low last game set "Recent games are grading below your session start",
  also when the later half was better than the start. That state now says what
  it is: the last game is the session's low.

Controls: a real slide and a climb keep their words.

Synthetic grades only (RM-906).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
_SESSION = json.loads((ROOT / "web" / "data" / "ui_mock" / "session.json").read_text(encoding="utf-8"))
_SHORT = 5400
_LONG = 11000


def _trend(mock_server, pw_browser, grades: str, played_s: int) -> dict:
    """The painted trend for GRADES, given oldest first as the strip shows them."""
    body = dict(_SESSION)
    row = _SESSION["matches"][0]
    body["matches"] = [
        dict(row, grade=g, timestamp=f"2026-05-23 {23 - i:02d}:00:00") for i, g in enumerate(reversed(grades))
    ]
    body["games"] = len(grades)
    body["time_played_s"] = played_s
    errors: list[str] = []
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    try:
        page.add_init_script(_WS_STUB)
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.route(
            "**/data/ui_mock/session.json",
            lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(body)),
        )
        page.goto(mock_server.url + "/?ui_mock=1#session", wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector("#session-trend-text:not(:empty)", timeout=10_000)
        seen = page.evaluate(
            """() => ({
              strip: [...document.querySelectorAll('#session-trend-strip li')]
                .map((e) => e.textContent).join(''),
              kind: document.getElementById('session-trend').dataset.kind,
              label: document.getElementById('session-trend-label').textContent,
              text: document.getElementById('session-trend-text').textContent,
            })"""
        )
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert seen.pop("strip") == grades
    return seen


@pytest.mark.parametrize(
    ("grades", "typical"),
    [
        ("DDDDDB", "D"),  # average 1.33, last game two grades up
        ("BBDA", "B"),  # 2.75
        ("CBDB", "C"),  # 2.25
        ("BDB", "C"),  # 2.33: the average, though no game was a C
        ("DBCC", "C"),  # 2.0, control: the last grade is the average
        ("DACB", "B"),  # 2.5 rounds up
        ("SSS", "S"),  # the top of the scale
        ("FFF", "F"),  # the bottom of it
    ],
)
def test_a_steady_session_names_its_average_grade(grades, typical, mock_server, pw_browser):
    seen = _trend(mock_server, pw_browser, grades, _SHORT)
    assert seen == {
        "kind": "neutral",
        "label": "Steady",
        "text": f"Averaging around {typical} across {len(grades)} games - no tilt signal.",
    }


# CDASD: start C D (1.5), later half S D (3.0). SAASAB: start 4.33, later 4.0.
@pytest.mark.parametrize("grades", ["CDASD", "SAASAB"])
def test_one_low_last_game_is_a_dip_not_a_slide(grades, mock_server, pw_browser):
    low = grades[-1]
    assert _trend(mock_server, pw_browser, grades, _SHORT) == {
        "kind": "warn",
        "label": "Fresh dip",
        "text": f"Your last game ({low}) is your session low.",
    }
    assert _trend(mock_server, pw_browser, grades, _LONG) == {
        "kind": "warn",
        "label": "Fatigue check",
        "text": f"3h+ in and your last game ({low}) is your session low - a break may reset the tilt.",
    }


def test_a_slide_and_a_climb_keep_their_words(mock_server, pw_browser):
    assert _trend(mock_server, pw_browser, "SSADDC", _SHORT) == {
        "kind": "warn",
        "label": "Cooling off",
        "text": "Recent games are grading below your session start (last game C).",
    }
    assert _trend(mock_server, pw_browser, "SSADDC", _LONG) == {
        "kind": "warn",
        "label": "Fatigue check",
        "text": "3h+ in and your grades are sliding (last game C) - a break may reset the tilt.",
    }
    assert _trend(mock_server, pw_browser, "DDCABA", _SHORT) == {
        "kind": "good",
        "label": "Heating up",
        "text": "Your recent games are outgrading your start (last game A) - ride it.",
    }
