"""s185 C29b - atlas.html HUD text is readable, and its stats box recites no stale counts.

Type floor: the HUD and overlay text ran from 9 px to 12.5 px. Every CSS
``font-size`` in the page (inline styles, the page stylesheet and the
cssText strings the main script builds) is now at least 12 px, the reading
text (detail readout body, tooltip body, README pop-up body) at least 13 px,
and the canvas label sizes at least 12 px.

Stats box: it was a snapshot dated 2026-09-14 that recited a commit count, the
last commit, an open-PR count and a DS test count (repo rule: never restate
suite counts anywhere; measure with --collect-only). Those rows are gone. What
stays is durable and guarded elsewhere against a measured source: the engine
and patch (tests/test_atlas_dust.py reads ENGINE_VERSION and
data/daemon_slayer/current.txt) and the node and dust counts (read off the
page's own NODES and DUST data). The box carries one date stamp.

ASCII only.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
ATLAS = ROOT / "atlas.html"

FLOOR_PX = 12.0
BODY_PX = 13.0


@pytest.fixture(scope="module")
def html() -> str:
    return ATLAS.read_text(encoding="utf-8")


def _authored(html: str) -> str:
    """The page minus the inlined font data and the snapshot images."""
    out = re.sub(r"(?s)@font-face\s*\{.*?\}", " ", html)
    return re.sub(r"(?s)window\.ATLAS_SNAPSHOTS=\[.*?\];</script>", "</script>", out)


def _sizes(text: str) -> list[float]:
    return [float(v) for v in re.findall(r"font-size:\s*([\d.]+)px", text)]


def test_every_css_font_size_meets_the_floor(html):
    sizes = _sizes(_authored(html))
    assert len(sizes) >= 30, sizes  # positive control: the scan sees the HUD
    small = sorted({s for s in sizes if s < FLOOR_PX})
    assert not small, f"font sizes under {FLOOR_PX}px: {small}"


@pytest.mark.parametrize(
    "anchor",
    [
        'id="atlas-d-desc"',  # detail readout body
        "tipEl.style.cssText=",  # hover tooltip body
        "font-family:'Rajdhani',system-ui,sans-serif;font-size:",  # README pop-up body
        "function tipDesc(",  # tooltip description paragraph
    ],
)
def test_reading_text_is_at_least_13px(html, anchor):
    at = html.index(anchor)
    m = re.search(r"font-size:\s*([\d.]+)px", html[at : at + 1200])
    assert m, anchor
    assert float(m.group(1)) >= BODY_PX, (anchor, m.group(1))


def test_canvas_label_sizes_meet_the_floor(html):
    m = re.search(r"var labFs\s*=\s*zoom>=[\d.]+\s*\?\s*(\d+)\s*:\s*(\d+);", html)
    assert m, "node label size expression moved"
    assert min(int(m.group(1)), int(m.group(2))) >= FLOOR_PX, m.group(0)
    m = re.search(r"var fsz=Math\.round\((\d+)\s*\+", html)
    assert m, "region label size expression moved"
    assert int(m.group(1)) >= FLOOR_PX, m.group(0)


def _stats_box(html: str) -> str:
    m = re.search(r'(?s)<div id="atlas-stats"[^>]*>(.*?)\n  </div>', html)
    assert m, "stats box markup moved"
    return m.group(1)


def test_stats_box_recites_no_unguarded_counts(html):
    box = _stats_box(html)
    for banned in ("commits:", "open PRs", "last:", "branch:"):
        assert banned not in box, banned
    assert not re.search(r"\d+\s+(?:DS\s+)?tests\b", box), box


def test_stats_box_keeps_only_guarded_rows_and_one_date_stamp(html):
    box = _stats_box(html)
    rows = re.findall(r"<div[^>]*>([^<]*)</div>", box)
    keys = [r.split(":")[0].strip() for r in rows[1:]]
    assert keys == ["engine", "nodes", "dust"], rows
    stamps = re.findall(r"\b\d{4}-\d{2}-\d{2}\b", box)
    assert len(stamps) == 1, stamps
    assert rows[0].startswith("repo stats as of " + stamps[0]), rows[0]
