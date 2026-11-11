"""
tests/snapshot_panels/test_champ_select_ta_verdict_whole_text.py
S144-U-309 (s144 uiux): the champ select TEAM ANALYSIS head shows its whole
verdict line at every window size, in every mode - the one actionable line
(#csv-ta-verdict, web/js/panels/champ_select.js _csvTeamAnalysisVerdict,
written by _csvRenderTeamAnalysis) wraps inside the head instead of
ellipsising with no title. Styled in web/css/panels/champ_select_view.css.

MEASURED headless before the fix (/?ui_mock=1&mode=<m>#champ-select): see
the S144-U-309 ruling in docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md for the
per-mode, per-size cut widths. The verdict carried no title (the head's own
title is the expand / collapse hint), so a cut word could not be read at all.

RULING: the verdict wraps (white-space normal, overflow-wrap anywhere), the
S144-U-305 .. S144-U-308 precedent. TEAM ANALYSIS and the [+] caret stay
whole on the head's first line; the head keeps its --hit-min floor.

S144-U-315 (s144 uiux): under a 400 px head the head STACKS - TEAM ANALYSIS
and the caret on its first row, the verdict on its own row under them across
the whole head - instead of squeezing the verdict into the 107 - 225 px left
between the title and the caret, where the longest line took 3 - 5 lines
(1440x900 / 1366x768: 3, 1280x720: 4, 380x800: 5; measured before the fix).
Stacked it reads in 2. A head of 400 px and up keeps the one-row layout
(title, verdict, caret, left to right), the 1920x920 baseline included.
The served verdict still fits the 42 px --hit-min head in both layouts.

The "long" state is synthetic: the two CC endpoints are routed to payloads
that select the longest verdict the rule can write (the conditional-CC
deficit line, two-digit seconds on both sides). No game data.
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_VPS = [(1920, 920), (1536, 864), (1440, 900), (1366, 768), (1280, 720),
        (1100, 800), (920, 1280), (720, 900), (380, 800)]
# S144-U-315: the head width (px) below which it stacks.
_STACK_BELOW = 400
# Worked out from the pre-fix measurement, not from the code: the head
# widths (+-1 px) these sizes give in every mode (538 / 418 / 388 / 365 /
# 338 / 990 / 810 / 610 / 270), so which layout each size gets is fixed
# here, and the container query must not move the head's width.
_HEAD_W = {(1920, 920): 538, (1536, 864): 418, (1440, 900): 388,
           (1366, 768): 365, (1280, 720): 338, (1100, 800): 990,
           (920, 1280): 810, (720, 900): 610, (380, 800): 270}
# The long line's line count beside the title before the fix, at the sizes
# that now stack (measured, every mode); stacked it must take fewer.
_LONG_LINES_BEFORE = {(1440, 900): 3, (1366, 768): 3, (1280, 720): 4,
                      (380, 800): 5}
_IDS = [f"{w}x{h}" for w, h in _VPS]
_MODES = ["sr", "aram", "arena"]
_SHEET = ("*, *::before, *::after { transition: none !important;"
          " animation: none !important; }")

# ccb: ok, the two chains within 0.5 s and tier "warn", so the rule falls
# through to ccp; ccp: a 10+ s conditional deficit.
_CCB = {"ok": True, "tier": "warn", "ratio": 1.0,
        "ally_avg_cc_blended_ehp": 2410.0, "enemy_avg_cc_blended_ehp": 2388.0,
        "ally_total_cc_seconds": 11.2, "enemy_total_cc_seconds": 11.4}
_CCP = {"ok": True, "tier": "bad", "ratio": 0.18,
        "ally_conditional_cc_s": 10.4, "enemy_conditional_cc_s": 16.9,
        "ally_total_cc_seconds": 10.4, "enemy_total_cc_seconds": 16.9}
_LONG = "Conditional-CC deficit - enemy setups land 16.9s vs your 10.4s"

_READ = """() => {
  const box = (e) => e.getBoundingClientRect();
  const head = document.getElementById('csv-ta-head');
  const v = document.getElementById('csv-ta-verdict');
  const t = head.querySelector('.csv-ta-title');
  const c = document.getElementById('csv-ta-caret');
  const hr = box(head);
  const part = (e) => {
    const r = box(e);
    const cs = getComputedStyle(e);
    return {
      text: e.textContent, cutX: e.scrollWidth - e.clientWidth,
      cutY: e.scrollHeight - e.clientHeight,
      inL: r.left - hr.left, inR: hr.right - r.right,
      inT: r.top - hr.top, inB: hr.bottom - r.bottom,
      left: r.left, right: r.right, top: r.top, w: r.width, h: r.height,
      lines: Math.round(r.height / parseFloat(cs.lineHeight)),
      fs: parseFloat(cs.fontSize), title: e.getAttribute('title'),
    };
  };
  return {
    shown: !document.getElementById('csv-team-analysis').hidden
      && hr.width > 0,
    head: {h: hr.height, w: hr.width,
           hit: parseFloat(getComputedStyle(document.documentElement)
             .getPropertyValue('--hit-min'))},
    verdict: part(v), title: part(t), caret: part(c),
    pageOverflow: document.documentElement.scrollWidth - window.innerWidth,
  };
}"""


def _measure(mock_server, pw_browser, vp, mode, state):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": vp[0], "height": vp[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if state == "long":
        page.route("**/api/cc-blended-ehp-threat*", lambda r: r.fulfill(
            status=200, content_type="application/json",
            body=json.dumps(_CCB)))
        page.route("**/api/cc-conditional-pressure*", lambda r: r.fulfill(
            status=200, content_type="application/json",
            body=json.dumps(_CCP)))
    want = _LONG if state == "long" else ""
    try:
        page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(want) => { const v = document.getElementById('csv-ta-verdict');"
            " const b = document.getElementById('csv-team-analysis');"
            " if (!v || !b || b.hidden) return false;"
            " const t = v.textContent.trim();"
            " return want ? t === want : (t && t !== '-'); }",
            arg=want, timeout=10_000)
        page.add_style_tag(content=_SHEET)
        page.evaluate("() => document.fonts.ready")
        got = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return got


@pytest.fixture(scope="module")
def measured():
    return {}


def _get(measured, mock_server, pw_browser, vp, mode, state):
    key = (vp, mode, state)
    if key not in measured:
        measured[key] = _measure(mock_server, pw_browser, vp, mode, state)
    return measured[key]


@pytest.mark.parametrize("state", ["served", "long"])
@pytest.mark.parametrize("mode", _MODES)
@pytest.mark.parametrize("vp", _VPS, ids=_IDS)
def test_ta_verdict_is_whole(measured, mock_server, pw_browser, vp, mode,
                             state):
    got = _get(measured, mock_server, pw_browser, vp, mode, state)
    # Anchors: the head painted, with a real verdict (an empty read passes).
    assert got["shown"], (vp, mode, state)
    if state == "long":
        assert got["verdict"]["text"] == _LONG, got["verdict"]
    else:
        assert got["verdict"]["text"].strip() not in ("", "-"), got
    cut = [(p["text"], p["cutX"], p["cutY"])
           for p in (got["verdict"], got["title"], got["caret"])
           if p["cutX"] > 0 or p["cutY"] > 0]
    assert not cut, (vp, mode, state, cut)
    out = [(p["text"], round(p["inL"], 1), round(p["inR"], 1),
            round(p["inT"], 1), round(p["inB"], 1))
           for p in (got["verdict"], got["title"], got["caret"])
           if min(p["inL"], p["inR"], p["inT"], p["inB"]) < -0.5]
    assert not out, (vp, mode, state, out)
    assert got["pageOverflow"] <= 0, got["pageOverflow"]


@pytest.mark.parametrize("state", ["served", "long"])
@pytest.mark.parametrize("mode", _MODES)
@pytest.mark.parametrize("vp", _VPS, ids=_IDS)
def test_ta_head_keeps_its_order_and_floor(measured, mock_server, pw_browser,
                                           vp, mode, state):
    # STRUCTURE / HIT-TARGETS: the head width is the pre-fix width (the
    # container query moved nothing); at 400 px and up TEAM ANALYSIS, the
    # verdict and the caret sit left to right on one row; under 400 px the
    # title and caret share the first row and the verdict runs under both,
    # from the title's left edge. Title and caret stay one line each, the
    # head keeps the --hit-min floor, every part stays on --fs-xs.
    got = _get(measured, mock_server, pw_browser, vp, mode, state)
    t, v, c = got["title"], got["verdict"], got["caret"]
    assert abs(got["head"]["w"] - _HEAD_W[vp]) <= 1, (vp, mode, got["head"])
    if _HEAD_W[vp] >= _STACK_BELOW:
        assert t["right"] <= v["left"] + 0.5, (vp, mode, state, t, v)
        assert v["right"] <= c["left"] + 0.5, (vp, mode, state, v, c)
    else:
        assert v["top"] >= t["top"] + t["h"] - 0.5, (vp, mode, state, t, v)
        assert v["top"] >= c["top"] + c["h"] - 0.5, (vp, mode, state, c, v)
        assert abs(c["top"] - t["top"]) <= 0.5, (vp, mode, state, t, c)
        assert t["right"] <= c["left"] + 0.5, (vp, mode, state, t, c)
        assert abs(v["left"] - t["left"]) <= 0.5, (vp, mode, state, t, v)
        # The verdict row spans the head (title left edge to caret right).
        assert v["right"] >= c["right"] - 0.5 or v["lines"] == 1, (
            vp, mode, state, v, c)
    assert t["lines"] == 1 and c["lines"] == 1, (vp, mode, state, t, c)
    assert got["head"]["h"] >= got["head"]["hit"] - 0.5, got["head"]
    assert v["fs"] == t["fs"] == c["fs"] == 16, (v["fs"], t["fs"], c["fs"])
    # The served verdicts are short: one line wherever the head is 270 px
    # or wider in either layout, and the head stays at the 42 px floor.
    if state == "served":
        assert v["lines"] == 1, (vp, mode, state, v)
        assert got["head"]["h"] <= got["head"]["hit"] + 0.5, (
            vp, mode, got["head"])


@pytest.mark.parametrize("mode", _MODES)
@pytest.mark.parametrize("vp", sorted(_LONG_LINES_BEFORE), ids=lambda v:
                         f"{v[0]}x{v[1]}")
def test_stacked_head_reads_the_long_line_in_two(measured, mock_server,
                                                 pw_browser, vp, mode):
    # S144-U-315: stacked, the longest verdict takes 2 lines, fewer than it
    # took beside the title (3 - 5), and the head is no taller than before
    # plus one 2 px row gap and a 19.2 px title row.
    got = _get(measured, mock_server, pw_browser, vp, mode, "long")
    v = got["verdict"]
    assert v["text"] == _LONG, v
    assert v["lines"] == 2 < _LONG_LINES_BEFORE[vp], (vp, mode, v)
    assert got["head"]["h"] <= 2 * 19.2 + 19.2 + 2 + 0.5, (vp, mode,
                                                            got["head"])
