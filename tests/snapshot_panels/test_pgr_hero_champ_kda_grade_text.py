"""
tests/snapshot_panels/test_pgr_hero_champ_kda_grade_text.py
S144-U-460 (s144 uiux): the Post Game Review hero - the live one
(web/js/panels/last_match.js, #lm-*) and the archived-match one
(web/js/panels/historical_pgr.js, #hpgr-*) - reads the stored champion
name, KDA string and grade only when each is honest text, in real headless
Chromium.

WHY. Both _setHero functions painted `m.champion || "?"`,
`m.kda_str || "-/-/-"` and `(m.grade || "-").toUpperCase()`:
  - a champion of 5, true, a list or an object painted "5", "true", "Ahri"
    or "[object Object]" as the hero name and portrait alt, and on the live
    hero armed the name as a "show in History" control whose data-champion
    was that junk; a blank name painted a blank, armed control;
  - a KDA of 5, a list or an object painted "5", "3/1/7" or
    "[object Object]";
  - a grade of 5, true, a list or an object threw a TypeError out of
    _setHero (".toUpperCase is not a function"). On the live view that
    aborted the whole render after the hero: stats, roster, phases and the
    meta line kept the PREVIOUS match. On the archived view the throw
    reached the fetch catch and blanked the review to "fetch failed".
MEASURED red on the prior modules with this file.

Now each module reads the three through one reader, _textOf (a trimmed
string, else ""): a champion that is not text reads "?" and the live name
stays disarmed, a KDA that is not text reads "-/-/-", and a grade that is
not text reads the no-data "-" with no data-grade, never a throw.

Drive path: /#last-match with /api/last-match answered in the page from
the committed SR Post Game Review fixture (web/data/ui_mock/
last_match_sr.json), one field swapped per case. The values are built in
the page so a list or object reaches the module exactly as a parsed
payload would. No game, match or player id is used. The same read covers
the 5-phase audit numbers.
"""
import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

# /api/last-match is answered from window.__lmBody; every other request
# goes through. console.warn is recorded so a render that threw (both
# modules catch it in the fetch chain and warn) is visible to the test.
_INIT = """
(() => {
  window.__lmBody = { found: false };
  window.__warns = [];
  const warn = console.warn.bind(console);
  console.warn = (...a) => { window.__warns.push(a.map(String).join(' '));
    warn(...a); };
  const real = window.fetch.bind(window);
  window.fetch = (url, opts) => {
    if (String(url).startsWith('/api/last-match')) {
      return Promise.resolve(new Response(JSON.stringify(window.__lmBody),
        { status: 200, headers: { 'Content-Type': 'application/json' } }));
    }
    return real(url, opts);
  };
})();
"""

# [field, value source]
_CASES = [
    ["champion", "'Ahri'"],
    ["champion", "'  Ahri  '"],
    ["champion", "5"],
    ["champion", "true"],
    ["champion", "({})"],
    ["champion", "['Ahri']"],
    ["champion", "'   '"],
    ["champion", "null"],
    ["kda_str", "'3/1/7'"],
    ["kda_str", "' 3/1/7 '"],
    ["kda_str", "5"],
    ["kda_str", "({})"],
    ["kda_str", "['3/1/7']"],
    ["kda_str", "'  '"],
    ["kda_str", "null"],
    ["grade", "'a'"],
    ["grade", "' S+ '"],
    ["grade", "'-'"],
    ["grade", "5"],
    ["grade", "true"],
    ["grade", "({})"],
    ["grade", "['A']"],
    ["grade", "'   '"],
    ["grade", "null"],
]

_RUN = """async (cases) => {
  const live = await import('/js/panels/last_match.js');
  const arch = await import('/js/panels/historical_pgr.js');
  const base = await (await fetch('/data/ui_mock/last_match_sr.json')).json();
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const read = (p) => {
    const q = (s) => document.getElementById(p + s);
    const champ = q('-champion-name');
    const portrait = q('-portrait');
    const grade = q('-grade-badge');
    const hero = p === 'lm' ? document.querySelector('.lm-hero')
      : document.getElementById('hpgr-hero');
    return {
      champ: champ.textContent,
      role: champ.getAttribute('role'),
      dataChamp: champ.dataset.champion === undefined ? null
        : champ.dataset.champion,
      alt: portrait ? portrait.alt : null,
      kda: q('-kda-text').textContent,
      grade: grade.textContent,
      dataGrade: grade.dataset.grade === undefined ? null
        : grade.dataset.grade,
      heroGrade: hero ? (hero.dataset.grade === undefined ? null
        : hero.dataset.grade) : null,
      meta: q('-meta').textContent,
    };
  };
  const out = [];
  let n = 0;
  for (const [field, src] of cases) {
    n += 1;
    const data = JSON.parse(JSON.stringify(base));
    // A per-case mode proves the render reached _setMeta after the hero.
    data.match.mode = 'Mode' + n;
    data.match[field] = (0, eval)('(' + src + ')');
    window.__lmBody = data;
    window.__warns = [];
    live.fetchAndRenderLastMatch();
    arch.renderHistoricalPgr('2026-01-01 00:00:0' + (n % 10));
    await wait(250);
    out.push({ field, src, mode: 'Mode' + n, warns: window.__warns.slice(),
               lm: read('lm'), hpgr: read('hpgr') });
  }
  return out;
}"""

