"""
tests/snapshot_panels/test_health_dot_real_rollup_s144u840.py
S144-U-840 (s144 uiux): the snapshot mock server answers /api/health/all with
the real rollup shape, and the footer health dot names a Daemon Slayer
warm-up in words.

Measured on the parent with this file, ?ui_mock=1#home at 1920x920:
- the mock server answered /api/health/all with the /api/health shape
  (alive / pid / mode / *_mode flags, no status / rc / supervisor / vision /
  daemon_slayer / cost / why), so every snapshot page painted the dot as the
  Y-13 "unknown" ring with "Health: not measured" and five "not read" lines.
  No snapshot page ever painted the dot a real answer gives (the S144-U-829
  report carried this as a FUTURE row);
- dashboard/routes_state.py _serve_health_all builds daemon_slayer as
  {**DS /health, "alive": status == "ok"}, and DS answers /health with
  status "loading" (champions 0, items 0) while its data cache warms up
  (agents/daemon_slayer/server.py _route_health). The dot read that as
  "Daemon Slayer down", the same words as a DS that is not running.

Now the mock server serves HEALTH_ALL_ROLLUP (conftest.py), whose top-level
keys are the keys _serve_health_all writes (pinned below against its source),
and the dot reads a warm-up as "Daemon Slayer starting up". Values are
synthetic (RM-906).
"""
import copy
import json
import re
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB, HEALTH_ALL_ROLLUP

_ROUTES_STATE = (Path(__file__).resolve().parents[2]
                 / "dashboard" / "routes_state.py")


def _served_rollup_keys() -> set[str]:
    src = _ROUTES_STATE.read_text(encoding="utf-8")
    start = src.index("def _serve_health_all(")
    end = src.index("\ndef ", start + 1)
    body = src[start:end]
    keys = set(re.findall(r'rollup\["(\w+)"\]\s*=', body))
    keys |= set(re.findall(r'rollup\s*=\s*\{"(\w+)"', body))
    return keys


def test_the_mock_rollup_carries_every_key_the_route_writes():
    served = _served_rollup_keys()
    # Anchor: an empty parse would pass a subset check vacuously.
    assert {"rc", "vision", "daemon_slayer", "supervisor", "cost", "status",
            "why", "rc_stale"} <= served, served
    assert set(HEALTH_ALL_ROLLUP) == served, (
        sorted(set(HEALTH_ALL_ROLLUP) ^ served))


def test_the_mock_rollup_is_a_green_the_route_would_compute():
    r = HEALTH_ALL_ROLLUP
    assert r["status"] == "green", r["status"]
    assert r["why"] == [], r["why"]
    assert r["rc"]["alive"] is True and r["rc_stale"] is False
    assert r["vision"]["alive"] is True
    assert r["daemon_slayer"]["status"] == "ok"
    assert r["daemon_slayer"]["alive"] is True
    assert r["cost"]["banner"] == "ok"
    assert r["agent6"]["status"] == "green"


def _page(mock_server, pw_browser, payload=None):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    try:
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.clock.install()
        page.add_init_script(_WS_STUB)
        if payload is not None:
            page.route("**/api/health/all", lambda route, _req: route.fulfill(
                status=200, content_type="application/json",
                body=json.dumps(payload)))
        page.goto(mock_server.url + "/?ui_mock=1#home",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function("document.body.dataset.view === 'home'",
                               timeout=10_000)
        page.clock.run_for(1000)
        page.wait_for_function(
            "(() => { const d = document.querySelector('.health-dot');"
            " return !!d && (d.getAttribute('data-tt') || '')"
            "   .startsWith('Health: ') && !d.getAttribute('data-tt')"
            "   .startsWith('Health: checking'); })()", timeout=10_000)
        dot = page.evaluate(
            "(() => { const d = document.querySelector('.health-dot');"
            " return {cls: Array.from(d.classList)"
            "          .filter(c => c !== 'health-dot').sort(),"
            "         tt: d.getAttribute('data-tt') || '',"
            "         label: d.getAttribute('aria-label') || ''}; })()")
        assert not errors, errors[:3]
        return dot
    finally:
        ctx.close()


def test_an_unrouted_page_paints_the_mock_rollup_in_words(
        mock_server, pw_browser):
    dot = _page(mock_server, pw_browser)
    assert dot["cls"] == ["green"], dot
    lines = dot["tt"].split("\n")
    assert lines[0] == "Health: all checks passed", lines
    assert not any("not read" in ln for ln in lines), lines
    assert lines[1].startswith("RC "), lines
    assert any(ln.startswith("Daemon Slayer engine ") for ln in lines), lines
    assert any(ln.startswith("Vision up") for ln in lines), lines
    assert dot["label"] == ". ".join(lines), dot


def test_a_daemon_slayer_warm_up_reads_starting_up_never_down(
        mock_server, pw_browser):
    warm = copy.deepcopy(HEALTH_ALL_ROLLUP)
    # _serve_health_all: {**DS /health, "alive": status == "ok"}, with DS
    # /health while its cache loads (server.py _route_health).
    warm["daemon_slayer"] = {"status": "loading", "engine_version": "1.2.3",
                             "patch": None, "champions": 0, "items": 0,
                             "alive": False}
    warm["status"] = "yellow"
    dot = _page(mock_server, pw_browser, warm)
    assert dot["cls"] == ["yellow"], dot
    lines = dot["tt"].split("\n")
    assert lines[0] == "Health: needs a look", lines
    assert "Daemon Slayer starting up" in lines, lines
    assert "Daemon Slayer down" not in lines, lines
    assert not any(ln.startswith("Engine data") for ln in lines), lines
