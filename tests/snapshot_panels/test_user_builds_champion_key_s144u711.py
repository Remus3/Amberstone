"""
tests/snapshot_panels/test_user_builds_champion_key_s144u711.py

S144-U-711 (s144 uiux): the User Builds page keys a build on the champion
id champ select asks for, so a build saved for Wukong shows in Wukong's
champ select build chooser.

The page (web/js/main.js, the User Builds view) offers DDragon DISPLAY
names in its datalist (/api/champions `name`) and used to send whatever
the input held as the store key (coaches/sr_user_builds.py keys
`champions[<string>]` verbatim). Champ select asks /api/loadout/list for
the DDragon ID (web/js/panels/champ_select.js `_csChampName`, the value of
CHAMPS.byId), and dashboard/routes_loadout.py folds `list_for(<that id>)`.
For the 21 of 173 champions whose id is not their name ("MonkeyKing" /
"Wukong", "LeeSin" / "Lee Sin", "Leblanc" / "LeBlanc", "Nunu" /
"Nunu & Willump"), and for any name typed in another case ("tristana"),
a build saved here was stored under a key champ select never reads: it
never reached the chooser, silently.

Rule pinned here:
- a typed display name, in any case or spacing, or a typed DDragon id,
  resolves to the DDragon id; every list, add and delete request carries
  that id, never the typed text;
- the page shows the display name: the committed input, the list label,
  the hint and the delete prompt;
- typing does not respell the input mid-word (a typed "Nunu" stays
  "Nunu" while the operator goes on to "Nunu & Willump"); a commit
  (Enter or a datalist pick) shows the display name;
- a committed name that is no champion asks nothing and says so;
- the remembered champion is stored as the id, and a remembered display
  name from before this change still restores to its id;
- when /api/champions does not answer there is nothing to resolve
  against, so the typed text is used as before (degraded, not blank).

Drive path: /?ui_mock=1#user-builds (see test_user_builds_view.py). The
champion route is answered by page.route with the {id: {name, slug}} shape
of dashboard/routes_champions.py built from the shipped
web/data/champions_index.json; the user-builds route is answered by
page.route with one synthetic build, and every request it gets is
recorded. Text-first: request params and bodies, input value, label and
hint text. No pixels. Synthetic builds and ids only (RM-906).
"""
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_INDEX = json.loads((_ROOT / "web" / "data" / "champions_index.json")
                    .read_text(encoding="utf-8"))
_CHAMPIONS = {
    str(cid): {"name": _INDEX["nameById"].get(slug, slug), "slug": slug}
    for cid, slug in _INDEX["byId"].items()
}
_BUILD = {
    "id": "a1b2c3d4", "label": "synthetic test build", "mode": "sr",
    "role": "TOP",
    "runes": {"keystone": "Conqueror", "primary": "Precision",
              "secondary": "Resolve"},
    "summoner_spells": [4, 12], "items": ["Trinity Force"],
    "notes": "", "created_at": 1700000000, "updated_at": 1700000000,
}
_INPUT = "#ub-champion-input"
_READ = """() => ({
  value: document.querySelector('#ub-champion-input').value,
  label: document.querySelector('#ub-list-label').textContent,
  hint: document.querySelector('#ub-hint').textContent,
  count: document.querySelector('#ub-count').textContent,
  rows: document.querySelectorAll('#ub-build-list .ub-build-row').length,
  empty: (document.querySelector('#ub-build-list .home-empty') || {})
    .textContent || '',
  stored: localStorage.getItem('rc-ub-last-champ'),
})"""


class _Page:
    def __init__(self, mock_server, pw_browser, remembered=None,
                 champions=True):
        self.asks: list[str] = []
        self.posts: list[dict] = []
        self.dialogs: list[str] = []
        self.errors: list[str] = []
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
        page.on("dialog", self._dialog)
        page.route("**/api/state", lambda route, _req: route.abort())
        if champions:
            page.route("**/api/champions", lambda route, _req: route.fulfill(
                status=200, content_type="application/json",
                body=json.dumps(_CHAMPIONS)))
        else:
            page.route("**/api/champions", lambda route, _req: route.fulfill(
                status=503, content_type="application/json", body="{}"))
        page.route("**/api/sr-draft/user-builds**", self._builds)
        page.goto(mock_server.url + "/?ui_mock=1#user-builds",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "document.querySelector('#ub-count')"
            " && !['-', ''].includes("
            "document.querySelector('#ub-count').textContent.trim())",
            timeout=10_000)
        if champions:
            page.wait_for_function(
                "document.querySelectorAll('#ub-champion-datalist option')"
                ".length > 100", timeout=10_000)

    def _dialog(self, dialog):
        self.dialogs.append(dialog.message)
        dialog.accept()

    def _builds(self, route, request):
        if request.method == "GET":
            champ = parse_qs(urlparse(request.url).query).get(
                "champion", [""])[0]
            self.asks.append(champ)
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps({"champion": champ,
                                           "builds": [_BUILD]}))
            return
        body = json.loads(request.post_data or "{}")
        self.posts.append(body)
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps({"ok": True, "id": "e5f6a7b8"}))

    def type(self, text, commit=True):
        self.page.focus(_INPUT)
        self.page.keyboard.press("Control+a")
        self.page.keyboard.type(text)
        if commit:
            self.page.keyboard.press("Enter")

    def wait_ask(self, champ):
        self.page.wait_for_function(
            "(c) => document.querySelector('#ub-list-label').textContent"
            " === c", arg=champ, timeout=10_000)

    def settle(self, ms=700):
        # The input handler debounces 300 ms; 700 ms covers it and the
        # routed answer.
        self.page.wait_for_timeout(ms)

    def read(self):
        return self.page.evaluate(_READ)

    def close(self):
        self.page.close()
        self.ctx.close()
        assert not self.errors, f"JS errors: {self.errors[:3]}"


