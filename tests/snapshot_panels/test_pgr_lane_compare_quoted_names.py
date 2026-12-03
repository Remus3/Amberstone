"""
tests/snapshot_panels/test_pgr_lane_compare_quoted_names.py
S144-U-554 (s144 uiux, the pgr_lane_compare.js half of S144-U-553): the
Post Game Review LANE MATCHUP card (#pgr-lane-compare-mount,
web/js/panels/pgr_lane_compare.js) writes each champion icon's key into
its alt="" verbatim and its 404 fallback still runs, in real headless
Chromium.

WHY. The module's _escHtml (innerHTML of a textContent node) escaped
& < > but not the double quote, and its output lands inside a
double-quoted alt="": a champion key holding a quote was cut short at it
and the rest spilled into stray attributes (the S144-U-535 / S144-U-536
defect of pgr_build_wpa.js and pgr_loadout.js). The icon src took the key
raw, and the onerror fallback wrote the CDN path as a single-quoted JS
string, so an apostrophe in the key threw ("Invalid or unexpected token")
and the local -> CDN fallback never ran. MEASURED red on the prior module.

Drive path: /?ui_mock=1&mode=sr#last-match and the committed SR Post Game
Review fixture, re-rendered after the champions index names the
fixture's own two lane champions (103, 238) with quoted keys. Champion ids
are public game constants; no game, match or player id is used. Icon
requests are answered 404 so the test never reaches a CDN. The same read
covers the 5-phase audit numbers at 1920x1080 and 1920x920 on the open
Build tab.
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_MOUNT = "pgr-lane-compare-mount"

# The SR fixture pairs the operator's pid 3 (champion 103) with pid 8
# (champion 238). Both quote kinds plus markup on one side, a double quote
# alone on the other.
_Q_ME = 'Ah"r\'i<b>'
_Q_OPP = 'Z"ed'
_CDN = "https://ddragon.leagueoflegends.com/cdn/"
_IMG_ATTRS = ["alt", "class", "loading", "onerror", "src"]

_RERENDER = """async ([id, me, opp]) => {
  const idx = await import('/js/lib/items_index.js');
  const l = await import('/js/panels/pgr_lane_compare.js');
  const t0 = Date.now();
  while (!idx.CHAMPS.ready && Date.now() - t0 < 4000) {
    await new Promise((r) => setTimeout(r, 50));
  }
  idx.CHAMPS.byId['103'] = me;
  idx.CHAMPS.byId['238'] = opp;
  const data = await (await fetch('/data/ui_mock/last_match_sr.json')).json();
  l.renderPgrLaneCompare(data);
  const h = document.getElementById(id);
  const imgs = () => Array.from(h.querySelectorAll('img'));
  const t1 = Date.now();
  while (imgs().some((i) => i.style.display !== 'none')
         && Date.now() - t1 < 4000) {
    await new Promise((r) => setTimeout(r, 50));
  }
  return idx.CHAMPS.version;
}"""

_READ = """(id) => {
  const h = document.getElementById(id);
  const card = h.querySelector('.plc-card');
  const fs = (sel) => Array.from(h.querySelectorAll(sel))
    .map((n) => parseFloat(getComputedStyle(n).fontSize));
  return {
    hidden: h.hidden,
    imgs: Array.from(h.querySelectorAll('img')).map((n) => ({
      cls: n.className,
      // data-cdn and style are set at run time by the 404 fallback;
      // every other attribute is authored, so a stray one is a broken tag.
      attrs: Array.from(n.attributes).map((a) => a.name)
        .filter((a) => a !== 'data-cdn' && a !== 'style').sort(),
      alt: n.getAttribute('alt'),
      src: n.getAttribute('src'),
      cdn: n.dataset.cdn || null,
      display: n.style.display,
    })),
    names: Array.from(h.querySelectorAll('.plc-name'))
      .map((n) => n.textContent),
    stray: h.querySelectorAll('.plc-card *').length
      - h.querySelectorAll(
        '.plc-head, .plc-title, .plc-sub, .plc-vs, .plc-side,'
        + ' .plc-champ-icon, .plc-champ-noimg, .plc-name, .plc-kda,'
        + ' .plc-vs-sep, .plc-rows, .plc-row, .plc-row-label,'
        + ' .plc-row-body, .plc-val, .plc-bar, .plc-bar-mine,'
        + ' .plc-bar-opp, .plc-delta').length,
    page: document.documentElement.scrollWidth
      - document.documentElement.clientWidth,
    card: card ? card.scrollWidth - card.clientWidth : null,
    width: card ? card.getBoundingClientRect().width : 0,
    fonts: [].concat(fs('.plc-title'), fs('.plc-sub'), fs('.plc-name'),
                     fs('.plc-kda'), fs('.plc-row-label'), fs('.plc-val'),
                     fs('.plc-delta')),
    controls: h.querySelectorAll('button, a, input, select, [tabindex]')
      .length,
  };
}"""


def _render(mock_server, pw_browser, height):
    # The mock server is session-scoped and its /api/state store outlives a
    # test: test_overlay_tft_view._open leaves a live TFT state in it, and
    # that state stream holds the last-match tabs hidden (s180: the Build
    # tab click timed out after test_overlay_tft_dim_ink_contrast). Start
    # from the empty state this page is written against.
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    def _empty_wpa(r):
        r.fulfill(status=200, content_type="application/json",
                  body='{"ok": true, "items": []}')

    page.route("**/api/item-wpa*", _empty_wpa)
    page.route("**/api/skill-wpa*", _empty_wpa)
    page.route("**/data/ddragon/**", lambda r: r.fulfill(status=404, body=""))
    page.route("https://ddragon.leagueoflegends.com/**",
               lambda r: r.fulfill(status=404, body=""))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(id) => { const h = document.getElementById(id);"
            " return h && !h.hidden && !!h.querySelector('.plc-card'); }",
            arg=_MOUNT, timeout=10_000)
        page.click(".lm-tab[data-tab='build']")
        page.wait_for_timeout(300)
        version = page.evaluate(_RERENDER, [_MOUNT, _Q_ME, _Q_OPP])
        read = page.evaluate(_READ, _MOUNT)
    finally:
        page.close()
        ctx.close()
    return version, read, errors


@pytest.mark.parametrize("height", [1080, 920])
def test_pgr_lane_compare_champion_keys_reach_their_attributes_verbatim(
        mock_server, pw_browser, height):
    version, read, errors = _render(mock_server, pw_browser, height)
    assert not errors, errors[:3]
    assert read["hidden"] is False, read
    assert read["stray"] == 0, read
    # Names are text, never attributes; the controls of the fixture stay.
    assert read["names"] == ["SamplePlayer", "ShadowStep"], read
    assert len(read["imgs"]) == 2, read
    for img, key in zip(read["imgs"], (_Q_ME, _Q_OPP)):
        assert img["cls"] == "plc-champ-icon", img
        assert img["attrs"] == _IMG_ATTRS, img
        assert img["alt"] == key, img
        # The local copy 404s; onerror swaps in the CDN copy of the same
        # key (which 404s too, so the icon hides) - the fallback ran.
        assert img["cdn"] == "1", img
        assert img["src"] == (
            f"{_CDN}{version}/img/champion/{key}.png"), img
        assert img["display"] == "none", img

    # --- 5-phase audit numbers on the open Build tab -------------------
    assert read["width"] > 0, read
    assert read["page"] <= 0, read
    assert read["card"] is not None and read["card"] <= 0, read
    assert read["fonts"] and min(read["fonts"]) >= 16, read
    assert read["controls"] == 0, read
