"""
tests/snapshot_panels/test_pgr_no_positives_why_render_s144u926.py
Headless render pin for S144-U-926: the Post Game Review "No standout
positives this match" hover note lists only the checks that ran.

The producer half is pinned by
tests/test_pgr_no_positives_why_checks_run_s144u926.py. Here real headless
Chromium paints the shipped ?ui_mock=1 Post Game Review fixtures and reads
the "What went right" column (#lm-qr-right, filled by
web/js/panels/last_match.js _renderQrColumn, which puts the producer's why in
the row's data-tt-html), at 1920x1080 and 1920x920:
  - ARAM Mayhem (queue 2400, store mode ARAM) and URF Brawl (queue 900,
    store mode BRAWL) both paint the filler row; the CS/min>=8 check never
    runs on a non-SR row, so the note never names it.
  - The painted note equals the producer's note for the fixture's own
    match row (the fixture is the producer payload, not hand text).
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parents[2]
MOCKS = ROOT / "web" / "data" / "ui_mock"
FILLER = "No standout positives this match"
_FJS = json.dumps(FILLER)

_READ = """() => {
  const ul = document.getElementById('lm-qr-right');
  const li = ul ? [...ul.querySelectorAll('li')] : [];
  const row = li.find((x) => x.textContent.trim().startsWith(""" + _FJS + """));
  const box = row ? row.getBoundingClientRect() : null;
  return {
    texts: li.map((x) => x.textContent.trim()),
    why: row ? row.getAttribute('data-tt-html') : null,
    visible: !!(box && box.width > 0 && box.height > 0),
  };
}"""


def _paint(mock_server, pw_browser, mode, height):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(() => { const ul = document.getElementById('lm-qr-right');"
            " return !!(ul && [...ul.querySelectorAll('li')].some("
            " (x) => x.textContent.trim().startsWith(" + _FJS + "))); })()",
            timeout=10_000,
        )
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return r


@pytest.mark.parametrize("height", [1080, 920])
@pytest.mark.parametrize("mode", ["mayhem", "brawl"])
def test_non_sr_no_positives_note_never_names_the_farm_check(
        mock_server, pw_browser, mode, height):
    from dashboard.builders_last_match import _compute_quick_review
    fx = json.loads((MOCKS / f"last_match_{mode}.json").read_text(
        encoding="utf-8"))
    assert fx["match"]["mode"] != "SR", fx["match"]["mode"]
    want = _compute_quick_review(fx["match"], [])["right"]
    assert [x["text"] for x in want] == [FILLER], want
    r = _paint(mock_server, pw_browser, mode, height)
    assert r["visible"], r
    assert r["texts"] == [FILLER], r
    assert r["why"] == want[0]["why"], r
    assert "CS/min" not in r["why"], r
    assert "KP>=70%" in r["why"], r
