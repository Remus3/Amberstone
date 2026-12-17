"""
tests/snapshot_panels/test_health_dot_words_s144u829.py
S144-U-829 (s144 uiux): the footer health dot's tooltip says the verdict and
each sub-probe in words, and says "not read" for a block it could not read,
never a "?" placeholder, a raw key ("pid", "run_id", "no-lock",
"daemon_slayer") or a default that reads as a value.

Measured on the parent with this file, ?ui_mock=1#home at 1920x920, the
dot painted from web/js/main.js refreshHealth:
- the snapshot mock server answers /api/health/all with the /api/health
  shape (no rc / supervisor / cost blocks), and the tooltip read
  "RC ? (pid ?)" / "supervisor pid ? . run_id ? . no-lock" / "vision down" /
  "DS engine DOWN" / "cost $0.00 . ok";
- a served supervisor {"error": ...} (an unreadable lock file) read
  "no-lock", and a served cost {"error": ...} read "cost $0.00 . ok";
- the green / yellow / red verdict was colour only, with no words;
- `why` named the raw keys "unmeasured: daemon_slayer, rc_fatal".

The view logic is web/js/lib/health_dot_text.js (unit test beside it); this
file pins what the page paints. Values are synthetic (RM-906).
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_GREEN = {
    "status": "green",
    "rc_version": "9.8.7",
    "rc": {"alive": True, "pid": 4242},
    "supervisor": {"pid": 4141, "run_id": "abcdef0123456",
                   "oslock_present": True},
    "vision": {"alive": True, "uptime_s": 600},
    "daemon_slayer": {"alive": True, "engine_version": "1.2.3",
                      "items": 1234, "champions": 172},
    "cost": {"today_usd": 0.5, "banner": "ok"},
    "agent6": {"status": "green"},
    "why": [],
}

# The /api/health shape, which the snapshot mock server gave /api/health/all
# until S144-U-840 (it now serves conftest.py HEALTH_ALL_ROLLUP).
_HEALTH_SHAPE = {
    "alive": True, "pid": 9999, "mode": "client", "has_game": False,
    "aram_mode": False, "arena_mode": False, "brawl_mode": False,
    "tft_mode": False, "last_reload_ok": True,
}

_ERRORED = {
    "status": "yellow",
    "rc_version": "9.8.7",
    "rc": {"alive": True, "pid": 4242},
    "supervisor": {"error": "internal error"},
    "vision": {"alive": True, "uptime_s": 30},
    "daemon_slayer": {"alive": False, "error": "internal error"},
    "cost": {"error": "internal error"},
    "agent6": {"error": "internal error", "status": "unknown"},
    "why": ["daemon_slayer", "supervisor", "cost", "agent6", "rc_fatal"],
}

_RED = {
    "status": "red",
    "rc_version": "9.8.7",
    "rc": {"alive": False, "pid": 4242},
    "rc_stale": True,
    "rc_heartbeat_age_s": 312.4,
    "supervisor": {"pid": 4141, "run_id": "abcdef0123456",
                   "oslock_present": False},
    "vision": {"alive": False, "error": "internal error"},
    "daemon_slayer": {"alive": True, "engine_version": "1.2.3",
                      "items": 1234, "champions": 172},
    "cost": {"today_usd": 12.0, "banner": "over"},
    "agent6": {"status": "yellow"},
    "why": ["vision"],
}

_RAW = ("?", "pid", "run_id", "no-lock", "DOWN", "daemon_slayer",
        "rc_fatal", "agent6", "unmeasured", "\u00b7")


def _paint(mock_server, pw_browser, payload):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    try:
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.clock.install()
        page.add_init_script(_WS_STUB)
        page.route("**/api/health/all", lambda route, _req: route.fulfill(
            status=200, content_type="application/json",
            body=json.dumps(payload)))
        page.goto(mock_server.url + "/?ui_mock=1#home",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function("document.body.dataset.view === 'home'",
                               timeout=10_000)
        page.clock.run_for(1000)
        page.wait_for_timeout(400)
        dot = page.evaluate(
            "(() => { const d = document.querySelector('.health-dot');"
            " if (!d) return null;"
            " return {cls: Array.from(d.classList)"
            "          .filter(c => c !== 'health-dot').sort(),"
            "         tt: d.getAttribute('data-tt') || '',"
            "         title: d.getAttribute('title') || '',"
            "         role: d.getAttribute('role') || '',"
            "         label: d.getAttribute('aria-label') || ''}; })()")
        assert not errors, errors[:3]
        assert dot is not None, "the footer health dot was never inserted"
        return dot
    finally:
        ctx.close()


def _lines(dot):
    return dot["tt"].split("\n")


def _no_raw(dot):
    for tok in _RAW:
        assert tok not in dot["tt"], (tok, dot["tt"])


def test_a_full_green_answer_reads_in_words(mock_server, pw_browser):
    dot = _paint(mock_server, pw_browser, _GREEN)
    assert dot["cls"] == ["green"], dot
    assert _lines(dot) == [
        "Health: all checks passed",
        "RC 9.8.7, process 4242",
        "Supervisor process 4141, run abcdef01",
        "Supervisor OS lock: held",
        "Vision up for 10 min",
        "Daemon Slayer engine 1.2.3 up",
        "Engine data: 1,234 items, 172 champions",
        "Claude cost today $0.50",
    ], dot["tt"]
    _no_raw(dot)


def test_the_health_shape_answer_reads_not_read_never_a_placeholder(
        mock_server, pw_browser):
    dot = _paint(mock_server, pw_browser, _HEALTH_SHAPE)
    # No status in the answer: the Y-13 ring, never a guessed yellow.
    assert dot["cls"] == ["unknown"], dot
    assert _lines(dot) == [
        "Health: not measured",
        "RC: not read",
        "Supervisor: not read",
        "Vision: not read",
        "Daemon Slayer: not read",
        "Claude cost today: not read",
    ], dot["tt"]
    _no_raw(dot)


def test_an_errored_block_reads_not_read_never_a_default_value(
        mock_server, pw_browser):
    dot = _paint(mock_server, pw_browser, _ERRORED)
    assert dot["cls"] == ["yellow"], dot
    lines = _lines(dot)
    assert lines[0] == "Health: needs a look", lines
    assert "Supervisor: not read" in lines, lines
    assert "Claude cost today: not read" in lines, lines
    assert "Daemon Slayer down" in lines, lines
    assert "Vision up" in lines, lines
    assert lines[-1] == ("Not measured: Daemon Slayer, supervisor, "
                         "Claude cost, audit agent, RC crash record"), lines
    assert not any("lock" in ln for ln in lines), lines
    _no_raw(dot)


def test_a_red_answer_names_what_failed(mock_server, pw_browser):
    dot = _paint(mock_server, pw_browser, _RED)
    assert dot["cls"] == ["red"], dot
    assert _lines(dot) == [
        "Health: RC or vision failed",
        "RC not running",
        "RC heartbeat 312 s old",
        "Supervisor process 4141, run abcdef01",
        "Supervisor OS lock: not held",
        "Vision down",
        "Daemon Slayer engine 1.2.3 up",
        "Engine data: 1,234 items, 172 champions",
        "Claude cost today $12.00, over budget",
        "Audit agent: last two runs failed",
        "Not measured: vision",
    ], dot["tt"]
    _no_raw(dot)


@pytest.mark.parametrize("payload", [_GREEN, _HEALTH_SHAPE, _RED])
def test_the_dot_carries_its_words_as_a_named_image(mock_server, pw_browser,
                                                    payload):
    dot = _paint(mock_server, pw_browser, payload)
    assert dot["role"] == "img", dot
    assert dot["label"] == ". ".join(_lines(dot)), dot
    assert dot["label"].startswith("Health: "), dot
