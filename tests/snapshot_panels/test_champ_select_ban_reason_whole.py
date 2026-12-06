"""
tests/snapshot_panels/test_champ_select_ban_reason_whole.py
The champ select BAN cells show their whole why-banned line at every window
size (s144 lane uiux, S144-U-340).

The ban cell carries a dim reason line under the champion name (OQ9,
_csvBanReasonLabel: "beats you 67% (4/6)"). The cell is a quarter of the
Pick & Ban card, so the line has 124 px at 1920x920 and 74 px at 1280x720,
and the label is 154 - 178 px on one line. .csv-pb168-reason was
white-space: nowrap + text-overflow: ellipsis, so it was cut at EVERY size,
the baseline included (MEASURED before the fix: 154 / 178 px of text in a
124 px box at 1920x920, in 74 px at 1280x720) - the cut always took the stat
("67% (4/6)"), the part that says why the ban is there.

Contract pinned here, with the champ_select_sr fixture in a ban round and a
pickban-recs payload of three counter bans and a struggle ban (two-line
display names "Nunu & Willump" / "Aurelion Sol" included), at 1920x920,
1366x768 and 1280x720, for a short and a long stat:
  - every ban cell shows its reason line, the label _csvBanReasonLabel
    builds, whole: no horizontal overflow, no ellipsis, nothing below the
    cell's own clip and nothing below any clipping ancestor;
  - the line breaks after the lead phrase: the first line is "beats you",
    no word is split across lines, and the stat reads after it;
  - the cell title still carries the plain "<name> - beats you N% (l/e)";
  - WHY THESE keeps room under the taller ban row (3 lines or more).
"""

import sys
from pathlib import Path

import pytest

from tests.snapshot_panels.test_champ_select_pickban_display_names import _recs
from tests.snapshot_panels.test_champ_select_pickban_keyboard import _close, _open

_SIZES = [(1920, 920), (1366, 768), (1280, 720)]
# (pct, encounters, losses): the shortest real stat and a long one.
_STATS = [(67, 6, 4), (100, 12, 12)]
# Counter bans: 96 Kog'Maw keeps the shared _READY gate; 20 / 136 are the
# two-line display names. The struggle ban is a fourth known champion.
_BANS = [(96, "KogMaw"), (20, "Nunu"), (136, "AurelionSol")]
_STRUGGLE = (268, "Azir")


def _payload(pct, enc, los):
    recs = _recs()
    recs["performance_bans"] = [
        {"champId": cid, "name": nm, "pct": pct, "encounters": enc, "losses": los} for cid, nm in _BANS
    ]
    recs["struggle_ban"] = {
        "champId": _STRUGGLE[0],
        "name": _STRUGGLE[1],
        "pct": pct,
        "encounters": enc,
        "losses": los,
    }
    return recs


_READ = r"""() => {
  const lineSplit = (el) => {
    const out = [];
    let cur = '';
    let top = null;
    const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let t = walk.nextNode(); t; t = walk.nextNode()) {
      for (let i = 0; i < t.length; i++) {
        const rg = document.createRange();
        rg.setStart(t, i);
        rg.setEnd(t, i + 1);
        const rr = rg.getClientRects();
        if (rr.length) {
          const tp = Math.round(rr[0].top);
          if (top !== null && tp !== top) { out.push(cur); cur = ''; }
          top = tp;
        }
        cur += t.data[i];
      }
    }
    out.push(cur);
    return out;
  };
  const clipBottom = (el) => {
    let b = Infinity;
    for (let a = el.parentElement; a; a = a.parentElement) {
      const o = getComputedStyle(a);
      if (o.overflowY !== 'visible' || o.overflowX !== 'visible') {
        b = Math.min(b, a.getBoundingClientRect().bottom);
      }
    }
    return b;
  };
  const cells = [...document.querySelectorAll(
    '#csv-pickban-body .csv-pb168-ban')].map((c) => {
    const r = c.querySelector('.csv-pb168-reason');
    const cr = c.getBoundingClientRect();
    if (!r) return { id: c.dataset.banId, reason: null, title: c.title };
    const rr = r.getBoundingClientRect();
    const cs = getComputedStyle(r);
    const lead = r.querySelector('.csv-pb168-reason-lead');
    return {
      id: c.dataset.banId,
      title: c.title,
      reason: r.textContent,
      lines: lineSplit(r),
      leadH: lead ? lead.getBoundingClientRect().height : 0,
      lineH: parseFloat(cs.lineHeight),
      reasonW: r.clientWidth,
      reasonSW: r.scrollWidth,
      reasonH: r.clientHeight,
      reasonSH: r.scrollHeight,
      reasonBottom: rr.bottom,
      reasonRight: rr.right,
      reasonLeft: rr.left,
      cellLeft: cr.left,
      cellRight: cr.right,
      cellInnerBottom: cr.bottom - parseFloat(getComputedStyle(c).borderBottomWidth),
      cellH: c.clientHeight,
      cellSH: c.scrollHeight,
      cellBottom: cr.bottom,
      clipBottom: clipBottom(c),
      textOverflow: cs.textOverflow,
      whiteSpace: cs.whiteSpace,
    };
  });
  const expl = document.querySelector('#csv-pickban-body .csv-pb168-expl-body');
  const lh = expl ? parseFloat(getComputedStyle(expl).fontSize) * 1.1 : 0;
  return {
    cells,
    explH: expl ? expl.clientHeight : null,
    lineH: lh,
  };
}"""

