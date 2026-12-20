# arch: Anthropic vision/coach + Tesseract OCR handlers | section=vision | frozen=no
"""Inference handlers: Sonnet vision, Haiku coach, Tesseract OCR.

Split out of moon_vision_server.py during Phase 2.4. Combines the plan's
``sonnet_escalation.py`` (vision API calls) and ``tier_routes.py`` (OCR
endpoints) - both run inside HTTP request handlers and feed the same stats
ring + cost tracker, so keeping them adjacent avoids a needless boundary.

Owns:
- ``_VISION_PROMPT`` - TFT analysis system prompt (cached via ``cache_control:
  ephemeral`` on subsequent calls).
- ``_parse_json`` - best-effort fenced/raw/braces JSON extraction.
- ``_crop_to_primary`` - halves Sonnet input area on stitched dual-monitor
  frames (RC_VISION_NO_CROP=1 disables).
- ``_record_to_cost_tracker`` - best-effort hook into ``core.cost_tracker``.
- ``handle_vision`` / ``handle_coach`` - Anthropic Messages API.
- ``handle_ocr`` - Tesseract over base64 crops.
"""
from __future__ import annotations

import base64
import json
import os
import re
import time
from io import BytesIO

from ._config import COACH_MODEL, VISION_MODEL, _get_client, log
from ._stats import _record
from ._stats import note_ocr_stack_missing as _note_ocr_stack_missing

_VISION_PROMPT = """Analyze TFT screenshot. Return ONLY valid JSON:
{"traits_active":["N.O.V.A. 3"],"board_units":["Aatrox 2-star","Caitlyn"],
"bench_units":["Kindred","empty"],"shop_units":["Akali","Leona","unknown","Corki","empty"],
"items_equipped":{"Aatrox":["Warmog"]},"items_on_bench":[],"augments":["Crest"],
"gold":null,"hp":null,"level":null,"stage_round":null,
"is_augment_select":false,"augment_choices":[],"last_round_result":null,"round_damage":null}
RULES: Read TRAITS panel (left), SHOP names (bottom cards), BENCH, BOARD (your side only).
Never output trait names as unit names. Spectating -> board_units=["SPECTATING"]."""


# AUDIT 2026-08-30 (lane 8 cycle 20): the model id is caller-controlled on
# both /vision and /coach. A membership allowlist was REJECTED as the guard -
# `modes/shared_vision.py` legitimately sends SONNET_MODEL for escalation
# (`tft/` sent its own until S144-R-92), so pinning to VISION_MODEL/COACH_MODEL
# would break the escalation path this server exists to serve. Validate SHAPE instead:
# printable, bounded, no control characters, no path separators.
# FENCE for a future migration: this pattern rejects Bedrock-style
# (`anthropic.claude-...-v2:0`, colon) and OpenRouter-style
# (`anthropic/claude-3.5-sonnet`, slash) ids. That is deliberate, and no live
# caller is affected - every model literal in the repo today is a plain
# `claude-*` (`VISION_MODEL` / `COACH_MODEL` in `_config.py`, `HAIKU_MODEL` /
# `SONNET_MODEL` in `modes/shared_vision.py`, `TftCoachEngine.__init__` in
# `tft/tft_coach_engine.py`), all of which match. If RC ever routes
# through Bedrock or a proxy, widen this REGEX rather than deleting the gate.
# Matched with fullmatch: a trailing "$" also matches BEFORE a final newline,
# so "claude-x\n" passed the no-control-characters rule above.
_MODEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")

