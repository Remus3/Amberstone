"""
tests/snapshot_panels/test_draft_score_junk_values.py
S144-U-425 (s144 uiux): the Champ Select DRAFT SCORE card never paints
NaN, "[object Object]", function source, markup, a false percent or a
wrapped count from a /api/draft-score value that is not a number or not
text, and a null layer row no longer throws out of the champ-select render.

WHY. web/js/panels/draft_score.js read the payload raw (MEASURED on the
prior tree with this file and the node cases in draft_score.test.mjs):
- a layer row that is null threw ("Cannot read properties of null") out of
  renderDraftScore, i.e. out of the champ-select render pass;
- the caption wrote band[0] / band[1] into innerHTML unescaped, so a band
  ["<b>9</b>", 58] painted a bold element;
- a layer named "constructor" looked up the label table's prototype and
  painted "function Object() { [native code] }" as the layer name, and a
  name that is an object painted "[object Object]";
- a sub_score true painted a full "100.0%" bar (Number(true)), a sub_score
  "abc" with contributed true painted "NaN%" and "width:NaN%";
- contributed "false" (a string) read as a live layer;
- a weight true painted "100%";
- every count went through "| 0" (1e10 read 1410065408, -3 read -3);
- a confidence that is an object painted "[OBJECT OBJECT]";
- a score 150 painted "150.0", a score true painted a red "1.0".

Drive path: /?ui_mock=1&mode=sr#champ-select (the shipped SR mock has five
committed ally champions, so the card is fetched) with /api/draft-score
routed to the payload under test. Synthetic values only: no game, match or
player id anywhere; champion ids come from the shipped mock.
"""
import json

from tests.snapshot_panels.conftest import _WS_STUB

# Real-shaped: mirrors core.draft_score.fuse_layers (4 of 5 contributing,
# scaling inert by design).
_REAL = {
    "ok": True, "score": 54.4, "confidence": "MED", "band": [42.0, 58.0],
    "contributing": 4,
    "layers": [
        {"name": "matchup", "weight": 0.3, "sub_score": 0.5233, "n": 45,
         "trust": 0.9, "contributed": True},
        {"name": "synergy", "weight": 0.2, "sub_score": 0.5, "n": 10,
         "trust": 0.6667, "contributed": True},
        {"name": "damage_balance", "weight": 0.15, "sub_score": 0.59,
         "n": 25, "trust": 0.8333, "contributed": True},
        {"name": "scaling", "weight": 0.1, "sub_score": None, "n": 0,
         "trust": 0.0, "contributed": False},
        {"name": "base_wr", "weight": 0.25, "sub_score": 0.5764, "n": 13,
         "trust": 0.7222, "contributed": True},
    ],
}

_JUNK = {
    "ok": True, "score": 150, "confidence": {"x": 1},
    "band": ["<b>9</b>", 58], "contributing": 1e10,
    "layers": [
        None, 7,
        {"name": {"x": 1}, "weight": 0.2, "sub_score": 0.5, "n": 5,
         "contributed": True},
        {"name": "constructor", "weight": True, "sub_score": True,
         "n": 1e10, "contributed": True},
        {"name": "synergy", "weight": "abc", "sub_score": "abc", "n": -3,
         "contributed": True},
        {"name": "scaling", "weight": 0.1, "sub_score": 0.9, "n": 30,
         "contributed": "false"},
        {"name": "base_wr", "weight": 0.25, "sub_score": 0.5764, "n": 13,
         "contributed": True},
    ],
}

_READ = """() => {
  const host = document.getElementById('csv-draft-score');
  const t = (n) => n ? n.textContent.replace(/\\s+/g, ' ').trim() : null;
  const layers = [...host.querySelectorAll('.ds-layer')].map((row) => ({
    text: t(row), cls: row.className,
    name: t(row.querySelector('.ds-layer-name')),
    w: t(row.querySelector('.ds-layer-w')),
    val: t(row.querySelector('.ds-layer-val')),
    valCls: row.querySelector('.ds-layer-val').className,
    n: t(row.querySelector('.ds-layer-n')),
    fill: row.querySelector('.ds-layer-fill').getAttribute('style'),
  }));
  const cap = host.querySelector('.ds-draft-caption');
  return {
    hidden: host.hidden, layers,
    score: t(host.querySelector('.ds-draft-score')),
    scoreCls: (host.querySelector('.ds-draft-score') || {}).className,
    conf: t(host.querySelector('.ds-draft-conf')),
    confCls: (host.querySelector('.ds-draft-conf') || {}).className,
    caption: t(cap),
    capFs: cap ? getComputedStyle(cap).fontSize : null,
    bold: host.querySelectorAll('b').length,
    html: host.innerHTML,
    overflow: document.documentElement.scrollWidth
              - document.documentElement.clientWidth,
  };
}"""


