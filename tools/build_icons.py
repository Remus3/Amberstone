#!/usr/bin/env python
"""Deterministic rasteriser for the Amberstone app icon (s185).

Sources (RC-original vector art, see assets/brand/README.md):
- assets/brand/amberstone-icon.svg        master, 1024 viewBox, feeds 32 px and up
- assets/brand/amberstone-icon-small.svg  hand-tuned 64 viewBox, feeds 16, 20 and 24 px

Outputs (paths relative to the output root, the repo root by default):
- rc-shell/assets/icon.ico                 16, 20, 24, 32, 40, 48, 64, 128, 256; every
                                           frame below 256 is a 32-bit BGRA DIB, the 256
                                           frame is PNG-compressed (Vista+ ICO form)
- assets/brand/png/amberstone-<n>.png      n in 16, 32, 48, 64, 128, 256, 512, 1024
- site/favicon.svg, rc-gep/renderer/favicon.svg   byte copies of the small variant
  (both surfaces show it at 16-30 CSS px, the size the small variant is tuned for)

Rasteriser: resvg-py 0.5.0 (MIT, the resvg Rust renderer) plus Pillow 13.0.0, installed
ONLY in the tools venv `<sidecar>/RC/Tools/icon_venv` (ADR-019; `<sidecar>` is the parent
of `python ops/loop/scratch_root.py`'s output). Set up once with:
    python -m venv <sidecar>/RC/Tools/icon_venv
    <sidecar>/RC/Tools/icon_venv/Scripts/python -m pip install resvg-py==0.5.0 Pillow==13.0.0
Run from any interpreter: when resvg_py or PIL is missing, the script re-runs itself under
that venv's python, and exits 2 when the venv is absent too.

Determinism: no timestamps, no system fonts (the SVGs hold no text), PNGs re-encoded by
Pillow with fixed settings, ICO bytes assembled here with struct. Two runs give identical
bytes (tests/test_build_icons_s185.py). Every file is written atomically (tmp + replace).

Usage: python tools/build_icons.py [--out-root DIR]
"""
from __future__ import annotations

import argparse
import importlib
import importlib.util
import io
import os
import struct
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from types import ModuleType

REPO = Path(__file__).resolve().parent.parent
BRAND = Path("assets") / "brand"
MASTER_SVG = BRAND / "amberstone-icon.svg"
SMALL_SVG = BRAND / "amberstone-icon-small.svg"
ICO_PATH = Path("rc-shell") / "assets" / "icon.ico"
PNG_DIR = BRAND / "png"
FAVICONS = (Path("site") / "favicon.svg", Path("rc-gep") / "renderer" / "favicon.svg")

ICO_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
PNG_SIZES = (16, 32, 48, 64, 128, 256, 512, 1024)
SMALL_MAX = 24  # sizes at or below this come from the hand-tuned small variant
VENV_NAME = "icon_venv"
REEXEC_ENV = "RC_BUILD_ICONS_REEXEC"
EXIT_NO_RASTERISER = 2
ICO_PNG_SIZE = 256  # ICO keeps this frame PNG-compressed; 0 encodes it in an ICONDIRENTRY
RENDER_TIMEOUT_S = 600  # the re-exec renders every frame; a hung child must not hang the caller


def _load(name: str) -> ModuleType:
    """Import `name` at call time (the repo packages after the sys.path insert, or a tools-venv-only module)."""
    return importlib.import_module(name)


def source_for(size: int) -> Path:
    """Return the SVG (repo-relative) that feeds a raster of `size` px."""
    return SMALL_SVG if size <= SMALL_MAX else MASTER_SVG


def venv_python() -> Path:
    """Return `<sidecar>/RC/Tools/icon_venv/Scripts/python.exe` (may not exist)."""
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    scratch_root = _load("ops.loop.scratch_root").scratch_root  # lazy: only the re-exec path needs it
    return Path(scratch_root()).parent / "Tools" / VENV_NAME / "Scripts" / "python.exe"


def render_png(svg_text: str, size: int) -> bytes:
    """Rasterise `svg_text` at size x size and return deterministic PNG bytes."""
    resvg_py = _load("resvg_py")
    image_mod = _load("PIL.Image")
    raw = bytes(resvg_py.svg_to_bytes(svg_string=svg_text, width=size, height=size,
                                      skip_system_fonts=True))
    img = image_mod.open(io.BytesIO(raw)).convert("RGBA")
    if img.size != (size, size):
        msg = f"rasteriser returned {img.size} for {size}px"
        raise ValueError(msg)
    out = io.BytesIO()
    img.save(out, format="PNG", optimize=False, compress_level=9)
    return out.getvalue()


