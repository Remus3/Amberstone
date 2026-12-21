"""RM-2238: the view follows a TFT match the League client does not name.

The Riot Client starts TFT itself, so the League client idles in gameflow phase
"None" for the whole match, or is closed (no phase). web/js/lib/tft_view_phase.js
corrects the phase handed to the view router from the served ``tft_context``; the
router (web/js/main.js ``_viewAutoDerive``, Settled) is unchanged.

Everything here runs the REAL JS under node: the helper module and the router
functions sliced out of main.js, stubs around them.

  1. NO-CHANGE TABLE - every phase, mode, sticky, flag and tft_context, stale ones
     included, against the router as it was BEFORE the fix (tests/fixtures/
     view_router_before_rm2238.js, cut out of git): only a TFT match may differ.
  2. MIRROR - dashboard/view_router_state.py tft_view_phase gives the same
     answer as the JS on every one of those cases.
  3. SEQUENCES - whole matches through ``_viewResolveAndApply``.

The rendered page is tests/snapshot_panels/
test_tft_view_follows_the_match_rm2238.py. Synthetic values only (RM-906).
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path

import pytest

from dashboard.view_router_state import (
    TFT_POST_SETTLE_MS,
    TFT_REAL_MATCH_MS,
    TftViewMemo,
    derive_view,
    is_postgame_pgr_edge,
    tft_view_phase,
)
from tests.test_view_router_js_parity import (
    MAIN_JS,
    MODES,
    PHASES,
    PRIORS,
    _js_functions,
    _slice,
)

LIB_JS = MAIN_JS.parent / "lib" / "tft_view_phase.js"
OLD_JS = Path(__file__).parent / "fixtures" / "view_router_before_rm2238.js"
_NODE = shutil.which("node")
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_MATCH = {"active": True, "phase": "match", "queue_id": 1100, "source": "standalone"}
_POST = {"active": True, "phase": "post", "queue_id": 1100, "source": "standalone"}
_STORE_POST = dict(_POST, source="last_match")
_LOBBY = {"active": True, "phase": "lobby", "queue_id": 1100, "source": "lcu_queue"}
_INACTIVE = {"active": False, "phase": None, "queue_id": None, "source": None}
_CONTEXTS = [None, _INACTIVE, _LOBBY, _MATCH, _POST, _STORE_POST, [], "match"]
_ANY_LC = {"game_mode": "X"}
# A round file of this match has been read: tft/tft_standalone.py _summary_from_raw.
_ROUND_LC = {"game_mode": "TFT", "source": "tft_standalone", "as_of": {"game_s": 61}}
# What the page remembers: nothing, a match just begun, a match that was played.
_MEMOS = [{}, {"match": True, "sinceMs": 500}, {"match": True, "real": True, "sinceMs": 500}]


def _run_node(tmp_path: Path, body: str, payload: object) -> object:
    assert _NODE is not None, "node is not on PATH; the view tests cannot run"
    lib = re.sub(r"^export ", "", LIB_JS.read_text(encoding="utf-8"), flags=re.MULTILINE)
    script = tmp_path / "tft_view.js"
    script.write_bytes(('"use strict";\n' + lib + "\n" + body).encode("utf-8"))
    done = subprocess.run(
        [_NODE, str(script)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        timeout=120,
        creationflags=_CREATE_NO_WINDOW,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


# One page: the stubs _viewResolveAndApply reads, around one version of the code.
_PAGE = r"""
function page%NAME%() {
  const VIEW_LABELS = {};
  const location = { hash: "" };
  const document = { body: { dataset: {} } };
  const state = { latest: {}, mode: "client" };
  const _VIEW = { gameStarted: null, current: "home", manual: null, bannerDismissed: null };
  let _am = true, _reviews = 0;
  function activeMatchEnabled() { return _am; }
  function _viewSaveManual(id) { _VIEW.manual = id; if (id === "last-match") _reviews += 1; }
  function _viewFromHash() { return null; }
  function fetchAndRenderLastMatch() {}
  function setTimeout() {}
  function applyView(id) { _VIEW.current = id; }
  function _viewBannerShow() {}
  function _viewBannerHide() {}
  const _tftViewMemo = newTftViewMemo();
%CODE%
  return {
    set(v) {
      if ("prior" in v) { _VIEW.gameStarted = v.prior; _VIEW.manual = null; _reviews = 0; }
      if ("am" in v) _am = v.am;
      if ("pick" in v) _VIEW.manual = v.pick;
      if ("memo" in v) Object.assign(_tftViewMemo, newTftViewMemo(), v.memo);
    },
    tick(r) {
      Date.now = () => r.now;
      state.mode = r.mode;
      state.latest = { liveclient: r.lc, tft_context: r.ctx, lcu: r.lcu };
      _viewResolveAndApply(r.lcu);
      return [_VIEW.current, _VIEW.gameStarted, _reviews, _VIEW.manual];
    },
    memo: () => ["match", "real", "sinceMs", "postAtMs", "aborted"].map((k) => _tftViewMemo[k]),
  };
}
"""


def _pages() -> str:
    """Return pageOld (the frozen pre-fix router) and pageNew (main.js today)."""
    src = MAIN_JS.read_text(encoding="utf-8")
    now = _js_functions() + "\n" + _slice(
        src, "function _viewResolveAndApply(latestLcu) {", "\n  // -- WHAT WENT view")
    old = OLD_JS.read_text(encoding="utf-8")
    return "".join(_PAGE.replace("%NAME%", name).replace("%CODE%", code)
                   for name, code in (("Old", old), ("New", now)))


# ------------------------------------------------- 1 + 2: table and mirror

_TABLE = r"""
const inp = JSON.parse(require("fs").readFileSync(0, "utf8"));
const before = pageOld(), after = pageNew();
process.stdout.write(JSON.stringify(inp.map((c) => {
  const [phase, mode, prior, am, live, ctx, memo] = c;
  const row = () => ({ now: 1000, mode, ctx, lc: live ? { game_mode: "X" } : {}, lcu: { phase } });
  before.set({ prior, am });
  after.set({ prior, am, memo });
  const mine = row();
  return [before.tick(row()), after.tick(mine), after.memo(), mine.lcu.phase === phase];
})));
"""


def _cases() -> list[list]:
    return [
        [phase, mode, prior, am, live, ctx, memo]
        for phase in PHASES
        for mode in MODES
        for prior in PRIORS
        for am in (True, False)
        for live in (True, False)
        for ctx in _CONTEXTS
        for memo in _MEMOS
    ]


@pytest.fixture(scope="module")
def table(tmp_path_factory):
    cases = _cases()
    rows = _run_node(tmp_path_factory.mktemp("table"), _pages() + _TABLE, cases)
    assert len(rows) == len(cases)
    return list(zip(cases, rows, strict=True))


def _idle(phase: object) -> bool:
    return phase is None or phase is False or phase in ("", "None") or (phase == 0 and phase is not True)


def _is_tft_case(case: list) -> bool:
    """Return True for the only rows the fix may route in a new way."""
    phase, mode, _prior, _am, live, ctx, memo = case
    if not isinstance(ctx, dict):
        return False
    if ctx["phase"] == "match" and mode == "tft":
        return (_idle(phase) and (live or bool(memo))) or (phase == "Reconnect" and live)
    # The end of a match this page saw. For an idle phase the server serves "post"
    # with mode_key "client" only (dashboard/routes_tft.py tft_context), and the
    # page's own mode may still read "tft" until its next health envelope.
    return ctx is _POST and mode in ("tft", "client") and _idle(phase) and bool(memo)


def test_only_a_tft_match_routes_differently_from_the_router_before_the_fix(table):
    changed: Counter = Counter()
    outside: Counter = Counter()
    sample = []
    for case, (before, after, _memo, untouched) in table:
        assert untouched, "the served lcu block is never mutated"
        if before == after:
            continue
        changed[str(case[1])] += 1
        if not _is_tft_case(case):
            outside[str(case[1])] += 1
            sample.append((case, before, after))
    assert not outside, (dict(outside), sample[:3])
    assert set(changed) == {"tft", "client"}, changed
    client = [c[5]["phase"] for c, (before, after, *_x) in table if c[1] == "client" and before != after]
    assert set(client) == {"post"}


def test_a_match_the_page_never_saw_changes_nothing_after_it(table):
    late = [(before, after) for case, (before, after, *_x) in table if case[5] is _POST and not case[6]]
    assert late
    assert all(before == after for before, after in late)


@pytest.mark.parametrize("mode", ["sr", "aram", "arena", "brawl", "client", "game", None])
def test_no_run_of_ticks_in_another_mode_ever_differs(tmp_path, mode):
    """2000 ticks of any phase against any stale tft_context, picks included."""
    rows = []
    for n in range(2000):
        # Each tick is picked by a digest: the same run every time, and no fixed
        # step from one tick to the next, because the order of the ticks matters.
        ctx, lc, named, phase, pick = hashlib.sha256(f"rm2238-{mode}-{n}".encode()).digest()[:5]
        rows.append({
            "now": n * 2000, "mode": mode, "ctx": _CONTEXTS[ctx % len(_CONTEXTS)],
            "lc": [{}, _ANY_LC, _ROUND_LC][lc % 3],
            "lcu": {"phase": PHASES[phase % len(PHASES)]} if named % 2 else {},
            "pick": ([None] * 9 + ["home", "history", "last-match"])[pick % 12],
        })
    body = _pages() + r"""
