"""S144-U-1084: View Profile on an Arena card opens the Arena radar.

The Home snapshot card and the Post Game Review card both hand their own mode
to the View Profile radar (web/js/panels/player_gpi.js showPlayerGpi). The
route (GET /api/player-profile) and the scorer serve sr, aram and arena, but
the panel knew only sr and aram and read any other mode as sr. So the Arena
tab's button asked for the Rift profile, pressed SR and said "SR": the
operator read their Rift scores as their Arena ones.

THE FIX: the panel knows arena, so the toggle has a third button. The head
wraps where the three buttons and the champion picker do not fit on one row.

The payloads are graded by the real scorer over an in-memory store, one per
mode, each weak at a different axis, so the page shows whose answer it drew.
Synthetic ids only (RM-906).
"""
import json
from urllib.parse import parse_qs, urlparse

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_home_snapshot_tags_true_of_the_median_s144u1081 import (
    HOME,
    _payloads,
)
from tests.snapshot_panels.test_pgr_snapshot_tags_true_of_the_median_s144u1079 import (
    _rubric,
)

# The weakest axis of each mode's synthetic profile.
_WEAK = {"sr": "vision", "aram": "farming", "arena": "survival"}
_WIDTHS = (1920, 923, 480, 320)

# [pressed modes, caption mode, tip axis] once the radar is drawn.
_READ = """(id) => {
  const r = document.getElementById(id);
  const text = (s) => (r.querySelector(s) || {textContent: ''}).textContent.trim();
  return [[...r.querySelectorAll('.gpi-mode[aria-pressed="true"]')]
            .map((b) => b.dataset.gpiMode),
          text('.gpi-cap-mode'), text('.gpi-tip-axis')];
}"""
# The radar is drawn for this mode.
_DRAWN = """([id, mode]) => {
  const r = document.getElementById(id);
  const on = r && r.querySelector('.gpi-mode[aria-pressed="true"]');
  return !!(on && on.dataset.gpiMode === mode && r.querySelector('.gpi-area'));
}"""
# What is wrong with the head's controls at this width; [] when nothing is.
_HEAD_FAULTS = """() => {
  const r = document.getElementById('home-gpi-radar');
  const box = r.getBoundingClientRect();
  const els = [...r.querySelectorAll('.gpi-head-title, .gpi-mode, .gpi-champ-select')];
  const out = [];
  if (els.length !== 5) out.push('controls: ' + els.length);
  const name = (e) => e.dataset.gpiMode || e.className;
  const boxes = els.map((e) => [name(e), e.getBoundingClientRect(), e]);
  for (const [n, b, e] of boxes) {
    if (b.left < box.left || b.right > box.right) out.push(n + ' leaves the card');
    if (e.matches('button, select') && b.height < 42) out.push(n + ' is ' + b.height);
    if (e.matches('button') && e.scrollWidth > e.clientWidth) out.push(n + ' is cut');
  }
  boxes.forEach(([n, a], i) => boxes.slice(i + 1).forEach(([m, b]) => {
    if (a.left < b.right - 0.5 && b.left < a.right - 0.5
        && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5) {
      out.push(n + ' covers ' + m);
    }
  }));
  if (document.documentElement.scrollWidth > innerWidth) out.push('sideways scroll');
  return out;
}"""


@pytest.fixture(scope="module")
def graded():
    """{mode: (card model, radar payload)} from the real scorer."""
    out = {m: _payloads(m, **{axis: 1}) for m, axis in _WEAK.items()}
    for _card, radar in out.values():
        radar["champions"] = [{"champion_id": 1, "n_games": 12},
                              {"champion_id": 2, "n_games": 9}]
    return out


