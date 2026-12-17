"""
tests/snapshot_panels/test_champ_select_enemy_wr_slot_spoken_s144u969.py
S144-U-969 (s144 uiux; filed by cycle 905 as the follow-up of
S144-U-968): the SR Champ Select enemy win-rate slot
(web/js/panels/champ_select.js _csvWrSlotApply, the leading
.csv-enemy-wr-slot on each enemy cell) paints only a percent ("62%") or
"--". What the percent MEASURES (your record against that enemy, the
wins and losses behind it, the 30 day window, and whether a failed
refresh left it "last known") lived only in the slot's title attribute.
A title on a plain span is not read by a screen reader in browse mode,
and Chromium does not put it in the accessibility snapshot, so a screen
reader heard "Favoured 62%" and nothing about whose record it was.

THE RULING:
  - Each slot is followed, inside the same enemy cell, by a visually
    hidden sibling (.csv-enemy-wr-sr, a 1px clipped absolute box, so the
    painted cell keeps its geometry) that speaks what the title says:
      a rate:      ", your win rate against Darius: 5 wins, 3 losses,
                    last 30 days"
      kept/stale:  the same plus " (last known, refresh failed)"
      "--":        "No games against Darius in the last 30 days" for a
                   real no-games answer, "Your record against Darius is
                   unavailable right now" for a failed fetch with
                   nothing kept, and the painted "--" itself is
                   aria-hidden (it would be read as "dash dash").
  - The slot's own text stays exactly the painted percent (every other
    slot guard reads textContent), and the S144-U-968 band word
    ("Favoured " / "Unfavoured ") still reads before it.
  - The title is unchanged (mouse users keep the hover), except that
    S144-U-970 made a failed fetch with nothing kept say "your record vs
    Thresh unavailable - fetch failed" instead of the no-games title.

Routing (synthetic numbers, RM-906). First answer, then every refetch:
  122 -> 62% 5W 3L (is-good), then 503   -> 62% kept, stale
  157 -> 38% 3W 5L (is-bad),  then 503   -> 38% kept, stale
  121 -> 50% 3W 3L (is-mid),  then 503   -> 50% kept, stale
  145 -> 200 sample_n 0 every time       -> "--"
  412 -> 503 every time                  -> "--"
Time moves with Playwright's clock; a re-render is forced by clearing
data-csv-sig, which is what a real champ-select state change does.
"""
import json
import re

import pytest

from tests.snapshot_panels.conftest import _WS_STUB


def _ok(wr, wins, losses, name):
    return {"ok": True, "sample_n": wins + losses, "wr_pct": wr,
            "wins": wins, "losses": losses, "days": 30, "champ_name": name}


_NONE = {"ok": True, "sample_n": 0, "wr_pct": 0, "wins": 0, "losses": 0,
         "days": 30}
_FIRST = {
    122: _ok(62, 5, 3, "Darius"),
    157: _ok(38, 3, 5, "Yasuo"),
    121: _ok(50, 3, 3, "Kha'Zix"),
    145: _NONE,
}
_503 = (503, {"ok": False, "error": "rewind_history.db missing"})
_LATER = {145: (200, _NONE)}

_ALL_PAINTED = """() => {
  const s = [...document.querySelectorAll(
    '#view-champ-select #csv-enemies-list .csv-enemy-wr-slot')]
    .filter((e) => e.dataset.champId);
  return s.length === 5 && s.every((e) => e.textContent.trim());
}"""

_RERENDER = """async () => {
  const mod = await import('/js/panels/champ_select.js');
  const fx = await (await fetch(
    mod.csMockFixtureUrl(location.search), {cache: 'no-store'})).json();
  const lcu = {phase: fx.phase || 'ChampSelect',
               champ_select: fx.champ_select, config: fx.config || {}};
  delete document.getElementById('view-champ-select').dataset.csvSig;
  mod.renderChampSelectView(lcu);
}"""