# RM-314: per-request bound on both Anthropic calls below. Without it each
# inherits the SDK default of 600s, and no client construction anywhere in the
# repo sets one (`_get_client` in `_config.py` passes api_key, base_url and
# max_retries), so the
# per-call kwarg is the ONLY bound that exists.
#
# `handle_vision` and `handle_coach` are DIFFERENT call shapes - image plus a
# cache_control system block at max_tokens=1400 versus text-only at
# max_tokens=600 - and that was checked rather than assumed. It is not the
# binding constraint. `core/moon_proxy.py` is the sole in-repo client of both
# routes (`MoonProxy.extract_vision` /vision, `MoonProxy.get_coaching`
# /coach) and it abandons the request at `core/moon_proxy.py`
# TIMEOUT_S = 8, so past ~10s either handler is
# producing a response nobody will read while occupying a ThreadingHTTPServer
# worker that also serves the 1 Hz LCU upload path. 10s is that 8s client
# budget plus margin - high enough that the server never abandons a request
# its caller would still have accepted, low enough that orphaned work is
# bounded. It is also the value the repo already uses for its shortest model
# call (`Coach._handle_anvil` in `coaches/arena_coach.py`).
#
# The kwarg bounds one ATTEMPT. `_get_client` builds the client with
# max_retries=0, so it bounds the whole call too: at the SDK default of 2 a
# hung call held its worker for three timeouts plus backoff, each a new
# request nobody was waiting for.
#
# Deliberately TIGHTER than the two reader-side sites (modes/shared_vision.py
# 20s, tft/tft_vision_reader.py 15s): those are direct SDK calls with no
# intermediary deadline in front of them, these two sit behind one.
_REQUEST_TIMEOUT_S = 10


def _body_object(body: bytes, route: str) -> tuple[dict | None, dict | None]:
    """Decode a request body that must be a JSON object.

    AUDIT 2026-08-30 (lane 8 cycle 20): all three handlers went straight to
    ``json.loads(body)`` then ``d.get(...)``. A top-level array or scalar -
    merely WRONG input, not hostile - raised AttributeError out of the
    handler, which ``do_POST`` turned into a bare HTTP 500 "internal error"
    with no stats record. Returns ``(obj, None)`` or ``(None, error_dict)``.

    RM-760c: 100k-deep nesting raises RecursionError, not ValueError, and
    escaped to the same bare 500; it is the same bad-input class.

    RM-771: the refusal logged nothing, so a malformed body left no parser
    detail anywhere. One WARNING per refusal names ``route`` and the parser's
    exception; the reply stays the fixed token. Not rate-limited: every route
    here is X-RC-Token gated on a loopback bind, and the package's two other
    bad-JSON refusals (``_http._json_object``, ``_relay``) already log one
    unthrottled WARNING each.
    """
    try:
        d = json.loads(body or b"{}")
    except (ValueError, RecursionError) as e:
        # ValueError covers JSONDecodeError, UnicodeDecodeError and the
        # 4300-digit int limit.
        log.warning("%s: bad JSON body: %s: %s", route, type(e).__name__, e)
        return None, {"error": "bad_json"}
    if not isinstance(d, dict):
        return None, {"error": "bad_body"}
    return d, None


def _resolve_model(d: dict, default: str) -> tuple[str | None, dict | None]:
    """Pick and shape-validate the model id. See ``_MODEL_RE``."""
    m = d.get("model")
    if m is None or m == "":
        m = default
    if not isinstance(m, str) or not _MODEL_RE.fullmatch(m):
        return None, {"error": "bad_model"}
    return m, None


def _first_text(resp) -> str | None:
    """First content block whose str ``.text`` is not blank, stripped, else None.

    AUDIT 2026-08-30 (lane 8 cycle 20): both handlers read
    ``resp.content[0].text``, which assumes a non-empty content list whose
    FIRST block is a text block. Measured: an empty list raises IndexError and
    a leading thinking block raises AttributeError - the thinking-block class
    CLAUDE.md names explicitly. Scan for the first text block instead.

    A blank block is no answer: it hid a real one behind it, and /coach
    served a whitespace-only reply as ok with an empty text.
    """
    for blk in (getattr(resp, "content", None) or []):
        t = getattr(blk, "text", None)
        if isinstance(t, str) and t.strip():
            return t.strip()
    return None


