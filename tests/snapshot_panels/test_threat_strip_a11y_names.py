"""
tests/snapshot_panels/test_threat_strip_a11y_names.py
S144-U-390: the Active Match THREATS strip is a list of enemy rows, and each
enemy's damage-mix donut is a named image.

Measured headless under ?ui_mock=1&mode=arena#active-match at 1920x920 (s144
uiux cycle 384): the strip (web/js/panels/active_match.js _threatRow) was a
generic flex div of generic rows, and each donut (web/js/panels/
threat_donut.js) was a span carrying its numbers in a `title` only, around a
bare <svg>. Chromium's tree read ten `img "<champion>"` nodes each followed by
an unnamed `img`: the damage mix ("AD 60% / AP 30% / true 10% / on-hit 0%"),
the strip's only per-enemy data, was mouse-hover only, and a screen reader
heard twenty images with no grouping and ten of them nameless. The same strip
is painted in the overlay BUILD widget.

After: the strip is role list, each enemy row a listitem, and every donut wrap
is role img named with the same words as its title, in every state:
  - drawn:    "Damage mix: AD <p>% / AP <m>% / true <t>% / on-hit <o>%"
  - no items: "Damage mix: no items yet"            (was title "no items yet")
  - fetching: "Damage mix: computing"               (was "computing damage mix...")
  - failed:   "Damage mix: unavailable"             (was "damage mix unavailable")
Every donut <svg> is aria-hidden: ARIA makes an img's children presentational
but Chromium still exposed the svg (an unnamed image, or the "?" / "." sigil
as StaticText), so the sigils stay painted and are no longer read. The THREATS
eyebrow stays a visible text line read once; the list takes no second name.
The fetching tile drew its ring inside a second .threat-donut span, whose 4px
margin made it 32px wide where every settled tile is 28; the ring now goes
straight into the one wrap, so the row no longer shifts when the mix lands.

S144-U-395 (s144 uiux cycle 390): the no-items, failed and fetching states
were pinned for the Arena dashboard only. The overlay BUILD widget paints the
same strip, so the Arena fixture is also rendered as the overlay
(?overlay=1, 1920x1080) and held to the same tree, names and 28px tiles; the
tile test checks its own row count instead of leaning on a sibling's.

Renders are served through page routes so nothing leaves the box: champion
squares answer a 1x1 PNG, /api/damage-mix answers one fixed mix, 400 for Zed
and never for Thresh (held until the page closes). Soraka's items are emptied
in the served Arena fixture. Text-first: Playwright's aria snapshot of the
strip plus DOM attributes; no pixels.
"""
import base64
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
UI_MOCK = ROOT / "web" / "data" / "ui_mock"

_MIX = {"physical": 0.6, "magical": 0.3, "true": 0.1, "on_hit": 0.0}
_DRAWN = "Damage mix: AD 60% / AP 30% / true 10% / on-hit 0%"
_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGA"
    "WjR9awAAAABJRU5ErkJggg==")

# Arena (6 duos, Jinx + Karma are mine): the ten enemy rows in roster order,
# portrait name -> the donut's expected name.
_ARENA_ROWS = [
    ("Garen", _DRAWN),
    ("Lulu", _DRAWN),
    ("Yasuo", _DRAWN),
    ("Yone", _DRAWN),
    ("Mundo", _DRAWN),
    ("Soraka", "Damage mix: no items yet"),
    ("Zed", "Damage mix: unavailable"),
    ("Akali", _DRAWN),
    ("Vayne", _DRAWN),
    ("Thresh", "Damage mix: computing"),
]
_SR_ROWS = [(name, _DRAWN) for name in ("Teemo", "Elise", "Ekko", "Kaisa", "Blitzcrank")]


def _fixture(mode: str) -> str:
    data = json.loads((UI_MOCK / f"active_match_{mode}.json").read_text(encoding="utf-8"))
    if mode == "arena":
        for pl in data["liveclient"]["allPlayers"]:
            if pl.get("championName") == "Soraka":
                pl["items"] = []
    return json.dumps(data)


def _mix_route(held: list):
    def handle(route):
        url = route.request.url
        if "champ_id=Thresh" in url:
            held.append(route)  # answered never: the donut stays "computing"
            return
        if "champ_id=Zed" in url:
            route.fulfill(status=400, content_type="application/json",
                          body=json.dumps({"ok": False}))
            return
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps({"ok": True, "mix": _MIX}))
    return handle