# Read every slot, its spoken sibling and its cell. Also measures the
# painted cell with the spoken siblings present and then removed (on a
# clone of the list), so a sibling that took layout space is caught.
_READ = """() => {
  const out = {};
  for (const slot of document.querySelectorAll(
      '#view-champ-select #csv-enemies-list .csv-enemy-wr-slot')) {
    const cid = slot.dataset.champId;
    if (!cid) continue;
    const sr = slot.nextElementSibling;
    const isSr = !!(sr && sr.classList.contains('csv-enemy-wr-sr'));
    const srCs = isSr ? getComputedStyle(sr) : null;
    const srBox = isSr ? sr.getBoundingClientRect() : null;
    out[cid] = {
      text: slot.textContent,
      cls: slot.className,
      title: slot.title || '',
      hidden: slot.getAttribute('aria-hidden'),
      sr: isSr ? sr.textContent : null,
      srPos: srCs ? srCs.position : null,
      srClip: srCs ? srCs.clipPath : null,
      srW: srBox ? srBox.width : null,
      srH: srBox ? srBox.height : null,
      srAria: isSr ? sr.getAttribute('aria-hidden') : null,
    };
  }
  const list = document.querySelector('#view-champ-select #csv-enemies-list');
  const rects = (root) => [...root.querySelectorAll('li')].map((li) => {
    const r = li.getBoundingClientRect();
    const kids = [...li.children].filter(
      (k) => !k.classList.contains('csv-enemy-wr-sr'))
      .map((k) => { const b = k.getBoundingClientRect();
                    return [k.className, Math.round(b.x), Math.round(b.y),
                            Math.round(b.width), Math.round(b.height)]; });
    return [Math.round(r.height), Math.round(r.width), kids];
  });
  const withSr = rects(list);
  const removed = [...list.querySelectorAll('.csv-enemy-wr-sr')];
  const parents = removed.map((n) => [n, n.parentNode, n.nextSibling]);
  removed.forEach((n) => n.remove());
  const withoutSr = rects(list);
  parents.forEach(([n, p, nx]) => p.insertBefore(n, nx));
  out.__geom = {withSr, withoutSr, count: removed.length};
  return out;
}"""


def _cid(url):
    return int(url.split("champ_id=")[1].split("&")[0])


def _cell_ax(page, cid):
    # The cell is found by its slot, so a re-render that rebuilds the
    # list between the read and the snapshot still resolves. An EMPTY
    # snapshot is never the state under test (every assertion needs the
    # cell's words), so it is re-taken up to twice: a sibling guard
    # (S144-U-968) once read '' from a painted slot. The cause (S144-U-971,
    # measured): aria_snapshot resolves the node, then snapshots it in a
    # second round trip, and a list rebuild between the two leaves it the
    # detached old node; see _live_ax in that guard.
    loc = page.locator(
        "#view-champ-select #csv-enemies-list li:has("
        f".csv-enemy-wr-slot[data-champ-id='{cid}'])")
    ax = ""
    for _ in range(3):
        ax = loc.aria_snapshot(timeout=10_000)
        if ax.strip():
            break
        page.wait_for_timeout(100)
    return ax


@pytest.fixture(scope="module")
def measured(mock_server, pw_browser):
    hits: dict[int, int] = {}

    def _route(route):
        cid = _cid(route.request.url)
        hits[cid] = hits.get(cid, 0) + 1
        if hits[cid] == 1 and cid in _FIRST:
            status, body = 200, _FIRST[cid]
        else:
            status, body = _LATER.get(cid, _503)
        route.fulfill(status=status, content_type="application/json",
                      body=json.dumps(body))

    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080})
    page = ctx.new_page()
    page.clock.install()
    page.add_init_script(_WS_STUB)
    page.route("**/api/personal-vs*", _route)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(_ALL_PAINTED, timeout=10_000)
        fresh = page.evaluate(_READ)
        fresh_ax = {c: _cell_ax(page, c)
                    for c in ("122", "157", "121", "145", "412")}
        # Past the 60 s success TTL: every champion refetches once.
        page.clock.run_for(70_000)
        page.evaluate(_RERENDER)
        page.wait_for_timeout(300)
        later = page.evaluate(_READ)
        later_ax = {c: _cell_ax(page, c) for c in ("122", "157", "121")}
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return {"fresh": fresh, "fresh_ax": fresh_ax, "later": later,
            "later_ax": later_ax, "hits": dict(hits)}


def test_positive_control_slots_painted_and_refetched(measured):
    f = measured["fresh"]
    assert [f[k]["text"] for k in ("122", "157", "121", "145", "412")] == [
        "62%", "38%", "50%", "--", "--"], f
    for k in (122, 157, 121):
        assert measured["hits"].get(k) == 2, measured["hits"]
    later = measured["later"]
    for k in ("122", "157", "121"):
        assert "is-stale" in later[k]["cls"], later[k]
        assert "refresh failed" in later[k]["title"], later[k]


