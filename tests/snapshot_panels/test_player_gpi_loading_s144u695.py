"""
tests/snapshot_panels/test_player_gpi_loading_s144u695.py
S144-U-695 (s144 uiux): the Home GPI radar (web/js/panels/player_gpi.js
showPlayerGpi, GET /api/player-profile) paints the mode or champion the
operator picked as soon as it is picked, the S144-U-692 / U-693 / U-694
rule for the last panel of that class.

Before: showPlayerGpi rendered only a cached answer, and renderPlayerGpi
HIDES the mount on a null payload, so a key with no answer yet hid the whole
radar, its mode toggle and its champion picker with it:
  (a) the first "View Profile" click un-hid the mount and showPlayerGpi hid
      it again at once, so the click showed nothing until the answer landed
      (up to 15 s on a hung route);
  (b) ARAM pressed under a painted SR radar made the panel vanish under the
      pointer, keyboard focus fell to the page, and the panel came back only
      when ARAM's answer landed;
  (c) a champion picked in the drilldown did the same to the picker.
Now a key with no answer paints the head (its mode pressed, the mode's
champion picker with its pick selected) over "Loading <MODE> profile..."
(the mount aria-busy; a mode with no answer yet has no champion pool, so
no picker) while its ask is out, and the existing "profile
unavailable" line while its failure is held off. Keyboard focus stays on the
pressed control through the loading paint and through the answer's paint.
A cached key is unchanged.

Drive path: ?ui_mock=1#home, SR tab, the Home player-snapshot card's real
"View Profile" button (main.js delegated click -> showPlayerGpi into
#home-gpi-radar). Text-first: hit counts, the radar's hidden flag, its
pressed mode, message line, caption mode, aria-busy and the focused control.
No pixels. Synthetic payloads only (RM-906): champion ids 1 and 2 are
placeholders, never a real game, match or player.
"""
import json

from tests.snapshot_panels.test_home_snapshot_card import (
    _RANK_PAYLOAD,
    _SNAPSHOT_MODEL,
    _TABS_READY,
    FIXTURE,
)

_AXES = [
    {"key": k, "label": k.title(), "unit": "u", "scoring": "relative",
     "higher_is_better": True, "score": s, "recent_value": 1.0,
     "baseline_p50": 1.0, "sample_n": 20}
    for k, s in (("aggression", 52.4), ("farming", 71.0), ("vision", 38.5),
                 ("objectives", 64.2), ("survival", 47.0), ("tempo", 55.8),
                 ("versatility", 29.3), ("consistency", 81.6))
]
_CHAMPS = [{"champion_id": 1, "n_games": 12},
           {"champion_id": 2, "n_games": 9}]

# What the radar shows: None while hidden, else
# [pressed mode, message line, caption mode, has the data polygon,
#  aria-busy, picker value or None].
_READ = """() => {
  const r = document.getElementById('home-gpi-radar');
  if (!r || r.hidden) return null;
  const on = r.querySelector('.gpi-mode[aria-pressed="true"]');
  const msg = r.querySelector('.gpi-msg');
  const cap = r.querySelector('.gpi-cap-mode');
  const sel = r.querySelector('[data-gpi-champ]');
  return [on ? on.getAttribute('data-gpi-mode') : '',
          msg ? msg.textContent.trim() : '',
          cap ? cap.textContent.trim() : '',
          !!r.querySelector('.gpi-area'),
          r.getAttribute('aria-busy') || '',
          sel ? sel.value : null];
}"""
# The focused control inside the radar: its mode, "champ", or None.
_FOCUS = """() => {
  const a = document.activeElement;
  const r = document.getElementById('home-gpi-radar');
  if (!a || !r || !r.contains(a)) return null;
  if (a.hasAttribute('data-gpi-mode')) return a.getAttribute('data-gpi-mode');
  if (a.hasAttribute('data-gpi-champ')) return 'champ';
  return a.tagName;
}"""


def _body(url):
    mode = "aram" if "mode=aram" in url else "sr"
    champ = None
    if "champion=" in url:
        champ = url.split("champion=")[1].split("&")[0]
    return {"ok": True, "mode": mode, "champion": champ, "n_games": 40,
            "window": 20, "min_games": 10, "confidence": "high",
            "axes": _AXES, "overall": 55.0, "reference": None,
            "champions": _CHAMPS, "weakest_axis": None, "tip": None,
            "cached": False, "elapsed_ms": 4}


def _fulfill(route, verdict):
    if verdict == "fail":
        route.fulfill(status=503, content_type="application/json",
                      body=json.dumps({"ok": False,
                                       "error": "rewind history unavailable"}))
        return
    route.fulfill(status=200, content_type="application/json",
                  body=json.dumps(_body(route.request.url)))