_READ = """(sel) => {
  const strip = document.querySelector(sel + ' .threat-strip');
  if (!strip) return null;
  const rows = [...strip.querySelectorAll('.threat-row')];
  const lines = [...document.querySelectorAll(sel + ' [data-call-line="threats"]')];
  return {
    role: strip.getAttribute('role'),
    rows: rows.map((r) => {
      const d = r.querySelector('.threat-donut');
      const sigil = d && d.querySelector('text');
      const box = d ? d.getBoundingClientRect() : null;
      return {
        role: r.getAttribute('role'),
        title: d ? d.title : null,
        label: d ? d.getAttribute('aria-label') : null,
        nested: d ? d.querySelectorAll('[role], [aria-label], [title]').length : -1,
        sigil: sigil ? sigil.textContent : null,
        sigilShown: sigil ? sigil.checkVisibility() : false,
        w: box ? box.width : 0, h: box ? box.height : 0,
      };
    }),
    eyebrows: lines.map((l) => ({
      text: l.textContent.trim(),
      hidden: !!l.closest('[aria-hidden="true"]'),
      shown: l.checkVisibility(),
    })),
  };
}"""


def _cdp_tree(ctx, page, css: str) -> list:
    """Chromium's own tree under the strip: (depth, role, name) of every
    node a screen reader is given (ignored nodes skipped, their children
    kept). Playwright's aria snapshot is its own model; this is the browser's,
    and it does NOT prune an img's <svg> child (measured: an unnamed image,
    or the sigil as StaticText, under the named donut)."""
    cdp = ctx.new_cdp_session(page)
    try:
        cdp.send("DOM.enable")
        cdp.send("Accessibility.enable")
        root = cdp.send("DOM.getDocument", {"depth": 0})["root"]["nodeId"]
        node = cdp.send("DOM.querySelector", {"nodeId": root, "selector": css})["nodeId"]
        backend = cdp.send("DOM.describeNode", {"nodeId": node})["node"]["backendNodeId"]
        nodes = cdp.send("Accessibility.getFullAXTree")["nodes"]
    finally:
        cdp.detach()
    by_id = {n["nodeId"]: n for n in nodes}
    start = next((n for n in nodes if n.get("backendDOMNodeId") == backend), None)
    assert start is not None, "the strip has no accessibility node"
    out: list = []

    def walk(n, depth):
        shown = not n.get("ignored")
        if shown:
            out.append((depth, n.get("role", {}).get("value"),
                        n.get("name", {}).get("value", "")))
        for c in n.get("childIds", []):
            if c in by_id:
                walk(by_id[c], depth + 1 if shown else depth)

    walk(start, 0)
    return out