@pytest.fixture
def served(mock_server, pw_browser, graded):
    """(page, the modes asked of /api/player-profile)."""
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    asked: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))

    def _mode_of(route):
        query = parse_qs(urlparse(route.request.url).query)
        return query.get("mode", ["sr"])[0].lower()

    def _json(route, body):
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(body))

    def _profile(route):
        asked.append(_mode_of(route))
        _json(route, graded[asked[-1]][1])

    home = json.loads(HOME.read_text(encoding="utf-8"))
    page.route("**/data/ui_mock/home.json", lambda r: _json(r, home))
    page.route("**/api/home/summary*", lambda r: _json(r, home))
    page.route("**/api/player-snapshot*",
               lambda r: _json(r, graded[_mode_of(r)][0]))
    page.route("**/api/player-profile*", _profile)
    page.route("**/api/post-game-rubric*", lambda r: _json(r, _rubric("")))
    yield page, asked
    page.close()
    ctx.close()
    assert not errors, errors[:3]


def _open_from_home(page, url, mode):
    page.goto(f"{url}/?ui_mock=1#home", wait_until="domcontentloaded",
              timeout=15_000)
    page.wait_for_function(
        "!!(document.getElementById('home-overlay') || {dataset: {}})"
        ".dataset.modeTab", timeout=10_000)
    page.locator(f'.home-mode-tab[data-hmode="{mode.upper()}"]').click()
    button = page.locator(
        f'#home-snapshot-card > .ps-viewprofile[data-mode="{mode}"]')
    button.wait_for(timeout=10_000)
    button.click()
    page.wait_for_selector("#home-gpi-radar .gpi-area", timeout=10_000)


@pytest.mark.parametrize("mode", sorted(_WEAK))
def test_the_home_button_opens_its_own_tabs_radar(served, mock_server, mode):
    page, asked = served
    _open_from_home(page, mock_server.url, mode)
    assert asked == [mode]
    assert page.evaluate(_READ, "home-gpi-radar") == [
        [mode], mode.upper(), _WEAK[mode].title()]


def test_each_button_opens_its_radar_and_keeps_the_keyboard(served, mock_server):
    page, asked = served
    _open_from_home(page, mock_server.url, "sr")
    for mode in ("arena", "aram", "sr"):
        page.locator(f'#home-gpi-radar [data-gpi-mode="{mode}"]').focus()
        page.keyboard.press("Enter")
        page.wait_for_function(_DRAWN, arg=["home-gpi-radar", mode], timeout=10_000)
        assert page.evaluate(_READ, "home-gpi-radar") == [
            [mode], mode.upper(), _WEAK[mode].title()]
        assert page.evaluate(
            "() => document.activeElement.dataset.gpiMode") == mode
    assert asked == ["sr", "arena", "aram"], "a held answer is not asked again"


def test_the_review_of_an_arena_game_opens_the_arena_radar(served, mock_server):
    page, asked = served
    page.goto(f"{mock_server.url}/?ui_mock=1&mode=arena#last-match",
              wait_until="domcontentloaded", timeout=15_000)
    page.locator(
        '#pgr-snapshot-card .ps-viewprofile[data-mode="arena"]').click(timeout=10_000)
    page.wait_for_selector("#pgr-gpi-radar .gpi-area", timeout=10_000)
    assert asked == ["arena"]
    assert page.evaluate(_READ, "pgr-gpi-radar") == [["arena"], "ARENA", "Survival"]


def test_an_unknown_mode_still_reads_as_the_rift(served, mock_server):
    page, asked = served
    _open_from_home(page, mock_server.url, "aram")
    page.evaluate("""async () => (await import('/js/panels/player_gpi.js'))
                     .showPlayerGpi('brawl', 'home-gpi-radar')""")
    page.wait_for_function(_DRAWN, arg=["home-gpi-radar", "sr"], timeout=10_000)
    assert asked == ["aram", "sr"]


def test_the_head_holds_every_control_at_every_width(served, mock_server):
    page, _asked = served
    _open_from_home(page, mock_server.url, "arena")
    faults = {}
    for width in _WIDTHS:
        page.set_viewport_size({"width": width, "height": 920})
        faults[width] = page.evaluate(_HEAD_FAULTS)
    assert faults == {w: [] for w in _WIDTHS}
