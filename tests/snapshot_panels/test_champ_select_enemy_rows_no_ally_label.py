"""
tests/snapshot_panels/test_champ_select_enemy_rows_no_ally_label.py
The SR ENEMIES rows no longer read "Ally 1" - "Ally 5" (s144 lane uiux,
S144-U-341).

The champ select producer (lcu/champ_select_shape.py _obfuscated_name, Riot
compliance 2026-08-11) replaces every non-local summoner name with a
positional "Ally <n>", their_team included (pinned by
tests/phase_b_champ_select/test_champ_select_shape_lane8_cycle46.py
test_enemy_slots_are_obfuscated_even_though_no_cell_matches). The enemy list
(web/js/panels/champ_select.js _csvRenderTeam) printed that string in its
summoner column, so on SR every enemy row said "Ally 1" - "Ally 5": an ally
word on an enemy row that names no one and only restates the row order.
ARAM already hid it (champ_select_view.css: "Enemy summ text is empty in
non-SR modes (LCU never reveals names)"); SR did not.

MEASURED headless before the fix (/?ui_mock=1&mode=sr#champ-select, the
served fixture): every enemy row carried "Ally <n>" at every size; at 380 x
800 the auto summoner track shrank to 52 px and cut four of the five labels
to "Ally ..." (3 px), at 320 x 800 it shrank to 0 px and hid all five.

RULING: the enemy list draws no summoner label in any mode (the ARAM
precedent, extended); the empty span stays so the grid tracks hold. The
producer string is unchanged (compliance seam, not this lane's).

Contract pinned here, SR and ARAM served fixtures, at 1920x920, 1366x768,
1280x720, 380x800 and 320x800:
  - five enemy rows, each naming its champion (anchor);
  - no enemy row shows "Ally" or any summoner text;
  - no text in an enemy row is cut (no ellipsis engaged, no sideways
    overflow) and no row runs past its list.
"""

import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_VPS = [(1920, 920), (1366, 768), (1280, 720), (380, 800), (320, 800)]
_SHEET = "*, *::before, *::after { transition: none !important; animation: none !important; }"

_READ = r"""() => {
  const list = document.getElementById('csv-enemies-list');
  const lr = list.getBoundingClientRect();
  return [...list.querySelectorAll('.csv-team-cell')].map((li) => {
    const r = li.getBoundingClientRect();
    const cut = [];
    for (const el of li.querySelectorAll('*')) {
      const cs = getComputedStyle(el);
      if (cs.display === 'none') continue;
      // S144-U-1067: a 1px clipped box is spoken, never painted (S144-U-969).
      if (cs.clipPath === 'inset(50%)' && el.clientWidth <= 1) continue;
      if (el.scrollWidth > el.clientWidth && cs.overflowX !== 'visible') {
        cut.push([el.className, el.textContent.trim(), el.scrollWidth - el.clientWidth]);
      }
    }
    const summ = li.querySelector('.csv-team-cell-summ-text');
    const nm = li.querySelector('.csv-team-cell-nm');
    return {
      text: li.innerText,
      name: nm ? nm.textContent.trim() : null,
      summ: summ ? summ.textContent : null,
      cut,
      inL: r.left - lr.left,
      inR: lr.right - r.right,
    };
  });
}"""

_CACHE: dict = {}


def _read(mock_server, pw_browser, mode, vp):
    key = (mode, vp)
    if key in _CACHE:
        return _CACHE[key]
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": vp[0], "height": vp[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(
            mock_server.url + f"/?ui_mock=1&mode={mode}#champ-select", wait_until="domcontentloaded", timeout=15_000
        )
        page.wait_for_function(
            "() => [...document.querySelectorAll('#csv-enemies-list .csv-team-cell .csv-team-cell-nm')]"
            ".filter((e) => e.textContent.trim() && e.textContent.trim() !== '-').length === 5",
            timeout=12_000,
        )
        page.add_style_tag(content=_SHEET)
        page.evaluate("() => document.fonts.ready")
        page.wait_for_timeout(200)
        out = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    _CACHE[key] = out
    return out


def _vid(vp):
    return f"{vp[0]}x{vp[1]}"


@pytest.mark.parametrize("vp", _VPS, ids=_vid)
@pytest.mark.parametrize("mode", ["sr", "aram"])
def test_five_enemy_rows_name_their_champion(mode, vp, mock_server, pw_browser):
    rows = _read(mock_server, pw_browser, mode, vp)
    assert len(rows) == 5, rows
    for r in rows:
        assert r["name"] and r["name"] != "-", r
        assert r["name"] in r["text"], r


@pytest.mark.parametrize("vp", _VPS, ids=_vid)
@pytest.mark.parametrize("mode", ["sr", "aram"])
def test_no_enemy_row_reads_ally(mode, vp, mock_server, pw_browser):
    rows = _read(mock_server, pw_browser, mode, vp)
    for r in rows:
        assert not re.search(r"\bAlly\b", r["text"]), r
        # The span stays (the grid tracks hold) but carries no label.
        assert r["summ"] == "", r


@pytest.mark.parametrize("vp", _VPS, ids=_vid)
@pytest.mark.parametrize("mode", ["sr", "aram"])
def test_no_enemy_row_text_is_cut(mode, vp, mock_server, pw_browser):
    rows = _read(mock_server, pw_browser, mode, vp)
    for r in rows:
        assert r["cut"] == [], r
        assert r["inL"] >= -0.5 and r["inR"] >= -0.5, r


def test_this_test_file_is_ascii():
    raw = Path(__file__).read_bytes()
    assert [b for b in raw if b > 0x7F] == []
    assert b"\r\n" not in raw
