"""
tests/snapshot_panels/test_tft_last_match_facts_semantics.py
S144-U-382 (s144 uiux): the TFT Post Game Review facts row is a named list of
label / value pairs, and a value the record does not carry is spoken as
"not recorded" instead of a bare "-".

WHY. web/js/panels/last_match.js _renderTftLastMatch drew the facts row
(Final HP / Level / Gold left / Rounds / Duration) as a div grid of
label span + value span, with no list, no group and no name, so a screen
reader heard nine loose words ("Final HP 0 Level - Gold left - ...") with no
boundary between one fact and the next, and every value the record does not
carry as a bare "-" (read as "dash" or skipped). The stock fixture is the
real payload RC served for a TFT game whose end-of-game source records no
level, gold or round, so three of its five facts are that "-".

MEASURED headless under /?ui_mock=1&mode=tft#last-match at 1920x920 on the
prior tree: the accessibility tree held the facts as bare text nodes under
#lm-tft (no list, term, definition or group role), and the three unknown
values as the text "-".

Fix: the row is a <dl> named "Match facts" (each fact a <div> holding one
<dt> label and one <dd> value, valid HTML), so a screen reader hears each
term with its value; an unknown value keeps its visible "-" (aria-hidden)
and carries a visually hidden "not recorded" for the screen reader. The
paint is unchanged: same boxes, same type, same visible text.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_FIXTURE = Path(__file__).resolve().parents[2] / "web/data/ui_mock/last_match_tft.json"

# S144-U-448: "Rounds" became "Last round" (the stage-round it ended on).
_LABELS = ["Final HP", "Level", "Gold left", "Last round", "Duration"]
# Visible text of the stock (end-of-game-only) record: three facts unknown.
_VISIBLE = ["0", "-", "-", "-", "36:09"]
_SPOKEN = ["0", "not recorded", "not recorded", "not recorded", "36:09"]

# The visible text of a node: its text minus any visually hidden part.
_READ = """() => {
  const host = document.getElementById('lm-tft');
  const row = host.querySelector('.lm-tft-facts');
  const vis = (el) => {
    const c = el.cloneNode(true);
    c.querySelectorAll('.lm-tft-sr').forEach((n) => n.remove());
    return c.textContent.trim();
  };
  const facts = [...row.querySelectorAll('.lm-tft-fact')].map((f) => {
    const lab = f.querySelector('.lm-tft-fact-label');
    const val = f.querySelector('.lm-tft-fact-value');
    const lr = lab.getBoundingClientRect();
    const vr = val.getBoundingClientRect();
    const fr = f.getBoundingClientRect();
    const sr = val.querySelector('.lm-tft-sr');
    const srr = sr ? sr.getBoundingClientRect() : null;
    return {
      labTag: lab.tagName, valTag: val.tagName,
      label: vis(lab), value: vis(val),
      empty: val.dataset.empty || '',
      sr: sr ? sr.textContent : null,
      srBox: srr ? [srr.width, srr.height] : null,
      srPos: sr ? getComputedStyle(sr).position : null,
      labLeft: lr.left - fr.left, valLeft: vr.left - fr.left,
      labSize: parseFloat(getComputedStyle(lab).fontSize),
      valSize: parseFloat(getComputedStyle(val).fontSize),
      valWeight: getComputedStyle(val).fontWeight,
      h: fr.height, w: fr.width,
    };
  });
  const rr = row.getBoundingClientRect();
  return {
    tag: row.tagName, name: row.getAttribute('aria-label'),
    margin: getComputedStyle(row).margin, rowH: rr.height,
    facts,
    hostOverflow: host.scrollWidth - host.clientWidth,
  };
}"""


def _open(mock_server, pw_browser, patch=None, width=1920, height=920):
    body = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    if patch:
        body["match"].update(patch)
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": width, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(
        "**/data/ui_mock/last_match_tft.json",
        lambda route: route.fulfill(status=200, content_type="application/json",
                                    body=json.dumps(body)),
    )
    page.goto(mock_server.url + "/?ui_mock=1&mode=tft#last-match",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "!!document.querySelector('#lm-tft .lm-tft-facts .lm-tft-fact')",
        timeout=10_000,
    )
    return ctx, page, errors


@pytest.fixture
def stock(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser)
    try:
        yield page, errors
    finally:
        page.close()
        ctx.close()


def test_the_facts_row_is_a_named_description_list(stock):
    page, errors = stock
    r = page.evaluate(_READ)
    assert r["tag"] == "DL", r["tag"]
    assert r["name"] == "Match facts"
    assert r["margin"] == "0px", "the list keeps no UA margin"
    assert [f["labTag"] for f in r["facts"]] == ["DT"] * 5
    assert [f["valTag"] for f in r["facts"]] == ["DD"] * 5
    assert [f["label"] for f in r["facts"]] == _LABELS
    assert not errors, errors[:3]


def _pairs(snap):
    """The (role, text) lines of a Playwright aria snapshot, YAML quotes
    dropped (a bare number is written quoted: definition: "0")."""
    out = []
    for line in snap.splitlines():
        role, _, text = line.strip().lstrip("- ").partition(": ")
        out.append((role, text.strip().strip('"')))
    return out


def test_the_accessibility_tree_pairs_each_term_with_its_value(stock):
    page, _ = stock
    snap = page.locator("#lm-tft .lm-tft-facts").aria_snapshot()
    want = []
    for label, spoken in zip(_LABELS, _SPOKEN):
        want += [("term", label), ("definition", spoken)]
    # Each term is followed by its own value; the bare dash never reaches
    # the tree.
    assert _pairs(snap) == want, snap


def test_chromium_names_the_description_list(stock):
    """Playwright's aria snapshot does not model a <dl>; Chromium's own
    tree (CDP) carries it as a DescriptionList named "Match facts"."""
    page, _ = stock
    cdp = page.context.new_cdp_session(page)
    nodes = cdp.send("Accessibility.getFullAXTree")["nodes"]
    lists = [n for n in nodes
             if (n.get("role") or {}).get("value") == "DescriptionList"
             and not n.get("ignored")]
    assert [(n.get("name") or {}).get("value") for n in lists] == ["Match facts"]
    terms = [(n.get("name") or {}).get("value") for n in nodes
             if (n.get("role") or {}).get("value") == "term" and not n.get("ignored")]
    # The labels are drawn upper case (text-transform), as before.
    assert terms == [lab.upper() for lab in _LABELS], terms


def test_an_unknown_value_still_shows_its_dash_and_nothing_moves(stock):
    page, _ = stock
    r = page.evaluate(_READ)
    facts = r["facts"]
    assert [f["value"] for f in facts] == _VISIBLE
    assert [f["empty"] for f in facts] == ["", "1", "1", "1", ""]
    assert [f["sr"] for f in facts] == [None, "not recorded", "not recorded",
                                        "not recorded", None]
    for f in facts:
        # dd keeps no UA indent: value lines up with its label.
        assert f["valLeft"] == f["labLeft"], f
        assert f["labSize"] == 16.0 and f["valSize"] >= f["labSize"], f
        assert f["valWeight"] == "600", f
        if f["sr"] is not None:
            assert f["srPos"] == "absolute", f
            assert f["srBox"][0] <= 1 and f["srBox"][1] <= 1, f
    # One row of five equal boxes: the hidden text adds no height.
    assert len({round(f["h"], 2) for f in facts}) == 1, facts
    # Grid tracks split the row to sub-pixel widths (355.59 / 355.61 on the
    # prior tree too), so equal means within half a pixel.
    assert max(f["w"] for f in facts) - min(f["w"] for f in facts) < 0.5, facts
    assert r["rowH"] == pytest.approx(facts[0]["h"], abs=0.5)
    assert r["hostOverflow"] == 0


def test_a_fully_recorded_game_carries_no_hidden_text(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser,
                              {"level": 8, "gold_left": 12, "last_round": "5-6",
                               "hp_final": 0})
    try:
        r = page.evaluate(_READ)
        snap = page.locator("#lm-tft .lm-tft-facts").aria_snapshot()
    finally:
        page.close()
        ctx.close()
    assert [f["value"] for f in r["facts"]] == ["0", "8", "12", "5-6", "36:09"]
    assert all(f["sr"] is None and f["empty"] == "" for f in r["facts"]), r
    assert "not recorded" not in snap, snap
    assert not errors, errors[:3]


def test_a_missing_duration_and_hp_read_not_recorded(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser,
                              {"duration_s": None, "hp_final": None})
    try:
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert [f["value"] for f in r["facts"]] == ["-"] * 5
    assert [f["sr"] for f in r["facts"]] == ["not recorded"] * 5
    assert not errors, errors[:3]


def test_the_companion_window_keeps_the_facts_on_the_grid(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser, width=923, height=1280)
    try:
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert r["tag"] == "DL"
    assert all(f["valLeft"] == f["labLeft"] for f in r["facts"]), r["facts"]
    assert r["hostOverflow"] == 0
    assert not errors, errors[:3]