def _open(mock_server, pw_browser, answers):
    """Home on the SR tab, /api/player-profile answered by
    answers(hit_number, url) ("ok" | "fail" | "hang"); hung routes are
    parked for the caller to fulfill."""
    from tests.snapshot_panels.conftest import _WS_STUB

    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    fixture["rank"] = _RANK_PAYLOAD
    home = json.dumps(fixture)
    mock_server._store["data"] = {}
    urls: list[str] = []
    parked: list = []

    def _answer(route, request):
        urls.append(request.url)
        verdict = answers(len(urls), request.url)
        if verdict == "hang":
            parked.append(route)
            return
        _fulfill(route, verdict)

    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/data/ui_mock/home.json",
               lambda r, _q: r.fulfill(status=200,
                                       content_type="application/json",
                                       body=home))
    page.route("**/api/home/summary*",
               lambda r, _q: r.fulfill(status=200,
                                       content_type="application/json",
                                       body=home))
    page.route("**/api/player-snapshot*",
               lambda r, _q: r.fulfill(status=200,
                                       content_type="application/json",
                                       body=json.dumps(_SNAPSHOT_MODEL)))
    page.route("**/api/player-profile**", _answer)
    page.goto(mock_server.url + "/?ui_mock=1#home",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(_TABS_READY, timeout=10_000)
    page.locator('.home-mode-tab[data-hmode="SR"]').click()
    page.wait_for_selector("#home-overlay .ps-viewprofile", timeout=10_000)
    return ctx, page, urls, parked, errors


def _view_profile(page):
    page.locator("#home-overlay .ps-viewprofile").first.click()
    page.wait_for_timeout(500)


def _press(page, mode):
    """Keyboard press of a radar mode button (focus, then Enter)."""
    page.locator(f'#home-gpi-radar [data-gpi-mode="{mode}"]').focus()
    page.keyboard.press("Enter")
    page.wait_for_timeout(400)


_SR_RADAR = ["sr", "", "SR", True, "", ""]
_ARAM_RADAR = ["aram", "", "ARAM", True, "", ""]


def test_first_view_profile_click_paints_loading_then_the_radar(
        mock_server, pw_browser):
    ctx, page, urls, parked, errors = _open(
        mock_server, pw_browser, lambda _n, _u: "hang")
    try:
        _view_profile(page)
        assert len(parked) == 1, urls
        assert page.evaluate(_READ) == [
            "sr", "Loading SR profile...", "", False, "true", None], (
            page.evaluate(_READ))
        _fulfill(parked[0], "ok")
        page.wait_for_timeout(600)
        assert page.evaluate(_READ) == _SR_RADAR, page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


def test_a_pressed_mode_paints_loading_keeps_focus_then_its_radar(
        mock_server, pw_browser):
    ctx, page, urls, parked, errors = _open(
        mock_server, pw_browser,
        lambda _n, u: "hang" if "mode=aram" in u else "ok")
    try:
        _view_profile(page)
        assert page.evaluate(_READ) == _SR_RADAR, page.evaluate(_READ)
        _press(page, "aram")
        assert len(parked) == 1, urls
        assert page.evaluate(_READ) == [
            "aram", "Loading ARAM profile...", "", False, "true", None], (
            page.evaluate(_READ))
        assert page.evaluate(_FOCUS) == "aram", page.evaluate(_FOCUS)
        _fulfill(parked[0], "ok")
        page.wait_for_timeout(600)
        assert page.evaluate(_READ) == _ARAM_RADAR, page.evaluate(_READ)
        assert page.evaluate(_FOCUS) == "aram", page.evaluate(_FOCUS)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


def test_a_mode_pressed_back_with_its_answer_out_is_loading_not_asked(
        mock_server, pw_browser):
    ctx, page, urls, parked, errors = _open(
        mock_server, pw_browser,
        lambda _n, u: "hang" if "mode=aram" in u else "ok")
    try:
        _view_profile(page)
        _press(page, "aram")
        _press(page, "sr")
        assert page.evaluate(_READ) == _SR_RADAR, page.evaluate(_READ)
        _press(page, "aram")
        assert len(parked) == 1, f"ARAM asked twice: {urls}"
        assert page.evaluate(_READ) == [
            "aram", "Loading ARAM profile...", "", False, "true", None], (
            page.evaluate(_READ))
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


def test_a_mode_pressed_back_inside_its_hold_off_says_unavailable(
        mock_server, pw_browser):
    ctx, page, urls, _parked, errors = _open(
        mock_server, pw_browser,
        lambda _n, u: "fail" if "mode=aram" in u else "ok")
    try:
        _view_profile(page)
        _press(page, "aram")
        unavailable = ["aram", "profile unavailable", "", False, "", None]
        assert page.evaluate(_READ) == unavailable, page.evaluate(_READ)
        _press(page, "sr")
        assert page.evaluate(_READ) == _SR_RADAR, page.evaluate(_READ)
        asked = len(urls)
        _press(page, "aram")
        assert len(urls) == asked, f"asked inside the hold-off: {urls}"
        assert page.evaluate(_READ) == unavailable, page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


def test_a_picked_champion_paints_loading_with_the_picker_kept(
        mock_server, pw_browser):
    ctx, page, urls, parked, errors = _open(
        mock_server, pw_browser,
        lambda _n, u: "hang" if "champion=" in u else "ok")
    try:
        _view_profile(page)
        assert page.evaluate(_READ) == _SR_RADAR, page.evaluate(_READ)
        sel = page.locator("#home-gpi-radar [data-gpi-champ]")
        sel.focus()
        sel.select_option("1")
        page.wait_for_timeout(400)
        assert len(parked) == 1, urls
        read = page.evaluate(_READ)
        assert read[0] == "sr" and read[4] == "true" and read[5] == "1", read
        assert read[1].startswith("Loading SR profile for "), read
        assert read[2] == "" and read[3] is False, read
        assert page.evaluate(_FOCUS) == "champ", page.evaluate(_FOCUS)
        _fulfill(parked[0], "ok")
        page.wait_for_timeout(600)
        assert page.evaluate(_READ) == ["sr", "", "SR", True, "", "1"], (
            page.evaluate(_READ))
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