_CACHE: dict = {}


def _read(mock_server, pw_browser, size, stat):
    key = (size, stat)
    if key in _CACHE:
        return _CACHE[key]
    ctx, page, errors, _ = _open(mock_server, pw_browser, recs=_payload(*stat), ban_round=True)
    try:
        page.set_viewport_size({"width": size[0], "height": size[1]})
        page.wait_for_timeout(400)
        out = page.evaluate(_READ)
    finally:
        _close(ctx, page, errors)
    _CACHE[key] = out
    return out


def _label(pct, enc, los):
    # _csvBanReasonLabel, restated: the line the cell must show whole.
    return f"beats you {pct}% ({los}/{enc})"


def _ids(param):
    return "x".join(str(v) for v in param)


@pytest.mark.parametrize("stat", _STATS, ids=_ids)
@pytest.mark.parametrize("size", _SIZES, ids=_ids)
def test_every_ban_cell_carries_its_reason_line(size, stat, mock_server, pw_browser):
    """Anchor: four ban cells, each with the reason line and the plain
    title - so the layout tests below never pass on an empty row."""
    out = _read(mock_server, pw_browser, size, stat)
    want = _label(*stat)
    assert len(out["cells"]) == 4, out["cells"]
    for c in out["cells"]:
        assert c["reason"] is not None, c
        assert " ".join(c["reason"].split()) == want, c
        assert c["title"].endswith(f" - {want}"), c


@pytest.mark.parametrize("stat", _STATS, ids=_ids)
@pytest.mark.parametrize("size", _SIZES, ids=_ids)
def test_the_reason_line_is_shown_whole(size, stat, mock_server, pw_browser):
    out = _read(mock_server, pw_browser, size, stat)
    for c in out["cells"]:
        assert c["textOverflow"] != "ellipsis", c
        assert c["whiteSpace"] not in ("nowrap", "pre"), c
        # Nothing cut sideways or below the line's own clip.
        assert c["reasonSW"] <= c["reasonW"], c
        assert c["reasonSH"] <= c["reasonH"] + 1, c
        assert c["reasonLeft"] >= c["cellLeft"] - 0.5, c
        assert c["reasonRight"] <= c["cellRight"] + 0.5, c
        # Nothing below the cell's own overflow clip.
        assert c["cellSH"] <= c["cellH"] + 1, c
        assert c["reasonBottom"] <= c["cellInnerBottom"] + 0.5, c
        # Nothing below any clipping ancestor.
        assert c["cellBottom"] <= c["clipBottom"] + 0.5, c


# "beats you" on one line in the narrowest cell is a text-width fact of the
# host (as in test_build_insights_chart_tabs_narrow): it holds on Windows,
# where it was measured, at every size; on the hosted Linux runner the body
# face falls back past Lato / Segoe UI / Roboto to a wider sans, and at
# 1280x720 the lead phrase wraps to "beats" / "you" (CI runs 47227470619,
# 47295330423, 47497669412, both stats, 1280x720 only).
def _lead_fits_one_line(size):
    return sys.platform == "win32" or size != (1280, 720)


@pytest.mark.parametrize("stat", _STATS, ids=_ids)
@pytest.mark.parametrize("size", _SIZES, ids=_ids)
def test_the_line_breaks_after_the_lead_phrase(size, stat, mock_server, pw_browser):
    out = _read(mock_server, pw_browser, size, stat)
    for c in out["cells"]:
        lines = [ln.strip() for ln in c["lines"]]
        assert "".join(c["lines"]) == c["reason"], c
        if _lead_fits_one_line(size):
            assert lines[0] == "beats you", c
            # The lead phrase is one line high at these widths (an inline-block
            # keeps one client rect even when it wraps inside, so measure height).
            assert 0 < c["leadH"] <= 1.5 * c["lineH"], c
        else:
            # The wider runner face still breaks only between words, and the
            # lead phrase still opens the cell.
            assert lines[:2] == ["beats", "you"], c
        # No word split across two lines.
        words = c["reason"].split()
        assert [w for ln in lines for w in ln.split()] == words, c


@pytest.mark.parametrize("size", _SIZES, ids=_ids)
def test_why_these_keeps_room_under_the_ban_row(size, mock_server, pw_browser):
    out = _read(mock_server, pw_browser, size, _STATS[1])
    assert out["explH"] >= 3 * out["lineH"], out


def test_this_test_file_is_ascii():
    raw = Path(__file__).read_bytes()
    assert [b for b in raw if b > 0x7F] == []
    assert b"\r\n" not in raw
