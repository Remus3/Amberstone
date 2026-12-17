"""
tests/snapshot_panels/test_pgr_death_line_render_s144u923.py
Headless render pin for S144-U-923: the Post Game Review "Death count cost
the team" line trips at the game's own family death line.

The producer half is pinned by tests/test_pgr_death_line_family_s144u923.py.
Here real headless Chromium paints the ?ui_mock=1 Post Game Review for the
ARAM Mayhem mock (queue 2400, 13 deaths, under the 15-death ARAM line) and
the URF Brawl mock (queue 900 on Summoner's Rift, 13 deaths, over the Rift
line of 10) and reads the "What went wrong (team)" column (#lm-qr-wrong,
filled by web/js/panels/last_match.js _renderQrColumn). The Mayhem column
has no death line; the URF column keeps it with the Rift note (positive
control), at 1920x1080 and 1920x920.
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_READ = """() => {
  const ul = document.getElementById('lm-qr-wrong');
  const li = ul ? [...ul.querySelectorAll('li')] : [];
  const row = li.find((x) => x.textContent.trim().startsWith(
    'Death count cost the team'));
  const box = row ? row.getBoundingClientRect() : null;
  return {
    texts: li.map((x) => x.textContent.trim()),
    why: row ? row.getAttribute('data-tt-html') : null,
    visible: !!(box && box.width > 0 && box.height > 0),
  };
}"""


def _paint(mock_server, pw_browser, mode, height):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        # Both mocks carry "Lost first tower": wait on it, so an absent
        # death line is read from a painted column, never an empty one.
        page.wait_for_function(
            "(() => { const ul = document.getElementById('lm-qr-wrong');"
            " return !!(ul && [...ul.querySelectorAll('li')].some("
            " (x) => x.textContent.trim() === 'Lost first tower')); })()",
            timeout=10_000,
        )
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return r


@pytest.mark.parametrize("height", [1080, 920])
def test_mayhem_thirteen_deaths_paints_no_death_line(
        mock_server, pw_browser, height):
    r = _paint(mock_server, pw_browser, "mayhem", height)
    assert r["why"] is None, r
    assert r["texts"] == ["Lost first blood", "Lost first tower"], r


@pytest.mark.parametrize("height", [1080, 920])
def test_urf_thirteen_deaths_keeps_the_rift_death_line(
        mock_server, pw_browser, height):
    r = _paint(mock_server, pw_browser, "brawl", height)
    assert r["visible"], r
    assert "Death count cost the team (13 deaths)" in r["texts"], r
    assert "30+s map pressure" in (r["why"] or ""), r
