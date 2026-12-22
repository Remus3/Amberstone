"""
tests/snapshot_panels/test_champ_select_wrong_type_s144u712.py
Champ select names a role, a summoner and a comp verdict only from a value
of the shape it expects (s144 lane uiux, S144-U-712).

Real path, the case: the producer (lcu/champ_select_shape.py) passes the
LCU's assignedPosition through as-is, and the LCU sends it in lower case
("bottom", "utility"; the shape tests under tests/phase_b_champ_select/ pin
that). The role pip map (_csvShortRole, web/js/panels/champ_select.js) only
held upper-case keys - the ?ui_mock=1 fixtures happen to be upper case - so
a real SR draft read "BOTTOM" / "UTILITY" / "MIDDLE" / "JUNGLE" where the
fixture reads ADC / SUP / MID / JG.

Wrong-type path (the S144-U-707 adversarial scan's filed FUTURE): a
non-string served value reached text and a class name through String():
  - an object assignedPosition drew a "[object Object]" role pip, and an
    object or number one on the operator's own cell threw in
    _csvResolveRole (pos.toUpperCase);
  - a non-string summonerName would throw at .slice in _csvRenderTeam (a
    dormant path: only the ally list draws a summoner label, and index.html
    no longer carries #csv-allies-list, so it is guarded, not pinned here);
  - the ARAM COMP VERDICT chip drew "[object Object]" and the class
    csv-bench-verdict-conf--[object Object]; an object recommendation drew
    a STAY banner with csv-bench-verdict--[object Object]; an object
    swap_to / variant_to / reason drew "[object Object]".

Contract pinned here, at the 1920x920 baseline:
  - lower-case positions draw the same pips as upper-case ones;
  - a non-string position draws no pip and throws nothing, and on the
    operator's own cell the counter-picks request simply carries no role
    (the role _csvResolveRole reads: BOT for the fixture, either case);
  - the confidence chip draws only for high / medium / low (any case),
    with only that modifier; anything else, an absent value included,
    draws no chip (it used to claim "low" for an absent value);
  - a recommendation other than stay / swap / variant draws no banner;
    an absent one still reads STAY;
  - no "[object" in the view's text, attributes or class names.
Fixtures are the repo's own ?ui_mock=1 champ select fixtures with synthetic
edits (RM-906: no Riot id of any kind).
"""

import copy
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from tests.snapshot_panels._repaint_clock import RepaintClock
from tests.snapshot_panels.conftest import _WS_STUB

_MOCK = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"
_VP = (1920, 920)
_SHORT = {"TOP": "TOP", "JUNGLE": "JG", "MIDDLE": "MID",
          "BOTTOM": "ADC", "UTILITY": "SUP"}


def _load(mode: str) -> dict:
    return json.loads((_MOCK / f"champ_select_{mode}.json").read_text(encoding="utf-8"))


_READ = """() => {
  const sec = document.getElementById('view-champ-select');
  const attrs = [];
  sec.querySelectorAll('*').forEach((e) => {
    for (const a of e.getAttributeNames()) attrs.push(a + '=' + e.getAttribute(a));
  });
  const pips = (id) => [...document.querySelectorAll('#' + id + ' .csv-team-cell')]
    .map((c) => {
      const p = c.querySelector('.csv-team-cell-pos');
      return p ? p.textContent : null;
    });
  const v = sec.querySelector('.csv-bench-verdict');
  const conf = sec.querySelector('.csv-bench-verdict-conf');
  return {
    text: sec.innerText, attrs,
    enemies: pips('csv-enemies-list'),
    verdict: v ? {cls: v.className,
                  rec: v.querySelector('.csv-bench-verdict-rec').textContent,
                  reason: v.querySelector('.csv-bench-verdict-reason').textContent,
                  conf: conf ? {cls: conf.className, text: conf.textContent} : null}
               : null,
  };
}"""


# The answer is painted in the next animation frame (_csvScheduleRender).
_TWO_FRAMES = """() => new Promise((r) => requestAnimationFrame(
  () => requestAnimationFrame(() => r())))"""