const before = pageOld(), after = pageNew();
process.stdout.write(JSON.stringify(JSON.parse(require("fs").readFileSync(0, "utf8")).map((r) => {
  if (r.pick) { before.set({ pick: r.pick }); after.set({ pick: r.pick }); }
  return [before.tick(r), after.tick(r)];
})));
"""
    out = _run_node(tmp_path, body, rows)
    assert [n for n, (a, b) in enumerate(out) if a != b][:5] == []
    assert len({row[0][0] for row in out}) > 3, "the run visits several views"


def test_the_python_mirror_gives_the_same_answers(table):
    misses = []
    for case, (_before, after, memo_js, _u) in table:
        phase, mode, prior, am, live, ctx, seen = case
        memo = TftViewMemo(match=bool(seen), real=bool(seen.get("real")), since_ms=seen.get("sinceMs"))
        latest = {"liveclient": _ANY_LC if live else {}, "tft_context": ctx}
        read = tft_view_phase(memo, phase, latest, mode, 1000)
        held = None if memo.aborted else prior
        r = derive_view(read, mode, held, active_match_enabled=am, live=live)
        edge = int(is_postgame_pgr_edge(read, held))
        got = [r.game_started, edge, [memo.match, memo.real, memo.since_ms, memo.post_at_ms, memo.aborted]]
        # On the edge tick the page shows the review it just pinned, not r.view.
        if got != [after[1], after[2], memo_js] or (not edge and r.view != after[0]):
            misses.append((case, "py", got, r.view, "js", after, memo_js))
    assert not misses, (len(misses), misses[:4])


def test_the_two_times_are_one_number_each():
    src = LIB_JS.read_text(encoding="utf-8")
    assert f"export const TFT_POST_SETTLE_MS = {TFT_POST_SETTLE_MS};" in src
    assert f"export const TFT_REAL_MATCH_MS = {TFT_REAL_MATCH_MS};" in src


# ------------------------------------------------- 3: whole matches

_SEQUENCE = r"""
const p = pageNew(), views = [];
let last = [null, null, 0], now = 0;
for (const r of JSON.parse(require("fs").readFileSync(0, "utf8"))) {
  if (r.pick) { p.set({ pick: r.pick }); continue; }
  now += r.dt;
  last = p.tick({ ...r, now });
  views.push(last[0]);
}
process.stdout.write(JSON.stringify([views, last[2]]));
"""


def _play(tmp_path: Path, rows: list[dict]) -> tuple[list[str], int]:
    views, reviews = _run_node(tmp_path, _pages() + _SEQUENCE, rows)
    return views, reviews


def _row(phase, ctx, *, mode="tft", live=True, rounds=True, dt=2000) -> dict:
    lcu = {} if phase is None else {"phase": phase}
    lc = (_ROUND_LC if rounds else _ANY_LC) if live else {}
    return {"lcu": lcu, "ctx": ctx, "mode": mode, "lc": lc, "dt": dt}


def _after(phase, ctx=None, **kw) -> dict:
    return _row(phase, _POST if ctx is None else ctx, mode="client", live=False, **kw)


_IDLE_PHASES = pytest.mark.parametrize("phase", ["None", None], ids=["league-idle", "league-closed"])


@_IDLE_PHASES
def test_a_match_shows_active_match_and_its_end_opens_the_review_once(tmp_path, phase):
    rows = [_after(phase, _INACTIVE)] + [_row(phase, _MATCH)] * 3 + [_after(phase)] * 3
    views, reviews = _play(tmp_path, rows)
    assert views == ["home"] + ["active-match"] * 3 + ["last-match"] * 3
    assert reviews == 1


@_IDLE_PHASES
def test_a_page_opened_mid_match_behaves_the_same(tmp_path, phase):
    views, reviews = _play(tmp_path, [_row(phase, _MATCH), _after(phase), _after(phase)])
    assert views == ["active-match", "last-match", "last-match"]
    assert reviews == 1


def test_league_closing_or_opening_mid_match_changes_nothing(tmp_path):
    rows = [_row(p, _MATCH) for p in ("None", None, "None", None)] + [_after("None"), _after(None)]
    views, reviews = _play(tmp_path, rows)
    assert views == ["active-match"] * 4 + ["last-match"] * 2
    assert reviews == 1


@_IDLE_PHASES
def test_a_dropped_live_block_mid_match_is_not_the_end(tmp_path, phase):
    rows = [_row(phase, _MATCH), _row(phase, _MATCH, live=False), _row(phase, _MATCH), _after(phase)]
    views, reviews = _play(tmp_path, rows)
    assert views == ["active-match"] * 3 + ["last-match"]
    assert reviews == 1


def test_leaving_the_review_is_not_undone_and_the_next_match_opens(tmp_path):
    rows = [_row("None", _MATCH), _after("None"), {"pick": "home"}, _after("None"),
            _row("None", _MATCH), _after("None")]
    views, reviews = _play(tmp_path, rows)
    assert views == ["active-match", "last-match", "home", "active-match", "last-match"]
    assert reviews == 2, "one per match"


def test_a_stale_tft_flag_with_no_live_block_is_not_a_match(tmp_path):
    # The item-281 rule: a mode flag alone never opens Active Match.
    views, reviews = _play(tmp_path, [_row("None", _MATCH, live=False)] * 2)
    assert views == ["home", "home"]
    assert reviews == 0


def test_an_rc_restart_mid_match_is_not_the_end(tmp_path):
    # A restarted RC serves the previous game from the match store until it has
    # read the TFT client's log again.
    rows = [_row("None", _MATCH), _after("None", _INACTIVE), _after("None", _STORE_POST),
            _after("None", _STORE_POST), _row("None", _MATCH), _after("None")]
    views, reviews = _play(tmp_path, rows)
    assert views == ["active-match"] * 5 + ["last-match"]
    assert reviews == 1


def test_a_match_that_ended_during_an_rc_restart_still_opens_the_review(tmp_path):
    rows = [_row("None", _MATCH), _after("None", _INACTIVE)] + [_after("None", _STORE_POST, dt=5000)] * 6
    views, reviews = _play(tmp_path, rows)
    assert views == ["active-match"] * 5 + ["last-match"] * 3
    assert reviews == 1


def test_tft_from_the_league_client_that_ends_in_none_opens_the_review(tmp_path):
    rows = [_row("InProgress", _MATCH), _after("None"), _after("None")]
    views, reviews = _play(tmp_path, rows)
    assert views == ["active-match", "last-match", "last-match"]
    assert reviews == 1


def test_a_league_game_after_a_tft_one_is_never_ended_by_the_tft_context(tmp_path):
    # The server holds "post" for 30 min after a TFT match, so a League loading
    # screen whose phase drops for a tick is served phase "" + post.
    rows = [_row("None", _MATCH), _after("None"), _after("ChampSelect", _INACTIVE),
            _after("GameStart", _INACTIVE), _after(None), _after("None"),
            _row("InProgress", _INACTIVE, mode="aram"), _after("EndOfGame")]
    views, reviews = _play(tmp_path, rows)
    assert views == ["active-match", "last-match", "champ-select", "active-match",
                     "active-match", "active-match", "active-match", "last-match"]
    assert reviews == 2, "one per match"


@_IDLE_PHASES
def test_an_aborted_start_does_not_reopen_the_previous_review(tmp_path, phase):
    # Recorded 2026-12-13: a match read as running at 22:21:29 with no game id and
    # no round file, over at 22:21:51, and the real one began at 22:22:18.
    rows = [_row(phase, _MATCH), _after(phase)]
    rows += [_row(phase, _MATCH, rounds=False)] * 11 + [_after(phase)] * 2
    rows += [_row(phase, _MATCH, rounds=False), _row(phase, _MATCH), _after(phase)]
    views, reviews = _play(tmp_path, rows)
    assert views == (["active-match", "last-match"] + ["active-match"] * 11 + ["home"] * 2
                     + ["active-match"] * 2 + ["last-match"])
    assert reviews == 2, "one per match that was played"


def test_a_long_match_whose_round_file_was_never_read_still_opens_the_review(tmp_path):
    ticks = TFT_REAL_MATCH_MS // 2000 + 1
    views, reviews = _play(tmp_path, [_row("None", _MATCH, rounds=False)] * ticks + [_after("None")])
    assert views[-1] == "last-match"
    assert reviews == 1


@pytest.mark.parametrize("prior", [[], [_row("InProgress", _MATCH)]], ids=["page-opened", "mid-match"])
def test_a_tft_reconnect_is_still_the_match(tmp_path, prior):
    rows = [*prior, _row("Reconnect", _MATCH), _row("InProgress", _MATCH), _after("EndOfGame")]
    views, reviews = _play(tmp_path, rows)
    assert views == ["active-match"] * (len(prior) + 2) + ["last-match"]
    assert reviews == 1


def test_a_reconnect_prompt_with_no_tft_client_is_not_the_match(tmp_path):
    views, _reviews = _play(tmp_path, [_row("Reconnect", _MATCH, live=False)])
    assert views == ["home"]


# ------------------------------------------------- wiring


def test_every_path_to_the_router_stamps_the_context_first():
    src = MAIN_JS.read_text(encoding="utf-8")
    stamp = "state.latest.tft_context = st.tft_context || null;"
    chunks = src.split(stamp)
    assert len(chunks) == 4, "the SSE stream, the HTTP fallback and the LCU poller"
    for after in chunks[1:]:
        assert "handleLcuEnvelope(st.lcu)" in after[:4000]
