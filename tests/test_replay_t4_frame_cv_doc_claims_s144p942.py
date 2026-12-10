"""S144-P-942 - the claims in ``docs/REPLAY_T4_FRAME_CV.md`` are pinned against the tree.

The page is a dated (2026-07-26) measurement record of a replay-only technique (render-toggle differencing plus the
camera back-projection). No test file named it. Read against the tree (2026-11-14) it opened on a status line that
read as live ("GO", "remaining experiments still open") with nothing saying that no product code implements T4, that
the first-run wave and ward magnitudes were revised by the page's own later runs, and that the experiment numbers
collide; it also named a Claude memory entry (``reference_tiered_vision_routing``) that a reader of the repo cannot open.

Pinned here, every value read from the code and never from the page:
  * the page carries no ``file:NNN`` line cite and names no ``reference_*`` memory entry;
  * the Status section exists, names this id and this file;
  * every backticked repo path and every companion doc resolves, and ROADMAP.md still names the page;
  * the symbols the page leans on are defined where it says (``screen_to_map``, ``LEGION_2560x1440_FOV60``,
    ``_capture_screen``, the ``/latest-frame`` handler);
  * the "mean 19, median 17" self-consistency the Status quotes equals the figure ``core/replay_camera.py`` records;
  * the "no product code implements T4" claim: no tracked non-test module names a render-toggle key;
  * the revised figures the Status says supersede the first run are the ones the body carries.
"""
from __future__ import annotations

import re

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

_DOC = "docs/REPLAY_T4_FRAME_CV.md"
_TEXT = (REPO_ROOT / _DOC).read_text(encoding="utf-8")
_FLAT = " ".join(_TEXT.split())
_SELF = "tests/test_replay_t4_frame_cv_doc_claims_s144p942.py"


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _status() -> str:
    m = re.search(r"^## Status \(.*?\)\n(.*?)^## 0\. ", _TEXT, re.S | re.M)
    assert m, "the page has lost its Status section"
    return m.group(1)


def test_the_page_carries_no_file_line_citation_and_no_memory_entry_name():
    hits = re.findall(r"[\w/]+\.(?:py|md|js|css|mjs):\d+", _TEXT)
    assert not hits, f"the page cites file:line (cite by symbol): {hits}"
    assert not re.findall(r"`reference_\w+`", _TEXT), "the page names a Claude memory entry a repo reader cannot open"


def test_the_status_section_names_this_id_and_its_pin():
    heading = re.search(r"^## Status \(.*?\)$", _TEXT, re.M)
    assert heading and "S144-P-942" in heading.group(0)
    assert _SELF in _status()
    assert (REPO_ROOT / _SELF).is_file()


def test_every_backticked_repo_path_resolves_and_roadmap_names_the_page():
    paths = set(re.findall(r"`((?:core|tools|docs|tests|lib|modes|vision_server)/[\w./-]+\.(?:py|md))`", _TEXT))
    assert {"docs/REPLAY_FRAME_ANALYSIS_SPEC.md", "docs/REPLAY_T2_PARSE_CRITERIA.md"} <= paths, paths
    missing = sorted(p for p in paths if not (REPO_ROOT / p).is_file())
    assert not missing, f"the page names paths that are not on disk: {missing}"
    assert "`docs/REPLAY_T4_FRAME_CV.md`" in _read("ROADMAP.md"), "ROADMAP.md no longer names the page"


def test_the_symbols_the_page_leans_on_are_defined_where_it_says():
    cam = _read("core/replay_camera.py")
    assert re.search(r"^def screen_to_map\(", cam, re.M)
    assert re.search(r"^LEGION_2560x1440_FOV60 = Intrinsics\(", cam, re.M)
    assert "`core/replay_camera.screen_to_map`" in _TEXT
    assert "LEGION_2560x1440_FOV60" in _TEXT
    assert re.search(r"^def _capture_screen\(", _read("modes/shared_vision.py"), re.M)
    assert "`modes/shared_vision._capture_screen()`" in _TEXT
    frame = _read("vision_server/_frame.py")
    assert "def get_latest_frame(" in frame and "/latest-frame" in frame
    assert "`/latest-frame`" in _TEXT


