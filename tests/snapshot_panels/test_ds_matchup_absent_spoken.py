"""
tests/snapshot_panels/test_ds_matchup_absent_spoken.py
S144-U-391: the Active Match DS matchup card speaks "not available" where it
paints its "-" sentinels.

Measured headless under ?ui_mock=1&mode=arena#active-match at 1920x920 (s144
uiux cycle 385), with every /api/ds-matchup pairing unanswered: Playwright's
aria snapshot of the card (web/js/panels/ds_matchup.js renderDsMatchup and
_gridHtml) read

  - text: DS matchup Jinx vs Garen - Jinx - - Garen Enemy team
  - list:
    - listitem: Garen - -
    ...

The pending headline read its "-" verdict chip, then the placeholder swing
bar's two end labels with their "-" pcts; each pending grid row read the
champion followed by two bare dashes (verdict and swing). In SR, a row whose
pairing failed read "JNG Elise - -" between landed rows.

After: the painted "-" sentinels and the placeholder swing bar stay drawn but
are aria-hidden, and one visually hidden .dsm-sr span says "not available"
(the S144-U-383 wording), in the head after the lane tag and in each pending
row after the champion. A landed head or row carries no "not available" (its
own swing words are S144-U-392's, pinned in test_ds_matchup_swing_spoken.py).
The .dsm-sr box is a 1px clipped absolute box, out of flow.

/api/ds-matchup is answered by page routes so nothing leaves the box: Arena
answers 404 for every pairing; SR answers ALL IN 62 for Teemo, 404 for Elise
and EVEN 50 for the rest. Text-first: aria snapshot, Chromium's own tree over
CDP and DOM attributes; no pixels. Synthetic payloads only.
"""
import json
from urllib.parse import parse_qs, urlparse

import pytest

_SR = "not available"


def _payload(champ_a: str, champ_b: str, verdict: str, swing: int) -> dict:
    return {"ok": True, "champ_a": champ_a, "champ_b": champ_b,
            "verdict": verdict, "swing_pct": swing,
            "pct_a_removed": 0.5, "pct_b_removed": 0.5, "notes": []}


def _route(mode: str, seen: list):
    def handle(route):
        q = parse_qs(urlparse(route.request.url).query)
        a = q.get("champ_a", [""])[0]
        b = q.get("champ_b", [""])[0]
        seen.append(b)
        if mode == "arena" or b == "Elise":
            route.fulfill(status=404, content_type="application/json",
                          body=json.dumps({"ok": False}))
            return
        body = (_payload(a, b, "all_in", 62) if b == "Teemo"
                else _payload(a, b, "even", 50))
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(body))
    return handle


_READ = """() => {
  const card = document.getElementById('csv-sugg-ds-matchup');
  const hidden = (e) => !!e.closest('[aria-hidden="true"]');
  const dashes = [...card.querySelectorAll('*')].filter((e) =>
    [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim() === '-'));
  return {
    shown: !card.hidden,
    dashes: dashes.map((e) => ({cls: e.className, hidden: hidden(e),
                                painted: e.checkVisibility()})),
    srs: [...card.querySelectorAll('.dsm-sr')].map((e) => {
      const r = e.getBoundingClientRect();
      const cs = getComputedStyle(e);
      return {text: e.textContent, w: r.width, h: r.height,
              pos: cs.position, clip: cs.clipPath, hidden: hidden(e),
              where: e.parentElement.className};
    }),
    swing: (() => {
      const s = card.querySelector('.dsm-swing');
      return s ? {cls: s.className, aria: s.getAttribute('aria-hidden')} : null;
    })(),
    rows: [...card.querySelectorAll('.dsm-grid-cell')].map((li) => ({
      empty: li.classList.contains('is-empty'),
      lane: li.classList.contains('is-lane'),
      h: li.getBoundingClientRect().height,
      sr: li.querySelectorAll('.dsm-sr').length,
      hidden: li.querySelectorAll('[aria-hidden="true"]').length,
    })),
  };
}"""