@pytest.mark.parametrize(("cid", "band_word", "pct", "who", "wins", "losses"), [
    ("122", "Favoured", "62%", "Darius", 5, 3),
    ("157", "Unfavoured", "38%", "Yasuo", 3, 5),
    ("121", None, "50%", "Kha'Zix", 3, 3),
])
def test_a_rate_says_whose_record_it_is(measured, cid, band_word, pct, who,
                                        wins, losses):
    s = measured["fresh"][cid]
    assert s["text"] == pct, s
    assert s["sr"] is not None, (
        f"no spoken sibling follows the {pct} slot: its record context"
        f" is in the title only ({s['title']!r})")
    want = (f", your win rate against {who}: {wins} wins, {losses}"
            f" losses, last 30 days")
    assert s["sr"] == want, s
    assert s["hidden"] is None, s
    ax = measured["fresh_ax"][cid]
    head = rf"\b{band_word}\s+" if band_word else r"(?<![A-Za-z]\s)"
    assert re.search(head + re.escape(pct), ax), ax
    assert f"your win rate against {who}: {wins} wins" in ax, ax
    assert "last 30 days" in ax, ax
    assert "last known" not in ax, ax


@pytest.mark.parametrize(("cid", "head", "tail"), [
    # 145 answered ok:true sample_n 0: a real "no games".
    ("145", "No games against ", " in the last 30 days"),
    # 412 failed (503) with nothing kept: unavailable, not empty.
    ("412", "Your record against ", " is unavailable right now"),
])
def test_dash_dash_reads_words_not_dash_dash(measured, cid, head, tail):
    s = measured["fresh"][cid]
    assert s["text"] == "--", s
    assert s["hidden"] == "true", (
        f"the painted '--' is read out as 'dash dash': {s}")
    assert s["sr"] is not None and s["sr"].startswith(head), s
    assert s["sr"].endswith(tail), s
    ax = measured["fresh_ax"][cid]
    assert "--" not in ax, ax
    assert head.strip() in ax, ax


# S144-U-970: the hover title says the same thing the spoken sibling does.
# A failed first fetch with nothing kept (412, 503) used to carry the
# no-games title, which is untrue: the record is unavailable, not empty.
# It does not say "refresh failed" (that marks a KEPT, last-known rate).
@pytest.mark.parametrize(("cid", "who", "title"), [
    ("145", "Kai'Sa", "no games vs Kai'Sa in last 30d"),
    ("412", "Thresh", "your record vs Thresh unavailable - fetch failed"),
])
def test_dash_dash_title_matches_what_is_spoken(measured, cid, who, title):
    s = measured["fresh"][cid]
    assert s["text"] == "--", s
    # Anchor: the spoken sibling names the same champion the title does.
    assert s["sr"] is not None and who in s["sr"], s
    assert s["title"] == title, s
    if cid == "412":
        assert "no games" not in s["title"], s
        assert "refresh failed" not in s["title"], s


@pytest.mark.parametrize(("cid", "pct"), [("122", "62%"), ("157", "38%"),
                                     ("121", "50%")])
def test_a_kept_rate_says_it_is_last_known(measured, cid, pct):
    s = measured["later"][cid]
    assert s["text"] == pct, s
    assert s["sr"] is not None, s
    assert s["sr"].endswith(" (last known, refresh failed)"), s
    assert "(last known, refresh failed)" in measured["later_ax"][cid]


def test_the_spoken_sibling_is_drawn_nowhere(measured):
    for when in ("fresh", "later"):
        m = measured[when]
        for cid in ("122", "157", "121", "145", "412"):
            s = m[cid]
            assert s["sr"] is not None, (when, s)
            assert s["srAria"] is None, (when, s)
            assert s["srPos"] == "absolute", (when, s)
            assert s["srClip"] == "inset(50%)", (when, s)
            assert s["srW"] <= 1 and s["srH"] <= 1, (when, s)
        g = m["__geom"]
        assert g["count"] == 5, (when, g)
        assert g["withSr"] == g["withoutSr"], (
            f"{when}: the spoken siblings move the painted enemy cells")