@pytest.fixture
def ub(mock_server, pw_browser):
    p = _Page(mock_server, pw_browser)
    try:
        yield p
    finally:
        p.close()


def test_datalist_offers_display_names(ub):
    """Control: the list already offers display names; the defect was in
    what a picked name keyed."""
    opts = ub.page.evaluate(
        "() => Array.from(document.querySelectorAll("
        "'#ub-champion-datalist option')).map(o => o.value)")
    assert "Wukong" in opts and "Lee Sin" in opts and "LeBlanc" in opts
    assert "MonkeyKing" not in opts and "LeeSin" not in opts
    assert len(opts) == len(_CHAMPIONS)


@pytest.mark.parametrize(("typed", "slug", "name"), [
    ("Wukong", "MonkeyKing", "Wukong"),
    ("lee sin", "LeeSin", "Lee Sin"),
    ("MonkeyKing", "MonkeyKing", "Wukong"),
    ("leblanc", "Leblanc", "LeBlanc"),
    ("Nunu & Willump", "Nunu", "Nunu & Willump"),
    ("kaisa", "Kaisa", "Kai'Sa"),
    ("tristana", "Tristana", "Tristana"),
])
def test_a_typed_champion_keys_the_ddragon_id(ub, typed, slug, name):
    ub.type(typed)
    ub.wait_ask(name.upper())
    ub.settle()
    r = ub.read()
    assert ub.asks and set(ub.asks) == {slug}, (
        f"typed {typed!r}: asked {ub.asks}, want only {slug!r}")
    assert r["value"] == name
    assert r["label"] == name.upper()
    assert r["hint"].endswith(f"profiles for {name}.")
    assert r["rows"] == 1
    assert r["stored"] == slug


def test_add_posts_the_ddragon_id(ub):
    ub.type("Lee Sin")
    ub.wait_ask("LEE SIN")
    ub.page.click("#ub-add-btn")
    ub.page.fill("#ub-f-label", "synthetic add")
    ub.page.fill("#ub-f-items", "Trinity Force")
    ub.page.click("#ub-form-save")
    ub.page.wait_for_function("() => true")
    ub.settle(500)
    adds = [p for p in ub.posts if p.get("action") == "add"]
    assert len(adds) == 1, ub.posts
    assert adds[0]["champion"] == "LeeSin"


def test_delete_posts_the_ddragon_id_and_names_the_champion(ub):
    ub.type("Wukong")
    ub.wait_ask("WUKONG")
    ub.page.wait_for_selector("#ub-build-list .ub-build-row .ub-btn-danger")
    ub.page.click("#ub-build-list .ub-build-row .ub-btn-danger")
    ub.settle(500)
    dels = [p for p in ub.posts if p.get("action") == "delete"]
    assert len(dels) == 1, ub.posts
    assert dels[0]["champion"] == "MonkeyKing"
    assert dels[0]["id"] == _BUILD["id"]
    assert ub.dialogs and ub.dialogs[0].endswith("for Wukong?"), ub.dialogs


def test_typing_does_not_respell_mid_word(ub):
    ub.type("Nunu", commit=False)
    ub.settle()
    assert ub.read()["value"] == "Nunu"
    ub.page.keyboard.type(" & Willump")
    ub.page.keyboard.press("Enter")
    ub.wait_ask("NUNU & WILLUMP")
    ub.settle()
    r = ub.read()
    assert r["value"] == "Nunu & Willump"
    assert ub.asks and set(ub.asks) == {"Nunu"}, ub.asks


def test_a_name_that_is_no_champion_asks_nothing(ub):
    ub.type("Wukong")
    ub.wait_ask("WUKONG")
    asked = len(ub.asks)
    ub.type("Notachampion")
    ub.settle()
    r = ub.read()
    assert len(ub.asks) == asked, ub.asks[asked:]
    assert r["label"] == "No champion selected"
    assert r["count"] == "-"
    assert r["rows"] == 0
    assert "Notachampion" in r["hint"]
    assert "No champion is named" in r["hint"]
    assert r["stored"] == "MonkeyKing"
    ub.page.click("#ub-add-btn")
    assert ub.page.evaluate(
        "document.querySelector('#ub-form-pane').hidden") is True


def test_a_remembered_display_name_restores_to_its_id(mock_server,
                                                       pw_browser):
    p = _Page(mock_server, pw_browser, remembered="Lee Sin")
    try:
        p.wait_ask("LEE SIN")
        p.settle()
        r = p.read()
        assert p.asks and set(p.asks) == {"LeeSin"}, p.asks
        assert r["value"] == "Lee Sin"
        assert r["stored"] == "LeeSin"
    finally:
        p.close()


def test_a_remembered_id_restores_with_its_name(mock_server, pw_browser):
    p = _Page(mock_server, pw_browser, remembered="MonkeyKing")
    try:
        p.wait_ask("WUKONG")
        p.settle()
        assert set(p.asks) == {"MonkeyKing"}, p.asks
        assert p.read()["value"] == "Wukong"
    finally:
        p.close()


def test_without_the_champion_list_the_typed_text_is_used(mock_server,
                                                          pw_browser):
    """Degraded control: no /api/champions answer, nothing to resolve
    against, so the page keeps working on the typed text."""
    p = _Page(mock_server, pw_browser, champions=False)
    try:
        p.type("Tristana")
        p.wait_ask("TRISTANA")
        p.settle()
        assert set(p.asks) == {"Tristana"}, p.asks
        assert p.read()["value"] == "Tristana"
    finally:
        p.close()
