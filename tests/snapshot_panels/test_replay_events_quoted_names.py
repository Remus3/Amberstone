"""
tests/snapshot_panels/test_replay_events_quoted_names.py
S144-U-554 (s144 uiux, the replay_events.js half of S144-U-553): the
Replay Timeline ribbon (#replay-events-list, web/js/panels/
replay_events.js) writes each actor / victim chip's summoner name into
its title="" verbatim, in real headless Chromium.

WHY. The module's _escHtml (innerHTML of a textContent node) escaped
& < > but not the double quote, and its output lands inside the
double-quoted title="" of the actor and victim chips ("<name> (P<pid>)"):
a name holding a quote was cut short at it and the rest spilled into
stray attributes of the chip span (the S144-U-535 / S144-U-536 defect of
pgr_build_wpa.js and pgr_loadout.js). MEASURED red on the prior module.

Drive path: /?ui_mock=1#replay with web/data/ui_mock/replay.json routed
to a copy whose first match's first event (a Jax -> Teemo kill) names
both players with quotes and markup; every other row is the committed
fixture (the positive controls). The names are synthetic; no game, match
or player id is used. Portrait requests are answered 404 so the test never
reaches a CDN. The same read covers the 5-phase audit numbers at
1920x1080 and 1920x920.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_FIXTURE = (Path(__file__).resolve().parents[2]
            / "web" / "data" / "ui_mock" / "replay.json")

_Q_ACTOR = 'Top "Gap" <b>&'
_Q_VICTIM = "Blind \"Pick\" '99'"


def _quoted_fixture():
    data = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    first = data["matches"][0]["events"][0]
    assert first["type"] == "CHAMPION_KILL" and first.get("victim"), first
    first["actor_name"] = _Q_ACTOR
    first["victim_name"] = _Q_VICTIM
    return data


_READ = """() => {
  const list = document.getElementById('replay-events-list');
  const chip = (n) => n ? {
    attrs: Array.from(n.attributes).map((a) => a.name).sort(),
    title: n.getAttribute('title'),
    text: n.textContent.trim(),
    kids: Array.from(n.children).map((k) => k.tagName.toLowerCase()),
  } : null;
  const rows = Array.from(list.querySelectorAll('.replay-events-row'));
  const lst = getComputedStyle(list);
  return {
    items: list.children.length,
    rows: rows.map((b) => ({
      actor: chip(b.querySelector('.replay-events-actor')),
      victim: chip(b.querySelector('.replay-events-victim')),
      over: b.scrollWidth - b.clientWidth,
    })),
    stray: list.querySelectorAll('*').length
      - list.querySelectorAll(
        'li.replay-events-item, .replay-events-row, .replay-events-clock,'
        + ' .replay-events-label, .replay-events-actor,'
        + ' .replay-events-victim, .replay-events-portrait,'
        + ' .replay-events-chip-text').length,
    page: document.documentElement.scrollWidth
      - document.documentElement.clientWidth,
    list: list.scrollWidth - list.clientWidth,
    fonts: Array.from(list.querySelectorAll(
      '.replay-events-clock, .replay-events-label, .replay-events-chip-text'))
      .map((n) => parseFloat(getComputedStyle(n).fontSize)),
    listFont: parseFloat(lst.fontSize),
  };
}"""


def _render(mock_server, pw_browser, height):
    body = json.dumps(_quoted_fixture())
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/data/ui_mock/replay.json",
               lambda r: r.fulfill(status=200, content_type="application/json",
                                   body=body))
    page.route("**/data/ddragon/**", lambda r: r.fulfill(status=404, body=""))
    page.route("https://ddragon.leagueoflegends.com/**",
               lambda r: r.fulfill(status=404, body=""))
    try:
        page.goto(mock_server.url + "/?ui_mock=1#replay",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector("#replay-match-list .replay-match-row",
                               timeout=10_000)
        page.click("#replay-match-list .replay-match-row")
        page.wait_for_function(
            "() => document.querySelectorAll('.replay-events-row').length"
            " > 0", timeout=10_000)
        page.wait_for_timeout(300)
        read = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    return read, errors


@pytest.mark.parametrize("height", [1080, 920])
def test_replay_events_chip_names_reach_their_titles_verbatim(
        mock_server, pw_browser, height):
    read, errors = _render(mock_server, pw_browser, height)
    assert not errors, errors[:3]
    fixture = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    events = fixture["matches"][0]["events"]
    assert read["items"] == len(events) == len(read["rows"]), read["items"]
    assert read["stray"] == 0, read

    # The quoted row: both chips keep their whole title and one span.
    first = read["rows"][0]
    assert first["actor"]["title"] == f"{_Q_ACTOR} (P1)", first
    assert first["victim"]["title"] == f"{_Q_VICTIM} (P6)", first
    for side in (first["actor"], first["victim"]):
        assert side["attrs"] == ["class", "title"], side
        assert side["kids"] == ["img", "span"], side
    assert first["actor"]["text"] == "Jax", first
    assert first["victim"]["text"] == "vs Teemo", first

    # Every other chip carries exactly its fixture name and pid.
    for row, ev in zip(read["rows"][1:], events[1:]):
        for side, who in (("actor", "actor"), ("victim", "victim")):
            pid = ev.get(who)
            chip = row[side]
            if not pid:
                assert chip["attrs"] == ["class"], (ev, chip)
                continue
            name = ev.get(f"{who}_name")
            want = f"{name} (P{pid})" if ev.get(f"{who}_champion") \
                else f"P{pid}"
            assert chip["title"] == want, (ev, chip)
            assert chip["attrs"] == ["class", "title"], (ev, chip)

    # --- 5-phase audit numbers ----------------------------------------
    assert read["page"] <= 0, read
    assert read["list"] <= 0, read
    assert all(r["over"] <= 0 for r in read["rows"]), read["rows"]
    assert read["fonts"] and min(read["fonts"]) >= 16, read["fonts"]
