"""Pin the Replay minimap figure as named, and described by its caption.

tests/snapshot_panels/test_replay_map_figure_name_s144u781.py
S144-U-781 (s144 uiux), the cycle 723 / 727 FUTURE row "figure#replay-map-
figure measures an empty accessible name even though it has a figcaption".
Measured on the parent (headless Chromium, CDP Accessibility, 1920x920,
/?ui_mock=1#replay, the SR draft win picked, map shown):
  - figure#replay-map-figure was role "figure" with name "" - this
    Chromium does not name a figure from its figcaption (name sources
    tried: aria-labelledby, aria-label, title, all absent), so moving by
    figure or group said "figure" and nothing more;
  - the caption under it ("Map at 0:00", the 60 s sampling note, the
    revive flag line) reached no one as the figure's name or description.
(WCAG 1.1.1, 1.3.1, 4.1.2.)

Ruling pinned here:
  - the figure is aria-label "Minimap": a short static name. The caption's
    clock is not the name: it reads "-" while a new match loads with the
    figure still shown, and it changes on every scrubber move;
  - the figure is aria-describedby its caption parts by static id
    (replay-map-clock, replay-map-note, replay-map-flags), so the
    description follows the clock as the scrubber moves, and the flags line
    adds nothing while it is empty;
  - the canvas inside keeps its own img name ("Champion positions at the
    selected time"). Paint is unchanged: one id and two attributes only.
"""
from __future__ import annotations

import pytest

from tests.snapshot_panels.test_replay_list_table_names_s144u776 import (
    _DRAFT, _DRAFT_EVENTS, _open, _pick)

_NOTE = ("Positions sampled every 60 s; the halo grows with time since "
         "the last sample")
_DESC_IDS = "replay-map-clock replay-map-note replay-map-flags"

_STATIC = """() => {
  const fig = document.getElementById('replay-map-figure');
  const cap = fig && fig.querySelector('figcaption');
  const ids = (fig && fig.getAttribute('aria-describedby') || '').split(/\\s+/);
  return {
    label: fig ? fig.getAttribute('aria-label') : null,
    by: fig ? fig.getAttribute('aria-describedby') : null,
    uniq: ids.map((id) => document.querySelectorAll('[id="' + id + '"]').length),
    inCaption: ids.map((id) => {
      const el = document.getElementById(id);
      return !!(el && cap && cap.contains(el));
    }),
    note: (document.getElementById('replay-map-note') || {}).textContent,
  };
}"""

_DRAG = """(v) => {
  const s = document.getElementById('replay-slider');
  s.value = String(v);
  s.dispatchEvent(new Event('input', { bubbles: true }));
}"""


def _ax(ctx, page, expr):
    """Chromium's (role, name, description) for the element expr evaluates
    to, or None when the accessibility tree ignores it."""
    cdp = ctx.new_cdp_session(page)
    obj = cdp.send("Runtime.evaluate", {"expression": expr})["result"]
    assert obj.get("objectId"), f"no element for {expr}"
    node = cdp.send("Accessibility.getPartialAXTree", {
        "objectId": obj["objectId"], "fetchRelatives": False,
    })["nodes"][0]
    cdp.detach()
    if node.get("ignored"):
        return None
    val = lambda k: ((node.get(k) or {}).get("value") or "").strip()  # noqa: E731
    return val("role"), val("name"), " ".join(val("description").split())


@pytest.fixture
def replay(pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server)
    _pick(page, _DRAFT, _DRAFT_EVENTS)
    page.wait_for_function(
        "() => !document.getElementById('replay-map-figure').hidden"
        " && /^Map at /.test(document.getElementById('replay-map-clock')"
        ".textContent)", timeout=10_000)
    yield ctx, page
    ctx.close()
    assert not errors, f"page errors: {errors}"


def test_static_label_and_caption_ids(replay):
    _ctx, page = replay
    s = page.evaluate(_STATIC)
    assert s["label"] == "Minimap", s
    assert s["by"] == _DESC_IDS, s
    assert s["uniq"] == [1, 1, 1], s
    assert s["inCaption"] == [True, True, True], s
    assert s["note"] == _NOTE, s


def test_figure_is_named_and_described_by_its_caption(replay):
    ctx, page = replay
    got = _ax(ctx, page, "document.getElementById('replay-map-figure')")
    assert got is not None, "minimap figure ignored by the accessibility tree"
    role, name, desc = got
    assert role == "figure", got
    assert name == "Minimap", got
    clock = page.evaluate(
        "document.getElementById('replay-map-clock').textContent.trim()")
    assert clock.startswith("Map at "), clock
    # Empty flags line adds nothing: clock then note, nothing after.
    assert desc == f"{clock} {_NOTE}", got


def test_description_follows_the_scrubber(replay):
    ctx, page = replay
    page.evaluate(_DRAG, 2)
    page.wait_for_function(
        "() => document.getElementById('replay-map-clock').textContent"
        " === 'Map at 20:00'", timeout=10_000)
    got = _ax(ctx, page, "document.getElementById('replay-map-figure')")
    assert got is not None
    assert got[1] == "Minimap", got
    assert got[2] == f"Map at 20:00 {_NOTE}", got


def test_canvas_keeps_its_own_image_name(replay):
    ctx, page = replay
    got = _ax(ctx, page, "document.getElementById('replay-map-canvas')")
    assert got is not None, "minimap canvas ignored by the accessibility tree"
    # CDP spells the ARIA img role "image".
    assert got[0] == "image", got
    assert got[1] == "Champion positions at the selected time", got