# Runs after the call is billed, so it must not raise: a None count used to
# raise TypeError, which dropped both the answer and its cost record.
def _usage_tokens(resp: object) -> int:
    """Input plus output tokens of a reply; an absent or junk count is 0."""
    u = getattr(resp, "usage", None)
    counts = (getattr(u, "input_tokens", 0), getattr(u, "output_tokens", 0))
    return sum(n for n in counts if isinstance(n, int))


# ValueError covers JSONDecodeError and the 4300-digit int limit, and deep
# nesting raises RecursionError. NaN / Infinity are not JSON: the field reads
# as null, the prompt's own spelling of "not visible".
def _loads_reply(text: str) -> object:
    """One JSON value from a model reply, or None when it is not JSON."""
    try:
        return json.loads(text, parse_constant=lambda _name: None)
    except (ValueError, RecursionError):
        return None


def _parse_json(raw: str) -> dict | None:
    # AUDIT 2026-08-30 (lane 8 cycle 20): the annotation has always said
    # `dict | None`, but a model answering `[1,2,3]` / `123` / `"x"` / `true`
    # returned that value straight through, and handle_vision then counted it
    # ok=True. Both live consumers isinstance-gate the result
    # (GameVisionReader._extract in modes/shared_vision.py, run_screen_read
    # in dashboard/_screen_read.py), so the
    # value was discarded downstream while the stats ring called it a
    # success. Enforce the documented contract here.
    # A non-dict parse falls THROUGH to the next candidate rather than
    # returning, so the brace fallback below still gets its turn. MEASURED
    # salvages: `[{"a":1}]` and `5 {"a":1}` both yield {"a": 1}. NOT salvaged,
    # and deliberately not claimed: a JSON *string* quoting an object, e.g.
    # the raw text `"{\"gold\": 5}"` - the fallback slices the braces out with
    # the backslashes still in them and json.loads rejects it. The first
    # version of this comment cited exactly that unreachable case; the
    # cycle-20 verifier refuted it by measurement.
    for t in [raw, raw.strip("`").strip()]:
        t2 = t[4:].strip() if t.startswith("json") else t
        v = _loads_reply(t2)
        if isinstance(v, dict):
            return v
    fb = raw.find("{")
    lb = raw.rfind("}")
    if fb != -1 and lb > fb:
        v = _loads_reply(raw[fb:lb + 1])
        if isinstance(v, dict):
            return v
    return None


# RM-247 (2026-10-03): dimension cap for the /vision frame path. Real
# captures are 1920x1080 and stitched dual-monitor 3840x1080 / 3840x1280; an
# 8K frame (7680x4320) is the ceiling anything legitimate could send. PIL's
# default 89 MP decompression-bomb threshold was the only bound before.
_VISION_MAX_W = 7680
_VISION_MAX_H = 4320


# Image formats the Messages API takes, by Pillow format name. Anything else
# Pillow can read (BMP, TIFF) is re-encoded as JPEG before it is sent.
_API_MEDIA_TYPES = {"JPEG": "image/jpeg", "PNG": "image/png",
                    "GIF": "image/gif", "WEBP": "image/webp"}


class FrameRefused(ValueError):
    """A frame that must be REFUSED, never forwarded at full size."""


