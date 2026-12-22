"""
tests/snapshot_panels/test_pgr_wpa_lane_mode_champ_text.py
S144-U-459 (s144 uiux): the two Post Game Review siblings of the LOADOUT
card (S144-U-458) read the stored champion name and game mode only when
each is honest text, in real headless Chromium.

WHY. web/js/panels/pgr_build_wpa.js _strH painted `match.champion || ''`
through _escHtml's String(), so 5, true, a list or an object painted
"5 . ", "true . ", "Ahri . " or "[object Object] . " ahead of the
"career WPA over your match history" subtitle, and a blank name painted a
dangling " . ". web/js/panels/pgr_lane_compare.js gated the LANE MATCHUP
card on `_LANE_MODE_RE.test(m.mode || "")`, which String()-coerces: a list
["ARAM"] or 5 hid the card while the phases / win-prob gate it mirrors
(last_match.js _setPhases, _modeText since S144-U-457) read the same junk
as "no mode recorded" and showed its panels, and a list ["Ranked Solo"]
or an object whose toString says CLASSIC passed the test as text.
MEASURED red on the prior modules with this file.

Now each module carries one reader, _textOf (a trimmed string, else ""):
a champion that is not text, or is blank, leaves the "<champion> . "
prefix out, and a mode that is not text reads as no mode recorded, the
same answer the _setPhases gate gives. Honest SR text still shows the
lane card and honest ARAM / ARENA text still hides it.

Drive path: /?ui_mock=1&mode=sr#last-match with the committed SR and
lane-compare fixtures, the field swapped per case in the page. The lane
card is drawn with the ui_mock flag lifted for the call so it draws the
given payload instead of re-fetching its own fixture. Career WPA routes
answer an empty list and icon requests answer 404, so the test never
reaches the DDragon CDN. No game, match or player id is used. The same
read covers the 5-phase audit numbers.
"""
from tests.snapshot_panels.conftest import _WS_STUB

_WPA = "pgr-build-wpa-mount"
_LANE = "pgr-lane-compare-mount"
_WPA_SUB = "career WPA over your match history (descriptive, not meta)"

_CHAMP_CASES = [
    "'Ahri'", "'  Ahri  '", "5", "true", "({})", "['Ahri']",
    "({ toString() { return 'Ahri'; } })", "'   '", "null",
]
_MODE_CASES = [
    "'SR'", "'Ranked Solo'", "' classic '", "'ARAM'", "' aram '", "'ARENA'",
    "null", "''", "'   '", "['ARAM']", "['Ranked Solo']",
    "({ toString() { return 'ARAM'; } })", "5", "true",
]

_RUN = """async ([wpaId, laneId, champs, modes]) => {
  const w = await import('/js/panels/pgr_build_wpa.js');
  const l = await import('/js/panels/pgr_lane_compare.js');
  const sr = await (await fetch('/data/ui_mock/last_match_sr.json')).json();
  const lane = await (await fetch('/data/ui_mock/pgr_lane_compare.json'))
    .json();
  const champ = [];
  for (const src of champs) {
    const data = JSON.parse(JSON.stringify(sr));
    data.match.champion = (0, eval)('(' + src + ')');
    let err = null;
    try { w.renderPgrBuildWpa(data); } catch (e) { err = String(e); }
    await new Promise((r) => setTimeout(r, 150));
    const host = document.getElementById(wpaId);
    const sub = host.querySelector('.pbw-sub');
    champ.push({ src, err, hidden: host.hidden,
                 sub: sub ? sub.textContent : null });
  }
  const mode = [];
  const flag = document.body.dataset.uiMock;
  delete document.body.dataset.uiMock;
  try {
    for (const src of modes) {
      const data = JSON.parse(JSON.stringify(lane));
      data.match.mode = (0, eval)('(' + src + ')');
      let err = null;
      try { l.renderPgrLaneCompare(data); } catch (e) { err = String(e); }
      const host = document.getElementById(laneId);
      mode.push({ src, err, hidden: host.hidden,
                  card: !!host.querySelector('.plc-card') });
    }
    l.renderPgrLaneCompare(lane);
  } finally {
    document.body.dataset.uiMock = flag;
  }
  return { champ, mode };
}"""