def _read(mock_server, pw_browser, payload):
    body = json.dumps(payload)
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/draft-score**", lambda r: r.fulfill(
        status=200, content_type="application/json", body=body))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector("#csv-draft-score:not([aria-busy]) .ds-draft-caption",
                               state="attached", timeout=10_000)
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    return r, errors


_BAD = ("NaN", "undefined", "[object", "[OBJECT", "function", "native code",
        "null", "Infinity", "1410065408")


def test_real_shaped_payload_paints_the_five_layers(mock_server, pw_browser):
    r, errors = _read(mock_server, pw_browser, _REAL)
    assert not errors, errors[:3]
    assert r["hidden"] is False
    assert r["score"] == "54.4" and "ds-good" in r["scoreCls"]
    assert r["conf"] == "MED" and "ds-conf-med" in r["confCls"]
    names = [row["name"] for row in r["layers"]]
    assert names == ["Lane matchup30%", "Team synergy20%",
                     "Damage balance15%", "Early / late scaling10%",
                     "Champion base WR25%"], names
    assert [row["val"] for row in r["layers"]] == [
        "52.3%n=45", "50.0%n=10", "59.0%n=25", "-no data", "57.6%n=13"]
    assert "is-inert" in r["layers"][3]["cls"]
    assert r["caption"].startswith("4 of 5 layers contributing")
    assert "Honest 42-58 band" in r["caption"]
    assert r["capFs"] == "16px"
    assert r["overflow"] <= 0


def test_junk_values_never_paint_garbage(mock_server, pw_browser):
    r, errors = _read(mock_server, pw_browser, _JUNK)
    # A null layer row threw out of the champ-select render on the prior
    # tree; the card must render, not vanish behind a page error.
    assert not errors, errors[:3]
    assert r["hidden"] is False
    for bad in _BAD:
        assert bad not in r["html"], (bad, r["html"])
    # band text is never markup; an unreadable band reads the 42-58 default
    assert r["bold"] == 0
    assert "Honest 42-58 band" in r["caption"], r["caption"]
    # score outside 0..100 is the unknown "-", never "150.0"
    assert r["score"] == "-" and "ds-dim" in r["scoreCls"]
    # an unreadable confidence reads the missing-value default LOW
    assert r["conf"] == "LOW" and "ds-conf-low" in r["confCls"]
    # nameless and null / scalar rows are skipped; "constructor" is not a
    # label-table key, so it paints as its own text, never function source
    names = [row["name"].split("%")[0] for row in r["layers"]]
    assert [row["name"] for row in r["layers"]] == [
        "constructor-", "Team synergy-", "Early / late scaling10%",
        "Champion base WR25%"], names
    con, syn, sca, base = r["layers"]
    # sub_score true is not a 0..1 win rate: dim "-", no bar, never "100.0%";
    # n 1e10 is a readable count, painted whole (never wrapped by "| 0")
    assert con["val"] == "-n=10000000000" and "ds-dim" in con["valCls"], con
    assert con["fill"] == "width:0%", con
    # sub_score "abc" on a live layer: dim "-", count -3 is "n=-"
    assert syn["val"] == "-n=-" and "ds-dim" in syn["valCls"], syn
    assert syn["fill"] == "width:0%", syn
    # contributed "false" (a string) is NOT live
    assert "is-inert" in sca["cls"] and sca["val"] == "-no data", sca
    assert base["val"] == "57.6%n=13", base
    # contributing 1e10 is not a count of these rows: it is never painted
    assert r["caption"].startswith("3 of 4 layers contributing"), r["caption"]
    assert r["overflow"] <= 0
