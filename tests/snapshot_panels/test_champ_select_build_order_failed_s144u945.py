"""
tests/snapshot_panels/test_champ_select_build_order_failed_s144u945.py
S144-U-945: the champ-select ORDERED SEQUENCE strip (#csv-builds-seq,
web/js/panels/champ_select.js _csvBuildSeqStripHtml) says the build order is
unavailable when its POST /api/build-order fails, never "computing..." for
good.

Before: build_order.js fetchBuildOrder stamped a failed request's backoff and
returned without telling its caller, and the strip only re-rendered through
onLand (a good answer). A refused connection (RC restarting), a 5xx, an ok
reply with no usable row or a request hung past BO_FETCH_TIMEOUT_MS left the
strip on "computing..." until something unrelated re-rendered champ select,
and even then it fetched nothing (backoff) and drew "computing..." again.

The strip now reads data-bo-state="failed" with "build order unavailable
right now", in the same tag / msg spans (so the RM-1144 contrast pin on those
classes covers it). A good answer still paints the ready strip. The RM-1163
"empty" branch is untouched (still unreachable; not this row).

Fixture: the repo's own /?ui_mock=1&mode=sr#champ-select picks drive the
champion and mode, as in test_champ_select_faint_text_contrast.py. The routed
order is synthetic (DDragon catalogue item ids, not game data).
"""
import json
import time

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_SEQ = "#view-champ-select #csv-builds-seq"

_ORDER = {"ok": True, "order": [
    {"slot": 1, "item_id": 3031, "item_name": "Infinity Edge",
     "delta": 210.4, "unit": "dps", "gold": 3450},
    {"slot": 2, "item_id": 6672, "item_name": "Kraken Slayer",
     "delta": 147.3, "unit": "dps", "gold": 3100},
]}


# The strip re-keys when the archetype pick lands after the first build
# order (the first POST carries no archetype): failed -> computing... ->
# failed, or ready -> loading -> ready. A wait in one call and a read in
# another can straddle that re-key (CI run 41231114850, the same trap in
# test_champ_select_faint_text_contrast.py), so this waits until the
# archetype-keyed POST has been answered, then waits and reads in ONE task.
_READ = """async (args) => {
  const [sel, want] = args;
  const t0 = Date.now();
  let s = document.querySelector(sel);
  while ((!s || s.dataset.boState !== want) && Date.now() - t0 < 8000) {
    await new Promise((r) => setTimeout(r, 25));
    s = document.querySelector(sel);
  }
  if (!s) return null;
  return {
    state: s.dataset.boState || '',
    tag: (s.querySelector('.csv-boseq-tag') || {}).textContent || '',
    msg: (s.querySelector('.csv-boseq-msg') || {}).textContent || '',
    chips: s.querySelectorAll('.csv-boseq-chip').length,
    inBuilds: !!s.closest('.csv-builds'),
    text: s.textContent.replace(/\\s+/g, ' ').trim(),
  };
}"""


def _strip(mock_server, pw_browser, handler, want):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080}
    )
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    answered: list[str] = []

    def _answer(route):
        body = route.request.post_data or ""
        handler(route)
        answered.append(body)

    page.route("**/api/build-order*", _answer)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(
            mock_server.url + "/?ui_mock=1&mode=sr#champ-select",
            wait_until="domcontentloaded", timeout=15_000,
        )
        page.wait_for_function(
            f"!!document.querySelector('{_SEQ}')", timeout=10_000)
        deadline = time.monotonic() + 10
        while (not any('"archetype"' in b for b in answered)
               and time.monotonic() < deadline):
            page.wait_for_timeout(50)
        out = page.evaluate(_READ, [_SEQ, want])
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    # Anchor: the read follows the archetype-keyed POST, the strip's last
    # re-key in this fixture, so it cannot pass on the pre-archetype key.
    assert any('"archetype"' in b for b in answered), answered
    return out


def _fail_503(route):
    route.fulfill(status=503, content_type="application/json", body="{}")


def _refused(route):
    route.abort("connectionrefused")


def _no_order(route):
    route.fulfill(status=200, content_type="application/json",
                  body=json.dumps({"ok": True, "order": []}))


@pytest.mark.parametrize("handler", [_fail_503, _refused, _no_order],
                         ids=["http-503", "connection-refused", "ok-no-order"])
def test_failed_build_order_reads_unavailable_not_computing(
        handler, mock_server, pw_browser):
    s = _strip(mock_server, pw_browser, handler, "failed")
    assert s is not None, "the strip did not render"
    assert s["state"] == "failed", s
    assert s["tag"] == "ORDERED SEQUENCE", s
    assert s["msg"] == "build order unavailable right now", s
    assert "computing" not in s["text"], s
    assert s["chips"] == 0, s
    assert s["inBuilds"], s


def test_a_good_answer_still_paints_the_ready_strip(mock_server, pw_browser):
    def ok(route):
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(_ORDER))

    s = _strip(mock_server, pw_browser, ok, "ready")
    assert s is not None, "the strip did not render"
    assert s["state"] == "ready", s
    assert s["chips"] == len(_ORDER["order"]), s
    assert "unavailable" not in s["text"], s
