"""
tests/snapshot_panels/test_history_session_dates_whole_s144u1052.py
A date on History and Session is never split at its hyphens (s144 lane uiux,
S144-U-1052).

A browser may break a line after a hyphen, so "2026-05-22" was drawn as
"2026-05-" over "22" in the History session list, in the MATCHES head and in
the Session sub-line, and "Most-played" and "8W-7L" broke the same way. With a
reader's own wider text spacing (WCAG 1.4.12) a 320 px Session page also ran
off its right side, held open by a REPLAYED CHAMPIONS row that never wrapped.

Contract, at every width and with both spacings, with the longest values the
two builders send: no word is split over two lines, no word runs off the page
or out of its row, and the page never scrolls sideways.

The long rows are synthetic: their shapes and sizes follow the match store
(22 games in a session, three-digit session KDA totals), no real match.
"""
import copy
import json
from functools import partial
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_user_builds_names_whole_s144u1050 import _SPACING

_WIDTHS = (1920, 1366, 1280, 1201, 923, 721, 480, 360, 320)
_MOCK = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"
_ROWS = (("Nunu & Willump", "ARAM", "KIWI", "14/11/20"),
         ("Aurelion Sol", "ARENA", "CHERRY", "13/13/15"),
         ("Miss Fortune", "SR", "CLASSIC", "10/12/34"),
         ("Renata Glasc", "ARAM", "ARAM", "21/10/43"))
_RESULTS = ((True, "win"), (False, "loss"), (None, "unknown"))


def _matches(shape):
    out = []
    for i in range(22):
        champ, mode, game_mode, kda = _ROWS[i % 4]
        win, result = _RESULTS[i % 3]
        kills, deaths, assists = map(int, kda.split("/"))
        out.append({**shape, "champion": champ, "mode": mode, "game_mode": game_mode,
                    "kda": kda, "kills": kills, "deaths": deaths, "assists": assists,
                    "grade": "SABCDF"[i % 6], "win": win, "result": result,
                    "timestamp": f"2026-05-{22 - i // 8} {23 - i % 8}:14:08"})
    return out


def _long(view):
    data = json.loads((_MOCK / f"{view}.json").read_text(encoding="utf-8"))
    data = copy.deepcopy(data)
    if view == "history":
        for scope in data["scopes"].values():
            first = scope["sessions"][0]
            first.update(matches=_matches(first["matches"][0]), games=22,
                         time_played_s=21960)
            scope["season_stats"].update(total=2914, favorite="Nunu & Willump",
                                         avg_kda=15.51)
        return data
    data.update(matches=_matches(data["matches"][0]), games=22,
                time_played_s=21960, total_kda="191/125/251", avg_kda=15.14,
                grades={"S": 10, "A": 12, "B": 11, "C": 10, "D": 12, "F": 10},
                modes={"ARENA": 10, "ARAM": 12, "SR": 11},
                champions=[{"champion": "Nunu & Willump", "games": 12,
                            "kda": "150/112/210"}])
    return data


# Every word of the view: its line boxes, against the page and its own row.
_WORDS = r"""(view) => {
  const bad = [], words = [];
  const walk = document.createTreeWalker(document.getElementById('view-' + view),
                                         NodeFilter.SHOW_TEXT);
  for (let n; (n = walk.nextNode());) {
    const e = n.parentElement;
    // A 1 px clipped box is screen-reader text, not on the page.
    if (e.closest('select') || e.getBoundingClientRect().width <= 1 || !e.checkVisibility({visibilityProperty: true})) continue;
    const trail = Math.max(0, parseFloat(getComputedStyle(e).letterSpacing) || 0);
    const row = e.closest('.history-session-row, .history-match-row, .session-row');
    const box = row && row.getBoundingClientRect();
    for (const m of n.textContent.matchAll(/\S+/g)) {
      const r = document.createRange();
      r.setStart(n, m.index);
      r.setEnd(n, m.index + m[0].length);
      const lines = [...r.getClientRects()].filter((q) => q.width > 0);
      if (!lines.length) continue;
      words.push(m[0]);
      if (lines.length > 1) bad.push(m[0] + ': split over two lines');
      for (const q of lines) {
        const right = q.right - trail;
        if (q.left < -0.5 || right > document.documentElement.clientWidth + 0.5) {
          bad.push(m[0] + ': off the page');
        }
        if (box && (q.left < box.left - 0.5 || right > box.right + 0.5
                    || q.top < box.top - 2 || q.bottom > box.bottom + 2)) {
          bad.push(m[0] + ': leaves its row');
        }
      }
    }
  }
  return {bad: [...new Set(bad)], words,
          wide: document.documentElement.scrollWidth - innerWidth};
}"""

