"""
tests/snapshot_panels/test_pgr_takeaway_placeholders.py
The Post Game Review takeaway headline never lifts a placeholder line
(session 144, lane uiux, S144-U-504).

THE DEFECT. web/js/panels/last_match.js _pickTakeaway lifts the first real
quick_review line into the headline above the hero: a recurring weakness
(my_chronic, "Fix next game") over a this-match team issue (wrong_team,
"This game") over a standout positive (right, "Strength"). Its
_isTakeawayPlaceholder skipped three of the filler lines
dashboard/builders_last_match.py _compute_quick_review emits when nothing
trips ("Team data unavailable", "No standout positives this match", the
Arena "Team checks do not apply in Arena") but not the other two:
"No chronic pattern detected (yet)" (my_chronic is never empty: the
producer sends this line when no baseline check trips) and "No team-level
red flags this match" (_compute_wrong_team_from_enriched's fallback). So a
game with no chronic pattern headlined "Fix next game: No chronic pattern
detected (yet)" under the warn styling - the ARAM ui_mock fixture, which is
the producer's own payload, painted exactly that above an S-grade game with
four real strengths - and a game whose team checks all passed headlined
"This game: No team-level red flags this match" as a warning.

Pinned here (every placeholder text is taken from the producer, not typed):
  - the producer's five filler lines are the ones the test uses (positive
    control on how they are derived);
  - the ARAM mock headlines its first real strength, "Strength: Top-tier
    performance (S)", with the good styling, at 1920x1080 and 1920x920;
  - a review whose three columns are all producer filler (each of the three
    team-column fillers in turn) shows no headline;
  - a real team line still headlines under a chronic placeholder ("This
    game: <line>", warn), and a real chronic line still wins (SR mock,
    unchanged: "Fix next game: <its chronic line>").
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
MOCK = ROOT / "web" / "data" / "ui_mock"


def _load(mode):
    return json.loads((MOCK / f"last_match_{mode}.json").read_text(
        encoding="utf-8"))


def _fillers():
    """The producer's filler lines, derived by calling it with inputs that
    trip none of its checks."""
    from dashboard.builders_last_match import (
        ARENA_TEAM_ROW,
        _compute_quick_review,
        _compute_wrong_team_from_enriched,
    )
    quiet = {"kills": 0, "deaths": 0, "assists": 0, "cs": 0,
             "cs_per_min": 0.0, "grade": "C", "mode": "SR", "kp_pct": 0}
    qr = _compute_quick_review(quiet, [])
    sr = _load("sr")["match"]
    no_flags = _compute_wrong_team_from_enriched(
        sr["enriched"], sr["kills"], sr["deaths"], sr["assists"])
    return {
        "chronic": qr["my_chronic"],
        "right": qr["right"],
        "team_unavailable": qr["wrong_team"],
        "no_flags": no_flags,
        "arena": [dict(ARENA_TEAM_ROW)],
    }


def test_the_producer_fillers_are_the_expected_lines():
    f = _fillers()
    assert [i["text"] for i in f["chronic"]] == [
        "No chronic pattern detected (yet)"]
    assert [i["text"] for i in f["right"]] == [
        "No standout positives this match"]
    assert [i["text"] for i in f["team_unavailable"]] == [
        "Team data unavailable"]
    assert [i["text"] for i in f["no_flags"]] == [
        "No team-level red flags this match"]
    assert [i["text"] for i in f["arena"]] == [
        "Team checks do not apply in Arena"]
    # The ARAM mock is the producer's payload with both new fillers in it.
    # The no-flags why names the mode's own checks (S144-U-498), so the
    # ARAM line is derived from the ARAM game, and shares the SR text.
    from dashboard.builders_last_match import (
        _compute_wrong_team_from_enriched)
    aram = _load("aram")
    qr = aram["quick_review"]
    m = aram["match"]
    assert qr["my_chronic"] == f["chronic"]
    assert qr["wrong_team"] == _compute_wrong_team_from_enriched(
        m["enriched"], m["kills"], m["deaths"], m["assists"])
    assert [i["text"] for i in qr["wrong_team"]] == [
        i["text"] for i in f["no_flags"]]


_READ = """() => {
  const w = document.getElementById("lm-takeaway");
  const txt = (id) => {
    const el = document.getElementById(id);
    return el ? el.textContent.trim() : null;
  };
  const qr = (id) => Array.from(document.querySelectorAll("#" + id + " > li"))
    .map((li) => li.textContent.trim());
  return {
    hidden: w ? w.hidden : null,
    display: w ? getComputedStyle(w).display : null,
    kind: w ? w.dataset.kind : null,
    label: txt("lm-takeaway-label"),
    text: txt("lm-takeaway-text"),
    title: (() => {
      const el = document.getElementById("lm-takeaway-text");
      return el ? el.getAttribute("title") : null;
    })(),
    qrRight: qr("lm-qr-right"),
    qrWrong: qr("lm-qr-wrong"),
    qrChronic: qr("lm-qr-chronic"),
  };
}"""


def _render(mock_server, pw_browser, mode, body=None, height=920):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    if body is not None:
        payload = json.dumps(body)
        page.route(f"**/data/ui_mock/last_match_{mode}.json*",
                   lambda route: route.fulfill(
                       status=200, content_type="application/json",
                       body=payload))
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#last-match",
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


@pytest.mark.parametrize("height", [1080, 920])
def test_the_aram_mock_headlines_its_first_strength(
        mock_server, pw_browser, height):
    qr = _load("aram")["quick_review"]
    r = _render(mock_server, pw_browser, "aram", height=height)
    # The page painted the producer's columns (positive control).
    assert r["qrChronic"] == [i["text"] for i in qr["my_chronic"]], r
    assert r["qrWrong"] == [i["text"] for i in qr["wrong_team"]], r
    first = qr["right"][0]
    assert r["hidden"] is False and r["display"] != "none", r
    assert (r["label"], r["text"], r["kind"]) == (
        "Strength", first["text"], "good"), r
    assert r["title"] == first["why"], r


@pytest.mark.parametrize("team", ["no_flags", "team_unavailable", "arena"])
def test_an_all_filler_review_shows_no_headline(mock_server, pw_browser,
                                                team):
    f = _fillers()
    fx = _load("sr")
    fx["quick_review"] = {"right": f["right"], "wrong_team": f[team],
                          "my_chronic": f["chronic"]}
    r = _render(mock_server, pw_browser, "sr", body=fx)
    # The served body really is the edited one (positive control).
    assert r["qrWrong"] == [i["text"] for i in f[team]], r
    assert r["qrChronic"] == [i["text"] for i in f["chronic"]], r
    assert r["hidden"] is True and r["display"] == "none", r
    assert r["text"] == "" and r["kind"] == "", r


def test_a_real_team_line_still_headlines_under_a_chronic_filler(
        mock_server, pw_browser):
    f = _fillers()
    team = [{"text": "Lost first blood",
             "why": "The enemy team took first blood."}]
    fx = _load("sr")
    fx["quick_review"] = {"right": f["right"], "wrong_team": f["no_flags"]
                          + team, "my_chronic": f["chronic"]}
    r = _render(mock_server, pw_browser, "sr", body=fx)
    assert (r["label"], r["text"], r["kind"]) == (
        "This game", "Lost first blood", "warn"), r
    assert r["hidden"] is False, r


def test_a_real_chronic_line_still_wins(mock_server, pw_browser):
    chronic = _load("sr")["quick_review"]["my_chronic"][0]
    r = _render(mock_server, pw_browser, "sr")
    assert (r["label"], r["text"], r["kind"]) == (
        "Fix next game", chronic["text"], "warn"), r