def _crop_to_primary(img_b64: str) -> tuple[str, str]:
    """AUDIT 2026-04-29 (gap C): a multi-monitor screen agent could stitch
    both monitors into one frame (3840x1280 typical). League runs on monitor 0
    at 1920x1080; the right half of a stitched frame is the dashboard
    on a secondary display, which Sonnet wastes time analysing.

    Crop to the primary 1920x1080 region before /vision. Cuts Sonnet input
    by ~50% (image area) -> roughly halves latency and cost.

    Returns (cropped_b64, media_type). On any decode/encode failure, returns
    the original b64 + best-guess media type - the worst case is "we burned
    3.6 s instead of 1.8 s on this one call".

    Disable the crop via env: RC_VISION_NO_CROP=1. The dimension cap and the
    media type still apply: the switch used to return before both.
    """
    # AUDIT 2026-08-30 (lane 8 cycle 20): every `startswith` below assumed a
    # str. On a wrong-typed `image_b64` the b64decode inside the try raised,
    # and then the EXCEPT handler raised too - AttributeError on the same
    # non-string - so the recovery path was itself a crash. Guard once here.
    if not isinstance(img_b64, str):
        return img_b64, "image/png"
    try:
        from PIL import Image
        raw = base64.b64decode(img_b64)
        with Image.open(BytesIO(raw)) as img:
            w, h = img.size
            # RM-247: Image.open reads the HEADER only, so this refuses an
            # oversized or bomb-class frame before a single pixel is decoded.
            if not (0 < w <= _VISION_MAX_W and 0 < h <= _VISION_MAX_H):
                raise FrameRefused(
                    f"frame {w}x{h} outside 1..{_VISION_MAX_W}x{_VISION_MAX_H}")
            # Already small? Skip - this is a non-stitched frame from a
            # single-monitor capture (or a future cropped agent).
            whole = (os.environ.get("RC_VISION_NO_CROP") == "1"
                     or (w <= 1920 and h <= 1080))
            media_type = _API_MEDIA_TYPES.get(img.format or "")
            if whole and media_type is not None:
                return img_b64, media_type
            box = (0, 0, w, h) if whole else (0, 0, min(1920, w), min(1080, h))
            # JPEG has no alpha or palette: without the convert, save raised on
            # an RGBA or P frame and the recovery below sent it uncropped.
            cropped = img.crop(box).convert("RGB")
        buf = BytesIO()
        # JPEG quality 85 keeps text legible while being ~70% smaller than
        # PNG. Sonnet sees the same content either way.
        cropped.save(buf, format="JPEG", quality=85, optimize=True)
        out = base64.b64encode(buf.getvalue()).decode("ascii")
        log.debug("Vision crop: %dx%d -> %dx%d (%d -> %d KB)",
                  w, h, cropped.width, cropped.height,
                  len(raw) // 1024, len(buf.getvalue()) // 1024)
        return out, "image/jpeg"
    except FrameRefused:
        raise
    except Exception as exc:
        # RM-247: the recovery below FORWARDS the original frame, which is
        # exactly wrong for a decompression bomb or an allocation failure -
        # the most expensive frame would reach the API at full size. Those
        # are refused; any other crop glitch keeps the forward-original path.
        _bomb = getattr(Image, "DecompressionBombError", None) \
            if "Image" in locals() else None
        if isinstance(exc, MemoryError) or (_bomb and isinstance(exc, _bomb)):
            raise FrameRefused(f"{type(exc).__name__}") from exc
        log.warning("Vision crop failed (%s) - sending original frame", exc)
        mt = "image/jpeg" if img_b64.startswith("/9j/") else "image/png"
        return img_b64, mt


def _record_to_cost_tracker(resp, *, model: str, purpose: str) -> None:
    """AUDIT 2026-04-29 (in-game audit gap B): the vision server holds the
    only Anthropic client that runs Sonnet for vision calls. Without this
    hook, cost_tracker stays at $0.00 forever even as vision burns real
    dollars. Best-effort: a telemetry hiccup must never break the coach
    loop, so failures are swallowed."""
    try:
        from core.cost_tracker import get_tracker as _gt
        u = getattr(resp, "usage", None)
        _gt().record_call(
            model=model,
            input_tokens=getattr(u, "input_tokens", 0) or 0 if u else 0,
            output_tokens=getattr(u, "output_tokens", 0) or 0 if u else 0,
            cache_read=getattr(u, "cache_read_input_tokens", 0) or 0 if u else 0,
            cache_write=getattr(u, "cache_creation_input_tokens", 0) or 0 if u else 0,
            purpose=purpose,
        )
    except Exception as e:  # noqa: BLE001
        log.debug("cost_tracker record_call: %s", e)


def handle_vision(body: bytes) -> dict:
    # AUDIT 2026-08-30 (lane 8 cycle 20): validate the body shape, the image
    # field type and the model id BEFORE any work. Each rejection is recorded
    # ok=False so malformed traffic is visible in /stats - pre-fix these paths
    # raised before `t0` was ever set, so not one of them reached the ring.
    d, err = _body_object(body, "vision")
    if err is not None:
        _record("vision", 0, ok=False)
        return err
    img = d.get("image_b64", "")
    if not img or not isinstance(img, str):
        _record("vision", 0, ok=False)
        return {"error": "no image_b64"}
    model, err = _resolve_model(d, VISION_MODEL)
    if err is not None:
        _record("vision", 0, ok=False)
        return err
    # Spend-gate (belt-and-suspenders, separate process): refuse the Sonnet
    # vision call when the "vision" gate is disabled. Re-reads coach_settings
    # off disk each call, so a Settings toggle applies here too.
    try:
        from core.cost_tracker import get_tracker as _gt
        if _gt().gate_disabled("vision"):
            return {"error": "vision_disabled"}
    except Exception:  # noqa: BLE001
        pass
    # AUDIT 2026-04-29 (gap C): crop stitched dual-monitor frame to the
    # primary 1920x1080 region before sending. Halves Sonnet input area.
    try:
        img_send, media_type = _crop_to_primary(img)
    except FrameRefused as exc:
        # RM-247: REFUSED and counted, never forwarded to the API.
        log.warning("Vision frame refused: %s", exc)
        _record("vision", 0, ok=False)
        return {"error": "frame_refused"}
    t0 = time.monotonic()
    try:
        # AUDIT 2026-04-29 (gap E): _VISION_PROMPT is identical for every
        # vision call this session - promote to a cache_control:ephemeral
        # system block instead of repeating it in user content. Cuts the
        # text-portion input cost ~90% on subsequent calls.
        resp = _get_client().messages.create(
            model=model, max_tokens=1400,
            system=[{"type": "text", "text": _VISION_PROMPT,
                     "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64",
                                             "media_type": media_type,
                                             "data": img_send}}]}],
            timeout=_REQUEST_TIMEOUT_S)
        ms = int((time.monotonic() - t0) * 1000)
        # AUDIT 2026-08-30 (lane 8 cycle 20): was resp.content[0].text.
        raw = _first_text(resp) or ""
        result = _parse_json(raw) if raw else None
        tokens = _usage_tokens(resp)
        # AUDIT 2026-04-29 (gap B): feed cost_tracker.
        _record_to_cost_tracker(resp, model=model, purpose="vision_relay")
        if result is None:
            _record("vision", ms, ok=False)
            return {"error": "parse_failed", "raw": raw[:200]}
        _record("vision", ms, ok=True, tokens=tokens)
        log.info("Vision OK %dms tok=%d", ms, tokens)
        return {"ok": True, "result": result, "latency_ms": ms}
    except Exception:
        ms = int((time.monotonic() - t0) * 1000)
        _record("vision", ms, ok=False)
        raise