def _cdp_names(ctx, page) -> list:
    """Every name Chromium gives a screen reader under the card (ignored
    nodes skipped), in tree order."""
    cdp = ctx.new_cdp_session(page)
    try:
        cdp.send("DOM.enable")
        cdp.send("Accessibility.enable")
        root = cdp.send("DOM.getDocument", {"depth": 0})["root"]["nodeId"]
        node = cdp.send("DOM.querySelector",
                        {"nodeId": root, "selector": "#csv-sugg-ds-matchup"})["nodeId"]
        backend = cdp.send("DOM.describeNode", {"nodeId": node})["node"]["backendNodeId"]
        nodes = cdp.send("Accessibility.getFullAXTree")["nodes"]
    finally:
        cdp.detach()
    by_id = {n["nodeId"]: n for n in nodes}
    start = next((n for n in nodes if n.get("backendDOMNodeId") == backend), None)
    assert start is not None, "the card has no accessibility node"
    out: list = []

    def walk(n):
        if not n.get("ignored") and n.get("role", {}).get("value") == "StaticText":
            out.append(n.get("name", {}).get("value", ""))
        for c in n.get("childIds", []):
            if c in by_id:
                walk(by_id[c])

    walk(start)
    return out


def _render(pw_browser, mock_server, mode: str) -> dict:
    from tests.snapshot_panels.conftest import _WS_STUB

    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True,
                                 viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    seen: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/ds-matchup*", _route(mode, seen))
    try:
        page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "() => document.querySelectorAll('#csv-sugg-ds-matchup .dsm-grid-cell')"
            ".length === 5", timeout=10_000)
        landed = 0 if mode == "arena" else 4
        page.wait_for_function(
            "(n) => document.querySelectorAll("
            "'#csv-sugg-ds-matchup .dsm-grid-cell:not(.is-empty)').length === n",
            arg=landed, timeout=10_000)
        # Every pairing has been asked for and answered (the 404s re-render
        # nothing, so the DOM alone cannot say they are in).
        for _ in range(50):
            if len(seen) >= 5:
                break
            page.wait_for_timeout(100)
        # Two frames so a render queued by the last answer has painted.
        page.evaluate("() => new Promise((r) => requestAnimationFrame("
                      "() => requestAnimationFrame(() => r())))")
        got = page.evaluate(_READ)
        got["aria"] = page.locator("#csv-sugg-ds-matchup").aria_snapshot()
        got["cdp"] = _cdp_names(ctx, page)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert len(seen) >= 5, seen
    return got


_ARENA = "\n".join([
    f"- text: DS matchup Jinx vs Garen {_SR}",
    # S144-U-686: the arena fixture names 10 opponents; the grid shows 5
    # and its name says so.
    '- list "Enemy team - 5 of 10 shown":',
    f"  - listitem: Garen {_SR}",
    f"  - listitem: Lulu {_SR}",
    f"  - listitem: Yasuo {_SR}",
    f"  - listitem: Yone {_SR}",
    f"  - listitem: Dr. Mundo {_SR}",
])
# S144-U-392: a landed swing bar is one named image and a landed row says
# whose swing its painted pct is (tests/snapshot_panels/
# test_ds_matchup_swing_spoken.py pins those words). S144-U-393: names are
# display names ("Kai'Sa", "Dr. Mundo"), not DDragon ids
# (test_ds_matchup_display_names.py).
_EVEN = "Jinx's swing 50%, even"
_SR_TREE = "\n".join([
    "- text: DS matchup Jinx vs Kai'Sa BOT lane EVEN",
    f"- img \"{_EVEN}. Jinx's combo removes 50% of Kai'Sa's health;"
    " Kai'Sa's combo removes 50% of Jinx's health\"",
    '- list "Enemy team - lane opponent marked":',
    "  - listitem: TOP Teemo ALL IN Jinx's swing 62%, favours Jinx",
    f"  - listitem: JNG Elise {_SR}",
    f"  - listitem: MID Ekko EVEN {_EVEN}",
    f"  - listitem: BOT Kai'Sa lane opponent EVEN {_EVEN}",
    f"  - listitem: SUP Blitzcrank EVEN {_EVEN}",
])


@pytest.fixture(scope="module")
def rendered():
    return {}


