"""
tests/snapshot_panels/test_ds_matchup_swing_spoken.py
S144-U-392: the Active Match DS matchup card says whose figure each landed
swing number is.

Measured headless under ?ui_mock=1&mode=sr#active-match at 1920x920 (s144
uiux cycle 386), with every /api/ds-matchup pairing answered: Playwright's
aria snapshot of the card (web/js/panels/ds_matchup.js renderDsMatchup and
_gridHtml) read

  - text: DS matchup Jinx vs Kaisa BOT lane TRADE Jinx 55% removed 30%
    removed Kaisa full combo Jinx lands full combo Enemy team - lane
    opponent marked
  - list:
    - listitem: TOP Teemo ALL IN 62%
    - listitem: JNG Elise BACK OFF 30%
    ...

The head's two "removed" figures were read as bare numbers between the two
names: nothing said that the 55% next to Jinx is the share of Kaisa's health
Jinx's combo removes (pct_b_removed) and the 30% next to Kaisa the share of
Jinx's health Kaisa's combo removes (pct_a_removed). The swing bar's reading
(the marker) was not read at all, and a grid row's "62%" did not say it is
Jinx's swing on a 0-100 scale where 50 is even, nor who it favours. The
full-combo note read "full combo" twice.

After: a landed swing bar is one role="img" whose name says the swing and
both removed figures ("Jinx's swing 55%, favours Jinx. Jinx's combo removes
55% of Kaisa's health; Kaisa's combo removes 30% of Jinx's health"), its
track and painted end labels aria-hidden; a landed grid row's painted swing
is aria-hidden beside a visually hidden .dsm-sr "Jinx's swing 62%, favours
Jinx" (the side is the backend's `favored`, else its +-0.05 band over
net_swing, else the side of 50 the swing sits on); the full-combo chip is
aria-hidden, so the note reads "Jinx lands full combo". Nothing painted moves.

/api/ds-matchup is answered by page routes so nothing leaves the box.
Text-first: aria snapshot, Chromium's own tree over CDP and DOM geometry; no
pixels. Synthetic payloads only.
"""
import json
from urllib.parse import parse_qs, urlparse

import pytest

# swing, pct_a_removed, pct_b_removed, verdict, a_can_full_combo, favored,
# net_swing per enemy. favored / net_swing None = left out of the payload.
# Ekko and Blitzcrank sit inside the backend's +-0.05 "even" band
# (routes_ds_matchup.py _favored) with a swing off 50: Ekko says so through
# `favored`, Blitzcrank only through `net_swing` (verifier round 1).
_PAIRS = {
    "Kaisa": (55, 0.30, 0.55, "trade", True, "A", 0.10),
    "Teemo": (62, 0.20, 0.70, "all_in", False, "A", 0.24),
    "Elise": (30, 0.60, 0.20, "back_off", False, "B", -0.40),
    "Ekko": (52, 0.40, 0.44, "even", False, "even", 0.04),
    "Blitzcrank": (51, 0.40, 0.42, "even", False, None, 0.02),
}


def _payload(champ_a: str, champ_b: str) -> dict:
    swing, a_rem, b_rem, verdict, combo, favored, net = _PAIRS[champ_b]
    out = {"ok": True, "champ_a": champ_a, "champ_b": champ_b,
           "verdict": verdict, "swing_pct": swing,
           "pct_a_removed": a_rem, "pct_b_removed": b_rem,
           "a_can_full_combo": combo, "b_can_full_combo": False,
           "notes": []}
    if favored is not None:
        out["favored"] = favored
    if net is not None:
        out["net_swing"] = net
    return out


def _route(seen: list):
    def handle(route):
        q = parse_qs(urlparse(route.request.url).query)
        a = q.get("champ_a", [""])[0]
        b = q.get("champ_b", [""])[0]
        seen.append(b)
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(_payload(a, b)))
    return handle


_READ = """() => {
  const card = document.getElementById('csv-sugg-ds-matchup');
  const hidden = (e) => !!e.closest('[aria-hidden="true"]');
  const box = (e) => {
    const r = e.getBoundingClientRect();
    return [r.left, r.top, r.width, r.height];
  };
  const swing = card.querySelector('.dsm-swing');
  return {
    shown: !card.hidden,
    swing: {role: swing.getAttribute('role'),
            label: swing.getAttribute('aria-label'),
            hidden: swing.getAttribute('aria-hidden'),
            kids: [...swing.children].map((k) => k.getAttribute('aria-hidden')),
            ends: [...swing.querySelectorAll('.dsm-swing-end')]
              .map((e) => e.textContent.replace(/\\s+/g, ' ').trim())},
    cast: [...card.querySelectorAll('.dsm-cast')].map((e) => ({
      text: e.textContent, hidden: hidden(e), painted: e.checkVisibility()})),
    rows: [...card.querySelectorAll('.dsm-grid-cell')].map((li) => {
      const sw = li.querySelector('.dsm-grid-swing');
      const srs = [...li.querySelectorAll('.dsm-sr')];
      return {
        swing: sw.textContent, swingHidden: hidden(sw),
        swingPainted: sw.checkVisibility(),
        sr: srs.map((s) => s.textContent),
        srBox: srs.map((s) => {
          const cs = getComputedStyle(s);
          return [s.getBoundingClientRect().width,
                  s.getBoundingClientRect().height, cs.position, cs.clipPath];
        }),
        h: li.getBoundingClientRect().height,
      };
    }),
    boxes: [...card.querySelectorAll('*')]
      .filter((e) => !e.closest('.dsm-sr')).map(box),
  };
}"""