_AUDIT = """([wpaId, laneId]) => {
  const fs = (host, sel) => {
    const n = host.querySelector(sel);
    return n ? parseFloat(getComputedStyle(n).fontSize) : 0;
  };
  const over = (host, sel) => {
    const n = host.querySelector(sel);
    return n ? n.scrollWidth - n.clientWidth : null;
  };
  const w = document.getElementById(wpaId);
  const l = document.getElementById(laneId);
  return {
    page: document.documentElement.scrollWidth
      - document.documentElement.clientWidth,
    wpaCard: over(w, '.pbw-card'),
    laneCard: over(l, '.plc-card'),
    wpaTitle: fs(w, '.pbw-title'), wpaSub: fs(w, '.pbw-sub'),
    laneTitle: fs(l, '.plc-title'), laneSub: fs(l, '.plc-sub'),
  };
}"""


def _render(mock_server, pw_browser):
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    def _empty_wpa(r):
        r.fulfill(status=200, content_type="application/json",
                  body='{"ok": true, "items": []}')

    page.route("**/api/item-wpa*", _empty_wpa)
    page.route("**/api/skill-wpa*", _empty_wpa)
    page.route("**/data/ddragon/**", lambda r: r.fulfill(status=404, body=""))
    page.route("https://ddragon.leagueoflegends.com/**",
               lambda r: r.fulfill(status=404, body=""))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(id) => { const h = document.getElementById(id);"
            " return h && !h.hidden && !h.hasAttribute('aria-busy')"
            " && !!h.querySelector('.pbw-card'); }",
            arg=_WPA, timeout=10_000)
        page.wait_for_timeout(300)
        out = page.evaluate(_RUN, [_WPA, _LANE, _CHAMP_CASES, _MODE_CASES])
        # Leave the honest SR build card painted for the audit read.
        page.evaluate(_RUN, [_WPA, _LANE, [_CHAMP_CASES[0]], []])
        audit = page.evaluate(_AUDIT, [_WPA, _LANE])
    finally:
        page.close()
        ctx.close()
    return out, audit, errors


def _by(rows, src):
    for r in rows:
        if r["src"] == src:
            return r
    raise AssertionError(src)


def test_pgr_build_wpa_and_lane_compare_read_only_honest_text(
        mock_server, pw_browser):
    out, audit, errors = _render(mock_server, pw_browser)
    champ, mode = out["champ"], out["mode"]

    assert not errors, errors[:3]
    assert len(champ) == len(_CHAMP_CASES), champ
    assert len(mode) == len(_MODE_CASES), mode
    for r in champ + mode:
        assert r["err"] is None, r

    # Build WPA: honest text (trimmed) heads the subtitle ...
    for src in ("'Ahri'", "'  Ahri  '"):
        r = _by(champ, src)
        assert r["hidden"] is False, r
        assert r["sub"] == "Ahri . " + _WPA_SUB, r
    # ... anything else, or a blank, leaves the prefix out; the card stays.
    for src in ("5", "true", "({})", "['Ahri']",
                "({ toString() { return 'Ahri'; } })", "'   '", "null"):
        r = _by(champ, src)
        assert r["hidden"] is False, r
        assert r["sub"] == _WPA_SUB, r

    # Lane compare: honest SR-shape text shows the card (positive controls).
    for src in ("'SR'", "'Ranked Solo'", "' classic '"):
        r = _by(mode, src)
        assert r["hidden"] is False and r["card"] is True, r
    # Honest non-SR text hides it (negative controls).
    for src in ("'ARAM'", "' aram '", "'ARENA'"):
        r = _by(mode, src)
        assert r["hidden"] is True and r["card"] is False, r
    # No mode recorded, and a mode that is not text, read alike: no gate,
    # the same answer last_match.js _setPhases gives the phases panels.
    for src in ("null", "''", "'   '", "['ARAM']", "['Ranked Solo']",
                "({ toString() { return 'ARAM'; } })", "5", "true"):
        r = _by(mode, src)
        assert r["hidden"] is False and r["card"] is True, r

    # 5-phase audit numbers on the painted cards (1920x920 viewport).
    assert audit["page"] <= 0, audit
    assert audit["wpaCard"] is not None and audit["wpaCard"] <= 0, audit
    assert audit["laneCard"] is not None and audit["laneCard"] <= 0, audit
    assert audit["wpaSub"] >= 16 and audit["laneSub"] >= 16, audit
    assert audit["wpaTitle"] >= 16 and audit["laneTitle"] >= 16, audit
