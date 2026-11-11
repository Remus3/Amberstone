"""
tests/snapshot_panels/test_champ_select_bench_keyboard.py
The ARAM champ select bench cells are keyboard controls (s144 lane uiux,
S144-U-321).

MEASURED headless before the fix (/?ui_mock=1&mode=aram#champ-select,
1920x920, the champ_select_aram fixture): every .csv-bench-cell (the
"Bench . click to swap" strip under MY PICK) was a bare <div> - tabIndex
-1, no role, no accessible name beyond a title, no key handler and no
:focus-visible rule - so a bench swap (the bench_swap LCU command the
click fires) was mouse-only. _csvRenderCentralPane rebuilds the MY PICK
body, the bench strip with it, through innerHTML on every champ select
render, so a focused cell would also be thrown to <body> by the next
repaint (lane doc section 6, trap 2).

Contract pinned here:
  - every bench cell is role=button, tabindex=0 and named "Swap to <name>"
    (the DDragon display name, the same words as its title);
  - Tab walks the bench in strip order;
  - Enter and Space on a focused cell send the same bench_swap command as
    the click, once, without scrolling the page; a held key does not
    re-send;
  - a keyboard-focused cell draws the one system ring INSET, and the cell
    the comp verdict recommends keeps its outer --good ring under it;
  - focus survives a champ select repaint (same champion, new node); when
    the focused champion has left the bench (it was swapped in), focus
    stays on the bench at the same position; a repaint never steals focus
    that was elsewhere.
"""

import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_MOCK = _ROOT / "web" / "data" / "ui_mock"
_DD = json.loads((_ROOT / "data" / "meta" / "ddragon_champions.json").read_text(encoding="utf-8"))["data"]
_NAME_BY_KEY = {str(info["key"]): info["name"] for info in _DD.values()}

_CELL = "#view-champ-select .csv-bench-cell"
_READY = "() => document.querySelectorAll('#view-champ-select .csv-bench-cell').length >= 10"
_NO_MOTION = (
    "addEventListener('DOMContentLoaded', () => {"
    " const s = document.createElement('style');"
    " s.textContent = '*, *::before, *::after { transition: none"
    " !important; animation: none !important; }';"
    " document.head.appendChild(s); });"
)

_CELLS = r"""(sel) => [...document.querySelectorAll(sel)].map((c) => ({
  id: c.dataset.benchId,
  role: c.getAttribute('role'),
  tab: c.tabIndex,
  label: c.getAttribute('aria-label'),
  title: c.getAttribute('title'),
  swap: c.classList.contains('is-verdict-swap'),
}))"""

_INSET_RING = """() => {
  const probe = document.createElement('div');
  probe.style.boxShadow = 'inset var(--focus-ring)';
  document.body.appendChild(probe);
  const ring = getComputedStyle(probe).boxShadow;
  probe.remove();
  return ring;
}"""

_GOOD_RING = """() => {
  const p = document.createElement('div');
  p.style.boxShadow = '0 0 0 2px var(--good)';
  document.body.appendChild(p);
  const s = getComputedStyle(p).boxShadow;
  p.remove();
  return s;
}"""

_ACTIVE = """() => {
  const a = document.activeElement;
  if (!a || a === document.body) return {tag: 'BODY'};
  const cs = getComputedStyle(a);
  const cells = [...document.querySelectorAll('#view-champ-select .csv-bench-cell')];
  return {tag: a.tagName, bench: a.dataset.benchId || null,
          idx: cells.indexOf(a),
          visible: a.matches(':focus-visible'), shadow: cs.boxShadow,
          outline: cs.outlineStyle,
          marked: a.dataset.preRepaint === '1'};
}"""

# A real repaint: mark the live cells, fire the champ select re-render
# trigger (the lol-descriptions land clears the section sig and schedules
# one rAF render, which rebuilds the MY PICK body and its bench strip),
# then wait until the cell at `idx` is a NEW node.
_REPAINT = """async (idx) => {
  const all = () => [...document.querySelectorAll('#view-champ-select .csv-bench-cell')];
  const old = all()[idx];
  all().forEach((c) => { c.dataset.preRepaint = '1'; });
  document.dispatchEvent(new Event('rc:lol-descriptions-ready'));
  const t0 = performance.now();
  while (performance.now() - t0 < 5000) {
    await new Promise((r) => requestAnimationFrame(r));
    const now = all()[idx];
    if (now && now !== old && !now.dataset.preRepaint) return true;
  }
  return false;
}"""


