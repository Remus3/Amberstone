"""S144-P-970 - the file and size claims in ADR-003 and ADR-004 are pinned against the tree.

``docs/adr/README.md`` sends every session to the ADRs before it re-litigates a choice. Read against the tree
(2026-11-14):

  * ADR-003 said ``moon_vision_server.py`` "has grown to 701 LOC (god module)" and that "Phase 2.4 will split this
    into ``vision/``". The split shipped as the ``vision_server/`` package and ``moon_vision_server.py`` is a
    22-line shim, so a reader weighing a re-merge would be arguing from a number that is no longer true.
  * ADR-004 named ``tools/bridge_watcher*.py`` as frozen daemons and ``rc_facts.py`` health counters. ADR-012
    deleted all of it; the status line said "Superseded" but nothing in the body said the files were gone.

Pinned here, every fact read from the tree and never from the record:
  * each ADR carries a dated Update naming S144-P-970 and the original body is unchanged in meaning;
  * ``moon_vision_server.py`` is a thin shim (well under the old 701 lines) that imports ``vision_server.main``,
    and the ``vision_server`` package carries the split modules the Update names;
  * ``vision_server/_frame.py`` ``handle_upload_frame`` still accepts both JPEG and PNG by magic byte;
  * no tracked path matches ``tools/bridge_watcher*`` and ``tools/rc_facts.py`` no longer names the two health
    counters ADR-004 cited.

Not pinned (named so a gap is not read as covered): ADR-003's "Vision API key stays on Legion only" and ADR-004's
acceptance-criteria wording.
"""
from __future__ import annotations

import re
import subprocess

from tests._repo_walk import REPO_ROOT

_ADR3 = "docs/adr/ADR-003-in-process-vision-server.md"
_ADR4 = "docs/adr/ADR-004-bridge-watcher-daemon.md"
_SPLIT_MODULES = ("_frame", "_http", "_inference", "_pool", "_reap", "_relay", "_stats")


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _update(text: str) -> str:
    m = re.search(r"^## Update 2026-11-14", text, re.M)
    return text[m.start():] if m else ""


def _tracked() -> list[str]:
    out = subprocess.run(["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
    return out.stdout.splitlines()


def test_both_adrs_carry_the_dated_update():
    for rel in (_ADR3, _ADR4):
        upd = _update(_read(rel))
        assert upd, f"{rel} must carry a '## Update 2026-11-14' section"
        assert "S144-P-970" in upd
        assert "test_adr003_adr004_claims_s144p970.py" in upd


def test_adr003_original_snapshot_is_kept_as_history():
    text = _read(_ADR3)
    assert "701 LOC" in text.split("## Update 2026-06-11", 1)[0], "the 2026-04 snapshot stays; the Update corrects it"
    assert "701 LOC" in _update(text), "the Update must name the figure it corrects"


def test_moon_vision_server_is_a_thin_shim():
    src = _read("moon_vision_server.py")
    lines = src.splitlines()
    assert len(lines) < 100, "ADR-003 says the god module was split; a shim must stay small"
    assert "from vision_server import main" in src
    assert "sys.exit(main())" in src


def test_vision_server_package_carries_the_named_split():
    pkg = REPO_ROOT / "vision_server"
    assert (pkg / "__init__.py").is_file()
    missing = [m for m in _SPLIT_MODULES if not (pkg / f"{m}.py").is_file()]
    assert not missing, f"ADR-003's Update names these split modules: {missing}"
    assert not (REPO_ROOT / "vision").exists(), "the package is vision_server/, not vision/"


def test_upload_frame_still_accepts_jpeg_and_png_by_magic_byte():
    src = _read("vision_server/_frame.py")
    assert "def handle_upload_frame" in src
    assert '_FRAME_FORMATS = ("jpeg", "png")' in src
    assert 'b"\\x89PNG\\r\\n\\x1a\\n"' in src, "the PNG magic-byte check is what the Update cites"


def test_bridge_watcher_files_are_gone_and_facts_does_not_surface_them():
    tracked = _tracked()
    assert tracked, "git ls-files returned nothing; the walk would be vacuous"
    assert any(p.startswith("tools/") for p in tracked)
    stale = [p for p in tracked if p.startswith("tools/bridge_watcher")]
    assert not stale, f"ADR-004 Update says these are deleted: {stale}"
    assert not (REPO_ROOT / "ops" / "RC-BridgeWatcher.xml").exists()
    facts = _read("tools/rc_facts.py")
    for token in ("watcher_alive", "auto_ok_since_boot"):
        assert token not in facts, f"ADR-004 Update says rc_facts no longer surfaces {token}"


def test_probe_update_finder_positive_and_negative():
    assert _update("a\n## Update 2026-11-14 (x)\nbody").startswith("## Update 2026-11-14")
    assert _update("a\n## Update 2026-06-11 (x)\nbody") == ""
