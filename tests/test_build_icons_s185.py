"""s185: the Amberstone app icon (assets/brand/, tools/build_icons.py).

Structural guards run everywhere:
- rc-shell/assets/icon.ico holds exactly the nine frames 16, 20, 24, 32, 40,
  48, 64, 128, 256 (ICONDIR parsed with struct), 256 PNG-compressed and every
  smaller frame a 32-bit DIB of its own size;
- site/favicon.svg and rc-gep/renderer/favicon.svg are byte-identical, and a
  copy of the small variant;
- the brand SVGs are ASCII + LF, hold no <text>, <image>, <style>, href or
  url(), and use only the palette assets/brand/README.md declares (together
  they use all of it);
- electron-builder.yml's win.icon still points at assets/icon.ico.

Rasteriser guards (skipped with a reason where resvg-py + Pillow and the
tools venv are both absent, e.g. CI): tools/build_icons.py run twice gives
identical bytes, and those bytes equal the committed outputs.
"""

from __future__ import annotations

import os
import re
import struct
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BRAND = ROOT / "assets" / "brand"
MASTER = BRAND / "amberstone-icon.svg"
SMALL = BRAND / "amberstone-icon-small.svg"
README = BRAND / "README.md"
ICO = ROOT / "rc-shell" / "assets" / "icon.ico"
FAVICONS = (ROOT / "site" / "favicon.svg", ROOT / "rc-gep" / "renderer" / "favicon.svg")
BUILDER_YML = ROOT / "rc-shell" / "electron-builder.yml"
BUILD = ROOT / "tools" / "build_icons.py"
ICO_SIZES = [16, 20, 24, 32, 40, 48, 64, 128, 256]
PNG_SIZES = [16, 32, 48, 64, 128, 256, 512, 1024]
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
EXIT_NO_RASTERISER = 2
_HEX = re.compile(r"#[0-9a-fA-F]{6}\b")


def _ico_entries(data: bytes) -> list[tuple[int, bytes]]:
    reserved, kind, count = struct.unpack_from("<HHH", data, 0)
    assert (reserved, kind) == (0, 1), "not an ICO header"
    out = []
    for i in range(count):
        w, h, _colors, _res, planes, bpp, size, offset = struct.unpack_from("<BBBBHHII", data, 6 + 16 * i)
        assert w == h, f"entry {i} is not square"
        assert (planes, bpp) == (1, 32), f"entry {i}: planes/bpp {planes}/{bpp}"
        assert offset + size <= len(data), f"entry {i} runs past the file end"
        out.append((w or 256, data[offset:offset + size]))
    return out


def test_ico_holds_exactly_the_nine_sizes() -> None:
    entries = _ico_entries(ICO.read_bytes())
    assert [s for s, _ in entries] == ICO_SIZES


def test_ico_frame_encodings() -> None:
    for size, blob in _ico_entries(ICO.read_bytes()):
        if size == 256:  # noqa: PLR2004 - the ICO PNG frame
            assert blob.startswith(PNG_MAGIC), "256 frame must be PNG-compressed"
            width, height = struct.unpack_from(">II", blob, 16)
            assert (width, height) == (256, 256)
        else:
            hdr, w, h, _planes, bpp = struct.unpack_from("<IiiHH", blob, 0)
            assert (hdr, w, h, bpp) == (40, size, 2 * size, 32), f"{size}px DIB header"
            mask = ((size + 31) // 32) * 4 * size
            assert len(blob) == 40 + size * size * 4 + mask, f"{size}px DIB length"


def test_favicons_are_identical_copies_of_the_small_variant() -> None:
    a, b = (p.read_bytes() for p in FAVICONS)
    assert a == b
    assert a == SMALL.read_bytes()


def _readme_palette() -> set[str]:
    text = README.read_text(encoding="ascii")
    section = text.split("## Palette", 1)[1]
    return {m.lower() for m in _HEX.findall(section)}


@pytest.mark.parametrize("svg", [MASTER, SMALL], ids=lambda p: p.name)
def test_svg_is_clean_ascii_vector(svg: Path) -> None:
    raw = svg.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    text = raw.decode("ascii").lower()
    for banned in ("<text", "<image", "<style", "<use", "<font", "href", "url(", "@import"):
        assert banned not in text, f"{svg.name} holds {banned!r}"
    assert text.startswith('<svg xmlns="http://www.w3.org/2000/svg" viewbox=')
    used = {m.lower() for m in _HEX.findall(text)}
    assert used, f"{svg.name} declares no colours"
    assert used <= _readme_palette(), f"{svg.name} colours outside the README palette: {used - _readme_palette()}"


def test_svgs_together_use_the_whole_palette() -> None:
    used = set()
    for svg in (MASTER, SMALL):
        used |= {m.lower() for m in _HEX.findall(svg.read_text(encoding="ascii"))}
    assert used == _readme_palette()


def test_viewboxes() -> None:
    assert 'viewBox="0 0 1024 1024"' in MASTER.read_text(encoding="ascii")
    assert 'viewBox="0 0 64 64"' in SMALL.read_text(encoding="ascii")


def test_electron_builder_win_icon_unchanged() -> None:
    text = BUILDER_YML.read_text(encoding="utf-8")
    assert re.search(r"^\s+icon:\s*assets/icon\.ico\s*$", text, re.MULTILINE)


def _build(out_root: Path) -> None:
    env = {k: v for k, v in os.environ.items() if k not in {"FLEET_SIDECAR_ROOT", "PYTEST_CURRENT_TEST"}}
    # The suite pins FLEET_SIDECAR_ROOT="" (and the kit ignores its built-in default while
    # PYTEST_CURRENT_TEST is set) so nothing under test reaches the sidecar; this child only
    # READS the tools venv's python from there and writes under out_root (tmp_path).
    proc = subprocess.run([sys.executable, str(BUILD), "--out-root", str(out_root)],  # noqa: S603 - fixed argv
                          env=env, capture_output=True, text=True, timeout=300, check=False)
    if proc.returncode == EXIT_NO_RASTERISER:
        pytest.skip("rasteriser unavailable (resvg-py + Pillow tools venv absent): " + proc.stderr.strip())
    assert proc.returncode == 0, proc.stderr


def _outputs(root: Path) -> dict[str, bytes]:
    rels = [Path("rc-shell/assets/icon.ico"), Path("site/favicon.svg"), Path("rc-gep/renderer/favicon.svg")]
    rels += [Path(f"assets/brand/png/amberstone-{n}.png") for n in PNG_SIZES]
    return {r.as_posix(): (root / r).read_bytes() for r in rels}


def test_build_is_deterministic_and_matches_the_tree(tmp_path: Path) -> None:
    _build(tmp_path / "a")
    _build(tmp_path / "b")
    first, second = _outputs(tmp_path / "a"), _outputs(tmp_path / "b")
    assert first == second
    committed = _outputs(ROOT)
    stale = sorted(k for k in first if first[k] != committed[k])
    assert not stale, f"committed outputs differ from a fresh build: {stale}"