def handle_coach(body: bytes) -> dict:
    # AUDIT 2026-08-30 (lane 8 cycle 20): same three gates as handle_vision.
    d, err = _body_object(body, "coach")
    if err is not None:
        _record("coach", 0, ok=False)
        return err
    p = d.get("prompt", "")
    if not p or not isinstance(p, str):
        _record("coach", 0, ok=False)
        return {"error": "no prompt"}
    model, err = _resolve_model(d, COACH_MODEL)
    if err is not None:
        _record("coach", 0, ok=False)
        return err
    t0 = time.monotonic()
    try:
        resp = _get_client().messages.create(
            model=model, max_tokens=600,
            messages=[{"role": "user", "content": p}],
            timeout=_REQUEST_TIMEOUT_S)
        ms = int((time.monotonic() - t0) * 1000)
        tokens = _usage_tokens(resp)
        # AUDIT 2026-04-29 (gap B): feed cost_tracker. Before the empty-reply
        # return: a reply with no usable text was billed all the same.
        _record_to_cost_tracker(resp, model=model, purpose="coach_relay")
        # AUDIT 2026-08-30 (lane 8 cycle 20): was resp.content[0].text.
        text = _first_text(resp)
        if text is None:
            _record("coach", ms, ok=False)
            return {"error": "empty_response"}
        _record("coach", ms, ok=True, tokens=tokens)
        log.info("Coach OK %dms tok=%d", ms, tokens)
        return {"ok": True, "text": text, "latency_ms": ms}
    except Exception:
        ms = int((time.monotonic() - t0) * 1000)
        _record("coach", ms, ok=False)
        raise