def test_the_quoted_self_consistency_equals_the_figure_the_module_records():
    cam = _read("core/replay_camera.py")
    m = re.search(r"model self-consistency\s+mean (\d+), median (\d+), max (\d+) map units", cam)
    assert m, "core/replay_camera.py no longer records its self-consistency line"
    mean, median = m.group(1), m.group(2)
    assert f"a self-consistency of mean {mean} and median {median} map units" in _FLAT
    assert f"calibrated ~{mean}-unit screen-to-map solve" in _FLAT
    assert f"measured ~{mean} map units self-consistency" in _FLAT


def test_no_tracked_non_test_module_names_a_render_toggle_key():
    """The Status says no product code implements T4: the capture would have to flip a /replay/render entity-class
    toggle, and none of the keys the page enumerates for that appears in any tracked non-test module."""
    keys = ("healthBarWards", "healthBarMinions", "healthBarChampions", "healthBarStructures", "outlineSelect")
    for key in keys:
        assert key in _TEXT, f"the page no longer enumerates the {key} toggle"
    scanned = 0
    offenders = []
    for path in repo_files(REPO_ROOT, ("*.py", "*.js", "*.mjs", "*.ps1")):
        rel = relative_posix(path)
        if rel.startswith(("tests/", "ops/fleet_kit/", "docs/")) or "/tests/" in rel:
            continue
        scanned += 1
        src = path.read_text(encoding="utf-8", errors="replace")
        offenders += [f"{rel}: {k}" for k in keys if k in src]
    assert scanned > 500, "the tracked-file walk returned almost nothing"
    assert not offenders, f"the Status says no module implements T4; these name a render toggle: {offenders}"


def test_the_revised_figures_the_status_cites_are_the_ones_the_body_carries():
    status = " ".join(_status().split())
    for needle in ("11694 px / 8 blobs", "4787 px", "7 blobs", "13 blobs", "2 ward blobs",
                   "neither confirms nor refutes the 13", "the 13 stays unverified"):
        assert needle in status, f"the Status no longer cites {needle}"
    body = _TEXT.split("## 0. MEASURED RESULT", 1)[1]
    flat_body = " ".join(body.split())
    assert "11694 px changed (0.317% of frame)" in body
    assert "changes **4787 px across 7 blobs**" in flat_body
    assert "inflated roughly 2.4x by the missing warm-up" in flat_body
    # The ward half: the body says the re-run does NOT refute the 13 (different game and framing) and that both
    # first-run figures lacked a warm-up; the Status must not claim more than that.
    assert "2 blobs**" in body and "COUNT NOT REPLICATED" in body
    assert "This does NOT refute the original 13 - that run used a different game and framing" in flat_body
    assert "The 11694 px wave-state figure and the 13-blob ward figure were taken without a warm-up" in flat_body
    assert "blobs >= 25 px ......   13" in body


def test_the_numbering_and_attendance_claims_match_the_body():
    flat = " ".join(_status().split())
    assert "section 6 items 1 to 5 ran" in flat and "attended and exclusive" in flat
    assert re.search(r"^### Experiment 4 - buff camps: INCONCLUSIVE", _TEXT, re.M)
    assert "**Experiment 4 first (determinism), because experiment 1 depends on it:**" in _TEXT
    assert re.search(r"^4\. \*\*Is the render deterministic", _TEXT, re.M)
    assert re.search(r"^### Experiment 5 - capture geometry", _TEXT, re.M)
    assert re.search(r"^### Experiment 6 - unattended operation: NEGATIVE by construction", _TEXT, re.M)
    assert "UNMEASURED and the only plausible escape" in _TEXT
    # s186 C7 moved the row body to docs/ROADMAP_DETAIL.md (anchor d10); the claim must live in THAT section, and
    # the ROADMAP.md stub must still point at it, so an empty or reshuffled detail file cannot pass.
    assert "[long form: docs/ROADMAP_DETAIL.md#d10]" in _read("ROADMAP.md"), "the stub lost its d10 pointer"
    detail = _read("docs/ROADMAP_DETAIL.md")
    d10 = re.search(r'<a id="d10"></a>\n(.*?)(?=<a id="d\d+"></a>|\Z)', detail, re.S)
    assert d10, "docs/ROADMAP_DETAIL.md lost its d10 section"
    assert "T4 is attended and EXCLUSIVE" in d10.group(1)
    assert "Full-screen `PIL.ImageGrab`" in _TEXT and "def grab" in _read("core/screen_grab.py")


def test_the_page_is_ascii_and_lf_only():
    raw = (REPO_ROOT / _DOC).read_bytes()
    assert b"\r" not in raw
    raw.decode("ascii")