# A session row's played time keeps the right edge, on one line or wrapped.
_TIMES = """() => [...document.querySelectorAll('.history-session-row')].map((r) => {
  const c = getComputedStyle(r), b = r.getBoundingClientRect();
  const t = r.lastElementChild.getBoundingClientRect();
  const d = r.firstElementChild.getBoundingClientRect();
  return {gap: b.right - parseFloat(c.borderRightWidth) - parseFloat(c.paddingRight) - t.right,
          left: d.left - b.left - parseFloat(c.borderLeftWidth) - parseFloat(c.paddingLeft),
          lines: t.top >= d.bottom ? 2 : 1, h: b.height};
})"""


def _serve(body, route):
    route.fulfill(status=200, content_type="application/json", body=body)


@pytest.fixture(scope="module")
def pages(mock_server, pw_browser):
    """One page per view, resized by each case; no case changes its data."""
    ctxs, out = [], {}
    mock_server._store["data"] = {}
    for view, row in (("history", ".history-session-row"), ("session", ".hmr-time")):
        ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
        ctxs.append(ctx)
        page = ctx.new_page()
        page.add_init_script(_WS_STUB)
        body = json.dumps(_long(view))
        page.route(f"**/data/ui_mock/{view}.json", partial(_serve, body))
        page.goto(f"{mock_server.url}/?ui_mock=1&mode=sr#{view}",
                  wait_until="domcontentloaded", timeout=15_000)
        page.locator(f"#view-{view} {row}").first.wait_for(timeout=10_000)
        if view == "history":
            page.locator(row).first.click()
            page.locator("#history-match-list .hmr-time").first.wait_for(timeout=10_000)
        page.add_style_tag(content="* { transition: none !important; }")
        page.add_style_tag(content=_SPACING)
        page.evaluate("() => { window._wide = document.head.lastElementChild; }")
        out[view] = page
    yield out
    for ctx in ctxs:
        ctx.close()


def _set(page, width, spacing):
    page.set_viewport_size({"width": width, "height": 920})
    page.evaluate("(off) => { window._wide.disabled = off; }", spacing == "normal")
    page.evaluate("() => document.fonts.ready.then(() => new Promise((ok) =>"
                  " requestAnimationFrame(() => requestAnimationFrame(ok))))")


@pytest.mark.parametrize("spacing", ["normal", "wide"])
@pytest.mark.parametrize("width", _WIDTHS)
@pytest.mark.parametrize("view", ["history", "session"])
def test_no_word_is_split_or_runs_off(pages, view, width, spacing):
    _set(pages[view], width, spacing)
    got = pages[view].evaluate(_WORDS, view)
    want = ({"2026-05-22", "Most-played", "8W-7L", "Willump"} if view == "history"
            else {"2026-05-23", "191/125/251", "Willump", "23:14:08"})
    assert want <= set(got["words"]), sorted(want - set(got["words"]))
    assert not got["bad"], got["bad"]
    assert got["wide"] <= 0, got["wide"]


@pytest.mark.parametrize("spacing", ["normal", "wide"])
@pytest.mark.parametrize("width", _WIDTHS)
def test_a_session_row_keeps_its_date_left_and_its_time_right(pages, width, spacing):
    _set(pages["history"], width, spacing)
    rows = pages["history"].evaluate(_TIMES)
    assert len(rows) >= 5
    for r in rows:
        assert abs(r["gap"]) <= 0.5 and abs(r["left"]) <= 0.5, r
        assert r["h"] >= 41.5, r
    if spacing == "normal" and width >= 480 and width != 1201:
        assert {r["lines"] for r in rows} == {1}, rows