def _cdp_names(ctx, page) -> list:
    """Every name Chromium gives a screen reader under the card (ignored
    nodes skipped), in tree order: [role, name]."""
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
        role = n.get("role", {}).get("value")
        if not n.get("ignored") and role in ("StaticText", "image", "img"):
            out.append([role, n.get("name", {}).get("value", "")])
        for c in n.get("childIds", []):
            if c in by_id:
                walk(by_id[c])

    walk(start)
    return out


def _render(pw_browser, mock_server, viewport) -> dict:
    from tests.snapshot_panels.conftest import _WS_STUB

    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport=viewport)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    seen: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/ds-matchup*", _route(seen))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "() => document.querySelectorAll("
            "'#csv-sugg-ds-matchup .dsm-grid-cell:not(.is-empty)').length === 5"
            " && !!document.querySelector('#csv-sugg-ds-matchup .dsm-notes')",
            timeout=10_000)
        page.evaluate("() => new Promise((r) => requestAnimationFrame("
                      "() => requestAnimationFrame(() => r())))")
        got = page.evaluate(_READ)
        got["aria"] = page.locator("#csv-sugg-ds-matchup").aria_snapshot()
        got["cdp"] = _cdp_names(ctx, page)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return got


_BAR = ("Jinx's swing 55%, favours Jinx. Jinx's combo removes 55% of"
        " Kai'Sa's health; Kai'Sa's combo removes 30% of Jinx's health")
_ROW_WORDS = {
    "Teemo": "Jinx's swing 62%, favours Jinx",
    "Elise": "Jinx's swing 30%, favours Elise",
    "Ekko": "Jinx's swing 52%, even",
    "Kaisa": "Jinx's swing 55%, favours Jinx",
    "Blitzcrank": "Jinx's swing 51%, even",
}
_TREE = "\n".join([
    "- text: DS matchup Jinx vs Kai'Sa BOT lane TRADE",
    f'- img "{_BAR}"',
    "- text: Jinx lands full combo",
    '- list "Enemy team - lane opponent marked":',
    f"  - listitem: TOP Teemo ALL IN {_ROW_WORDS['Teemo']}",
    f"  - listitem: JNG Elise BACK OFF {_ROW_WORDS['Elise']}",
    f"  - listitem: MID Ekko EVEN {_ROW_WORDS['Ekko']}",
    f"  - listitem: BOT Kai'Sa lane opponent TRADE {_ROW_WORDS['Kaisa']}",
    f"  - listitem: SUP Blitzcrank EVEN {_ROW_WORDS['Blitzcrank']}",
])

_DESK = {"width": 1920, "height": 920}
_COMPANION = {"width": 923, "height": 1280}


@pytest.fixture(scope="module")
def rendered():
    return {}


def _get(rendered, pw_browser, mock_server, key="desk"):
    if key not in rendered:
        vp = _DESK if key == "desk" else _COMPANION
        rendered[key] = _render(pw_browser, mock_server, vp)
    return rendered[key]


def test_the_card_says_whose_swing_and_removed_figure_each_number_is(
        rendered, pw_browser, mock_server):
    got = _get(rendered, pw_browser, mock_server)
    assert got["shown"]
    assert got["aria"] == _TREE, got["aria"]


def test_the_swing_bar_is_one_named_image_over_its_hidden_drawing(
        rendered, pw_browser, mock_server):
    got = _get(rendered, pw_browser, mock_server)
    s = got["swing"]
    assert (s["role"], s["label"], s["hidden"]) == ("img", _BAR, None), s
    assert s["kids"] and all(k == "true" for k in s["kids"]), s
    # The painted end labels are unchanged: name, then the removed figure.
    # S144-U-393: the display name, not the DDragon id "Kaisa".
    assert s["ends"] == ["Jinx 55% removed", "30% removed Kai'Sa"], s


def test_chromium_reads_no_bare_swing_or_removed_figure(
        rendered, pw_browser, mock_server):
    got = _get(rendered, pw_browser, mock_server)
    names = [n for _, n in got["cdp"]]
    texts = [n.strip() for r, n in got["cdp"] if r == "StaticText"]
    assert texts, "an empty tree must not pass"
    for bare in ("55% removed", "30% removed", "62%", "30%", "52%", "55%",
                 "51%", "full combo"):
        assert bare not in texts, (bare, texts)
    assert _BAR in names, names
    for words in _ROW_WORDS.values():
        assert words in texts, (words, texts)


def test_each_row_paints_its_swing_and_speaks_it_once(
        rendered, pw_browser, mock_server):
    got = _get(rendered, pw_browser, mock_server)
    rows = got["rows"]
    assert [r["swing"] for r in rows] == ["62%", "30%", "52%", "55%", "51%"], rows
    for r, words in zip(rows, ["Teemo", "Elise", "Ekko", "Kaisa", "Blitzcrank"],
                        strict=True):
        assert r["swingPainted"] and r["swingHidden"], r
        # S144-U-394: the lane row (Kai'Sa) speaks its mark first.
        lane = ["lane opponent"] if words == "Kaisa" else []
        assert r["sr"] == [*lane, _ROW_WORDS[words]], r
        for w, h, pos, clip in r["srBox"]:
            assert (w, h, pos, clip) == (1, 1, "absolute", "inset(50%)"), r
    assert len({r["h"] for r in rows}) == 1, rows


def test_the_full_combo_chip_is_painted_and_not_read_twice(
        rendered, pw_browser, mock_server):
    got = _get(rendered, pw_browser, mock_server)
    assert got["cast"] == [{"text": "full combo", "hidden": True,
                            "painted": True}], got["cast"]


def test_the_companion_window_reads_the_same_card(
        rendered, pw_browser, mock_server):
    got = _get(rendered, pw_browser, mock_server, "companion")
    assert got["aria"] == _TREE, got["aria"]
    assert got["swing"]["label"] == _BAR, got["swing"]