def _fixture():
    return json.loads((_MOCK / "champ_select_aram.json").read_text(encoding="utf-8"))


def _open(mock_server, pw_browser, doc=None):
    body = json.dumps(doc if doc is not None else _fixture())
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_NO_MOTION)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    sent: list[dict] = []

    def _cmd(route):
        # Only the bench swaps; the page also syncs item sets here.
        try:
            req = json.loads(route.request.post_data or "{}")
        except ValueError:
            req = {"raw": route.request.post_data}
        if req.get("cmd") == "bench_swap":
            sent.append(req)
        route.fulfill(status=200, body='{"ok": true}', content_type="application/json")

    page.route(
        "**/data/ui_mock/champ_select_aram.json*",
        lambda r: r.fulfill(status=200, body=body, content_type="application/json"),
    )
    page.route("**/api/lcu-cmd*", _cmd)
    page.route("**/api/minimap-crop*", lambda r: r.fulfill(status=404, body=""))
    page.goto(mock_server.url + "/?ui_mock=1&mode=aram#champ-select", wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(_READY, timeout=12_000)
    page.wait_for_timeout(300)
    return ctx, page, errors, sent


def _focus(page, idx):
    # A real key press first, so a programmatic focus matches
    # :focus-visible the way it does after Tab.
    page.keyboard.press("Shift")
    page.evaluate("(i) => document.querySelectorAll('#view-champ-select .csv-bench-cell')[i].focus()", idx)


def _close(ctx, page, errors):
    try:
        assert not errors, f"JS errors: {errors[:3]}"
    finally:
        page.close()
        ctx.close()


def test_fixture_anchor():
    """The fixture still carries a full ten-champion bench."""
    bench = _fixture()["champ_select"]["bench"]
    assert len(bench) == 10 and all(int(c) > 0 for c in bench), bench


def test_bench_cells_are_named_buttons(mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser)
    try:
        cells = page.evaluate(_CELLS, _CELL)
    finally:
        _close(ctx, page, errors)
    bench = [str(c) for c in _fixture()["champ_select"]["bench"]]
    assert [c["id"] for c in cells] == bench, cells
    for c in cells:
        assert c["role"] == "button", c
        assert c["tab"] == 0, c
        assert c["label"] == f"Swap to {_NAME_BY_KEY[c['id']]}", c
        assert c["label"] == c["title"], c


def test_tab_walks_the_bench_in_order(mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser)
    try:
        ids = [c["id"] for c in page.evaluate(_CELLS, _CELL)]
        _focus(page, 0)
        seen = [page.evaluate(_ACTIVE)["bench"]]
        for _ in range(len(ids) - 1):
            page.keyboard.press("Tab")
            seen.append(page.evaluate(_ACTIVE)["bench"])
    finally:
        _close(ctx, page, errors)
    assert seen == ids, (seen, ids)


@pytest.mark.parametrize("key", ["Enter", " "], ids=["enter", "space"])
def test_enter_and_space_swap_like_a_click(key, mock_server, pw_browser):
    ctx, page, errors, sent = _open(mock_server, pw_browser)
    try:
        ids = [c["id"] for c in page.evaluate(_CELLS, _CELL)]
        _focus(page, 3)
        page.keyboard.press(key)
        page.wait_for_timeout(200)
        active = page.evaluate(_ACTIVE)
        scroll = page.evaluate("() => [window.scrollY, document.scrollingElement.scrollTop]")
    finally:
        _close(ctx, page, errors)
    assert sent == [{"cmd": "bench_swap", "championId": int(ids[3])}], sent
    assert active["bench"] == ids[3], active
    assert scroll == [0, 0], "the key scrolled the page"


def test_a_held_key_does_not_resend(mock_server, pw_browser):
    ctx, page, errors, sent = _open(mock_server, pw_browser)
    try:
        _focus(page, 0)
        page.evaluate(
            "() => { const c = document.querySelector('#view-champ-select .csv-bench-cell');"
            " for (const repeat of [false, true, true]) c.dispatchEvent("
            "new KeyboardEvent('keydown', {key: 'Enter', repeat,"
            " bubbles: true, cancelable: true})); }"
        )
        page.wait_for_timeout(200)
    finally:
        _close(ctx, page, errors)
    assert len(sent) == 1, sent


def test_focused_cell_draws_the_inset_ring(mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser)
    try:
        ring = page.evaluate(_INSET_RING)
        good = page.evaluate(_GOOD_RING)
        cells = page.evaluate(_CELLS, _CELL)
        plain_idx = next(i for i, c in enumerate(cells) if not c["swap"])
        swap_idx = next(i for i, c in enumerate(cells) if c["swap"])
        _focus(page, plain_idx)
        plain = page.evaluate(_ACTIVE)
        _focus(page, swap_idx)
        swap = page.evaluate(_ACTIVE)
    finally:
        _close(ctx, page, errors)
    assert ring.startswith("inset") or " inset" in ring, ring
    assert plain["visible"] is True, plain
    assert plain["outline"] == "none", plain
    assert plain["shadow"] == ring, (plain, ring)
    assert swap["visible"] is True, swap
    assert swap["shadow"].startswith(f"{ring}, {good}"), (swap, ring, good)


def test_focus_survives_a_repaint(mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser)
    try:
        _focus(page, 6)
        before = page.evaluate(_ACTIVE)
        rebuilt = page.evaluate(_REPAINT, 6)
        after = page.evaluate(_ACTIVE)
    finally:
        _close(ctx, page, errors)
    assert rebuilt, "the bench strip never rebuilt"
    assert before["tag"] == "DIV", before
    assert after["tag"] == "DIV", after
    assert after["marked"] is False, "focus is on a stale node"
    assert after["bench"] == before["bench"], (before, after)


def test_focus_stays_on_the_bench_when_its_champion_leaves(mock_server, pw_browser):
    """A swap takes the focused champion off the bench (the LCU puts the
    old pick in its place); the next repaint keeps focus on the bench at
    the same position instead of dropping it to <body>."""
    doc = _fixture()
    swapped = json.loads(json.dumps(doc))
    cs = swapped["champ_select"]
    took = cs["bench"][4]
    cs["bench"][4] = cs["my_champion"]
    cs["my_champion"] = took
    lcu = {"phase": "ChampSelect", "champ_select": cs, "config": swapped.get("config", {})}
    ctx, page, errors, _ = _open(mock_server, pw_browser, doc)
    try:
        _focus(page, 4)
        # Render the post-swap state through the page's own module (the
        # same instance main.js imported): slot 4 now holds the old pick.
        rebuilt = page.evaluate(
            """async (lcu) => {
              const cells = () => [...document.querySelectorAll('#view-champ-select .csv-bench-cell')];
              cells().forEach((c) => { c.dataset.preRepaint = '1'; });
              const mod = await import('/js/panels/champ_select.js');
              document.getElementById('view-champ-select').dataset.csvSig = '';
              mod.renderChampSelectView(lcu);
              const now = cells()[4];
              return {id: now ? now.dataset.benchId : null,
                      fresh: !!now && !now.dataset.preRepaint};
            }""",
            lcu,
        )
        after = page.evaluate(_ACTIVE)
    finally:
        _close(ctx, page, errors)
    assert rebuilt == {"id": str(doc["champ_select"]["my_champion"]), "fresh": True}, rebuilt
    assert after["tag"] == "DIV", after
    assert after["marked"] is False, "focus is on a stale node"
    assert (after["idx"], after["bench"]) == (4, rebuilt["id"]), after


def test_a_repaint_never_steals_focus(mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser)
    try:
        page.evaluate(
            "() => { const b = document.createElement('button');"
            " b.id = 'bk-outside'; b.textContent = 'x';"
            " document.body.appendChild(b); b.focus(); }"
        )
        rebuilt = page.evaluate(_REPAINT, 0)
        active = page.evaluate("() => document.activeElement.id")
    finally:
        _close(ctx, page, errors)
    assert rebuilt
    assert active == "bk-outside", active