def _get(rendered, pw_browser, mock_server, mode):
    if mode not in rendered:
        rendered[mode] = _render(pw_browser, mock_server, mode)
    return rendered[mode]


@pytest.mark.parametrize(("mode", "tree"), [
    pytest.param("arena", _ARENA, id="arena-all-pending"),
    pytest.param("sr", _SR_TREE, id="sr-one-failed"),
])
def test_the_card_reads_not_available_instead_of_dashes(
        mode, tree, rendered, pw_browser, mock_server):
    got = _get(rendered, pw_browser, mock_server, mode)
    assert got["shown"]
    assert got["aria"] == tree, got["aria"]


@pytest.mark.parametrize(("mode", "spoken"), [
    pytest.param("arena", 6, id="arena-all-pending"),
    pytest.param("sr", 1, id="sr-one-failed"),
])
def test_chromium_reads_no_bare_dash_on_the_card(
        mode, spoken, rendered, pw_browser, mock_server):
    got = _get(rendered, pw_browser, mock_server, mode)
    names = [n.strip() for n in got["cdp"]]
    assert names, "an empty tree must not pass"
    assert "-" not in names, names
    assert names.count(_SR) == spoken, names


@pytest.mark.parametrize(("mode", "dashes"), [
    # Arena: head chip + two swing pcts + verdict and swing of 5 rows.
    pytest.param("arena", 13, id="arena-all-pending"),
    # SR: the landed head paints none; Elise's row paints two.
    pytest.param("sr", 2, id="sr-one-failed"),
])
def test_every_dash_is_still_painted_and_hidden_from_a_reader(
        mode, dashes, rendered, pw_browser, mock_server):
    got = _get(rendered, pw_browser, mock_server, mode)
    assert len(got["dashes"]) == dashes, got["dashes"]
    for d in got["dashes"]:
        assert d["painted"] and d["hidden"], d


@pytest.mark.parametrize("mode", ["arena", "sr"])
def test_the_spoken_words_are_drawn_nowhere_and_only_where_data_is_absent(
        mode, rendered, pw_browser, mock_server):
    got = _get(rendered, pw_browser, mock_server, mode)
    absent = [s for s in got["srs"] if s["text"] == _SR]
    # S144-U-392: the only other spoken words are a landed row's swing words
    # and (S144-U-394) the one "lane opponent" mark of a role-matched grid.
    lane = [s for s in got["srs"] if s["text"] == "lane opponent"]
    swings = [s for s in got["srs"] if s["text"] not in (_SR, "lane opponent")]
    assert len(absent) == (6 if mode == "arena" else 1), got["srs"]
    assert len(swings) == (0 if mode == "arena" else 4), got["srs"]
    assert len(lane) == (0 if mode == "arena" else 1), got["srs"]
    for s in got["srs"]:
        assert not s["hidden"], s
        assert (s["w"], s["h"]) == (1, 1), s
        assert s["pos"] == "absolute" and s["clip"] == "inset(50%)", s
    for s in swings:
        assert s["text"].startswith("Jinx's swing "), s
        assert s["where"].startswith("dsm-grid-cell"), s
    pending = [r for r in got["rows"] if r["empty"]]
    landed = [r for r in got["rows"] if not r["empty"]]
    assert len(pending) == (5 if mode == "arena" else 1), got["rows"]
    for r in pending:
        assert (r["sr"], r["hidden"]) == (1, 2), r
    for r in landed:
        # The painted swing pct is hidden beside its spoken swing words; the
        # lane row also carries its "lane opponent" mark (S144-U-394).
        assert (r["sr"], r["hidden"]) == ((2 if r["lane"] else 1), 1), r
    # The words never change a row's height: pending and landed rows match.
    assert len({r["h"] for r in got["rows"]}) == 1, got["rows"]
    if mode == "arena":
        # Pending head: the placeholder bar is hidden, its words are in the head.
        assert got["swing"]["aria"] == "true", got["swing"]
        assert [s["where"] for s in got["srs"]].count("dsm-head") == 1, got["srs"]
    else:
        assert got["swing"]["aria"] is None, got["swing"]
        assert all(s["where"] != "dsm-head" for s in got["srs"]), got["srs"]
