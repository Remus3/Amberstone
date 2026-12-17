"""
tests/snapshot_panels/test_operator_hidden_pills_s144u760.py
S144-U-760 (s144 uiux): a header pill the operator hid stays hidden in
every state, so no slot appears or vanishes when its value arrives.

THE DEFECT. MEASURED headless (fixtures sr / aram / arena / brawl /
adv_null_fields / adv_no_coach / tft / tft_live_s134 at /#active-match,
1920x920) before this slice. The operator hid four row-1 header pills:
KDA and the summoner-spell pills (2026-04-25, header.css `header .kda`,
`header .self-spells`, display none !important) and the CS and vision
pills (2026-04-29, map_state.css `.cs-pill` / `.vis-pill`, display none).
Those hides cover a pill only while it HAS a value. renderHeader adds
.hidden to a pill with no value, and the static-pill rule
(`header .cs-pill.hidden { display: inline-flex !important }`, 0,2,1)
out-ranks them, so:
- on sr (CS 72) the CS pill was gone, but on aram / arena / brawl and the
  adversarial fixtures (no CS) a faded "CS -" took a 185px slot;
- the vision pill showed a faded "-" on every fixture (no fixture carries
  a vision score), so on sr it sat at x 905 and on aram at x 1102 - the
  row reflowed by the CS slot when a CS value arrived;
- in TFT renderHeader adds .hidden to KDA, so a faded, unnamed "-" took a
  125px slot at x 614 for the whole TFT game (KDA is hidden everywhere
  else).

THE RULING (recorded in docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md). The
operator's hides win in every state: KDA, summoner spells, CS and vision
are absent from the header whether or not they have a value. Rejected:
showing CS and vision values (it reverses an explicit operator ask; every
later operator word on these pills - s162 pre-game, s219 Post Game Review -
removed more of them, none brought one back).

THE FIX. web/css/panels/header.css: one rule after the static-pill block,
`body header .kda.hidden, ... .vis-pill.hidden { display: none !important }`
(0,2,2), so the placeholder form loses to the operator hide. The
static-pill rule still holds a no-data placeholder for every pill that is
shown with a value (WIN, zone, clock, heartbeat).

Synthetic values only (RM-906).
"""
import pytest

from tests.snapshot_panels.test_header_row1_pills_spoken_s144u759 import (
    _Open,
    _data,
)

_HIDDEN = ("champion-pill", "kda", "self-spells", "cs-pill", "vis-pill")
_ROW = ("win-pill", "zone-pill", "game-time", "heartbeat")
# fixture -> data-mode it boots into.
_FIXTURES = {
    "sr": "sr", "aram": "aram", "arena": "arena", "brawl": "brawl",
    "adv_null_fields": "sr", "adv_no_coach": "sr",
    "tft": "tft", "tft_live_s134": "tft",
}

_STATE = """(ids) => {
  const out = {};
  for (const id of ids) {
    const p = document.getElementById(id);
    if (!p) { out[id] = null; continue; }
    const b = p.getBoundingClientRect();
    out[id] = {cls: String(p.className),
               display: getComputedStyle(p).display,
               shown: p.checkVisibility(),
               x: Math.round(b.x), w: Math.round(b.width)};
  }
  return out;
}"""

# The ids of the header row-1 pills a reader sees, left to right.
_SHOWN_ROW = """() => [...document.querySelectorAll('.header-row-1 > [id]')]
  .filter((n) => n.checkVisibility())
  .sort((a, b) => a.getBoundingClientRect().x - b.getBoundingClientRect().x)
  .map((n) => ({id: n.id}))"""


@pytest.fixture
def open_page(mock_server, pw_browser):
    made: list[_Open] = []

    def _make(name):
        pg = _Open(mock_server, pw_browser, _data(name), _FIXTURES[name])
        made.append(pg)
        return pg

    yield _make
    for pg in made:
        errors = pg.errors
        pg.close()
        assert not errors, errors[:3]


def _state(pg, ids):
    return pg.page.evaluate(_STATE, list(ids))


@pytest.mark.parametrize("name", list(_FIXTURES))
def test_operator_hidden_pills_are_absent(open_page, name):
    pg = open_page(name)
    got = _state(pg, _HIDDEN)
    for pid in _HIDDEN:
        p = got[pid]
        assert p is not None, pid
        assert p["display"] == "none", (name, pid, p)
        assert not p["shown"], (name, pid, p)
        assert pg.say(pid) is None, (name, pid)


def test_the_slot_map_does_not_move_when_a_value_arrives(open_page):
    """Sr carries a CS value, aram does not: the shown pills sit in the
    same slots on both, and the row has only the shown pills."""
    sr_pg, aram_pg = open_page("sr"), open_page("aram")
    sr = _state(sr_pg, _ROW + _HIDDEN)
    aram = _state(aram_pg, _ROW + _HIDDEN)
    row = [pg.page.evaluate(_SHOWN_ROW) for pg in (sr_pg, aram_pg)]
    assert row[0] == row[1], row
    ids = [r["id"] for r in row[0]]
    assert [i for i in ids if i in _ROW] == list(_ROW), ids
    assert not set(ids) & set(_HIDDEN), ids
    for pid in _ROW:
        assert sr[pid]["shown"] and aram[pid]["shown"], (pid, sr[pid], aram[pid])
        assert (sr[pid]["x"], sr[pid]["w"]) == (aram[pid]["x"], aram[pid]["w"]), (
            pid, sr[pid], aram[pid])


def test_a_value_written_live_or_cleared_keeps_the_pill_hidden(open_page):
    """Both renderHeader forms: a value (no .hidden, a CS/m class) and no
    value (.hidden). Neither shows the pill nor moves a shown pill."""
    pg = open_page("aram")
    before = _state(pg, _ROW)
    pg.page.evaluate("""() => {
      const cs = document.getElementById('cs-pill');
      document.getElementById('cs-val').textContent = '245 \\u00b7 7.5/m';
      cs.className = 'cs-pill cs-good';
      const vis = document.getElementById('vis-pill');
      document.getElementById('vis-val').textContent = '48';
      vis.classList.remove('hidden');
      document.getElementById('kda').classList.remove('hidden');
    }""")
    valued = _state(pg, _ROW + _HIDDEN)
    pg.page.evaluate("""() => {
      for (const id of ['cs-pill', 'vis-pill', 'kda', 'self-spells']) {
        document.getElementById(id).classList.add('hidden');
      }
    }""")
    cleared = _state(pg, _ROW + _HIDDEN)
    for snap in (valued, cleared):
        for pid in _HIDDEN:
            assert snap[pid]["display"] == "none", (pid, snap[pid])
        for pid in _ROW:
            assert (snap[pid]["x"], snap[pid]["w"]) == (
                before[pid]["x"], before[pid]["w"]), (pid, snap[pid], before[pid])


def test_the_static_pill_rule_still_holds_shown_placeholders(open_page):
    """The fix must not reach the pills that ARE shown: a no-data WIN and
    zone pill keep a faded placeholder in their slot (aram has neither)."""
    got = _state(open_page("aram"), ("win-pill", "zone-pill"))
    for pid in ("win-pill", "zone-pill"):
        p = got[pid]
        assert "hidden" in p["cls"].split(), (pid, p)
        assert p["shown"] and p["display"] == "flex", (pid, p)
