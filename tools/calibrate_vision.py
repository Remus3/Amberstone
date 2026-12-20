"""
calibrate_vision.py - Pull latest frame, overlay current OCR regions, run OCR.

The boxes are the ones the live OCR crops (core.vision_tesseract): the active
HUD profile when there is one, else data/vision_regions.json, scaled from the
size they were calibrated at to the size of the frame.

A box that cannot be cropped (inverted, empty, off the frame, not four
numbers) or whose name is not a plain file name is listed as skipped; the
rest are still drawn. Exit code 1: no usable frame, a skipped box, or a
failed OCR read.

The OCR result comes from the running dashboard, which caches its regions and
leaves out the fields a fresh Live Client feed already gives: after a hand
edit of the region file it reads the old boxes until RC is restarted.

Outputs (gitignored; crops of regions that are gone are removed):
  data/debug_frame.jpg            - raw frame
  data/debug_frame_annotated.jpg  - frame + bbox overlay + field labels
  data/debug_crops/<field>.png    - per-field cropped region

Usage:
  python tools/calibrate_vision.py
"""
import base64
import http.client
import io
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw, ImageFont

# Lane 8 cycle 14: this was an UNCONDITIONAL copy of the constant retired by
# the 2026-04-28 audit, so every request this tool made returned 401 - the
# CLAUDE.md OCR-coverage workflow ("calibrate data/vision_regions.json to
# expand OCR coverage") ran through a tool that could not authenticate.
from core import vision_tesseract
from core.loopback_http import open_local
from core.relay_age import is_stale
from core.vision_token import get_vision_token as _get_vision_token

# Older than this, the overlay shows a past screen (the server keeps the last
# frame when League is not in front).
STALE_FRAME_S = 10.0

# A region name becomes a file name in debug_crops.
_PLAIN_NAME = re.compile(r"[A-Za-z0-9_-]+")


# Raises RuntimeError (no token), OSError (no server, no frame, not an image),
# HTTPException (reply cut short), ValueError (not JSON, not base64) or TypeError (not the frame envelope).
def fetch_frame() -> tuple[bytes, Image.Image]:
    req = urllib.request.Request(
        "http://127.0.0.1:8889/latest-frame",
        headers={"X-RC-Token": _get_vision_token()}
    )
    with open_local(req, timeout=5) as resp:
        data = json.loads(resp.read())
    b64 = data.get("b64") if isinstance(data, dict) else None
    if not isinstance(b64, str):
        msg = "the vision server sent no image"
        raise TypeError(msg)
    raw = base64.b64decode(b64)
    img = Image.open(io.BytesIO(raw)).convert("RGB")
    ts = data.get("ts")
    age = f"{time.time() - ts:.1f}s" if isinstance(ts, (int, float)) else "unknown"
    stale = " STALE: not the current screen" if is_stale(ts, STALE_FRAME_S) else ""
    print(f"frame age={age} {img.width}x{img.height}{stale}")
    return raw, img


def _live_boxes(img: Image.Image) -> tuple[dict, list]:
    """Split the live region table into boxes of ``img`` and refused names."""
    boxes, skipped = {}, []
    for name, bbox in vision_tesseract._regions().items():
        try:
            left, top, right, bottom = vision_tesseract._scale_bbox(bbox, *img.size)
            fits = 0 <= left < right <= img.width and 0 <= top < bottom <= img.height
        except (TypeError, ValueError):
            fits = False
        if fits and _PLAIN_NAME.fullmatch(name):
            boxes[name] = (left, top, right, bottom)
        else:
            skipped.append(f"{name!r} {bbox}")
    return boxes, skipped


def main() -> int:
    try:
        raw, img = fetch_frame()
    except (RuntimeError, OSError, http.client.HTTPException, ValueError, TypeError) as exc:
        print(f"no usable frame from the vision server on :8889: {exc}")
        return 1
    (ROOT / "data" / "debug_frame.jpg").write_bytes(raw)
    regions, skipped = _live_boxes(img)
    if skipped:
        print(f"skipped, not a box inside the frame: {', '.join(skipped)}")

    # Annotated overlay
    ann = img.copy()
    d = ImageDraw.Draw(ann)
    try:
        font = ImageFont.truetype("arial.ttf", 14)
    except Exception:  # noqa: BLE001
        font = ImageFont.load_default()
    palette = ["#ff2244", "#44ff88", "#4a9eff", "#ffa84a",
               "#c77dff", "#ffdd00", "#3ddba8"]
    crops_dir = ROOT / "data" / "debug_crops"
    crops_dir.mkdir(exist_ok=True)
    for i, (name, bbox) in enumerate(regions.items()):
        color = palette[i % len(palette)]
        d.rectangle(bbox, outline=color, width=2)
        # Label above the box (or below if at top)
        ly = bbox[1] - 16 if bbox[1] >= 18 else bbox[3] + 2
        d.text((bbox[0], ly), name, fill=color, font=font)
        crop = img.crop(bbox)
        crop.save(crops_dir / f"{name}.png")
    for old in crops_dir.glob("*.png"):
        if old.stem not in regions:
            old.unlink()

    out = ROOT / "data" / "debug_frame_annotated.jpg"
    ann.save(out, format="JPEG", quality=85)
    print(f"annotated -> {out}\ncrops -> {crops_dir}: {', '.join(regions)}")

    # Run OCR via the dashboard endpoint (uses the same code path as live)
    try:
        from core.tls_policy import client_context_noverify
        _ctx = client_context_noverify()   # RM-752: the shared TLS floor
        with open_local("https://127.0.0.1:8888/api/ocr", timeout=10, context=_ctx) as r:
            print("OCR result:", r.read().decode())
    except Exception as e:  # noqa: BLE001
        print("OCR failed:", e)
        return 1

    return 1 if skipped else 0


if __name__ == "__main__":
    sys.exit(main())