def _render(mock_server, pw_browser, mode: str, data: dict) -> dict:
    mock_server._store["data"] = {}
    body = json.dumps(data)
    ctx = pw_browser.new_context(viewport={"width": _VP[0], "height": _VP[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    clock = RepaintClock(page)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    counters: list[str] = []
    page.on("request", lambda req: counters.append(req.url)
            if "/api/champ-select/counter-picks" in req.url else None)
    reads: list[str] = []
    page.on("requestfinished", lambda req: reads.append(req.url)
            if f"/data/ui_mock/champ_select_{mode}.json" in req.url else None)
    page.route(f"**/data/ui_mock/champ_select_{mode}.json*",
               lambda r: r.fulfill(status=200, body=body,
                                   content_type="application/json"))
    try:
        page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "() => document.querySelectorAll("
            "'#csv-enemies-list .csv-team-cell .csv-team-cell-nm').length >= 5",
            timeout=10_000)
        if mode == "aram":
            page.wait_for_selector("#view-champ-select .csv-bench", timeout=10_000)
        # The view reads its fixture three times: the draft, the operator's own
        # build variants, and in ARAM the comp verdict. On the Rift the tests
        # read the role off the counter-picks request.
        clock.settle(1500 if mode == "aram" else 1000)
        assert len(reads) >= 3, f"{len(reads)} of 3 fixture reads answered"
        assert mode == "aram" or counters, "no counter-picks request"
        page.evaluate(_TWO_FRAMES)
        page.evaluate("() => document.fonts.ready")
        got = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    got["errors"] = errors
    got["counter_roles"] = sorted({
        parse_qs(urlparse(u).query).get("role", [""])[0] for u in counters})
    return got


def _no_object_text(got: dict) -> None:
    assert not got["errors"], got["errors"][:3]
    assert "[object" not in got["text"], [
        ln for ln in got["text"].splitlines() if "[object" in ln]
    bad = [a for a in got["attrs"] if "[object" in a]
    assert not bad, bad[:5]


# ---- SR role pips -------------------------------------------------------

def _sr(case: str) -> dict:
    data = copy.deepcopy(_load("sr"))
    cs = data["champ_select"]
    if case == "lower":
        for p in cs["my_team"] + cs["their_team"]:
            p["assignedPosition"] = p["assignedPosition"].lower()
    elif case == "wrong":
        me = cs["my_cell_id"]
        theirs = cs["their_team"]
        theirs[0]["assignedPosition"] = {"role": "top"}
        theirs[1]["assignedPosition"] = 7
        theirs[2]["assignedPosition"] = ["middle"]
        for p in cs["my_team"]:
            if p["cellId"] == me:
                p["assignedPosition"] = {"role": "bottom"}
    return data


@pytest.fixture(scope="module")
def sr(mock_server, pw_browser):
    return {case: _render(mock_server, pw_browser, "sr", _sr(case))
            for case in ("upper", "lower", "wrong")}


def test_upper_case_fixture_draws_short_role_pips(sr):
    """Control: the fixture as shipped (upper case) draws the short labels."""
    want = [_SHORT[p["assignedPosition"]] for p in _load("sr")["champ_select"]["their_team"]]
    assert sr["upper"]["enemies"] == want, sr["upper"]["enemies"]
    _no_object_text(sr["upper"])


def test_lower_case_positions_draw_the_same_pips(sr):
    assert sr["lower"]["enemies"] == sr["upper"]["enemies"], sr["lower"]["enemies"]
    assert set(sr["lower"]["enemies"]) == set(_SHORT.values()), sr["lower"]["enemies"]
    _no_object_text(sr["lower"])


def test_non_string_positions_draw_no_pip_and_throw_nothing(sr):
    got = sr["wrong"]
    _no_object_text(got)
    upper = sr["upper"]["enemies"]
    assert got["enemies"] == [None, None, None, upper[3], upper[4]], got["enemies"]


def test_operator_role_reads_either_case_and_skips_a_wrong_type(sr):
    # Control: the fixture's own cell is BOTTOM, so the counter-picks
    # request names BOT; lower case reads the same.
    assert sr["upper"]["counter_roles"] == ["BOT"], sr["upper"]["counter_roles"]
    assert sr["lower"]["counter_roles"] == ["BOT"], sr["lower"]["counter_roles"]
    # An object position on the operator's own cell: the request still
    # goes, with no role, and nothing throws.
    assert sr["wrong"]["counter_roles"] == [""], sr["wrong"]["counter_roles"]


# ---- ARAM comp verdict --------------------------------------------------

_ABSENT = object()

_VERDICT_CASES = {
    "conf_high": ({"confidence": "high"}, "high"),
    "conf_caps": ({"confidence": " MEDIUM "}, "medium"),
    "conf_object": ({"confidence": {"level": "high"}}, None),
    "conf_number": ({"confidence": 0.9}, None),
    "conf_unknown": ({"confidence": "bogus"}, None),
    "conf_absent": ({"confidence": _ABSENT}, None),
}


def _aram(edit: dict) -> dict:
    data = copy.deepcopy(_load("aram"))
    v = data["aram_comp_verdict"]
    for k, val in edit.items():
        if val is _ABSENT:
            v.pop(k, None)
        else:
            v[k] = val
    return data


@pytest.fixture(scope="module")
def aram(mock_server, pw_browser):
    cases = {name: edit for name, (edit, _) in _VERDICT_CASES.items()}
    cases.update({
        "rec_object": {"recommendation": {"do": "swap"}},
        "rec_unknown": {"recommendation": "hold"},
        "rec_absent": {"recommendation": _ABSENT},
        "fields_object": {"recommendation": "swap", "swap_to": {"id": "Ashe"},
                          "reason": {"text": "x"}},
        "variant_object": {"recommendation": "variant", "variant_to": ["v1"]},
    })
    return {name: _render(mock_server, pw_browser, "aram", _aram(edit))
            for name, edit in cases.items()}


@pytest.mark.parametrize("case", list(_VERDICT_CASES))
def test_confidence_chip_only_for_a_known_level(aram, case):
    got = aram[case]
    _no_object_text(got)
    assert got["verdict"], "the banner must still draw"
    want = _VERDICT_CASES[case][1]
    if want is None:
        assert got["verdict"]["conf"] is None, got["verdict"]
    else:
        assert got["verdict"]["conf"] == {
            "cls": f"csv-bench-verdict-conf csv-bench-verdict-conf--{want}",
            "text": want}, got["verdict"]


def test_unknown_recommendation_draws_no_banner(aram):
    for case in ("rec_object", "rec_unknown"):
        _no_object_text(aram[case])
        assert aram[case]["verdict"] is None, (case, aram[case]["verdict"])


def test_absent_recommendation_still_reads_stay(aram):
    got = aram["rec_absent"]
    _no_object_text(got)
    assert got["verdict"]["rec"] == "STAY", got["verdict"]
    assert "csv-bench-verdict--stay" in got["verdict"]["cls"], got["verdict"]


def test_non_string_target_and_reason_draw_no_object_text(aram):
    got = aram["fields_object"]
    _no_object_text(got)
    assert got["verdict"]["rec"] == "SWAP -> ?", got["verdict"]
    assert got["verdict"]["reason"] == "", got["verdict"]
    got = aram["variant_object"]
    _no_object_text(got)
    assert got["verdict"]["rec"] == "VARIANT -> ?", got["verdict"]
