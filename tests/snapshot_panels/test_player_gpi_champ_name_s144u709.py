"""
tests/snapshot_panels/test_player_gpi_champ_name_s144u709.py
S144-U-709 (s144 uiux): the Home GPI radar (web/js/panels/player_gpi.js)
names every champion the way a person reads it.

Before, _champName read CHAMPS.byId straight, so:
  (a) a champion whose DDragon id is not its name read as the id: the
      champion picker and the "last game - <champion>" legend said
      "LeeSin", "MonkeyKing", "Kaisa" (21 of 173 champions in the shipped
      index), where champ select (S144-U-318) says "Lee Sin", "Wukong",
      "Kai'Sa";
  (b) an id the loaded index lacks (a champion shipped after the local
      DDragon mirror) read as the internal token "cid:<n>";
  (c) a radar painted before /data/champions_index.json landed read
      "cid:<n>" for EVERY champion and kept it: the render signature
      did not change when the index arrived, and nothing repainted.
Now the name goes through champDisplayName, an id with no name reads
"Unknown champion" (the S144-U-708 label; "Unknown" in the 150px-capped
champion picker, where the long label clips), and the radar repaints once
when the index lands (rc:champs-ready), keeping the picked champion and
keyboard focus.

Drive path: ?ui_mock=1#home, SR tab, the player-snapshot card's real
"View Profile" button (the S144-U-695 harness). Text-first: option
labels, legend and loading-line text. No pixels. Synthetic payloads only
(RM-906): champion ids index the shipped champions_index.json, 9999 is an
id no index holds; no real game, match or player.
"""
import json
import time

from tests.snapshot_panels.test_player_gpi_loading_s144u695 import (
    _AXES,
    _open,
    _view_profile,
)

_POOL = [{"champion_id": 64, "n_games": 12},
         {"champion_id": 62, "n_games": 9},
         {"champion_id": 1, "n_games": 4},
         {"champion_id": 9999, "n_games": 2}]
# The picker (max-width 150px) takes the short no-name label: the long one
# measured 176-185px against 132px of text room and clipped.
_NAMED = ["All champions", "Lee Sin (12)", "Wukong (9)", "Annie (4)",
          "Unknown (2)"]
# S144-U-715: more than one no-name option each take an ordinal in pool
# order, so no two read the same.
_UNNAMED = ["All champions", "Unknown 1 (12)", "Unknown 2 (9)",
            "Unknown 3 (4)", "Unknown 4 (2)"]

_OPTIONS = """() => Array.from(document.querySelectorAll(
  '#home-gpi-radar [data-gpi-champ] option')).map(o => o.textContent.trim())"""
_LEGEND = """() => {
  const el = document.querySelector('#home-gpi-radar .gpi-match-text');
  return el ? el.textContent.trim() : null;
}"""
_RADAR_TEXT = """() => {
  const r = document.getElementById('home-gpi-radar');
  return r ? r.textContent : '';
}"""
_PICKED = """() => {
  const s = document.querySelector('#home-gpi-radar [data-gpi-champ]');
  return s ? s.value : null;
}"""
_FOCUS_CHAMP = """() => {
  const a = document.activeElement;
  return !!(a && a.hasAttribute && a.hasAttribute('data-gpi-champ'));
}"""
_MSG = """() => {
  const m = document.querySelector('#home-gpi-radar .gpi-msg');
  return m ? m.textContent.trim() : null;
}"""


def _profile_body(this_match_cid=None):
    body = {"ok": True, "mode": "sr", "champion": None, "n_games": 40,
            "window": 20, "min_games": 10, "confidence": "high",
            "axes": _AXES, "overall": 55.0, "reference": None,
            "champions": _POOL, "weakest_axis": None, "tip": None,
            "cached": False, "elapsed_ms": 4}
    if this_match_cid is not None:
        body["this_match"] = {
            "match_id": "SYNTH_1", "champion_id": this_match_cid,
            "game_creation_ts": int(time.time() * 1000) - 3 * 3600 * 1000,
            "axes": [{"key": a["key"], "score": 60.0} for a in _AXES]}
    return body


def _open_with(mock_server, pw_browser, body, hang_index=False,
               hang_champ=False):
    """The S144-U-695 Home harness, the profile route answered with body,
    the champion index optionally parked (returned for the caller)."""
    parked_index: list = []
    parked_profile: list = []

    ctx, page, urls, _parked, errors = _open(
        mock_server, pw_browser, lambda _n, _u: "hang")
    page.unroute("**/api/player-profile**")

    def _profile(route, request):
        urls.append(request.url)
        if hang_champ and "champion=" in request.url:
            parked_profile.append(route)
            return
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(body))

    page.route("**/api/player-profile**", _profile)
    if hang_index:
        # A fresh load whose index answer is parked: the radar paints first.
        page.route("**/data/champions_index.json*",
                   lambda r, _q: parked_index.append(r))
        page.reload(wait_until="domcontentloaded", timeout=15_000)
        from tests.snapshot_panels.test_home_snapshot_card import _TABS_READY
        page.wait_for_function(_TABS_READY, timeout=10_000)
        page.locator('.home-mode-tab[data-hmode="SR"]').click()
        page.wait_for_selector("#home-overlay .ps-viewprofile",
                               timeout=10_000)
    return ctx, page, errors, parked_index, parked_profile


