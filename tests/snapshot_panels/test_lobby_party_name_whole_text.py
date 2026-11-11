"""
tests/snapshot_panels/test_lobby_party_name_whole_text.py
S144-U-306 (s144 uiux): every PARTY member name on the Pre-Game Lobby
(.lobby-member-name, rendered by web/js/main.js _renderPartyMembers,
styled in web/css/panels/header.css) shows its whole game name at every
window size, wrapping inside its column instead of ellipsising.

MEASURED headless before the fix (/?ui_mock=1#lobby):
- the shipped fixture's own self name "SamplePlayer" (12 characters) was
  cut by 5 px at 1366x768 and by 31 px at 1280x720;
- a 16-character game name (the Riot ID maximum) was cut by 41 px at
  1366x768 and 67 px at 1280x720;
- 1920x920, 920x1280 and the narrow reflow (840 px and under) cut nothing.
The name span carries no title and no data-tt, so the cut letters could
not be read at all (the RM-1766 / RM-1767 ellipsis contract needs the
whole text in a title), and two party members who share a prefix read
the same. 1366x768 and 1280x720 are common laptop windows.

RULING: the name wraps (white-space normal, overflow-wrap anywhere), as
the TFT board unit names (S144-U-300) and the champ select personal build
card (S144-U-305) do. It keeps its 18 px / 800 type and its six-track row
above the 840 px line; a wrapped row grows taller, never wider.

The long names are synthetic (no Riot ID of a real player, RM-906): one
16-character name made of the widest Latin capital, one with a space, one
mixed-case 16-character name. The duo-synergy champion names in the same
card (.lv-duosyn-name) also ellipsise at 1366 / 1280; that block is
RM-881's (the queue lane's) and is not judged here.
"""
import json
import pathlib

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_VPS = [(1920, 920), (1366, 768), (1280, 720), (1100, 800), (920, 1280),
        (842, 900), (640, 900), (380, 800)]
_IDS = [f"{w}x{h}" for w, h in _VPS]
_FIXTURE = pathlib.Path(__file__).resolve().parents[2] / "web" / "data" \
    / "ui_mock" / "lobby.json"
_LONG_NAMES = ["WWWWWWWWWWWWWWWW", "Midnight Sunrise", "MoonlitHextech77"]

_SETTLE = (
    "document.fonts.ready.then(() => new Promise((ok) =>"
    " requestAnimationFrame(() => requestAnimationFrame(ok))))"
)

_READ = """() => {
  const rows = Array.from(document.querySelectorAll(
    '#view-lobby .lobby-members-list .lobby-member-row'))
    .filter((li) => li.querySelector('.lobby-member-name'));
  return rows.map((li) => {
    const n = li.querySelector('.lobby-member-name');
    const cs = getComputedStyle(n);
    const sec = n.closest('.lv-party-section-name');
    const range = document.createRange();
    range.selectNodeContents(n);
    const lines = new Set(Array.from(range.getClientRects())
      .filter((r) => r.width > 0).map((r) => Math.round(r.top)));
    const nr = n.getBoundingClientRect();
    const sr = sec.getBoundingClientRect();
    const lr = li.getBoundingClientRect();
    return {
      text: n.textContent, sw: n.scrollWidth, cw: n.clientWidth,
      sh: n.scrollHeight, ch: n.clientHeight,
      ws: cs.whiteSpace, to: cs.textOverflow,
      fs: parseFloat(cs.fontSize), fw: parseInt(cs.fontWeight, 10),
      lines: lines.size,
      inSec: nr.left >= sr.left - 1 && nr.right <= sr.right + 1,
      inRow: nr.left >= lr.left - 1 && nr.right <= lr.right + 1
        && nr.top >= lr.top - 1 && nr.bottom <= lr.bottom + 1,
      rowSw: li.scrollWidth, rowCw: li.clientWidth,
      display: getComputedStyle(li).display,
      tracks: getComputedStyle(li).gridTemplateColumns.split(' ').length,
    };
  });
}"""


def _payload(long_names):
    fx = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    if long_names:
        for m, name in zip(fx["lobby"]["members"], _LONG_NAMES):
            m["riot_id"] = name + "#NA1"
            m["summoner_name"] = name
    return fx


def _read(pw_browser, url, size, long_names):
    body = json.dumps(_payload(long_names))
    ctx = pw_browser.new_context(
        ignore_https_errors=True,
        viewport={"width": size[0], "height": size[1]},
    )
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.route("**/data/ui_mock/lobby.json", lambda r: r.fulfill(
        status=200, content_type="application/json", body=body))
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(url + "/?ui_mock=1#lobby", wait_until="domcontentloaded",
                  timeout=15_000)
        page.wait_for_function(
            "document.body.dataset.view === 'lobby' && document"
            ".querySelectorAll('.lobby-members-list .lobby-member-row"
            " .lobby-member-name').length >= 3",
            timeout=10_000,
        )
        page.evaluate(_SETTLE)
        got = page.evaluate(_READ)
    finally:
        ctx.close()
    assert not errors, f"page errors at {size}: {errors[:3]}"
    return got


@pytest.fixture(scope="module")
def shots(mock_server, pw_browser):
    mock_server._store["data"] = {}
    return {(s, lng): _read(pw_browser, mock_server.url, s, lng)
            for s in _VPS for lng in (False, True)}


@pytest.mark.parametrize("long_names", (False, True),
                         ids=("fixture", "long"))
@pytest.mark.parametrize("size", _VPS, ids=_IDS)
def test_every_party_name_shows_whole(shots, size, long_names):
    rows = shots[(size, long_names)]
    assert len(rows) == 3, rows
    want = (_LONG_NAMES if long_names
            else ["SamplePlayer", "Brawler", "WardBot"])
    assert [r["text"] for r in rows] == want, rows
    for r in rows:
        assert r["sw"] <= r["cw"] + 1, (size, r)
        assert r["sh"] <= r["ch"] + 1, (size, r)
        assert r["inSec"] and r["inRow"], (size, r)
        assert r["rowSw"] <= r["rowCw"] + 1, (size, r)
        assert r["fs"] == 18 and r["fw"] == 800, (size, r)


@pytest.mark.parametrize("size", _VPS, ids=_IDS)
def test_names_wrap_into_few_lines_not_a_letter_column(shots, size):
    for r in shots[(size, True)]:
        assert r["lines"] <= 3, (size, r)
    for r in shots[(size, False)]:
        assert r["lines"] <= 2, (size, r)


@pytest.mark.parametrize("size", [s for s in _VPS if s[0] > 840],
                         ids=[i for s, i in zip(_VPS, _IDS) if s[0] > 840])
def test_desktop_rows_keep_six_tracks(shots, size):
    for lng in (False, True):
        for r in shots[(size, lng)]:
            assert r["display"] == "grid" and r["tracks"] == 6, (size, r)