_TESSERACT_DEFAULT = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
# P2-W1-app-A subprocess hardening (sibling of the cycle-7 core.vision_tesseract
# fix this slice missed): pytesseract default timeout=0 waits unbounded, so a
# hung tesseract.exe blocks this HTTP handler thread forever. Cap every call.
_OCR_TIMEOUT_S = 10.0
# AUDIT 2026-08-30 (lane 8 cycle 20): `_pre` upscales every crop 3-4x LINEAR,
# i.e. 9-16x in pixels, with no bound on the decoded input. MEASURED on the
# pre-fix file: a 5 KB 1000x1000 PNG became a 16 MB resident "L" buffer at
# scale=4 - a ~3000x wire-to-memory amplification, under a do_POST body cap of
# 10 MiB. A 9000x9000 crop sits just under PIL's 89 MP bomb threshold and
# reaches ~1.3 GB after the 4x upscale, on a ThreadingHTTPServer worker.
# Cap the decoded dimensions and the crop count.
_OCR_MAX_CROP_PX = 4096
_OCR_MAX_CROPS = 12


def handle_ocr(body: bytes) -> dict:
    # AUDIT 2026-08-30 (lane 8 cycle 20): `crops` was used with `in` and then
    # `[]`. Both succeed on a str/list for `in` and raise TypeError on the
    # index, so a wrong-typed field became an HTTP 500. Validate the shape
    # BEFORE importing the OCR stack, so bad input costs nothing.
    d, err = _body_object(body, "ocr")
    if err is not None:
        _record("ocr", 0, ok=False)
        return err
    crops = d.get("crops", {})
    if not isinstance(crops, dict):
        _record("ocr", 0, ok=False)
        return {"error": "bad_crops"}
    if not crops:
        return {"error": "no crops"}
    if len(crops) > _OCR_MAX_CROPS:
        _record("ocr", 0, ok=False)
        return {"error": "too_many_crops"}
    try:
        import pytesseract
        from PIL import Image, ImageEnhance
    except ImportError as exc:
        # Capability, not a per-call error (RM-272): no _record here.
        _note_ocr_stack_missing(exc)
        return {"error": "pytesseract/PIL missing"}
    # winget install does not add Tesseract to PATH on Windows; pin to default.
    from pathlib import Path
    if (
        (not pytesseract.pytesseract.tesseract_cmd
         or not Path(pytesseract.pytesseract.tesseract_cmd).is_file())
        and Path(_TESSERACT_DEFAULT).is_file()
    ):
        pytesseract.pytesseract.tesseract_cmd = _TESSERACT_DEFAULT
    results: dict = {}
    t0 = time.monotonic()

    def _pre(b64, scale=3):
        """Decode + upscale one crop. Raises ValueError on anything unusable.

        AUDIT 2026-08-30 (lane 8 cycle 20): the type check and the dimension
        cap are the guard against the amplification measured above. The size
        is read BEFORE `convert`/`resize`, so an oversized crop is refused
        without ever allocating the upscaled buffer.
        """
        if not isinstance(b64, str):
            raise ValueError("crop is not a string")
        img = Image.open(BytesIO(base64.b64decode(b64)))
        w, h = img.size
        if not (0 < w <= _OCR_MAX_CROP_PX and 0 < h <= _OCR_MAX_CROP_PX):
            raise ValueError(
                f"crop {w}x{h} outside 1..{_OCR_MAX_CROP_PX}")
        img = img.convert("L").resize((w * scale, h * scale), Image.LANCZOS)
        return ImageEnhance.Contrast(img).enhance(2.5)

    # AUDIT (2026-04-22): specific exception classes - pytesseract raises
    # pytesseract.TesseractError / EnvironmentError / OSError on tool
    # failures; PIL raises PIL.UnidentifiedImageError / OSError on crop
    # decode. Keep the silent-continue behaviour (OCR is best-effort) but
    # stop swallowing SystemExit/KeyboardInterrupt.
    # AUDIT 2026-08-30 (lane 8 cycle 20): TypeError (wrong-typed crop value),
    # MemoryError (the amplification above) and PIL's DecompressionBombError
    # (a direct Exception subclass, so NOT covered by any entry below) all
    # escaped this tuple and became an HTTP 500. A bad crop must degrade to a
    # skipped field, never to a 5xx.
    # DecompressionBombError is resolved defensively: `tests/test_p2w1_app_a.py`
    # substitutes a SimpleNamespace for the PIL Image module, which has no such
    # attribute, and a hard reference raises AttributeError at tuple-build time.
    # Under a stub there is no real PIL to raise it either, so nothing is lost;
    # against real PIL the class is always present and stays pinned by
    # OcrResourceTests::test_decompression_bomb_is_skipped_not_raised.
    _bomb = getattr(Image, "DecompressionBombError", None)
    _OCR_EXC = (RuntimeError, OSError, ValueError, AttributeError,
                TypeError, MemoryError)
    if isinstance(_bomb, type) and issubclass(_bomb, BaseException):
        _OCR_EXC = (*_OCR_EXC, _bomb)
    # Track attempt/failure so a call where EVERY crop threw is not recorded
    # as a clean read - see the _record call at the end of this function.
    attempts = 0
    fails = 0
    if "stage_round" in crops:
        attempts += 1
        try:
            t = re.sub(r"[^0-9\-]", "",
                       pytesseract.image_to_string(
                           _pre(crops["stage_round"], 4),
                           config="--oem 3 --psm 7 -c tessedit_char_whitelist=0123456789-",
                           timeout=_OCR_TIMEOUT_S).strip())
            m = re.match(r"^([1-7])-([1-7])$", t)
            if m:
                s, r2 = int(m.group(1)), int(m.group(2))
                if 1 <= s <= 7 and 1 <= r2 <= (4 if s == 1 else 7):
                    results["stage_round"] = f"{s}-{r2}"
        except _OCR_EXC as _oe:
            fails += 1
            log.debug("OCR crop skipped: %s", _oe)
    if "level" in crops:
        attempts += 1
        try:
            t = pytesseract.image_to_string(
                _pre(crops["level"]),
                config="--oem 3 --psm 7 -c tessedit_char_whitelist=Llv0123456789 ",
                timeout=_OCR_TIMEOUT_S).strip()
            m = re.search(r"\d+", t)
            if m and 1 <= int(m.group()) <= 10:
                results["level"] = int(m.group())
        except _OCR_EXC as _oe:
            fails += 1
            log.debug("OCR crop skipped: %s", _oe)
    if "gold" in crops:
        attempts += 1
        try:
            t = re.sub(r"[^0-9]", "",
                       pytesseract.image_to_string(
                           _pre(crops["gold"]),
                           config="--oem 3 --psm 7 -c tessedit_char_whitelist=0123456789",
                           timeout=_OCR_TIMEOUT_S).strip())
            if t and 0 <= int(t) <= 999:
                results["gold"] = int(t)
        except _OCR_EXC as _oe:
            fails += 1
            log.debug("OCR crop skipped: %s", _oe)
    ms = int((time.monotonic() - t0) * 1000)
    # AUDIT 2026-08-30 (lane 8 cycle 20): this was an unconditional ok=True,
    # so a call in which EVERY crop threw was indistinguishable in /stats from
    # a clean read. A call that simply found no legible text is still a
    # success (attempts>0, fails<attempts); only an all-failed call is not.
    _record("ocr", ms, ok=not (attempts > 0 and fails == attempts))
    log.info("OCR: %s %dms (%d/%d crops failed)", results, ms, fails, attempts)
    return {"ok": True, "result": results}