def png_to_dib(png: bytes) -> bytes:
    """Return the ICO DIB form of a PNG: BITMAPINFOHEADER, bottom-up BGRA, AND mask."""
    img = _load("PIL.Image").open(io.BytesIO(png)).convert("RGBA")
    w, h = img.size
    px = img.tobytes()
    rows = []
    for y in range(h - 1, -1, -1):
        row = bytearray()
        for x in range(w):
            r, g, b, a = px[(y * w + x) * 4:(y * w + x) * 4 + 4]
            row += bytes((b, g, r, a))
        rows.append(bytes(row))
    mask_stride = ((w + 31) // 32) * 4
    mask_rows = []
    for y in range(h - 1, -1, -1):
        bits = bytearray(mask_stride)
        for x in range(w):
            if px[(y * w + x) * 4 + 3] == 0:
                bits[x // 8] |= 0x80 >> (x % 8)
        mask_rows.append(bytes(bits))
    xor = b"".join(rows)
    mask = b"".join(mask_rows)
    header = struct.pack("<IiiHHIIiiII", 40, w, h * 2, 1, 32, 0, len(xor) + len(mask), 0, 0, 0, 0)
    return header + xor + mask


def build_ico(frames: dict[int, bytes]) -> bytes:
    """Assemble an ICO from {size: png bytes}; 256 stays PNG, the rest become DIBs."""
    sizes = sorted(frames)
    images = [frames[s] if s >= ICO_PNG_SIZE else png_to_dib(frames[s]) for s in sizes]
    out = bytearray(struct.pack("<HHH", 0, 1, len(sizes)))
    offset = 6 + 16 * len(sizes)
    for size, data in zip(sizes, images, strict=True):
        dim = 0 if size >= ICO_PNG_SIZE else size
        out += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    for data in images:
        out += data
    return bytes(out)


def atomic_write(path: Path, data: bytes) -> None:
    """Write `data` to `path` atomically through core.polled_json (RM-258 / RM-261)."""
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    _load("core.polled_json").atomic_write_bytes(path, data)


def build(out_root: Path) -> list[Path]:
    """Render every output under `out_root`; return the written paths."""
    svgs = {p: (REPO / p).read_text(encoding="ascii") for p in (MASTER_SVG, SMALL_SVG)}
    cache: dict[int, bytes] = {}

    def png(size: int) -> bytes:
        if size not in cache:
            cache[size] = render_png(svgs[source_for(size)], size)
        return cache[size]

    written = []
    ico = out_root / ICO_PATH
    atomic_write(ico, build_ico({s: png(s) for s in ICO_SIZES}))
    written.append(ico)
    for size in PNG_SIZES:
        dest = out_root / PNG_DIR / f"amberstone-{size}.png"
        atomic_write(dest, png(size))
        written.append(dest)
    small = (REPO / SMALL_SVG).read_bytes()
    for fav in FAVICONS:
        atomic_write(out_root / fav, small)
        written.append(out_root / fav)
    return written


def _have_rasteriser() -> bool:
    return all(importlib.util.find_spec(name) is not None for name in ("PIL", "resvg_py"))


def main(argv: list[str] | None = None) -> int:
    """CLI entry point; returns the process exit code."""
    args_in = sys.argv[1:] if argv is None else argv
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out-root", type=Path, default=REPO, help="output root (default: repo root)")
    args = ap.parse_args(args_in)
    if not _have_rasteriser():
        why = ""
        try:
            py = venv_python()
        except RuntimeError as exc:  # sidecar root unresolved (e.g. under the test suite's env pin)
            py, why = Path(), f" ({exc})"
        if os.environ.get(REEXEC_ENV) or not py.is_file():
            sys.stderr.write(f"build_icons: resvg_py + Pillow not importable and no {VENV_NAME} venv{why}\n")
            return EXIT_NO_RASTERISER
        env = dict(os.environ, **{REEXEC_ENV: "1"})
        return subprocess.run([str(py), str(Path(__file__).resolve()), *args_in],  # noqa: S603 - fixed argv
                              env=env, check=False, timeout=RENDER_TIMEOUT_S,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode
    for path in build(args.out_root.resolve()):
        sys.stdout.write(f"{path}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
