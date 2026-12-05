"""
tests/snapshot_panels/test_user_builds_add_waits_for_pick_s144u752.py

S144-U-752 (s144 uiux): "+ Add build" opens the editor for the champion
the operator just typed, even while the champion list is still on its way.

Since S144-U-711 a committed champion name resolves to its DDragon id
through /api/champions (web/js/main.js `_ubChampionPicked`, which waits on
`_ubChampionsList()`). Until that list is cached every pick waits on the
network, and the list is never cached when /api/champions does not answer.
The Add button opened the form at once (`_userBuildsOpenForm`), reading
`_UB.champion` BEFORE the pending pick had set it. Measured at the lane tip:
- no champion yet: type "Tristana", commit, click "+ Add build" -> the
  status reads "Pick a champion first." and the editor never opens
  (3 of 3 headless runs; this also turned every user-builds read of
  test_theme_swap_reads_settled.py and the whole of
  test_user_builds_rune_tabs.py red, which drive exactly that path);
- a previous champion: the editor opened for the OLD champion, then the
  pick landed and shut it (`_ubChampionPicked` hides the pane on a
  champion change), so the click did nothing visible.

Rule pinned here:
- with a pick still pending, "+ Add build" waits for it to settle, then
  opens the editor for the champion it settled on;
- with no pick pending, "+ Add build" opens the editor in the click's own
  task, as before (focus on the label field, no wait);
- a committed text that is no champion still says "Pick a champion
  first." (the wait does not invent a champion).

Drive path: /?ui_mock=1#user-builds. /api/champions requests are HELD
(page.route without an answer) and released by the test, so the pending
window is deterministic, not a timing guess. The champion answer is the
{id: {name, slug}} shape of dashboard/routes_champions.py built from the
shipped web/data/champions_index.json; the user-builds route answers one
synthetic build (RM-906). Text-first: hidden flags, text content, request
params. No pixels.
"""
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from playwright.sync_api import TimeoutError as PwTimeout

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
    "role": "BOTTOM",
    "runes": {"keystone": "Lethal Tempo", "primary": "Precision",
              "secondary": "Sorcery"},
    "summoner_spells": [4, 7], "items": ["Kraken Slayer"],
    "notes": "", "created_at": 1700000000, "updated_at": 1700000000,
}
_READ = """() => {
  const q = (s) => document.querySelector(s);
  const st = q('#ub-form-status');
  return {
    open: !q('#ub-form-pane').hidden,
    title: q('#ub-form-title').textContent.trim(),
    status: st.hidden ? '' : st.textContent.trim(),
    label: q('#ub-list-label').textContent.trim(),
    focus: document.activeElement ? document.activeElement.id : '',
  };
}"""


class _Page:
    """The User Builds page with every /api/champions request held until
    release(); `answer` is the body a released request gets (None = 503)."""

    def __init__(self, mock_server, pw_browser, answer):
        self.answer = answer
        self.held: list = []
        self.seen = 0      # /api/champions requests held so far
        self._base = 0     # self.seen at the last commit
        self.asks: list[str] = []
        self.errors: list[str] = []
        mock_server._store["data"] = {}
        self.ctx = pw_browser.new_context(
            ignore_https_errors=True, viewport={"width": 1920, "height": 920})
        page = self.page = self.ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.on("pageerror", lambda err: self.errors.append(str(err)))
        page.route("**/api/state", lambda route, _req: route.abort())
        page.route("**/api/champions", self._hold)
        page.route("**/api/sr-draft/user-builds**", self._builds)
        page.goto(mock_server.url + "/?ui_mock=1#user-builds",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "document.querySelector('#ub-count')"
            " && !['-', ''].includes("
            "document.querySelector('#ub-count').textContent.trim())",
            timeout=10_000)

    def _hold(self, route, _request):
        self.seen += 1
        self.held.append(route)

    def _builds(self, route, request):
        champ = parse_qs(urlparse(request.url).query).get("champion", [""])[0]
        self.asks.append(champ)
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps({"champion": champ, "builds": [_BUILD]}))

    def release(self):
        held, self.held = self.held, []
        for route in held:
            if self.answer is None:
                route.fulfill(status=503, content_type="application/json",
                              body="{}")
            else:
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps(self.answer))

    def commit(self, text):
        self._base = self.seen
        self.page.fill("#ub-champion-input", text)
        self.page.dispatch_event("#ub-champion-input", "change")

    def wait_held(self):
        # The commit's OWN /api/champions request is in flight (held), not
        # just the datalist's load request from page boot.
        for _ in range(100):
            if self.seen > self._base:
                return
            self.page.wait_for_timeout(20)
        raise AssertionError("no /api/champions request was held")

    def read(self):
        return self.page.evaluate(_READ)

    def wait_open(self, ms=3_000):
        try:
            self.page.wait_for_function(
                "!document.querySelector('#ub-form-pane').hidden",
                timeout=ms)
        except PwTimeout:
            pass  # read the closed state below; the asserts name it
        # Let a late pick (the defect's close) land before the read.
        self.page.wait_for_timeout(300)
        return self.read()

    def close(self):
        self.page.close()
        self.ctx.close()
        assert not self.errors, f"JS errors: {self.errors[:3]}"


