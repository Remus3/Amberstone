"""
tests/snapshot_panels/test_analyze_now_says_what_it_did_s144u1041.py
The A shortcut says on screen that Analyze Now is running and how it ended
(s144 lane uiux, S144-U-1041).

Before: A clicked #analyze-now, which is display: none on every view (operator
request 2026-04-29), as is the footer text that names the run. The analyzer ran
for seconds and no word on the page changed, whether it finished, failed or
never answered.
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_VIEWS = ["home", "lobby", "champ-select", "active-match", "last-match",
          "session", "history", "replay", "user-builds", "build-insights",
          "settings"]

_RUNNING = "Analyze Now is running"
_DONE = "Analyze Now is done"
_PARTLY = "Analyze Now is done, but not for every mode"
_FAILED = "Analyze Now gave no result"

_SAYS = """(words) => {
  const t = document.getElementById('keybinds-toast');
  return !!t && t.classList.contains('show') && t.textContent === words
    && getComputedStyle(t).opacity === '1';
}"""

_BOX = """() => {
  const t = document.getElementById('keybinds-toast');
  const r = t.getBoundingClientRect();
  return {
    out: Math.max(-r.top, -r.left, r.bottom - innerHeight, r.right - innerWidth),
    px: parseFloat(getComputedStyle(t).fontSize),
    role: t.getAttribute('role'),
  };
}"""


class _Run:
    """One page. Each POST /api/analyze is held until the test answers it."""

    def __init__(self, page):
        self.page = page
        self.held = []

    def hold(self, route):
        self.held.append(route)

    def press_a(self):
        with self.page.expect_request("**/api/analyze", timeout=5_000):
            self.page.keyboard.press("a")

    def says(self, words):
        self.page.wait_for_function(_SAYS, arg=words, timeout=5_000)

    def answer(self, status=200, body="{}"):
        self.held.pop(0).fulfill(
            status=status, content_type="application/json", body=body)


@pytest.fixture
def open_run(pw_browser, mock_server):
    ctxs, runs, errors = [], [], []

    def _open(view="home", query="ui_mock=1", w=1920, h=920):
        ctx = pw_browser.new_context(viewport={"width": w, "height": h})
        ctxs.append(ctx)
        page = ctx.new_page()
        run = _Run(page)
        runs.append(run)
        page.clock.install()
        page.add_init_script(_WS_STUB)
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.route("**/api/analyze", run.hold)
        page.goto(f"{mock_server.url}/?{query}#{view}",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(v) => document.body.dataset.view === v", arg=view, timeout=10_000)
        return run

    yield _open
    for run in runs:
        for route in run.held:
            route.abort()
    for ctx in ctxs:
        ctx.close()
    assert not errors, errors[:3]


@pytest.mark.parametrize("view", _VIEWS)
def test_every_view_says_the_run_started_and_ended(view, open_run):
    run = open_run(view)
    run.press_a()
    run.says(_RUNNING)
    run.answer()
    run.says(_DONE)


def test_the_overlay_says_it_too(open_run):
    run = open_run("active-match", "overlay=1&ui_mock=1&mode=sr")
    run.press_a()
    run.says(_RUNNING)
    run.answer()
    run.says(_DONE)


_OK = {"rows_scanned": 3}
_SKIP = {"skipped": True, "reason": "mode DB missing"}
_ERR = {"error": "analyze failed - see supervisor log"}


@pytest.mark.parametrize(("status", "body", "words"), [
    (200, json.dumps(_OK), _DONE),
    (200, json.dumps({"per_mode": {"aram": _OK, "arena": _OK}}), _DONE),
    (200, json.dumps({"per_mode": {"aram": _OK, "arena": _SKIP}}), _DONE),
    (200, json.dumps({"per_mode": {"aram": _OK, "arena": _ERR}}), _PARTLY),
    (200, json.dumps({"per_mode": {"aram": _ERR, "arena": _ERR}}), _FAILED),
    (200, json.dumps({"per_mode": {"aram": _SKIP, "arena": _ERR}}), _FAILED),
    (200, json.dumps({"per_mode": {"aram": _SKIP}}), _FAILED),
    (200, json.dumps(_ERR), _FAILED),
    (200, "null", _FAILED),
    (200, "<html>", _FAILED),
    (401, "{}", _FAILED),
    (404, json.dumps({"error": "analyze data not found"}), _FAILED),
    (500, json.dumps({"error": "synthetic raw cause"}), _FAILED),
], ids=["one-mode", "all-modes", "one-mode-has-no-store", "one-mode-failed",
        "every-mode-failed", "none-ran", "every-mode-skipped", "error-body",
        "null", "not-json", "401", "404", "500"])
def test_the_words_match_the_reply(status, body, words, open_run):
    run = open_run()
    run.press_a()
    run.says(_RUNNING)
    run.answer(status, body)
    run.says(words)


def test_the_supervisor_gone_is_not_done(open_run):
    run = open_run()
    run.press_a()
    run.says(_RUNNING)
    run.held.pop(0).abort()
    run.says(_FAILED)


def test_running_stays_up_until_the_answer_and_the_answer_then_fades(open_run):
    run = open_run()
    run.press_a()
    run.says(_RUNNING)
    run.page.clock.run_for(20_000)
    run.says(_RUNNING)
    run.answer()
    run.says(_DONE)
    run.page.clock.run_for(4_000)
    toast = run.page.locator("#keybinds-toast")
    assert toast.text_content() == ""
    assert "show" not in toast.get_attribute("class")


def test_a_run_that_never_answers_ends_and_a_can_start_another(open_run):
    run = open_run()
    run.press_a()
    run.says(_RUNNING)
    run.page.clock.run_for(36_000)
    run.says(_FAILED)
    run.page.clock.run_for(2_000)
    run.press_a()
    run.says(_RUNNING)
    assert len(run.held) == 2


def test_a_second_press_does_not_start_a_second_run(open_run):
    run = open_run()
    run.press_a()
    run.says(_RUNNING)
    run.page.keyboard.press("a")
    run.page.clock.run_for(2_000)
    assert len(run.held) == 1
    run.says(_RUNNING)


def test_the_shortcut_list_and_the_run_take_turns(open_run):
    """One toast: the list opened over a run shows, and the result follows it;
    the list opened over a result is the whole list, and then fades."""
    run = open_run()
    toast = run.page.locator("#keybinds-toast")
    run.press_a()
    run.says(_RUNNING)
    run.page.keyboard.press("?")
    assert "run Analyze Now" in toast.text_content()
    assert _RUNNING not in toast.text_content()
    run.answer()
    run.says(_DONE)
    run.page.keyboard.press("?")
    assert "run Analyze Now" in toast.text_content()
    assert _DONE not in toast.text_content()
    run.page.clock.run_for(16_000)
    assert toast.text_content() == ""


@pytest.mark.parametrize(("w", "h"), [
    (1920, 920), (923, 1280), (960, 460), (360, 640), (320, 256),
])
def test_the_longest_words_are_whole_and_at_the_text_floor(w, h, open_run):
    run = open_run(w=w, h=h)
    run.press_a()
    run.says(_RUNNING)
    run.answer(200, json.dumps({"per_mode": {"aram": _OK, "arena": _ERR}}))
    run.says(_PARTLY)
    got = run.page.evaluate(_BOX)
    assert got["out"] <= 0, got
    assert got["px"] >= 16
    assert got["role"] == "status"
