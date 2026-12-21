"""RM-2238: the view follows a TFT match the League client does not name.

The Riot Client starts TFT itself, so the League client idles in gameflow phase
"None" for the whole match, or is closed (no phase). web/js/lib/tft_view_phase.js
corrects the phase handed to the view router from the served ``tft_context``; the
router (web/js/main.js ``_viewAutoDerive``, Settled) is unchanged.

Everything here runs the REAL JS under node: the helper module and the router
functions sliced out of main.js.

  1. NO-CHANGE TABLE - every phase, mode, sticky, flag and tft_context: the view,
     the sticky and the review edge with the correction equal those without it,
     except for an idle phase during, or at the end of, a TFT match.
  2. MIRROR - dashboard/view_router_state.py tft_view_phase gives the same
     answer as the JS on every one of those cases.
  3. SEQUENCES - whole matches through ``_viewResolveAndApply``.

The rendered page is tests/snapshot_panels/
test_tft_view_follows_the_match_rm2238.py. Synthetic values only (RM-906).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from dashboard.view_router_state import (
    TFT_POST_SETTLE_MS,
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
_NODE = shutil.which("node")
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_MATCH = {"active": True, "phase": "match", "queue_id": 1100, "source": "standalone"}
_POST = {"active": True, "phase": "post", "queue_id": 1100, "source": "standalone"}
_STORE_POST = dict(_POST, source="last_match")
_LOBBY = {"active": True, "phase": "lobby", "queue_id": 1100, "source": "lcu_queue"}
_INACTIVE = {"active": False, "phase": None, "queue_id": None, "source": None}
_CONTEXTS = [None, _INACTIVE, _LOBBY, _MATCH, _POST, _STORE_POST, [], "match"]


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


# ------------------------------------------------- 1 + 2: table and mirror

_TABLE = r"""
const state = { latest: {} };
const _VIEW = { gameStarted: null };
let _am = true, _saved = 0;
function activeMatchEnabled() { return _am; }
function _viewSaveManual() { _saved += 1; }
function fetchAndRenderLastMatch() {}
function setTimeout() {}
%ROUTER%
function derive(lcu, c) {
  _VIEW.gameStarted = c[2]; _am = c[3]; _saved = 0;
  return [_viewAutoDerive(lcu, c[1]), _VIEW.gameStarted, _saved];
}
const inp = JSON.parse(require("fs").readFileSync(0, "utf8"));
process.stdout.write(JSON.stringify(inp.map((c) => {
  state.latest = { liveclient: c[4] ? { game_mode: "X" } : {}, tft_context: c[5] };
  const memo = { match: c[6], postAtMs: null };
  const lcu = { phase: c[0] };
  const read = tftViewLcu(memo, lcu, state.latest, 1000);
  return [derive(lcu, c), derive(read, c), read.phase, memo.match, memo.postAtMs, lcu.phase === c[0]];
})));
"""


def _cases() -> list[list]:
    return [
        [phase, mode, prior, am, live, ctx, seen]
        for phase in PHASES
        for mode in MODES
        for prior in PRIORS
        for am in (True, False)
        for live in (True, False)
        for ctx in _CONTEXTS
        for seen in (True, False)
    ]


def _idle(phase: object) -> bool:
    return phase is None or phase is False or phase in ("", "None") or (phase == 0 and phase is not True)


def _is_tft_correction(case: list) -> bool:
    phase, _mode, _prior, _am, live, ctx, seen = case
    if not _idle(phase) or not isinstance(ctx, dict):
        return False
    return (ctx["phase"] == "match" and (live or seen)) or (ctx is _POST and seen)


def test_only_an_unnamed_tft_match_routes_differently(tmp_path):
    cases = _cases()
    rows = _run_node(tmp_path, _TABLE.replace("%ROUTER%", _js_functions()), cases)
    assert len(rows) == len(cases)
    changed_outside = []
    changed_inside = 0
    for case, (before, after, phase, _seen, _at, untouched) in zip(cases, rows, strict=True):
        assert untouched, "the served lcu block is never mutated"
        if _is_tft_correction(case):
            changed_inside += before != after
        elif before != after or phase != case[0]:
            changed_outside.append((case, before, after))
    assert not changed_outside, (len(changed_outside), changed_outside[:8])
    assert changed_inside > 0, "the table never reached the case the fix is for"


def test_the_python_mirror_gives_the_same_answers(tmp_path):
    cases = _cases()
    rows = _run_node(tmp_path, _TABLE.replace("%ROUTER%", _js_functions()), cases)
    misses = []
    for case, (_before, after, phase, seen, at, _u) in zip(cases, rows, strict=True):
        raw, mode, prior, am, live, ctx, was_seen = case
        memo = TftViewMemo(match=was_seen)
        got_phase = tft_view_phase(memo, raw, ctx, live=live, now_ms=1000)
        r = derive_view(got_phase, mode, prior, active_match_enabled=am, live=live)
        got = [[r.view, r.game_started, int(is_postgame_pgr_edge(got_phase, prior))],
               got_phase, memo.match, memo.post_at_ms]
        if got != [after, phase, seen, at]:
            misses.append((case, "py", got, "js", [after, phase, seen, at]))
    assert not misses, (len(misses), misses[:8])


def test_the_settle_time_is_one_number():
    src = LIB_JS.read_text(encoding="utf-8")
    assert f"export const TFT_POST_SETTLE_MS = {TFT_POST_SETTLE_MS};" in src


# ------------------------------------------------- 3: whole matches

_SEQUENCE = r"""
const VIEW_LABELS = {};
const location = { hash: "" };
const document = { body: { dataset: {} } };
const state = { latest: {}, mode: "client" };
const _VIEW = { gameStarted: null, current: "home", manual: null, bannerDismissed: null };
const views = [];
let reviews = 0, now = 0;
Date.now = () => now;
function activeMatchEnabled() { return true; }
function _viewSaveManual(id) { _VIEW.manual = id; if (id === "last-match") reviews += 1; }
function _viewFromHash() { return null; }
function fetchAndRenderLastMatch() {}
function setTimeout() {}
function applyView(id) { _VIEW.current = id; }
function _viewBannerShow() {}
function _viewBannerHide() {}
const _tftViewMemo = newTftViewMemo();
%ROUTER%
%RESOLVE%
for (const r of JSON.parse(require("fs").readFileSync(0, "utf8"))) {
  if (r.pick) { _VIEW.manual = r.pick; continue; }
  now += r.dt;
  state.mode = r.mode;
  state.latest = { liveclient: r.live ? { game_mode: "X" } : {}, tft_context: r.ctx, lcu: r.lcu };
  _viewResolveAndApply(r.lcu);
  views.push(_VIEW.current);
}
process.stdout.write(JSON.stringify([views, reviews]));
"""


def _play(tmp_path: Path, rows: list[dict]) -> tuple[list[str], int]:
    resolve = _slice(MAIN_JS.read_text(encoding="utf-8"),
                     "function _viewResolveAndApply(latestLcu) {", "\n  // -- WHAT WENT view")
    body = _SEQUENCE.replace("%ROUTER%", _js_functions()).replace("%RESOLVE%", resolve)
    views, reviews = _run_node(tmp_path, body, rows)
    return views, reviews


def _row(phase, ctx, *, mode="tft", live=True, dt=2000) -> dict:
    lcu = {} if phase is None else {"phase": phase}
    return {"lcu": lcu, "ctx": ctx, "mode": mode, "live": live, "dt": dt}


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


# ------------------------------------------------- wiring


def test_every_path_to_the_router_stamps_the_context_first():
    src = MAIN_JS.read_text(encoding="utf-8")
    stamp = "state.latest.tft_context = st.tft_context || null;"
    chunks = src.split(stamp)
    assert len(chunks) == 4, "the SSE stream, the HTTP fallback and the LCU poller"
    for after in chunks[1:]:
        assert "handleLcuEnvelope(st.lcu)" in after[:4000]
