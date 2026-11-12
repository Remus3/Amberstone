"""
tests/snapshot_panels/test_tft_stat_strip_semantics.py
S144-U-383 (s144 uiux): the Active Match TFT stat strip is a named list of
label / value pairs, and a value the feed does not carry is spoken as
"not available" instead of a bare "-".

WHY. web/js/panels/active_match.js _amRenderLiveFallback drew the strip
(STAGE / LEVEL / HP / GOLD) as a div named "TFT live state" (role group)
holding label span + value span cells, so a screen reader heard one run of
words with no boundary between one stat and the next, and every value the
TFT client has not written yet as a bare "-" (read as "dash" or skipped).

MEASURED headless under /?ui_mock=1&mode=tft#active-match at 1920x920 on
the prior tree (the real payload RC served at the start of a live TFT game,
every TFT field empty): Playwright's aria snapshot of the strip was the
single line `group "TFT live state": STAGE - LEVEL - HP - GOLD -`, and
Chromium's tree held the four values as the text "-".

Fix: the strip is a <dl> named "TFT live state" (each cell a <div> holding
one <dt> label and one <dd> value, valid HTML), so a screen reader hears
each term with its value; an absent value keeps its visible "-"
(aria-hidden) and carries a visually hidden "not available". The words are
built inside the strip's own render, so every rebuild carries them. The
paint is unchanged: same boxes, same type, same visible text, dashboard and
overlay shell (measured before / after: every rect and computed style the
same at 1920x920, 923x1280 and the overlay at ovscale 1 and 1.333).
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_LIVE = Path(__file__).resolve().parents[2] / (
    "web/data/ui_mock/active_match_tft_live.json")

_LABELS = ["STAGE", "LEVEL", "HP", "GOLD"]

# The visible text of a node: its text minus any visually hidden part.
_READ = """async () => {
  await document.fonts.ready;
  const g = document.querySelector('#am-call-body .am-tft-stats');
  const vis = (el) => {
    const c = el.cloneNode(true);
    c.querySelectorAll('.am-tft-sr').forEach((n) => n.remove());
    return c.textContent.trim();
  };
  const cells = [...g.querySelectorAll('.am-tft-stat')].map((c) => {
    const lab = c.querySelector('.am-tft-stat-label');
    const val = c.querySelector('.am-tft-stat-value');
    const cr = c.getBoundingClientRect();
    const lr = lab.getBoundingClientRect();
    const vr = val.getBoundingClientRect();
    const sr = val.querySelector('.am-tft-sr');
    const srr = sr ? sr.getBoundingClientRect() : null;
    const hidden = val.querySelector('[aria-hidden="true"]');
    return {
      cellTag: c.tagName, parentTag: c.parentElement.tagName,
      labTag: lab.tagName, valTag: val.tagName,
      label: vis(lab), value: vis(val),
      empty: c.classList.contains('is-empty'),
      sr: sr ? sr.textContent : null,
      hiddenDash: hidden ? hidden.textContent : null,
      srBox: srr ? [srr.width, srr.height] : null,
      srPos: sr ? getComputedStyle(sr).position : null,
      valMargin: getComputedStyle(val).margin,
      labLeft: lr.left - cr.left, valLeft: vr.left - cr.left,
      valCut: val.scrollWidth - val.clientWidth,
      h: cr.height, w: cr.width,
    };
  });
  const gr = g.getBoundingClientRect();
  return {
    tag: g.tagName, name: g.getAttribute('aria-label'),
    role: g.getAttribute('role'),
    margin: getComputedStyle(g).margin, gridH: gr.height,
    cells,
    overflow: document.documentElement.scrollWidth
      - document.documentElement.clientWidth,
  };
}"""


def _open(mock_server, pw_browser, mode="tft", patch=None, width=1920,
          height=920):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": width, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if patch is not None:
        body = json.loads(_LIVE.read_text(encoding="utf-8"))
        body["coach"].update(patch)
        page.route(
            "**/data/ui_mock/active_match_tft_live.json",
            lambda route: route.fulfill(status=200,
                                        content_type="application/json",
                                        body=json.dumps(body)),
        )
    page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#active-match",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "(document.getElementById('am-sub')?.textContent || '')"
        ".indexOf('InProgress') >= 0"
        " && document.querySelectorAll("
        "'#am-call-body .am-tft-stats .am-tft-stat').length === 4",
        timeout=10_000,
    )
    return ctx, page, errors


@pytest.fixture
def empty(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser)
    try:
        yield page, errors
    finally:
        page.close()
        ctx.close()


def _pairs(snap):
    """The (role, text) lines of a Playwright aria snapshot, YAML quotes
    dropped (a bare number is written quoted: definition: "8")."""
    out = []
    for line in snap.splitlines():
        role, _, text = line.strip().lstrip("- ").partition(": ")
        out.append((role, text.strip().strip('"')))
    return out


def test_the_strip_is_a_named_description_list(empty):
    page, errors = empty
    r = page.evaluate(_READ)
    assert r["tag"] == "DL", r["tag"]
    assert r["name"] == "TFT live state"
    # role="group" would override the description-list semantics.
    assert r["role"] is None
    assert r["margin"] == "4px 0px 0px", "the list keeps no UA block margin"
    assert [c["cellTag"] for c in r["cells"]] == ["DIV"] * 4
    assert [c["parentTag"] for c in r["cells"]] == ["DL"] * 4
    assert [c["labTag"] for c in r["cells"]] == ["DT"] * 4
    assert [c["valTag"] for c in r["cells"]] == ["DD"] * 4
    assert [c["label"] for c in r["cells"]] == _LABELS
    assert not errors, errors[:3]


def test_the_accessibility_tree_pairs_each_term_with_not_available(empty):
    page, _ = empty
    snap = page.locator("#am-call-body .am-tft-stats").aria_snapshot()
    want = []
    for label in _LABELS:
        want += [("term", label), ("definition", "not available")]
    # Each term is followed by its own value; the bare dash never reaches
    # the tree.
    assert _pairs(snap) == want, snap


def test_chromium_names_the_description_list(empty):
    """Playwright's aria snapshot does not model a <dl>; Chromium's own
    tree (CDP) carries it as a DescriptionList named "TFT live state"."""
    page, _ = empty
    cdp = page.context.new_cdp_session(page)
    root = cdp.send("DOM.getDocument", {"depth": 0})["root"]["nodeId"]
    strip = cdp.send("DOM.querySelector", {
        "nodeId": root, "selector": "#am-call-body .am-tft-stats"})["nodeId"]
    assert strip, "no strip node"

    def under(**query):
        # Chromium's AX nodes in the strip's own subtree, ignored ones out.
        found = cdp.send("Accessibility.queryAXTree",
                         {"nodeId": strip, **query})["nodes"]
        return [n for n in found if not n.get("ignored")]

    def names(nodes):
        return [(n.get("name") or {}).get("value") for n in nodes]

    assert names(under(role="DescriptionList")) == ["TFT live state"]
    # Exactly the four terms, in order (drawn upper case, as before).
    assert names(under(role="term")) == _LABELS
    # No "-" reaches the tree under the strip; four "not available" do.
    assert under(accessibleName="-") == []
    assert len([n for n in under(role="StaticText")
                if (n.get("name") or {}).get("value") == "not available"]) == 4


def test_an_absent_value_still_shows_its_dash_and_nothing_moves(empty):
    page, _ = empty
    r = page.evaluate(_READ)
    cells = r["cells"]
    assert [c["value"] for c in cells] == ["-"] * 4
    assert [c["empty"] for c in cells] == [True] * 4
    assert [c["hiddenDash"] for c in cells] == ["-"] * 4
    assert [c["sr"] for c in cells] == ["not available"] * 4
    for c in cells:
        # dd keeps no UA indent: the value lines up with its label.
        assert c["valMargin"] == "0px", c
        assert c["valLeft"] == c["labLeft"], c
        assert c["srPos"] == "absolute", c
        assert c["srBox"][0] <= 1 and c["srBox"][1] <= 1, c
        # The hidden words never read as a cut value.
        assert c["valCut"] <= 0, c
    # One row of four equal boxes: the hidden text adds no height.
    assert len({round(c["h"], 2) for c in cells}) == 1, cells
    assert max(c["w"] for c in cells) - min(c["w"] for c in cells) < 0.5
    assert r["gridH"] == pytest.approx(cells[0]["h"], abs=0.5)
    assert r["overflow"] == 0


def test_a_full_feed_carries_no_hidden_text(mock_server, pw_browser):
    """Regression guard (green on the prior tree too): every value read,
    nothing hidden, the snapshot is the four term / value pairs."""
    ctx, page, errors = _open(mock_server, pw_browser, mode="tft_live")
    try:
        r = page.evaluate(_READ)
        snap = page.locator("#am-call-body .am-tft-stats").aria_snapshot()
    finally:
        page.close()
        ctx.close()
    assert [c["value"] for c in r["cells"]] == ["4-2", "8", "100", "57"]
    assert all(c["sr"] is None and not c["empty"] for c in r["cells"]), r
    assert "not available" not in snap, snap
    assert not errors, errors[:3]


def test_one_absent_value_reads_not_available_beside_read_ones(
    mock_server, pw_browser
):
    """A live feed whose gold the client has not written: only GOLD reads
    "not available"; the read values are spoken as they are drawn."""
    ctx, page, errors = _open(mock_server, pw_browser, mode="tft_live",
                              patch={"gold": None})
    try:
        r = page.evaluate(_READ)
        snap = page.locator("#am-call-body .am-tft-stats").aria_snapshot()
    finally:
        page.close()
        ctx.close()
    assert [c["value"] for c in r["cells"]] == ["4-2", "8", "100", "-"]
    assert [c["sr"] for c in r["cells"]] == [None, None, None,
                                             "not available"]
    assert _pairs(snap) == [
        ("term", "STAGE"), ("definition", "4-2"),
        ("term", "LEVEL"), ("definition", "8"),
        ("term", "HP"), ("definition", "100"),
        ("term", "GOLD"), ("definition", "not available"),
    ], snap
    assert not errors, errors[:3]


_OVERLAY_READ = """() => {
  const g = document.querySelector('#am-call-body .am-tft-stats');
  if (!g) return null;
  const s = getComputedStyle(g);
  const v = g.querySelector('.am-tft-stat-value');
  return {tag: g.tagName, shell: document.body.dataset.shell,
          inCall: !!g.closest('.ovx-widget[data-ovx-id="w-call"]'),
          display: s.display, margin: s.margin, gap: s.columnGap,
          cols: s.gridTemplateColumns,
          ddMargin: getComputedStyle(v).margin,
          srPos: getComputedStyle(g.querySelector('.am-tft-sr')).position};
}"""


def test_the_overlay_shell_keeps_the_strip_rules(mock_server, pw_browser):
    """The overlay's w-call 2x2 rule names dl.am-tft-stats and carries the
    0 0 5px margin the "#am-call-body > div" tiering rule gave the div
    strip (measured 0px 0px 5px on the prior tree, ovscale 1.333)."""
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 2560, "height": 1440})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=tft&overlay=1"
                  "&ovscale=1.333", wait_until="domcontentloaded",
                  timeout=15_000)
        page.wait_for_function(
            "(document.getElementById('am-sub')?.textContent || '')"
            ".indexOf('InProgress') >= 0"
            " && document.querySelectorAll("
            "'#am-call-body .am-tft-stats .am-tft-stat').length === 4",
            timeout=10_000,
        )
        r = page.evaluate(_OVERLAY_READ)
    finally:
        page.close()
        ctx.close()
    assert r is not None
    assert r["shell"] == "overlay" and r["inCall"], r
    assert r["tag"] == "DL", r
    assert r["display"] == "grid", r
    assert r["margin"] == "0px 0px 5px", r
    assert r["gap"] == "4px", r
    assert r["cols"].startswith("repeat(2") or len(r["cols"].split()) == 2, r
    assert r["ddMargin"] == "0px", r
    assert r["srPos"] == "absolute", r
    assert not errors, errors[:3]


def test_the_companion_window_keeps_the_strip_on_the_grid(
    mock_server, pw_browser
):
    ctx, page, errors = _open(mock_server, pw_browser, width=923,
                              height=1280)
    try:
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert r["tag"] == "DL"
    assert all(c["valLeft"] == c["labLeft"] for c in r["cells"]), r["cells"]
    assert all(c["sr"] == "not available" for c in r["cells"]), r["cells"]
    assert r["overflow"] == 0
    assert not errors, errors[:3]
