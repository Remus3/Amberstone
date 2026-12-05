"""
tests/snapshot_panels/test_user_builds_mock_form_beats_restore_s144u716.py

S144-U-716 (s144 uiux): the User Builds audit hook ?ub_form=mock opens
its editor on the mock fixture's champion, and the page names that
champion, whichever of the hook and the remembered-champion restore
lands first.

The page (web/js/main.js, the User Builds view) restores the remembered
champion (localStorage "rc-ub-last-champ") through _ubChampionPicked,
which drops a resolution older than the newest pick (_UB.pickSeq,
S144-U-711). The ?ub_form=mock hook set _UB.champion from
web/data/ui_mock/user_builds.json without taking a pick number, so:

- restore slower than the hook (the /api/champions answer arrives after
  the editor opened): the restore was still the newest pick, changed the
  champion to the remembered one and CLOSED the editor the hook had just
  opened;
- restore faster than the hook: the editor's own list repaint
  (_userBuildsOpenForm) re-keyed the list on the fixture champion, but
  the champion input still named the remembered one, so the page showed
  one champion in the field a Save is keyed by and another in the list
  and editor; with nothing remembered the input stayed empty while the
  editor edited the fixture champion's build.

Rule pinned here:
- the hook is the newest pick: a restore still in flight is dropped, so
  the editor stays open on the fixture build, nothing is asked for the
  remembered champion, and the remembered champion is not overwritten;
- the input, the list label and the last list ask all name the champion
  the editor edits, whether a restore landed first or nothing was
  remembered.

Drive path: /?ui_mock=1&ub_form=mock#user-builds (the hook's own URL,
see test_user_builds_editor_title_clamp.py). /api/champions is answered
by page.route with the {id: {name, slug}} shape of
dashboard/routes_champions.py built from the shipped
web/data/champions_index.json; the race is forced by holding either that
answer or the fixture answer until the other side has landed. Text-first:
request params, input value, label text, editor title. No pixels.
Synthetic build and ids only (RM-906).
"""
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_INDEX = json.loads((_ROOT / "web" / "data" / "champions_index.json")
                    .read_text(encoding="utf-8"))
_CHAMPIONS = {
    str(cid): {"name": _INDEX["nameById"].get(slug, slug), "slug": slug}
    for cid, slug in _INDEX["byId"].items()
}
_FIXTURE = (_ROOT / "web" / "data" / "ui_mock" / "user_builds.json"
            ).read_text(encoding="utf-8")
_MOCK = json.loads(_FIXTURE)
_MOCK_CHAMP = _MOCK["champion"]
_MOCK_TITLE = "Edit build: " + _MOCK["builds"][0]["label"].strip()
_REMEMBERED = "Vayne"
_BUILD = {
    "id": "a1b2c3d4", "label": "synthetic test build", "mode": "sr",
    "role": "BOTTOM",
    "runes": {"keystone": "Conqueror", "primary": "Precision",
              "secondary": "Resolve"},
    "summoner_spells": [4, 7], "items": ["Trinity Force"],
    "notes": "", "created_at": 1700000000, "updated_at": 1700000000,
}
_READ = """() => ({
  value: document.querySelector('#ub-champion-input').value,
  label: document.querySelector('#ub-list-label').textContent,
  open: !document.getElementById('ub-form-pane').hidden,
  title: document.getElementById('ub-form-title').textContent,
  field: document.getElementById('ub-f-label').value,
  stored: localStorage.getItem('rc-ub-last-champ'),
})"""
_EDITOR_OPEN = (
    "() => !document.getElementById('ub-form-pane').hidden"
    " && document.getElementById('ub-f-label').value")