def _index_bytes():
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    return (root / "web" / "data" / "champions_index.json").read_bytes()


def _wait_index(page):
    # The shipped index lands asynchronously at page load: wait until the
    # first pool entry (id 64) reads as neither the pre-fix token nor the
    # no-name label (plain or, S144-U-715, numbered), then let the
    # assertion name what it reads.
    page.wait_for_function(
        "() => { const o = document.querySelectorAll("
        "'#home-gpi-radar [data-gpi-champ] option')[1];"
        " if (!o) return false; const t = o.textContent.trim();"
        " return t !== 'cid:64 (12)' && t.indexOf('Unknown') !== 0; }",
        timeout=10_000)


def test_picker_names_read_as_display_names(mock_server, pw_browser):
    ctx, page, errors, _pi, _pp = _open_with(
        mock_server, pw_browser, _profile_body())
    try:
        _view_profile(page)
        _wait_index(page)
        assert page.evaluate(_OPTIONS) == _NAMED, page.evaluate(_OPTIONS)
        assert "cid:" not in page.evaluate(_RADAR_TEXT)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


def test_last_game_legend_reads_the_display_name(mock_server, pw_browser):
    ctx, page, errors, _pi, _pp = _open_with(
        mock_server, pw_browser, _profile_body(this_match_cid=145))
    try:
        _view_profile(page)
        _wait_index(page)
        legend = page.evaluate(_LEGEND)
        assert legend is not None and legend.startswith(
            "last game - Kai'Sa - "), legend
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


def test_last_game_legend_for_an_unknown_id(mock_server, pw_browser):
    ctx, page, errors, _pi, _pp = _open_with(
        mock_server, pw_browser, _profile_body(this_match_cid=9999))
    try:
        _view_profile(page)
        _wait_index(page)
        legend = page.evaluate(_LEGEND)
        assert legend is not None and legend.startswith(
            "last game - Unknown champion - "), legend
        assert "cid:" not in page.evaluate(_RADAR_TEXT)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


def test_loading_line_names_the_picked_champion(mock_server, pw_browser):
    ctx, page, errors, _pi, parked = _open_with(
        mock_server, pw_browser, _profile_body(), hang_champ=True)
    try:
        _view_profile(page)
        _wait_index(page)
        page.locator("#home-gpi-radar [data-gpi-champ]").select_option("62")
        page.wait_for_timeout(400)
        assert len(parked) == 1
        assert page.evaluate(_MSG) == "Loading SR profile for Wukong...", (
            page.evaluate(_MSG))
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


def test_radar_painted_before_the_index_repaints_when_it_lands(
        mock_server, pw_browser):
    ctx, page, errors, parked_index, _pp = _open_with(
        mock_server, pw_browser, _profile_body(this_match_cid=64),
        hang_index=True)
    try:
        _view_profile(page)
        assert len(parked_index) >= 1, "index was not parked"
        assert page.evaluate(_OPTIONS) == _UNNAMED, page.evaluate(_OPTIONS)
        assert page.evaluate(_LEGEND).startswith(
            "last game - Unknown champion - "), page.evaluate(_LEGEND)
        assert "cid:" not in page.evaluate(_RADAR_TEXT)
        # The operator's pick and focus survive the repaint.
        page.locator("#home-gpi-radar [data-gpi-champ]").focus()
        assert page.evaluate(_FOCUS_CHAMP)
        data = _index_bytes()
        for r in parked_index:
            r.fulfill(status=200, content_type="application/json", body=data)
        page.wait_for_timeout(600)
        assert page.evaluate(_OPTIONS) == _NAMED, page.evaluate(_OPTIONS)
        assert page.evaluate(_LEGEND).startswith(
            "last game - Lee Sin - "), page.evaluate(_LEGEND)
        assert page.evaluate(_PICKED) == ""
        assert page.evaluate(_FOCUS_CHAMP), "focus lost on the repaint"
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


_FITS = """() => {
  const s = document.querySelector('#home-gpi-radar [data-gpi-champ]');
  const cs = getComputedStyle(s);
  const c = document.createElement('canvas').getContext('2d');
  c.font = cs.fontWeight + ' ' + cs.fontSize + ' ' + cs.fontFamily;
  // Not clientWidth: by Chromium 159 an <input>'s leaves out the padding, and
  // the same change to a select would subtract it twice here (RM-2226).
  const room = s.offsetWidth - ['borderLeftWidth', 'borderRightWidth',
    'paddingLeft', 'paddingRight'].reduce((n, k) => n + parseFloat(cs[k]), 0);
  const opts = Array.from(s.options).filter(
    o => o.textContent.indexOf('Unknown') === 0);
  return [room, opts.map(o => Math.ceil(c.measureText(o.textContent).width))];
}"""


def test_picker_no_name_label_fits_the_picker(mock_server, pw_browser):
    """The no-name option a person picks reads whole in the closed picker
    (the long "Unknown champion (12)" measured 185px against 132px)."""
    ctx, page, errors, _pi, _pp = _open_with(
        mock_server, pw_browser, _profile_body())
    try:
        _view_profile(page)
        _wait_index(page)
        room, widths = page.evaluate(_FITS)
        assert widths, "no Unknown option rendered"
        assert max(widths) < room - 20, (room, widths)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
