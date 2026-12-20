"""
tests/snapshot_panels/test_replay_meta_status_s144u963.py
S144-U-963 (s144 uiux; the cycle 899 NEXT CANDIDATE): the Replay meta line
(#replay-meta) is a polite status line, so a screen reader hears what a
match pick did.

THE DEFECT. MEASURED headless on the prior tree (Replay view, 1920x920):
#replay-meta (web/index.html) is a plain <div>. A pick rewrites its text in
place (web/js/panels/dev.js _replayLoadMatch): "loading <id>..." while the
match reply is out, then "<id> - <queue> - <duration> - patch <p> (W)" when
it lands, or "could not load <id> - pick it again to retry" when it fails
(S144-U-184). Focus stays on the picked row, and nothing in the
accessibility tree marks the meta line as a live region, so a screen reader
user hears none of that: not that the match loaded, and not that it failed
and wants a retry. The Timeline note beside it became a status line in
S144-U-962; the pick outcome itself had none.

THE FIX. #replay-meta carries role="status" (implicit aria-live polite) and
aria-atomic="true". dev.js already writes the text in place on the same
node, so no script changes.

WHAT IS MEASURED (headless Chromium; the live /api path with the ui_mock
replay fixture's rows as replies):
  - Chromium's own accessibility tree (CDP Accessibility.getPartialAXTree)
    gives the node the status role and live "polite";
  - a held pick's "loading <id>..." and its loaded line are both exposed
    as status text, on the SAME node (a marker set before the pick is
    still on it after);
  - a failed pick's "could not load <id> - pick it again to retry" is
    exposed as status text on that node;
  - control: leaving the view and coming back does not rewrite the line
    (a MutationObserver records no change), so the live region never
    re-speaks a match nobody picked.
"""
import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

_MOCK = (Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"
         / "replay.json")
_ROWS = "#replay-match-list .replay-match-row"
_A = "MOCK_NORMAL_DRAFT_WIN"
_B = "MOCK_RANKED_SOLO_WIN_ZERO_KDA"

_LOADED = (
    "(id) => {"
    " const m = document.getElementById('replay-meta').textContent;"
    " return m.startsWith(id + ' - ') && / - patch /.test(m); }"
)
_META_IS = (
    "(t) => document.getElementById('replay-meta').textContent === t"
)
_MARKED = "() => document.getElementById('replay-meta').__u963 === 1"


def _fixture():
    doc = json.loads(_MOCK.read_text(encoding="utf-8"))
    return doc, {m["match_id"]: m for m in doc["matches"]}


def _json(route, obj, status=200):
    route.fulfill(status=status, content_type="application/json",
                  body=json.dumps(obj))