@pytest.fixture
def listed(mock_server, pw_browser):
    p = _Page(mock_server, pw_browser, _CHAMPIONS)
    try:
        yield p
    finally:
        p.close()


@pytest.fixture
def unlisted(mock_server, pw_browser):
    p = _Page(mock_server, pw_browser, None)
    try:
        yield p
    finally:
        p.close()


def test_add_before_the_champion_list_lands_opens_for_the_typed_champion(
        listed):
    listed.commit("tristana")
    listed.wait_held()
    listed.page.click("#ub-add-btn")
    early = listed.read()
    assert early["status"] != "Pick a champion first.", early
    listed.release()
    got = listed.wait_open()
    assert got["open"], got
    assert got["title"] == "Add build", got
    assert got["status"] == "", got
    assert got["label"] == "TRISTANA", got
    assert got["focus"] == "ub-f-label", got
    assert "Tristana" in listed.asks, listed.asks


def test_add_during_a_champion_change_opens_for_the_new_champion(unlisted):
    unlisted.commit("Ahri")
    unlisted.wait_held()
    unlisted.release()
    unlisted.page.wait_for_function(
        "document.querySelector('#ub-list-label').textContent === 'AHRI'",
        timeout=5_000)
    unlisted.commit("Tristana")
    unlisted.wait_held()
    unlisted.page.click("#ub-add-btn")
    unlisted.release()
    got = unlisted.wait_open()
    assert got["open"], got
    assert got["label"] == "TRISTANA", got
    assert got["title"] == "Add build", got
    assert unlisted.asks[-1] == "Tristana", unlisted.asks


def test_add_with_no_pick_pending_opens_in_the_click_task(listed):
    """Control: a settled page opens the editor in the click's own task,
    the label field focused, exactly as before this change."""
    listed.page.wait_for_timeout(100)
    listed.release()
    listed.page.wait_for_function(
        "document.querySelectorAll('#ub-champion-datalist option').length"
        " > 100", timeout=5_000)
    # The list is cached now, so this pick settles with no request.
    listed.commit("Tristana")
    listed.page.wait_for_function(
        "document.querySelector('#ub-list-label').textContent"
        " === 'TRISTANA'", timeout=5_000)
    listed.page.wait_for_timeout(100)
    got = listed.page.evaluate(
        "() => { document.querySelector('#ub-add-btn').click();"
        " return [!document.querySelector('#ub-form-pane').hidden,"
        " document.activeElement && document.activeElement.id]; }")
    assert got == [True, "ub-f-label"], got


def test_a_committed_non_champion_still_asks_for_a_champion(listed):
    listed.commit("Not A Champion")
    listed.wait_held()
    listed.page.click("#ub-add-btn")
    listed.release()
    got = listed.wait_open(ms=1_000)
    assert not got["open"], got
    assert got["status"] == "Pick a champion first.", got
