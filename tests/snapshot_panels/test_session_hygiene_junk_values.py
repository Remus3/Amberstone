"""
tests/snapshot_panels/test_session_hygiene_junk_values.py
S144-U-424 (s144 uiux): the Session view SHOULD I QUEUE card never paints
NaN, "[object Object]", a false score, a wrapped count or function source
from a payload value that is not a number or not text, and a null factor
or tilt row no longer takes the whole card down to "Session readiness
unavailable.".

WHY. web/js/panels/session_hygiene.js read the payload raw (MEASURED on
the prior tree with the node cases in session_hygiene.test.mjs, red
7 / 24):
- a score true painted "1/100" (Number(true)), "" painted a red "0/100",
  150 painted "150/100";
- a confidence that is an object painted "[OBJECT OBJECT]";
- a factor "constructor" looked up the label table's prototype and painted
  "function Object() { [native code] }" as the factor name;
- a live factor with a junk delta painted "+0.0pt" (Number("abc") || 0),
  and every count went through "| 0" (1e10 read 1410065408, -3 read -3);
- a tilt win rate true painted a full "100%" bar, 5 painted "500%";
- an overall win rate "abc" painted "NaN%" in the caption;
- a null factor, flag or tilt row threw, and the fetch's catch painted the
  degraded "Session readiness unavailable." over every real value;
- the repaint key read only the score, state, flags, confidence, factor
  deltas and n, so a refetch that moved only the baseline, a tilt bar, a
  note, the basis or a flag line kept the stale text on screen.

Drive path: /?ui_mock=1#session with /data/ui_mock/session.json routed and
its session_hygiene block replaced (the recipe of
test_session_hygiene_inert_contrast).
"""
import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]

# Synthetic values only (no game, match or player id anywhere).
_REAL = {"factor": "rust", "n": 100, "delta_pts": 5.97,
         "contributed": True, "note": "63.7h since last game"}
_HYGIENE = {
    "ok": True, "n": "<b>9</b>", "overall_wr": "abc",
    "readiness": {
        "score": True, "confidence": {"x": 1}, "state": {"x": 1},
        "basis": {"x": 1},
        "factors": [
            None, 7, {"factor": {"x": 1}, "n": 5, "delta_pts": 3,
                      "contributed": True},
            {"factor": "constructor", "n": 1e10, "delta_pts": "abc",
             "contributed": True, "note": {"x": 1}},
            _REAL,
        ],
        "flags": [None, {"note": {"x": 1}, "flag": {"x": 1},
                         "kind": "override"},
                  {"flag": "loss_streak", "kind": "override",
                   "note": {"x": 1}}],
    },
    "wr_by_session_position": [
        None, 3,
        {"position": 1, "label": {"x": 1}, "wr": True, "games": 1e10},
        {"position": 2, "label": "2", "wr": 5, "games": "abc"},
        {"position": 3, "label": "3", "wr": 0.52, "games": 529},
    ],
}

_READ = """() => {
  const host = document.getElementById('session-hygiene-card');
  const t = (n) => n ? n.textContent.replace(/\\s+/g, ' ').trim() : null;
  const factors = [...host.querySelectorAll('.sh-factor')].map((row) => ({
    text: t(row), cls: row.className,
    val: row.querySelector('.sh-factor-val').className,
    h: Math.round(row.getBoundingClientRect().height),
  }));
  const cols = [...host.querySelectorAll('.sh-tilt-col')].map((c) => ({
    title: c.getAttribute('title'), label: t(c.querySelector('.sh-tilt-label')),
    h: c.querySelector('.sh-tilt-fill').style.height,
  }));
  const cap = host.querySelector('.sh-caption');
  return {
    factors, cols,
    score: t(host.querySelector('.sh-score')),
    scoreCls: host.querySelector('.sh-score').className,
    state: t(host.querySelector('.sh-state')),
    conf: t(host.querySelector('.sh-conf')),
    basis: t(host.querySelector('.sh-basis')),
    flags: [...host.querySelectorAll('.sh-flag')].map(t),
    caption: t(cap),
    capFs: cap ? getComputedStyle(cap).fontSize : null,
    bold: host.querySelectorAll('b').length,
    html: host.innerHTML,
    overflow: document.documentElement.scrollWidth
              - document.documentElement.clientWidth,
  };
}"""


def _read(mock_server, pw_browser, hygiene):
    path = _ROOT / "web" / "data" / "ui_mock" / "session.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["session_hygiene"] = hygiene
    body = json.dumps(data)
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/data/ui_mock/session.json", lambda r: r.fulfill(
        status=200, content_type="application/json", body=body))
    try:
        page.goto(mock_server.url + "/?ui_mock=1#session",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector("#session-hygiene-card .sh-caption",
                               state="visible", timeout=10_000)
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    return r, errors


def test_a_null_row_no_longer_takes_the_card_down(mock_server, pw_browser):
    r, errors = _read(mock_server, pw_browser, _HYGIENE)
    assert "unavailable" not in r["html"], r["html"][:400]
    assert [f["text"][:11] for f in r["factors"]] == [
        "constructor", "Rust (time "], r["factors"]
    assert r["factors"][1]["text"] == (
        "Rust (time off) 63.7h since last game+6.0ptn=100"), r["factors"]
    assert [c["label"] for c in r["cols"]] == ["1", "2", "3"], r["cols"]
    assert not errors, errors[:3]


def test_junk_values_paint_no_false_value(mock_server, pw_browser):
    r, errors = _read(mock_server, pw_browser, _HYGIENE)
    assert r["score"] == "-/100", r["score"]
    assert "sh-dim" in r["scoreCls"], r["scoreCls"]
    assert r["state"] == "UNKNOWN", r["state"]
    assert r["conf"] == "LOW", r["conf"]
    junk = r["factors"][0]
    assert junk["text"] == "constructor-n=10000000000", junk
    assert "sh-dim" in junk["val"], junk
    assert r["cols"][0]["title"] == "game #1: - over 10000000000 games"
    assert r["cols"][1]["title"] == "game #2: -, games not available"
    assert r["cols"][2]["title"] == "game #3: 52% over 529 games"
    assert [c["h"] for c in r["cols"]] == ["0%", "0%", "52%"], r["cols"]
    for bad in ("NaN", "object Object", "OBJECT OBJECT", "1410065408",
                "undefined", "null", "abc", "native code", "Infinity"):
        assert bad not in r["html"], (bad, r["html"])
    # A junk factor row is no taller than a real one (no wrap).
    assert junk["h"] <= r["factors"][1]["h"], r["factors"]
    assert not errors, errors[:3]


def test_flags_basis_and_caption_drop_unreadable_values(mock_server,
                                                        pw_browser):
    r, errors = _read(mock_server, pw_browser, _HYGIENE)
    assert r["bold"] == 0, r["html"]
    assert r["flags"] == ["loss_streak"], r["flags"]
    assert r["basis"].startswith("Unknown: not enough games"), r["basis"]
    assert r["caption"].startswith(
        "Readiness is a signed nudge off your baseline over your own "
        "games - a lean, not a guarantee."), r["caption"]
    assert r["capFs"] == "16px", r["capFs"]
    assert r["overflow"] == 0, r["overflow"]
    assert not errors, errors[:3]
