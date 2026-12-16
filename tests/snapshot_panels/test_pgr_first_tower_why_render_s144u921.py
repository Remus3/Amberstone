"""
tests/snapshot_panels/test_pgr_first_tower_why_render_s144u921.py
Headless render pin for S144-U-921: the Post Game Review "Lost first tower"
hover note names the game's own map.

The producer half is pinned by tests/test_pgr_first_tower_why_family_s144u921.py.
Here real headless Chromium paints the ?ui_mock=1 Post Game Review for the
ARAM Mayhem mock (queue 2400, the Howling Abyss) and the URF Brawl mock
(queue 900, Summoner's Rift) and reads the "What went wrong (team)" column
(#lm-qr-wrong, filled by web/js/panels/last_match.js _renderQrColumn, which
puts the producer's why in the row's data-tt-html). The Mayhem row carries
the ARAM note with no turret-plating prose; the URF row keeps the Rift note
(positive control), at 1920x1080 and 1920x920.
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_READ = """() => {
  const ul = document.getElementById('lm-qr-wrong');
  const li = ul ? [...ul.querySelectorAll('li')] : [];
  const row = li.find((x) => x.textContent.trim() === 'Lost first tower');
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
def test_mayhem_first_tower_note_names_the_howling_abyss(
        mock_server, pw_browser, height):
    from dashboard.builders_last_match import _FIRST_TOWER_WHY
    r = _paint(mock_server, pw_browser, "mayhem", height)
    assert r["visible"], r
    assert r["why"] == _FIRST_TOWER_WHY["aram"], r
    low = r["why"].lower()
    for word in ("plating", "trinket", "freeze"):
        assert word not in low, r


@pytest.mark.parametrize("height", [1080, 920])
def test_urf_first_tower_note_keeps_the_rift_wording(
        mock_server, pw_browser, height):
    from dashboard.builders_last_match import _FIRST_TOWER_WHY
    r = _paint(mock_server, pw_browser, "brawl", height)
    assert r["visible"], r
    assert r["why"] == _FIRST_TOWER_WHY["sr"], r
