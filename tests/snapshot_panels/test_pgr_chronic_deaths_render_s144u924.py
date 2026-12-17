"""
tests/snapshot_panels/test_pgr_chronic_deaths_render_s144u924.py
The Post Game Review paints the per-mode "Deaths above your <mode> average"
line (session 144, lane uiux, S144-U-924).

dashboard/builders_last_match.py _compute_quick_review now takes the deaths
median over the window's games of this game's own store mode word, and the
line names the mode ("SR", "ARAM", "Arena", "rotating-mode"). The pure
producer behaviour is pinned in tests/test_pgr_chronic_deaths_family_s144u924.py;
this file pins the render: headless Chromium over the ?ui_mock=1 SR Post
Game Review at the 1920x920 baseline (Chrome chrome present), with the
mock's quick_review replaced by the producer's own output for an SR spike
after an ARAM run and for the longest label (rotating-mode). Every line is
taken from the producer, never typed. Checked: the "Fix next game" column
lists the line, the takeaway headline lifts it ("Fix next game", warn) with
the producer's why as its title, neither the line nor the page overflows
horizontally, and the line paints at or above the 16px --fs-xs floor.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
MOCK = ROOT / "web" / "data" / "ui_mock"


def _row(mode, deaths):
    return {"mode": mode, "grade": "B", "kills": 3, "deaths": deaths,
            "assists": 5, "cs": 0, "cs_per_min": 0.0}


def _review(mode, deaths, history):
    from dashboard.builders_last_match import _compute_quick_review
    return _compute_quick_review(_row(mode, deaths), history)


CASES = {
    # An SR spike after an ARAM run: the mixed median (12) hid it.
    "sr_after_aram": ("SR", 11, [_row("ARAM", 12)] * 15
                      + [_row("SR", 6)] * 5),
    # The longest mode label the line can carry.
    "rotating_mode": ("BRAWL", 12, [_row("BRAWL", 6)] * 5),
}

_READ = """() => {
  const txt = (id) => {
    const el = document.getElementById(id);
    return el ? el.textContent.trim() : null;
  };
  const items = Array.from(document.querySelectorAll("#lm-qr-chronic > li"));
  const t = document.getElementById("lm-takeaway-text");
  const w = document.getElementById("lm-takeaway");
  return {
    chronic: items.map((li) => li.textContent.trim()),
    overflowing: items.filter((li) => li.scrollWidth > li.clientWidth + 1)
      .map((li) => li.textContent.trim()),
    pageScrollX: document.documentElement.scrollWidth
      > document.documentElement.clientWidth,
    fontPx: items.length ? parseFloat(getComputedStyle(items[0]).fontSize)
      : null,
    visible: items.length ? items[0].getBoundingClientRect().height > 0
      : null,
    label: txt("lm-takeaway-label"),
    text: txt("lm-takeaway-text"),
    title: t ? t.getAttribute("title") : null,
    kind: w ? w.dataset.kind : null,
    hidden: w ? w.hidden : null,
  };
}"""


def _render(mock_server, pw_browser, body):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    payload = json.dumps(body)
    page.route("**/data/ui_mock/last_match_sr.json*",
               lambda route: route.fulfill(
                   status=200, content_type="application/json",
                   body=payload))
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(() => { const t = document.getElementById('lm-mode-tag');"
            " const v = t ? t.textContent.trim() : '';"
            " return v !== '' && v !== '-'; })()",
            timeout=10_000,
        )
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return r


def test_the_producer_draws_the_per_mode_lines():
    # Positive control: the inputs really trip the line.
    for mode, deaths, history in CASES.values():
        texts = [i["text"] for i in _review(mode, deaths, history)
                 ["my_chronic"]]
        assert texts and texts[0].startswith("Deaths above your "), texts


@pytest.mark.parametrize("case", sorted(CASES))
def test_the_review_paints_the_per_mode_line(mock_server, pw_browser, case):
    mode, deaths, history = CASES[case]
    qr = _review(mode, deaths, history)
    fx = json.loads((MOCK / "last_match_sr.json").read_text(
        encoding="utf-8"))
    fx["quick_review"]["my_chronic"] = qr["my_chronic"]
    r = _render(mock_server, pw_browser, fx)
    line = qr["my_chronic"][0]
    assert r["chronic"] == [i["text"] for i in qr["my_chronic"]], r
    assert r["hidden"] is False, r
    assert (r["label"], r["text"], r["kind"]) == (
        "Fix next game", line["text"], "warn"), r
    assert r["title"] == line["why"], r
    assert r["overflowing"] == [], r
    assert r["pageScrollX"] is False, r
    # Typography floor (--fs-xs, 16px) and a painted box, by computed value.
    assert r["fontPx"] is not None and r["fontPx"] >= 16, r
    assert r["visible"] is True, r
