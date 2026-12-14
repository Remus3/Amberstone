"""
tests/snapshot_panels/test_ui_mock_coach_clock_served_shape_s144u723.py
S144-U-723 (session 144, lane uiux): every League Active Match ui_mock
fixture carries the coach clock its mode's coach really serves, so the
audit page's subtitle clock reads as the live page would.

THE DEFECT. Every served coach row carries game_time_s (coaches/
_base_coach.py mirror_live_stats maps game_seconds onto it), and only the
ARAM and Brawl coaches also write a "M:SS" game_time string, unpadded
(coaches/aram_coach.py f"{mins}:{secs:02d}", coaches/brawl_coach.py the
same). The recorded rows agree: fixtures/sr.json and fixtures/arena_served
.json carry game_time_s and no game_time; fixtures/aram_served.json
carries both ("17:07"). Five hand-authored ui_mock fixtures (sr, aram,
mayhem, arena, complete) carried no game_time_s at all, so #am-sub
(active_match.js _amSubClock) fell back to the coach's game_time string,
and two of those strings were a shape no coach writes: arena "07:24" and
mayhem "09:47", zero-padded. Measured headless on this tree: the Arena
audit page read "ARENA - Jinx - 07:24 - phase InProgress" and the Mayhem
page "ARAM - Ziggs - 09:47 - ..." while the same fixtures' liveclient
clock is "7:24" / "9:47", the live page and the overlay read "7:24", and
the SR / Arena coach rows never carry a game_time string at all.

THE FIX (fixtures only, no code). Each coach block gains the game_time_s
its liveclient block already holds; the SR, complete and Arena blocks drop
the game_time string their coach never serves; the ARAM and Mayhem blocks
keep it in the coach's unpadded form ("12:18", "9:47"). Brawl and the
Arena live twin were already served-shaped (positive controls).

Reverses if: a coach starts serving a zero-padded game_time, or the SR /
Arena coach starts writing a game_time string (then the shape test's
writer set moves with it).
"""
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parent.parent.parent
_MOCK = _ROOT / "web" / "data" / "ui_mock"

# ?mode= flag -> fixture file (active_match.js AM_MOCK_FIXTURES, League rows).
_MODES = {
    "sr": "active_match_sr.json",
    "aram": "active_match_aram.json",
    "mayhem": "active_match_aram_mayhem.json",
    "arena": "active_match_arena.json",
    "arena_live": "active_match_arena_live.json",
    "complete": "active_match_complete.json",
    "brawl": "active_match_brawl.json",
}

# Fixture "mode" values whose coach writes a game_time string
# (coaches/aram_coach.py, coaches/brawl_coach.py; Mayhem is MODE_ARAM).
_STRING_CLOCK_MODES = {"aram", "brawl"}

_CLOCK_RE = re.compile(r"^(0|[1-9]\d*):[0-5]\d$")


def _load(name: str) -> dict:
    return json.loads((_MOCK / name).read_text(encoding="utf-8"))


def _mmss(seconds) -> str:
    t = max(0, int(seconds // 1))
    return f"{t // 60}:{t % 60:02d}"


@pytest.mark.parametrize("flag", sorted(_MODES))
def test_fixture_coach_clock_is_the_served_shape(flag):
    data = _load(_MODES[flag])
    coach = data["coach"]
    lc = data["liveclient"]
    gs = coach.get("game_time_s")
    assert isinstance(gs, (int, float)) and not isinstance(gs, bool), (
        f"{flag}: coach.game_time_s missing ({gs!r}); every served coach "
        "row carries it")
    assert int(gs) == lc["game_time_s"], (flag, gs, lc["game_time_s"])
    if data["mode"] in _STRING_CLOCK_MODES:
        g = coach.get("game_time")
        assert isinstance(g, str) and _CLOCK_RE.match(g), (flag, g)
        assert g == _mmss(gs), (flag, g, gs)
    else:
        assert "game_time" not in coach, (
            f"{flag}: the {data['mode']} coach serves no game_time string, "
            f"the fixture carries {coach.get('game_time')!r}")


@pytest.mark.parametrize("flag", sorted(_MODES))
def test_audit_page_subtitle_clock_reads_the_live_clock(
        flag, mock_server, pw_browser):
    data = _load(_MODES[flag])
    lc = data["liveclient"]
    # The subtitle and the header pill floor the coach's game_time_s
    # (S144-U-661, floor since S144-U-725); a fixture without one is measured against its own
    # liveclient clock, which every fixture carries.
    gs = data["coach"].get("game_time_s")
    want = _mmss(gs if isinstance(gs, (int, float)) else lc["game_time_s"])
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + f"/?ui_mock=1&mode={flag}#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(document.getElementById('am-sub')?.dataset.amState || '')"
            " === 'live'", timeout=10_000)
        sub = page.evaluate("document.getElementById('am-sub').textContent")
    finally:
        ctx.close()
    parts = sub.split(" - ")
    # MODE - champion - clock (S144-U-832 dropped the "- phase" tail).
    assert len(parts) == 3, sub
    assert parts[2] == want, f"{flag}: subtitle {sub!r}, live clock {want!r}"
    assert lc.get("game_time") in (None, _mmss(lc["game_time_s"])), (
        flag, lc.get("game_time"))
    assert not errors, errors[:3]
