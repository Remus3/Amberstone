"""Audit which containers inside <main> no view and no overlay shell can show.

tests/snapshot_panels/test_orphaned_containers_rm2189.py
RM-2189 (s189 S4 finding). The augment pick block sat inside the coaching
grid, which header.css hides in every view, so it was painted for months
and never seen. The team item-value bar was the same defect (S144-U-255).

The audit loads the dashboard and the real overlay shell, lifts every DATA
gate (the `hidden` attribute, the .hidden class, an inline display:none, an
:empty rule, an unselected Last Match tab) and then reads every id that
index.html writes inside <main>, in every view and mode. An id that still
sits under a display:none is hidden by the stylesheet for good: an orphan.

Measured 2026-12-18 at 1920x920. Outside the coaching grid the only orphans
are the two hero mode tags, hidden on purpose (last_match.css, s-PGR-S2).
Inside it:
  - #item-build and #adaptation, whole, show nowhere;
  - #right-now only wraps its three overlay widgets (#rn-lead, #rn-choices,
    #rn-callouts); its own lines, the SCREEN READ button and the personal
    context cards show nowhere.

_ORPHANS is a ledger of that debt, not a licence. A new id here means a
panel nobody can see: mount it in a view section instead. When a listed
panel is retired or moved, take its ids out.

Not covered: an element with no id, an id a script makes at run time, a
data gate no script ever lifts, and hiding by size, position, opacity or a
narrow-window rule.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
INDEX = ROOT / "web" / "index.html"
MODES = ["client", "sr", "aram", "arena", "brawl", "tft"]

# Outermost orphan -> every id inside it, itself included. The STATS rows
# (#st-*) are folded into one entry and counted by _STATS_ROWS.
_ORPHANS = {
    "lm-mode-tag": {"lm-mode-tag"},
    "hpgr-mode-tag": {"hpgr-mode-tag"},
    "rn-panel-title": {"rn-panel-title"},
    "rn-action": {"rn-action"},
    "rn-immediate": {"rn-immediate"},
    "rn-risk": {"rn-risk"},
    "rn-fight-rule": {"rn-fight-rule"},
    "rn-reset": {"rn-reset"},
    "rn-sr-btn": {"rn-sr-btn"},
    "rn-sr-pill": {"rn-sr-pill"},
    "personal-context-section": {
        "personal-context-section", "personal-context-list",
        "personal-context-empty", "personal-context-rolegrade",
        "personal-context-rolegrade-score",
        "personal-context-rolegrade-count",
        "personal-context-rolegrade-tiers",
        "personal-context-rolegrade-byrole",
    },
    "item-build": {
        "item-build", "ib-build-label", "ib-recommended", "ib-owned",
        "ib-ds-block", "ib-ds-picks", "ib-builds-block", "ib-builds-status",
        "ib-build-list",
    },
    "adaptation": {
        "adaptation", "adapt-panel-title", "adapt-status", "stats-view",
        "st-*", "adapt-view", "game-sense-block", "gs-early",
        "gs-early-blurb", "gs-mid", "gs-mid-blurb", "gs-late",
        "gs-late-blurb", "gs-trend", "adapt-notice", "adapt-champ",
        "adapt-baseline", "adapt-recent", "adapt-kda", "adapt-counters",
        "adapt-items", "adapt-streaks", "streaks-hot", "streaks-cold",
        "adapt-flag", "adapt-flag-val", "adapt-copy",
    },
}
_STATS_ROWS = 90
_OVERLAY_GRID_MOUNTS = {"right-now", "rn-lead", "rn-choices", "rn-callouts"}


def _view_ids():
    text = (ROOT / "web" / "js" / "lib" / "state.js").read_text(
        encoding="utf-8")
    m = re.search(r"export const VIEW_IDS = \[(.*?)\];", text, re.S)
    assert m, "VIEW_IDS not found in web/js/lib/state.js"
    return re.findall(r'"([a-z0-9-]+)"', m.group(1))


VIEWS = _view_ids()


def _static_ids():
    """Every id index.html itself writes inside <main>."""
    html = re.sub(r"<!--.*?-->", " ", INDEX.read_text(encoding="utf-8"),
                  flags=re.S)
    body = html[html.index("<main"):html.index("</main>")]
    return re.findall(r'\sid="([^"]+)"', body)


# One synchronous pass, so no page timer can put a gate back half way.
_AUDIT = r"""([ids, views, modes]) => {
  const main = document.querySelector('main');
  const sections = [...main.querySelectorAll('.view-section, #home-overlay')];
  for (const n of main.querySelectorAll('*')) {
    if (!sections.includes(n)) {
      n.removeAttribute('hidden');
      n.classList.remove('hidden', 'ovx-hidden');
      if (n.style && n.style.display === 'none') n.style.display = '';
    }
    if (n.matches('.lm-tab-panel')) n.classList.add('is-active');
    if (!n.childNodes.length) n.append('x');
  }
  // No box by nature: a hidden form field, a datalist, an SVG symbol.
  const nodes = ids.map((i) => document.getElementById(i))
    .filter((n) => n && !n.matches('input[type="hidden"], datalist, symbol'));
  const shown = {};
  for (const n of nodes) shown[n.id] = [];
  for (const v of views) {
    const own = v === 'home' ? 'home-overlay' : 'view-' + v;
    document.body.dataset.view = v;
    for (const s of sections) {
      s.hidden = s.id !== own;
      s.classList.toggle('hidden', s.id !== own);
    }
    for (const m of modes) {
      document.body.dataset.mode = m;
      const memo = new Map();
      const up = (n) => {
        if (n === document.documentElement) return true;
        if (!memo.has(n)) {
          memo.set(n, getComputedStyle(n).display !== 'none'
            && up(n.parentElement));
        }
        return memo.get(n);
      };
      for (const n of nodes) {
        if (up(n) && !shown[n.id].includes(v)) shown[n.id].push(v);
      }
    }
  }
  const parents = {};
  for (const n of nodes) {
    const chain = [];
    for (let p = n.parentElement; p && p !== main; p = p.parentElement) {
      if (p.id) chain.push(p.id);
    }
    parents[n.id] = chain;
  }
  return { shown, parents,
    grid: nodes.filter((n) => n.closest('.coaching-grid')).map((n) => n.id) };
}"""

# The mounts s189 and S144-U-255 rescued, put back where they were.
_REORPHAN = """() => {
  const host = document.querySelector('#item-build .panel-body');
  host.append(document.getElementById('ib-aug-reco-block'),
              document.getElementById('gold-diff'));
}"""


def _run(mock_server, pw_browser, *, reorphan=False):
    """Audit the dashboard and the overlay shell; merge the two readings."""
    ids = _static_ids()
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    out = {}
    try:
        for shell, url, ready in (
            ("dashboard", "/?ui_mock=1#home",
             "document.body.dataset.view === 'home'"),
            ("overlay", "/?ui_mock=1&overlay=1&mode=sr#active-match",
             "document.body.dataset.shell === 'overlay' && document"
             ".querySelector('#am-pane-ovds').matches('.ovx-widget')"),
        ):
            page = ctx.new_page()
            page.add_init_script(_WS_STUB)
            page.goto(mock_server.url + url, wait_until="load",
                      timeout=20_000)
            page.wait_for_function(ready, timeout=10_000)
            if reorphan:
                page.evaluate(_REORPHAN)
            out[shell] = page.evaluate(_AUDIT, [ids, VIEWS, MODES])
            page.close()
    finally:
        ctx.close()
    return out


def _orphans(audit):
    """Outermost orphan id -> set of ids inside it, STATS rows folded."""
    dash, over = audit["dashboard"], audit["overlay"]
    dead = {i for i in dash["shown"]
            if not dash["shown"][i] and not over["shown"].get(i)}
    groups = {}
    for i in dead:
        chain = [p for p in dash["parents"][i] if p in dead]
        groups.setdefault(chain[-1] if chain else i, set()).add(
            "st-*" if i.startswith("st-") else i)
    return groups, sum(i.startswith("st-") for i in dead)


@pytest.fixture(scope="module")
def audit(mock_server, pw_browser):
    return _run(mock_server, pw_browser)


def test_the_audit_reads_the_whole_page(audit):
    ids = _static_ids()
    assert len(ids) == len(set(ids)) and len(ids) > 400, len(ids)
    assert len(VIEWS) >= 12, VIEWS
    for shell in ("dashboard", "overlay"):
        assert len(audit[shell]["shown"]) > 400, shell
    # Every view shows something of its own, so no view was read blank.
    shown = audit["dashboard"]["shown"]
    for v in VIEWS:
        own = "home-overlay" if v == "home" else f"view-{v}"
        assert shown[own] == [v], (own, shown[own])


def test_only_the_listed_containers_show_nowhere(audit):
    groups, stats_rows = _orphans(audit)
    assert groups == _ORPHANS, (
        "A container no view and no overlay can show was added (mount it in "
        "a view section) or a listed one went away (take it out of _ORPHANS)")
    assert stats_rows == _STATS_ROWS


def test_the_coaching_grid_shows_only_the_overlay_widgets(audit):
    dash, over = audit["dashboard"], audit["overlay"]
    assert len(dash["grid"]) > 100, len(dash["grid"])
    assert [i for i in dash["grid"] if dash["shown"][i]] == []
    assert {i for i in over["grid"]
            if over["shown"][i]} == _OVERLAY_GRID_MOUNTS


def test_a_panel_put_back_in_the_hidden_grid_is_named(
        mock_server, pw_browser, audit):
    """Control: replay the s189 and S144-U-255 defects."""
    shown = audit["dashboard"]["shown"]
    assert shown["ib-aug-reco-block"] == ["active-match"]
    assert shown["gold-diff"] == ["active-match"]
    groups, _ = _orphans(_run(mock_server, pw_browser, reorphan=True))
    extra = groups["item-build"] - _ORPHANS["item-build"]
    assert {"ib-aug-reco-block", "ib-aug-reco-list", "gold-diff",
            "gold-diff-val"} <= extra, extra
