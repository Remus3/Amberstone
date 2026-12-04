"""S144-U-688: the Post Game Review asks the rubric and WPA routes for the
rewind store's match id, never the match_history row id.

/api/post-game-rubric (the player-snapshot dial) and /api/post-game-wpa
(the phases strip) look the match up in data/rewind_history.db by the
Match-V5 id "<platformId>_<gameId>". last_match.js sent match.id, the
match_history.db ROW id, which that store never holds (measured
2026-12-04: 0 of 354 rows resolve by row id), so the live dial always read
"No grade yet" and the phases strip stayed hidden. The page now sends
match.match_id (the builder's rewind key) and, without one, asks neither
route and paints the empty card. The Review -> button hands Replay the
same key (Replay's rows carry it), and still opens Replay without one.

Headless Chromium through the snapshot harness, the ?ui_mock=1 SR fixture
(both routes are live asks on that page, so the request URL is the pin).
"""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURE = ROOT / "web" / "data" / "ui_mock" / "last_match_sr.json"

_RUBRIC = {
    "ok": True, "match_id": "MOCK_9003", "role": "MIDDLE",
    "total_score": 61.0, "percentile_grade": "B",
    "components": {"kda": 2.0, "cs_per_min": 1.0, "obj_participation": 0.5,
                   "vision": 0.4, "dpm": 1.5},
    "weights_used": {"kda": 1.5, "cs_per_min": 1.2, "obj_participation": 0.8,
                     "vision_score": 0.5, "damage_per_min": 1.0},
}

_LANDED = (
    "document.querySelector('#lm-mode-tag') && "
    "document.querySelector('#lm-mode-tag').textContent.trim() !== '-' && "
    "document.querySelector('#lm-mode-tag').textContent.trim() !== ''"
)


def _open(mock_server, pw_browser, fixture_body: str | None = None):
    from tests.snapshot_panels.conftest import _WS_STUB

    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    asked: dict[str, list[str]] = {"rubric": [], "wpa": []}
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))

    def _rubric(route):
        asked["rubric"].append(route.request.url)
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(_RUBRIC))

    def _wpa(route):
        asked["wpa"].append(route.request.url)
        route.fulfill(status=404, content_type="application/json",
                      body=json.dumps({"ok": False}))

    page.route("**/api/post-game-rubric**", _rubric)
    page.route("**/api/post-game-wpa**", _wpa)
    if fixture_body is not None:
        page.route("**/data/ui_mock/last_match_sr.json",
                   lambda route: route.fulfill(
                       status=200, content_type="application/json",
                       body=fixture_body))
    page.goto(mock_server.url + "/?ui_mock=1&mode=sr#last-match",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(_LANDED, timeout=10_000)
    page.wait_for_selector('[data-testid="player-snapshot"]', timeout=10_000)
    return ctx, page, asked, errors


def _ids(urls: list[str]) -> list[str]:
    return [parse_qs(urlparse(u).query).get("match_id", [""])[0]
            for u in urls]


def test_rubric_and_wpa_ask_for_the_rewind_key(mock_server, pw_browser):
    m = json.loads(FIXTURE.read_text(encoding="utf-8"))["match"]
    want = m["match_id"]
    assert want == f"MOCK_{m['enriched']['game_id']}", want
    ctx, page, asked, errors = _open(mock_server, pw_browser)
    try:
        page.wait_for_function(
            "(document.querySelector('#pgr-snapshot-card .ps-dial-label')"
            " || {}).textContent === 'B'", timeout=10_000)
        page.wait_for_timeout(300)
        assert _ids(asked["rubric"]) == [want], asked["rubric"]
        assert _ids(asked["wpa"]) and set(_ids(asked["wpa"])) == {want}, (
            asked["wpa"])
        assert str(m["id"]) not in _ids(asked["rubric"] + asked["wpa"])
        # The Review -> hand-off stashes the id Replay's rows carry.
        btn = page.locator("#lm-go-to-review")
        assert btn.get_attribute("data-match-id") == want
        assert btn.is_enabled()
        assert errors == [], errors
    finally:
        ctx.close()


def test_no_rewind_key_asks_neither_route(mock_server, pw_browser):
    doc = json.loads(FIXTURE.read_text(encoding="utf-8"))
    doc["match"].pop("match_id", None)
    ctx, page, asked, errors = _open(mock_server, pw_browser, json.dumps(doc))
    try:
        page.wait_for_timeout(800)
        assert asked == {"rubric": [], "wpa": []}, asked
        label = (page.locator("#pgr-snapshot-card .ps-empty-msg")
                 .text_content() or "").strip()
        assert label == "No grade yet", label
        champ = (page.locator("#lm-champion-name").text_content() or "")
        assert champ.strip() == "Ahri", champ
        # Review -> still opens Replay (row id present), with no focus id.
        btn = page.locator("#lm-go-to-review")
        assert btn.get_attribute("data-match-id") == ""
        assert btn.is_enabled()
        assert errors == [], errors
    finally:
        ctx.close()
