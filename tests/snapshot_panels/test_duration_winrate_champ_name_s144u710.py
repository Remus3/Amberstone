"""
tests/snapshot_panels/test_duration_winrate_champ_name_s144u710.py
S144-U-710 (s144 uiux): the Build Insights Game Length tab's champion
filter (web/js/panels/duration_winrate.js) names every champion the way a
person reads it, and finds a champion by that name.

Before, the picker worked on CHAMPS.byId values, which are DDragon ids,
not names (21 of 173 champions in the shipped index differ):
  (a) the datalist offered "MonkeyKing", "LeeSin", "Kaisa", "Nunu",
      "Renata" ... where champ select (S144-U-318) and the GPI radar
      (S144-U-709) say "Wukong", "Lee Sin", "Kai'Sa", "Nunu & Willump",
      "Renata Glasc";
  (b) a picked champion's input value, loading line and chart caption
      read the DDragon id ("Loading LeeSin ARAM game-length stats...",
      "over your own MonkeyKing ARAM games");
  (c) typing a display name whose letters differ from the id resolved to
      nothing, so the filter silently stayed on ALL: "Wukong",
      "Nunu & Willump", "Renata Glasc".
Now the datalist offers display names, a picked champion shows its
display name everywhere it is painted, and a typed display name or a
typed DDragon id both resolve. The route still gets the numeric id.

Drive path: /?ui_mock=1#build-insights, the Game Length tab, its champion
input driven through the keyboard. The mock fixture route is answered by
page.route with the measured ARAM payload minus its "champion" key (a
payload without it is drawn as is, S144-U-567), so a filtered answer
draws its caption. Text-first: option values, input value, the caption
and loading-line text, and the route's champion. No pixels. No game,
match or player id anywhere (RM-906); champion ids index the shipped
champions_index.json.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = json.loads((_ROOT / "web" / "data" / "ui_mock" /
                       "duration_winrate.json").read_text(encoding="utf-8"))
_NO_CHAMP = {k: v for k, v in _FIXTURE.items() if k != "champion"}
_INDEX = json.loads((_ROOT / "web" / "data" / "champions_index.json")
                    .read_text(encoding="utf-8"))

_MOUNT = "#bi-duration-mount"
_INPUT = f"{_MOUNT} .dw-champ-input"

_OPTIONS = """() => Array.from(document.querySelectorAll(
  '#dw-champ-list option')).map(o => o.value)"""
_READ = """() => {
  const h = document.getElementById('bi-duration-mount');
  const box = h && h.querySelector('.dw-champ');
  const inp = h && h.querySelector('.dw-champ-input');
  const cap = h && h.querySelector('.dw-caption');
  const load = h && h.querySelector('.dw-loading');
  return {
    value: inp ? inp.value : null,
    filtered: !!(box && box.classList.contains('is-filtered')),
    caption: cap ? cap.textContent : null,
    loading: load ? load.textContent.trim() : null,
  };
}"""


class _Tab:
    """One page on the Game Length tab. park=True holds every filtered
    answer, so the loading line stays up."""

    def __init__(self, mock_server, pw_browser, park=False):
        self.park = park
        self.parked = []
        self.errors: list[str] = []
        mock_server._store["data"] = {}
        self.ctx = pw_browser.new_context(
            ignore_https_errors=True, viewport={"width": 1920, "height": 920})
        page = self.page = self.ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.add_init_script(
            "document.addEventListener('rc:champs-ready', () => {"
            " window.__s144u710Ready = true; });")
        page.on("pageerror", lambda err: self.errors.append(str(err)))
        self.asks = 0
        page.route("**/data/ui_mock/duration_winrate.json", self._answer)
        page.route("**/api/state", lambda route, _request: route.abort())
        page.goto(mock_server.url + "/?ui_mock=1#build-insights",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function("window.__s144u710Ready === true",
                               timeout=10_000)
        page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='duration']",
                               timeout=10_000)
        page.click("#bi-tabs .bi-tab[data-bi-tab='duration']")
        page.wait_for_selector(f"{_MOUNT} .dw-chart", timeout=10_000)
        page.wait_for_function(
            "document.querySelectorAll('#dw-champ-list option').length > 0",
            timeout=10_000)

    def _answer(self, route, _request):
        self.asks += 1
        if self.park and self.asks > 1:
            self.parked.append(route)
            return
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(_NO_CHAMP))

    def type(self, text):
        self.page.focus(_INPUT)
        self.page.keyboard.press("Control+a")
        self.page.keyboard.type(text)
        self.page.keyboard.press("Enter")

    def read(self):
        return self.page.evaluate(_READ)

    def close(self):
        for r in self.parked:
            try:
                r.abort()
            except Exception:  # noqa: BLE001 - page may be gone
                pass
        self.page.close()
        self.ctx.close()
        assert not self.errors, f"JS errors: {self.errors[:3]}"


@pytest.fixture
def tab(mock_server, pw_browser):
    t = _Tab(mock_server, pw_browser)
    try:
        yield t
    finally:
        t.close()


@pytest.fixture
def parked_tab(mock_server, pw_browser):
    t = _Tab(mock_server, pw_browser, park=True)
    try:
        yield t
    finally:
        t.close()


def _wait_caption(tab, name):
    tab.page.wait_for_function(
        "(n) => { const c = document.querySelector("
        "'#bi-duration-mount .dw-caption');"
        " return !!c && c.textContent.includes('your own ' + n + ' ARAM'); }",
        arg=name, timeout=10_000)


def test_datalist_offers_display_names_never_ddragon_ids(tab):
    opts = tab.page.evaluate(_OPTIONS)
    names = _INDEX["nameById"]
    assert len(opts) == len(_INDEX["byId"])
    assert sorted(opts) == sorted(names[s] for s in _INDEX["byId"].values())
    for shown in ("Wukong", "Lee Sin", "Kai'Sa", "Nunu & Willump",
                  "Renata Glasc", "Dr. Mundo", "Bel'Veth"):
        assert shown in opts, shown
    for ddragon_id in ("MonkeyKing", "LeeSin", "Kaisa", "Nunu", "Renata",
                       "DrMundo", "Belveth"):
        assert ddragon_id not in opts, ddragon_id


@pytest.mark.parametrize(("typed", "shown"), [
    ("Wukong", "Wukong"),
    ("Nunu & Willump", "Nunu & Willump"),
    ("Renata Glasc", "Renata Glasc"),
    ("Lee Sin", "Lee Sin"),
    ("kaisa", "Kai'Sa"),
    ("MonkeyKing", "Wukong"),
])
def test_typed_name_filters_and_paints_the_display_name(tab, typed, shown):
    tab.type(typed)
    _wait_caption(tab, shown)
    st = tab.read()
    assert st["filtered"] is True
    assert st["value"] == shown
    assert f"over your own {shown} ARAM games" in st["caption"]


def test_route_gets_the_numeric_id(mock_server, pw_browser):
    # Off the mock path: the live route must be asked &champion=<key>.
    seen = []
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True,
                                 viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    try:
        page.add_init_script(_WS_STUB)
        page.add_init_script(
            "document.addEventListener('rc:champs-ready', () => {"
            " window.__s144u710Ready = true; });")

        def _api(route, request):
            seen.append(request.url)
            body = dict(_NO_CHAMP)
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(body))
        page.route("**/api/duration-winrate*", _api)
        page.goto(mock_server.url + "/#build-insights",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function("window.__s144u710Ready === true",
                               timeout=10_000)
        page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='duration']",
                               timeout=10_000)
        page.click("#bi-tabs .bi-tab[data-bi-tab='duration']")
        page.wait_for_selector(f"{_MOUNT} .dw-chart", timeout=10_000)
        page.focus(_INPUT)
        page.keyboard.type("Wukong")
        page.keyboard.press("Enter")
        page.wait_for_function(
            "() => { const b = document.querySelector("
            "'#bi-duration-mount .dw-champ');"
            " return !!b && b.classList.contains('is-filtered'); }",
            timeout=10_000)
        page.wait_for_timeout(300)
    finally:
        page.close()
        ctx.close()
    assert any(u.endswith("&champion=62") for u in seen), seen


def test_loading_line_names_the_display_name(parked_tab):
    parked_tab.type("Lee Sin")
    parked_tab.page.wait_for_selector(f"{_MOUNT} .dw-loading",
                                      timeout=10_000)
    st = parked_tab.read()
    assert st["value"] == "Lee Sin"
    assert st["loading"] == "Loading Lee Sin ARAM game-length stats..."


def test_unknown_text_keeps_the_all_filter(tab):
    tab.type("Notachampion")
    tab.page.wait_for_timeout(300)
    st = tab.read()
    assert st["filtered"] is False