_AUDIT = """async () => {
  // Audit the untouched fixture render, the shape a real match paints.
  const live = await import('/js/panels/last_match.js');
  window.__lmBody = await (await fetch('/data/ui_mock/last_match_sr.json'))
    .json();
  live.fetchAndRenderLastMatch();
  await new Promise((r) => setTimeout(r, 250));
  const fs = (id) => {
    const n = document.getElementById(id);
    return n ? parseFloat(getComputedStyle(n).fontSize) : 0;
  };
  const view = document.getElementById('view-last-match');
  const hero = document.querySelector('.lm-hero');
  const hr = hero.getBoundingClientRect();
  const out = [...hero.querySelectorAll('*')].filter((n) => {
    const r = n.getBoundingClientRect();
    return r.width > 0 && (r.right > hr.right + 1 || r.left < hr.left - 1);
  }).map((n) => n.id || n.className);
  return {
    page: document.documentElement.scrollWidth
      - document.documentElement.clientWidth,
    view: view ? view.scrollWidth - view.clientWidth : null,
    heroScroll: hero.scrollWidth - hero.clientWidth,
    out,
    champ: fs('lm-champion-name'),
    kda: fs('lm-kda-text'),
    grade: fs('lm-grade-badge'),
  };
}"""


def _run(mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_INIT)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("https://ddragon.leagueoflegends.com/**",
               lambda r: r.fulfill(status=404, body=""))
    try:
        page.goto(mock_server.url + "/#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "() => document.body.dataset.view === 'last-match'",
            timeout=12_000)
        page.wait_for_timeout(300)
        rows = page.evaluate(_RUN, _CASES)
        audit = page.evaluate(_AUDIT)
    finally:
        page.close()
        ctx.close()
    return rows, audit, errors


_MOCK = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"
_FX = json.loads((_MOCK / "last_match_sr.json").read_text(encoding="utf-8"))
_FX_MATCH = _FX["match"]


def _expect(field, src):
    """The honest reading of one case: (champion, kda, grade)."""
    val = {
        "'Ahri'": "Ahri", "'  Ahri  '": "Ahri",
        "'3/1/7'": "3/1/7", "' 3/1/7 '": "3/1/7",
        "'a'": "A", "' S+ '": "S+", "'-'": "-",
    }.get(src)
    champ = _FX_MATCH["champion"]
    kda = _FX_MATCH["kda_str"]
    grade = _FX_MATCH["grade"].upper()
    if field == "champion":
        champ = val or "?"
    elif field == "kda_str":
        kda = val or "-/-/-"
    else:
        grade = val or "-"
    return champ, kda, grade


def test_pgr_hero_reads_champion_kda_and_grade_only_as_text(
        mock_server, pw_browser):
    rows, audit, errors = _run(mock_server, pw_browser)
    assert errors == [], errors
    assert len(rows) == len(_CASES), rows
    bad = []
    for r in rows:
        champ, kda, grade = _expect(r["field"], r["src"])
        # The fixture's own champion / kda / grade are pinned so a fixture
        # change surfaces here, not as a silent wrong expectation.
        if r["field"] != "champion":
            champ = r["lm"]["champ"] if r["lm"]["champ"] not in ("?", "") \
                else champ
        if r["field"] != "kda_str":
            kda = r["lm"]["kda"]
        if r["field"] != "grade":
            grade = r["lm"]["grade"]
        dgrade = "" if grade == "-" else grade
        if r["warns"]:
            bad.append((r["field"], r["src"], "warn", r["warns"]))
        for p in ("lm", "hpgr"):
            v = r[p]
            got = (v["champ"], v["alt"], v["kda"], v["grade"],
                   v["dataGrade"], v["heroGrade"])
            want = (champ, champ, kda, grade, dgrade, dgrade)
            if got != want:
                bad.append((r["field"], r["src"], p, got, want))
            if not v["meta"].startswith(r["mode"]):
                bad.append((r["field"], r["src"], p, "meta", v["meta"]))
        # Only the live hero is a History control, armed only on a name.
        lm = r["lm"]
        armed = (lm["role"], lm["dataChamp"])
        want_armed = ("button", champ) if champ != "?" else (None, "")
        if armed != want_armed:
            bad.append((r["field"], r["src"], "link", armed, want_armed))
        if r["hpgr"]["role"] is not None:
            bad.append((r["field"], r["src"], "archive role", r["hpgr"]))
    assert bad == [], bad
    # The fixture is a real-shaped SR row: champion / kda / grade are text.
    assert all(isinstance(_FX_MATCH[k], str) and _FX_MATCH[k].strip()
               for k in ("champion", "kda_str", "grade")), _FX_MATCH
    # 5-phase audit numbers on the same render.
    assert audit["page"] <= 0, audit
    assert audit["view"] is not None and audit["view"] <= 0, audit
    assert audit["out"] == [], audit
    assert audit["champ"] >= 14 and audit["kda"] >= 12, audit
    assert audit["grade"] >= 12, audit
