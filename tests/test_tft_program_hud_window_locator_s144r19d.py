"""S144-R-19 (d): the TFT-HUD spec names the game-window client-rect rule.

docs/TFT_PROGRAM.md section 10 is the acceptance text for the TFT-HUD slices.
Until this row it said the HUD reader grabs "the named regions of interest
(ROIs) at native resolution" and named no window, client rect or crop. The live
TFT client was measured WINDOWED (S7, 2026-11-08), so a HUD-02 built to that
text would scale profile boxes to the whole screen and read the desktop: the
defect S7 fixed for the vision self-grab. S144-R-19 (a) moved the one window
locator RC has to `core/game_window.py`, so the RC process can import it
without loading the `vision_server` package.

These checks pin that:
  - 10.5 Capture names `core/game_window.py`, the client rect and the
    `plan_crop` no-plan refusal, and says the ROI rect is the client origin
    plus `profile.box(name, (client_w, client_h))`;
  - 10.5 Gates names the gate seams by symbol (the old `_frame.py:104` line
    cite had drifted onto a comment) and the suite stub for the HUD locator;
  - the HUD-00 and HUD-02 rows of 10.8 carry `core/game_window.py` in their
    file sets;
  - every symbol the new text names exists in the code it names.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT / "docs" / "TFT_PROGRAM.md"


def _section(head: str) -> str:
    text = DOC.read_text(encoding="utf-8")
    start = text.index(f"\n### {head}")
    nxt = text.find("\n### ", start + 1)
    return text[start:] if nxt == -1 else text[start:nxt]


def _bullet(section: str, label: str) -> str:
    """The `- **<label>.**` bullet of 10.5's common pipeline, to the next bullet."""
    i = section.index(f"- **{label}.**")
    j = section.find("\n- ", i + 1)
    return section[i:] if j == -1 else section[i:j]


def _row(slice_id: str) -> list[str]:
    for line in _section("10.8 Slices").splitlines():
        if line.startswith(f"| {slice_id} |"):
            return [c.strip() for c in line.strip().strip("|").split("|")]
    raise AssertionError(f"10.8 has no {slice_id} row")


def _defs(rel: str) -> set[str]:
    tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    return names


def _methods(rel: str, cls: str) -> set[str]:
    tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == cls:
            return {f.name for f in node.body if isinstance(f, ast.FunctionDef)}
    raise AssertionError(f"{rel} has no class {cls}")


def test_capture_bullet_names_the_client_rect_rule():
    cap = _bullet(_section("10.5 Design per field"), "Capture")
    assert "core/game_window.py" in cap, "10.5 Capture names no window locator"
    assert "find_game_window" in cap and "plan_crop" in cap, cap
    assert "client rect" in cap, "10.5 Capture never says the ROIs come from the client rect"
    assert "profile.box(name, (client_w, client_h))" in cap, (
        "10.5 Capture should give the ROI geometry: client origin + profile.box")
    assert "clipped and padded, never shifted" in cap, cap
    assert re.search(r"returns None.{0,80}grabs nothing", cap, re.S), (
        "10.5 Capture should say a None plan means no grab and a recorded reason")
    assert "_DPI_PER_MONITOR_AWARE_V2" in cap, (
        "10.5 Capture should name the existing DPI constant, not invite a second literal")


def test_capture_bullet_forbids_importing_the_vision_server_package():
    cap = _bullet(_section("10.5 Design per field"), "Capture")
    assert re.search(r"never\s+from\s+`vision_server`", cap), (
        "10.5 Capture should say the HUD imports the locator from core, never vision_server")
    assert "vision_server/_game_window.py" not in _section("10.5 Design per field"), (
        "10.5 still names the pre-move path vision_server/_game_window.py")


def test_gates_bullet_cites_seams_by_symbol_and_the_suite_stub():
    gates = _bullet(_section("10.5 Design per field"), "Gates")
    assert not re.search(r"_frame\.py:\d+", gates), (
        "10.5 Gates cites a _frame.py line number; cite the seam by symbol")
    for sym in ("_gdi_gate", "_FOREGROUND_GRACE_S", "input_desktop_locked",
                "no_live_game_window"):
        assert sym in gates, f"10.5 Gates does not name {sym}"


def test_hud_00_and_hud_02_file_sets_name_the_locator():
    for slice_id in ("TFT-HUD-00", "TFT-HUD-02"):
        files = _row(slice_id)[2]
        assert "`core/game_window.py`" in files, (
            f"10.8 {slice_id} file set does not name core/game_window.py: {files}")


def test_no_frame_py_line_cites_anywhere_in_the_doc():
    """Same-root sweep: every `vision_server/_frame.py:<n>` line cite in this doc had
    drifted (measured 2026-11-14: :69, :71, :72, :104, :234, :482 each landed on an
    unrelated line), so the doc names the module's symbols instead."""
    text = DOC.read_text(encoding="utf-8")
    assert not re.findall(r"_frame\.py:\d+", text), "TFT_PROGRAM.md cites _frame.py by line"
    item = text[text.index("1. **Grab on demand.**"):text.index("2. **OCR thread.**")]
    assert not re.search(r"`:\d+`", item.replace("`:8889`", "")), (
        "10.3 item 1 still carries a bare line continuation cite")
    for sym in ("_SELF_GRAB_STALE_S", "get_latest_frame", "_SELF_GRAB_MAX_WIDTH",
                "_SELF_GRAB_JPEG_QUALITY"):
        assert sym in item, f"10.3 item 1 does not name {sym}"
    assert "_fetch_frame_direct" in text and "ImageGrab.grab()" in text


def test_named_frame_constants_hold_the_values_the_doc_states():
    tree = ast.parse((ROOT / "vision_server" / "_frame.py").read_text(encoding="utf-8"))
    vals = {t.id: node.value.value for node in tree.body if isinstance(node, ast.Assign)
            and isinstance(node.value, ast.Constant)
            for t in node.targets if isinstance(t, ast.Name)}
    assert vals["_SELF_GRAB_STALE_S"] == 1.0
    assert vals["_SELF_GRAB_MAX_WIDTH"] == 1280
    assert vals["_SELF_GRAB_JPEG_QUALITY"] == 85
    src = (ROOT / "vision_server" / "_frame.py").read_text(encoding="utf-8")
    body = ast.get_source_segment(src, next(
        n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "get_latest_frame"))
    assert "_SELF_GRAB_STALE_S" in body
    direct = ast.get_source_segment(src, next(
        n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_fetch_frame_direct"))
    assert "ImageGrab.grab()" in direct


def test_every_symbol_the_new_text_names_exists():
    assert (ROOT / "core" / "game_window.py").is_file()
    assert not (ROOT / "vision_server" / "_game_window.py").exists()
    gw = _defs("core/game_window.py")
    for sym in ("find_game_window", "plan_crop", "crop_to_plan",
                "_DPI_PER_MONITOR_AWARE_V2"):
        assert sym in gw, f"core/game_window.py defines no {sym}"
    frame = _defs("vision_server/_frame.py")
    for sym in ("_gdi_gate", "_FOREGROUND_GRACE_S", "_game_window"):
        assert sym in frame, f"vision_server/_frame.py defines no {sym}"
    assert "input_desktop_locked" in _defs("core/screen_grab.py")
    assert "box" in _methods("tft/cv/profile.py", "Profile")
    assert "def no_live_game_window" in (ROOT / "tests" / "conftest.py").read_text(
        encoding="utf-8")