def _render(pw_browser, mock_server, mode: str, overlay: bool) -> dict:
    from tests.snapshot_panels.conftest import _WS_STUB

    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True,
        viewport={"width": 1920, "height": 1080 if overlay else 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    held: list = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    body = _fixture(mode)
    page.route(f"**/data/ui_mock/active_match_{mode}.json*",
               lambda route: route.fulfill(status=200, content_type="application/json",
                                           body=body))
    page.route("**/img/champion/*.png",
               lambda route: route.fulfill(status=200, content_type="image/png", body=_PNG))
    page.route("**/api/damage-mix*", _mix_route(held))
    sel = '.ovx-widget[data-ovx-id="w-build"]' if overlay else "#view-active-match"
    url = f"/?ui_mock=1&mode={mode}" + ("&overlay=1" if overlay else "#active-match")
    try:
        page.goto(mock_server.url + url, wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector(f"{sel} .threat-strip .threat-row",
                               state="attached", timeout=10_000)
        # Every donut that will settle has settled (the held one never does).
        page.wait_for_function(
            "(sel) => [...document.querySelectorAll(sel + ' .threat-donut-loading')]"
            ".length <= 1", arg=sel, timeout=10_000)
        page.wait_for_function(
            "(sel) => [...document.querySelectorAll(sel + ' img.threat-portrait')]"
            ".every((i) => i.complete)", arg=sel, timeout=10_000)
        got = page.evaluate(_READ, sel)
        got["aria"] = page.locator(f"{sel} .threat-strip").first.aria_snapshot()
        got["cdp"] = _cdp_tree(ctx, page, f"{sel} .threat-strip")
    finally:
        for route in held:
            try:
                route.abort()
            except Exception:  # noqa: BLE001 - the page may already be gone
                pass
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert got, "no THREATS strip"
    return got


def _img(name: str) -> str:
    # Playwright YAML-quotes a whole entry whose name holds ": ".
    entry = f'img "{name}"'
    return f"'{entry}'" if ": " in name else entry


def _expected_aria(rows) -> str:
    lines = ["- list:"]
    for champ, donut in rows:
        lines += ["  - listitem:", f"    - {_img(champ)}", f"    - {_img(donut)}"]
    return "\n".join(lines)


_CASES = [
    pytest.param("arena", False, _ARENA_ROWS, id="arena-dashboard"),
    pytest.param("sr", False, _SR_ROWS, id="sr-dashboard"),
    pytest.param("sr", True, _SR_ROWS, id="sr-overlay"),
    pytest.param("arena", True, _ARENA_ROWS, id="arena-overlay"),
]


@pytest.fixture(scope="module")
def rendered():
    return {}


def _get(rendered, pw_browser, mock_server, mode, overlay):
    key = (mode, overlay)
    if key not in rendered:
        rendered[key] = _render(pw_browser, mock_server, mode, overlay)
    return rendered[key]


@pytest.mark.parametrize(("mode", "overlay", "rows"), _CASES)
def test_the_threats_strip_reads_as_a_list_of_named_rows(
        mode, overlay, rows, rendered, pw_browser, mock_server):
    got = _get(rendered, pw_browser, mock_server, mode, overlay)
    # Exact tree: one list, one listitem per enemy, the portrait then the
    # donut, both named; no nameless img and no "?" / "." sigil text.
    assert got["aria"] == _expected_aria(rows), got["aria"]


@pytest.mark.parametrize(("mode", "overlay", "rows"), _CASES)
def test_chromium_gives_each_donut_one_named_image_and_nothing_inside(
        mode, overlay, rows, rendered, pw_browser, mock_server):
    got = _get(rendered, pw_browser, mock_server, mode, overlay)
    want = [(0, "list", "")]
    for champ, donut in rows:
        want += [(1, "listitem", ""), (2, "image", champ), (2, "image", donut)]
    assert got["cdp"] == want, got["cdp"]


@pytest.mark.parametrize(("mode", "overlay", "rows"), _CASES)
def test_every_donut_names_itself_with_its_title_words(
        mode, overlay, rows, rendered, pw_browser, mock_server):
    got = _get(rendered, pw_browser, mock_server, mode, overlay)
    assert got["role"] == "list"
    assert len(got["rows"]) == len(rows)
    for row, (_champ, donut) in zip(got["rows"], rows):
        assert row["role"] == "listitem", row
        assert row["label"] == donut, row
        # The tooltip says what the screen reader says.
        assert row["title"] == donut, row
        # One named node per donut: nothing inside it carries a role or name.
        assert row["nested"] == 0, row


@pytest.mark.parametrize(("mode", "overlay", "rows"), _CASES)
def test_every_donut_tile_is_28px_and_keeps_its_sigil(
        mode, overlay, rows, rendered, pw_browser, mock_server):
    """Every donut wrap is a 28x28 tile in every state (the fetching tile was
    32 wide on the prior tree, red only in the two Arena cases, which hold one
    fetch open); a placeholder still paints its sigil; and the THREATS eyebrow
    is still one visible line in the tree (the list takes no second name, so
    it is not hidden either)."""
    got = _get(rendered, pw_browser, mock_server, mode, overlay)
    # Own count check: zip() alone would pass a strip that lost its last rows.
    assert len(got["rows"]) == len(rows), got["rows"]
    for row, (_champ, donut) in zip(got["rows"], rows):
        assert (row["w"], row["h"]) == (28, 28), row
        if donut == "Damage mix: no items yet" or donut == "Damage mix: unavailable":
            assert row["sigil"] == "?" and row["sigilShown"], row
        elif donut == "Damage mix: computing":
            assert row["sigil"] == "." and row["sigilShown"], row
        else:
            assert row["sigil"] is None, row
    assert got["eyebrows"] == [{"text": "THREATS", "hidden": False, "shown": True}]