class _Page:
    """One ?ui_mock=1&ub_form=mock page. hold="champions" holds every
    /api/champions answer, hold="fixture" every fixture answer, until
    release() fulfils them."""

    def __init__(self, mock_server, pw_browser, remembered, hold):
        self.asks: list[str] = []
        self.errors: list[str] = []
        self.held: list = []
        self.hold = hold
        mock_server._store["data"] = {}
        self.ctx = pw_browser.new_context(
            ignore_https_errors=True, viewport={"width": 1920, "height": 920})
        page = self.page = self.ctx.new_page()
        page.add_init_script(_WS_STUB)
        if remembered is not None:
            page.add_init_script(
                "try { localStorage.setItem('rc-ub-last-champ', "
                + json.dumps(remembered) + "); } catch (_) {}")
        page.on("pageerror", lambda err: self.errors.append(str(err)))
        page.on("dialog", lambda d: d.dismiss())
        page.route("**/api/state", lambda route, _req: route.abort())
        page.route("**/api/champions", self._champions)
        page.route("**/data/ui_mock/user_builds.json", self._fixture)
        page.route("**/api/sr-draft/user-builds**", self._builds)
        page.goto(mock_server.url + "/?ui_mock=1&ub_form=mock#user-builds",
                  wait_until="domcontentloaded", timeout=15_000)

    def _champions(self, route, _req):
        if self.hold == "champions":
            self.held.append(("champions", route))
            return
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(_CHAMPIONS))

    def _fixture(self, route, _req):
        if self.hold == "fixture":
            self.held.append(("fixture", route))
            return
        route.fulfill(status=200, content_type="application/json",
                      body=_FIXTURE)

    def _builds(self, route, request):
        champ = parse_qs(urlparse(request.url).query).get(
            "champion", [""])[0]
        self.asks.append(champ)
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps({"champion": champ,
                                       "builds": [_BUILD]}))

    def release(self):
        self.hold = None
        held, self.held = self.held, []
        for kind, route in held:
            body = json.dumps(_CHAMPIONS) if kind == "champions" else _FIXTURE
            route.fulfill(status=200, content_type="application/json",
                          body=body)

    def read(self):
        return self.page.evaluate(_READ)

    def close(self):
        self.page.close()
        self.ctx.close()
        assert not self.errors, f"JS errors: {self.errors[:3]}"


def test_a_slow_restore_never_closes_the_mock_editor(mock_server, pw_browser):
    ub = _Page(mock_server, pw_browser, _REMEMBERED, hold="champions")
    try:
        ub.page.wait_for_function(_EDITOR_OPEN, timeout=12_000)
        assert ub.held, "the /api/champions answer was never asked"
        ub.release()
        # The restore resolves on the champion list; give it, a list ask
        # and a repaint time to land.
        ub.page.wait_for_function(
            "document.querySelectorAll('#ub-champion-datalist option')"
            ".length > 100", timeout=10_000)
        ub.page.wait_for_timeout(700)
        got = ub.read()
        assert got["open"], f"the restore closed the mock editor: {got}"
        assert got["title"] == _MOCK_TITLE, got
        assert got["value"] == _MOCK_CHAMP, got
        assert _REMEMBERED not in ub.asks, (
            f"the dropped restore still asked for {_REMEMBERED}: {ub.asks}")
        assert got["stored"] == _REMEMBERED, (
            f"the mock hook overwrote the remembered champion: {got}")
    finally:
        ub.close()


def test_a_landed_restore_is_rekeyed_to_the_mock_champion(mock_server,
                                                          pw_browser):
    ub = _Page(mock_server, pw_browser, _REMEMBERED, hold="fixture")
    try:
        want = _REMEMBERED.upper()
        ub.page.wait_for_function(
            "(c) => document.querySelector('#ub-list-label').textContent"
            " === c", arg=want, timeout=12_000)
        assert ub.held, "the mock fixture was never asked"
        ub.release()
        ub.page.wait_for_function(_EDITOR_OPEN, timeout=12_000)
        ub.page.wait_for_function(
            "(c) => document.querySelector('#ub-list-label').textContent"
            " === c", arg=_MOCK_CHAMP.upper(), timeout=5_000)
        ub.page.wait_for_timeout(300)
        got = ub.read()
        assert got["open"] and got["title"] == _MOCK_TITLE, got
        assert got["value"] == _MOCK_CHAMP, (
            f"the editor edits {_MOCK_CHAMP} but the input names: {got}")
        assert got["label"] == _MOCK_CHAMP.upper(), got
        assert ub.asks and ub.asks[-1] == _MOCK_CHAMP, ub.asks
    finally:
        ub.close()


def test_with_nothing_remembered_the_input_names_the_edited_champion(
        mock_server, pw_browser):
    ub = _Page(mock_server, pw_browser, None, hold=None)
    try:
        ub.page.wait_for_function(_EDITOR_OPEN, timeout=12_000)
        ub.page.wait_for_function(
            "(c) => document.querySelector('#ub-list-label').textContent"
            " === c", arg=_MOCK_CHAMP.upper(), timeout=5_000)
        ub.page.wait_for_timeout(300)
        got = ub.read()
        assert got["title"] == _MOCK_TITLE, got
        assert got["value"] == _MOCK_CHAMP, (
            f"the editor edits {_MOCK_CHAMP} but the input names: {got}")
        assert got["stored"] is None, (
            f"the mock hook wrote a remembered champion: {got}")
        assert ub.asks == [_MOCK_CHAMP], ub.asks
    finally:
        ub.close()