def _open(pw_browser, mock_server, match_handler):
    mock_server._store["data"] = {}
    doc, _by_id = _fixture()
    ctx = pw_browser.new_context(ignore_https_errors=True,
                                 viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/recordings/*", lambda r: _json(r, {"has_video": False}))
    page.route("**/api/replay/events*", lambda r: _json(r, {"events": []}))
    page.route("**/api/replay/matches*",
               lambda r: _json(r, {"matches": doc["matches"]}))
    page.route("**/api/replay/match/*", match_handler)
    page.goto(mock_server.url + "/#replay",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector(_ROWS, timeout=10_000)
    page.evaluate("() => { document.getElementById('replay-meta')"
                  ".__u963 = 1; }")
    return ctx, page, errors


def _match_id(route):
    return route.request.url.rsplit("/", 1)[-1].split("?")[0]


def _status_count(page, text):
    return page.get_by_role("status").filter(has_text=text).count()


def _pick(page, match_id):
    page.locator(f'{_ROWS}[data-match-id="{match_id}"]').click()


# --- 1. Chromium's accessibility tree ---------------------------------------

def test_meta_is_a_polite_status_in_the_ax_tree(mock_server, pw_browser):
    _doc, by_id = _fixture()
    ctx, page, errors = _open(
        pw_browser, mock_server,
        lambda r: _json(r, by_id.get(_match_id(r))))
    try:
        attrs = page.evaluate("""() => {
          const e = document.getElementById('replay-meta');
          return {role: e.getAttribute('role'),
                  live: e.getAttribute('aria-live'),
                  atomic: e.getAttribute('aria-atomic')};
        }""")
        cdp = ctx.new_cdp_session(page)
        root = cdp.send("DOM.getDocument", {"depth": 0})["root"]["nodeId"]
        node = cdp.send("DOM.querySelector",
                        {"nodeId": root, "selector": "#replay-meta"})
        ax = cdp.send("Accessibility.getPartialAXTree",
                      {"nodeId": node["nodeId"],
                       "fetchRelatives": False})["nodes"]
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    assert attrs["role"] == "status", attrs
    # role=status is polite by default; an explicit value must agree.
    assert attrs["live"] in (None, "polite"), attrs
    assert attrs["atomic"] == "true", attrs
    own = [n for n in ax if not n.get("ignored")]
    assert own, ax
    role = own[0]["role"]["value"]
    props = {p["name"]: p["value"].get("value")
             for p in own[0].get("properties", [])}
    assert role == "status", (role, props)
    assert props.get("live") == "polite", props
    assert props.get("atomic") is True, props


# --- 2. a pick's loading and loaded lines -----------------------------------

def test_pick_loading_then_loaded_are_status_text(mock_server, pw_browser):
    _doc, by_id = _fixture()
    held = []
    ctx, page, errors = _open(pw_browser, mock_server,
                              lambda r: held.append(r))
    try:
        _pick(page, _A)
        loading = f"loading {_A}..."
        page.wait_for_function(_META_IS, arg=loading, timeout=10_000)
        loading_status = _status_count(page, loading)
        for _ in range(50):
            if held:
                break
            page.wait_for_timeout(100)
        assert len(held) == 1, f"match requests held: {len(held)}"
        _json(held[0], by_id[_A])
        page.wait_for_function(_LOADED, arg=_A, timeout=10_000)
        loaded_text = page.evaluate(
            "() => document.getElementById('replay-meta').textContent")
        loaded_status = _status_count(page, loaded_text)
        same_node = page.evaluate(_MARKED)
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    assert loading_status == 1, "the loading line is not a status"
    assert loaded_status == 1, f"the loaded line is not a status: {loaded_text!r}"
    assert same_node, "the meta line was replaced, not changed in place"


# --- 3. a failed pick -------------------------------------------------------

def test_failed_pick_retry_line_is_status_text(mock_server, pw_browser):
    _doc, by_id = _fixture()

    def handler(route):
        mid = _match_id(route)
        if mid == _B:
            _json(route, {"ok": False, "error": "not found"}, 404)
        else:
            _json(route, by_id.get(mid))

    ctx, page, errors = _open(pw_browser, mock_server, handler)
    try:
        _pick(page, _A)
        page.wait_for_function(_LOADED, arg=_A, timeout=10_000)
        _pick(page, _B)
        failed = f"could not load {_B} - pick it again to retry"
        page.wait_for_function(_META_IS, arg=failed, timeout=10_000)
        failed_status = _status_count(page, failed)
        same_node = page.evaluate(_MARKED)
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    assert failed_status == 1, "the retry line is not a status"
    assert same_node, "the meta line was replaced, not changed in place"


# --- 4. control: a view re-entry does not re-speak the line ----------------

def test_view_reentry_leaves_the_line_unwritten(mock_server, pw_browser):
    _doc, by_id = _fixture()
    ctx, page, errors = _open(
        pw_browser, mock_server,
        lambda r: _json(r, by_id.get(_match_id(r))))
    try:
        _pick(page, _A)
        page.wait_for_function(_LOADED, arg=_A, timeout=10_000)
        before = page.evaluate("""() => {
          const m = document.getElementById('replay-meta');
          window.__u963muts = 0;
          new MutationObserver((l) => { window.__u963muts += l.length; })
            .observe(m, {childList: true, characterData: true,
                         subtree: true, attributes: true});
          return m.textContent;
        }""")
        page.evaluate("() => { location.hash = '#home'; }")
        page.wait_for_timeout(400)
        page.evaluate("() => { location.hash = '#replay'; }")
        page.wait_for_selector(_ROWS, timeout=10_000)
        page.wait_for_timeout(400)
        after = page.evaluate("""() => ({
          text: document.getElementById('replay-meta').textContent,
          muts: window.__u963muts })""")
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    assert after["text"] == before, after
    assert after["muts"] == 0, after


def test_ascii():
    raw = Path(__file__).read_bytes()
    assert all(b < 128 for b in raw), "non-ASCII byte in test file"
    assert b"\r" not in raw
