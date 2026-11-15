"""
tests/snapshot_panels/test_build_insights_champs_late.py
S144-U-412 (s144 uiux): the Build Insights Skills tab draws its champion
icons even when the champion index lands AFTER the table painted.

WHY. _SKILLS_TAB.iconTag (web/js/panels/build_insights.js _champImgTag)
resolves championId -> DDragon slug through CHAMPS.byId, which
web/js/lib/items_index.js hydrates ASYNC from /data/champions_index.json
and announces with the "rc:champs-ready" event. build_insights.js never
listened for it, so a Skills table (and its takeaway rail) painted before
the index arrived kept a name-only row for good: measured headless with the
index request held, 9 rows and 0 icons before the release, still 0 icons
1 s after it (11 with the index on time). Only leaving the tab and coming
back repainted it. duration_winrate.js already re-renders on that event;
this tab did not.

Contract pinned here:
  - with the index on time, every Skills row and both takeaway movers draw
    a champion square from /img/champion/<slug>.png (the positive pin the
    cycle-409 verifier asked for);
  - with the index late, the painted Skills table gains its icons once the
    index lands, with no tab switch;
  - that repaint keeps keyboard focus on the sort header it was on;
  - the event never fetches a tab the user has not opened.

Drive path: /?ui_mock=1#build-insights, fixture
web/data/ui_mock/build_insights_skill.json (231 rows since S144-U-564, the
measured /api/skill-wpa payload).
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB

VIEWPORT = {"width": 1920, "height": 920}
_SKILL_MOCK = "/data/ui_mock/build_insights_skill.json"
_ROWS = 231

_COUNT = """() => {
  const m = document.getElementById('bi-skill-table-mount');
  const rail = document.getElementById('bi-summary-skills');
  return {
    rows: m.querySelectorAll('tbody tr').length,
    rowIcons: m.querySelectorAll('tbody tr img.bi-champ-icon').length,
    railIcons: rail.querySelectorAll('img.bi-champ-icon').length,
    srcs: [...m.querySelectorAll('tbody tr img.bi-champ-icon')]
      .map((i) => i.getAttribute('src')),
  };
}"""

_READY_FLAG = """
document.addEventListener('rc:champs-ready', () => {
  window.__s144u412Ready = true;
});
"""


@pytest.fixture
def open_bi(mock_server, pw_browser):
    made = []

    def _open(hold_index):
        mock_server._store["data"] = {}
        ctx = pw_browser.new_context(ignore_https_errors=True,
                                     viewport=VIEWPORT)
        page = ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.add_init_script(_READY_FLAG)
        errors: list[str] = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        requests: list[str] = []
        page.on("request", lambda req: requests.append(req.url))
        held = []
        if hold_index:
            page.route("**/data/champions_index.json*",
                       lambda route: held.append(route))
        made.append((ctx, errors))
        page.goto(mock_server.url + "/?ui_mock=1#build-insights",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "document.querySelector('#bi-table-mount table.bi-table')"
            " !== null", timeout=10_000)
        return page, held, requests

    yield _open
    for ctx, errors in made:
        ctx.close()
        assert not errors, f"JS errors: {errors[:3]}"


def _open_skills(page):
    page.click('#bi-tabs [data-bi-tab="skills"]')
    page.wait_for_function(
        "document.querySelector('#bi-skill-table-mount table.bi-table')"
        " !== null", timeout=10_000)


def _release(page, held):
    page.wait_for_function("() => true")
    assert len(held) == 1, "the champion index request was not held"
    held[0].continue_()
    page.wait_for_function("window.__s144u412Ready === true",
                           timeout=10_000)


def test_on_time_index_draws_a_champion_square_per_row(open_bi):
    page, _, _ = open_bi(False)
    page.wait_for_function("window.__s144u412Ready === true",
                           timeout=10_000)
    _open_skills(page)
    c = page.evaluate(_COUNT)
    assert c["rows"] == _ROWS, c
    assert c["rowIcons"] == _ROWS, c
    assert c["railIcons"] == 2, c
    # Sona is champion 37 in the fixture; her square resolves by slug.
    assert any(s.endswith("/img/champion/Sona.png") for s in c["srcs"]), c


def test_late_index_repaints_the_painted_skills_table(open_bi):
    page, held, _ = open_bi(True)
    _open_skills(page)
    before = page.evaluate(_COUNT)
    # The table painted name-only while the index was out.
    assert before["rows"] == _ROWS and before["rowIcons"] == 0, before
    _release(page, held)
    page.wait_for_function(
        "document.querySelectorAll("
        "'#bi-skill-table-mount tbody tr img.bi-champ-icon').length === "
        f"{_ROWS}", timeout=5_000)
    after = page.evaluate(_COUNT)
    assert after["rowIcons"] == _ROWS, after
    assert after["railIcons"] == 2, after
    # Still the Skills tab: the repaint did not switch or re-select.
    sel = page.evaluate(
        "document.querySelector('#bi-tabs .bi-tab[aria-selected=\"true\"]')"
        ".dataset.biTab")
    assert sel == "skills"


def test_late_index_repaint_keeps_focus_on_the_sort_header(open_bi):
    page, held, _ = open_bi(True)
    _open_skills(page)
    page.focus('#bi-skill-table-mount th.bi-sortable[data-sort="n"]'
               ' .bi-sort-btn')
    _release(page, held)
    page.wait_for_function(
        "document.querySelectorAll("
        "'#bi-skill-table-mount tbody tr img.bi-champ-icon').length === "
        f"{_ROWS}", timeout=5_000)
    focus = page.evaluate("""() => {
      const a = document.activeElement;
      const th = a && a.closest ? a.closest('th.bi-sortable') : null;
      return {cls: a ? a.className : null,
              sort: th ? th.getAttribute('data-sort') : null,
              inMount: document.getElementById('bi-skill-table-mount')
                .contains(a)};
    }""")
    assert focus == {"cls": "bi-sort-btn", "sort": "n",
                     "inMount": True}, focus


def test_late_index_never_fetches_an_unopened_tab(open_bi):
    page, held, requests = open_bi(True)
    _release(page, held)
    page.wait_for_timeout(300)
    assert not any(_SKILL_MOCK in u for u in requests), requests
    empty = page.evaluate(
        "document.getElementById('bi-skill-table-mount').innerHTML")
    assert empty == ""
