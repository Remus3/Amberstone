"""TFT HUD region profile: rectangles authored at native resolution, scaled per frame.

Spec: docs/TFT_PROGRAM.md section 3.2 stage 2. Regions are authored once at
2560x1440 native in tracked ``config/tft_regions/2560x1440.json`` (rectangles and
probe colours only - no art) and scaled to the frame size with the same semantics
as ``core.vision_tesseract._scale_bbox`` (``int(v * frame / base)`` per axis).

Resolution handling (the profile key is resolution + UI scale):

- An exact ``<W>x<H>.json`` whose ``ui_scale`` matches is used as is.
- Otherwise a profile of the SAME aspect ratio and UI scale is used scaled
  (``exact=False``): the TFT HUD scales uniformly with resolution, so the
  2560x1440 map also covers a 1920x1080 client and the 1280x720 relay frame.
  Callers lower confidence by ``conf_factor`` for a scaled profile.
- Any other aspect ratio has no profile: ``load_profile`` returns None and every
  field reads ``absent`` until a profile file for it exists.

Only files named ``<W>x<H>.json`` whose own ``base`` is that W x H are profiles.

Box format everywhere is ``[left, top, right, bottom]`` in base pixels, and every
box (fields, expanded group slots, panel probes) lies on the base canvas.

Validation contract (lane 8 s144 cycle 411, S144-T-1416..1425): a document that
``parse_profile`` accepts is one every frame can use - every number is finite,
every count an integer, every box on the canvas - and ``parse_profile`` raises
only ValueError. ``load_profile`` and ``load_client_profile`` never raise.
"""
from __future__ import annotations

import codecs
import json
import logging
import math
import numbers
import os
import re
import reprlib
from dataclasses import dataclass, field
from pathlib import Path

_log = logging.getLogger("rc.tft.cv.profile")

ROOT = Path(__file__).resolve().parent.parent.parent
CONFIG_DIR = ROOT / "config" / "tft_regions"
BASE_RESOLUTION = (2560, 1440)
ASPECT_TOLERANCE = 0.01
SCALED_CONF_FACTOR = 0.9
# Largest client / frame side accepted (16K). A larger value is junk input, and
# an unbounded one overflowed the float aspect ratio in ``fits``.
MAX_DIM = 16384
# Group slot count bound (odds 5, shop 5, scoreboard 7, traits 9 at authoring).
MAX_GROUP_SLOTS = 16

# The client's own settings file. It carries ResolutionSizeX / ResolutionSizeY
# as key lines and the UI scale as a field inside one struct value:
# ``GraphicsSettings=(...,UIScale=1.000000)`` under ``_UI_SCALE_SECTION``
# (measured 2026-12-14; a key-per-line search misses it).
CLIENT_INI_RELPATH = Path("TFT") / "Saved" / "Config" / "WindowsClient" / "GameUserSettings.ini"

_SIMPLE_FIELDS = ("stage", "timer", "level", "xp", "gold", "streak", "streak_icon", "own_hp")
_GROUP_FIELDS = ("odds", "shop", "scoreboard", "traits")
_PROFILE_NAME = re.compile(r"^([0-9]+)x([0-9]+)\.json$", re.ASCII)

_REPR = reprlib.Repr()
_REPR.maxlevel = 3
_REPR.maxlist = 6
_REPR.maxtuple = 6
_REPR.maxdict = 4
_REPR.maxstring = 40
_REPR.maxother = 40
_REPR_CAP = 80


def _short(v) -> str:
    """Bounded repr for error and log text: depth-, length- and size-capped.

    ``reprlib`` stops at ``maxlevel`` (a deep value cannot recurse). An int
    past the str digit limit is a placeholder on Python 3.14, but reprlib on
    3.12 calls ``repr()`` on it and raises ValueError ("Exceeds the limit ...
    for integer string conversion"; measured 3.12.13 local, 3.12.16 CI), which
    would replace the caller's message, so that case is rendered here (also
    when the huge int sits inside a list or dict).
    """
    try:
        text = _REPR.repr(v)
    except ValueError:
        if isinstance(v, int) and not isinstance(v, bool):
            text = f"<int of {v.bit_length()} bits>"
        else:
            text = f"<{type(v).__name__} holding an int too large to render>"
    return text if len(text) <= _REPR_CAP else text[: _REPR_CAP - 3] + "..."


def _num(v, what: str = "value") -> float:
    """A finite real number (bool and non-numbers rejected) as float; ValueError."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(f"{what} is not a number: {_short(v)}")
    try:
        out = float(v)
    except OverflowError:
        raise ValueError(f"{what} is out of range: {_short(v)}") from None
    if not math.isfinite(out):
        raise ValueError(f"{what} is not finite: {_short(v)}")
    return out


def _int(v, what: str) -> int:
    """An integer (an integral float such as 3.0 is accepted, bool is not); ValueError."""
    out = _num(v, what)
    if out != int(out):
        raise ValueError(f"{what} must be an integer: {_short(v)}")
    return int(out)


def _box(v) -> tuple[float, float, float, float]:
    if not isinstance(v, (list, tuple)) or len(v) != 4:
        raise ValueError(f"box must be [l, t, r, b]: {_short(v)}")
    lft, top, rgt, bot = (_num(x, "box coordinate") for x in v)
    if rgt <= lft or bot <= top:
        raise ValueError(f"empty box: {_short(v)}")
    return (lft, top, rgt, bot)


def _box_map(v, what: str) -> dict:
    if not isinstance(v, dict) or not v:
        raise ValueError(f"{what} must be a non-empty box map")
    return {k: _box(b) for k, b in v.items()}


def _shift(box, dx: float, dy: float):
    return (box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy)


def _frame_side(v, what: str) -> int:
    if isinstance(v, bool) or not isinstance(v, numbers.Integral):
        raise ValueError(f"{what} must be an int: {_short(v)}")
    if v <= 0:
        raise ValueError(f"{what} must be positive: {_short(v)}")
    return int(v)


@dataclass(frozen=True)
class Probe:
    """A small patch whose mean colour identifies a panel (or a cover over it)."""

    box: tuple[float, float, float, float]
    rgb: tuple[float, float, float]
    tol: float
    max_std: float | None = None


@dataclass(frozen=True)
class PanelSpec:
    probes: tuple[Probe, ...] = ()
    min_match: int = 0
    cover: tuple[Probe, ...] = ()
    cover_min: int = 0


@dataclass(frozen=True)
class Profile:
    key: str
    base_w: int
    base_h: int
    ui_scale: float
    exact: bool
    boxes: dict = field(default_factory=dict)
    groups: dict = field(default_factory=dict)
    panels: dict = field(default_factory=dict)
    field_panel: dict = field(default_factory=dict)
    source: str = ""

    @property
    def aspect(self) -> float:
        return self.base_w / self.base_h

    @property
    def conf_factor(self) -> float:
        return 1.0 if self.exact else SCALED_CONF_FACTOR

    def fits(self, frame_w: int, frame_h: int) -> bool:
        """True when a frame of this size can be read with this profile."""
        if frame_w <= 0 or frame_h <= 0:
            return False
        return abs(frame_w / frame_h - self.aspect) <= ASPECT_TOLERANCE * self.aspect

    def scale(self, box, frame_w: int, frame_h: int) -> tuple[int, int, int, int]:
        """Base-pixel box -> frame-pixel crop box (``_scale_bbox`` semantics, clamped).

        ``frame_w`` / ``frame_h`` must be positive ints (ValueError otherwise):
        a zero-size frame has no crop, and the old clamp fabricated (0, 0, 1, 1).
        """
        frame_w = _frame_side(frame_w, "frame width")
        frame_h = _frame_side(frame_h, "frame height")
        sx = frame_w / self.base_w
        sy = frame_h / self.base_h
        lft, top, rgt, bot = box
        out = [int(lft * sx), int(top * sy), int(rgt * sx), int(bot * sy)]
        out[0] = max(0, min(out[0], frame_w - 1))
        out[1] = max(0, min(out[1], frame_h - 1))
        out[2] = max(out[0] + 1, min(out[2], frame_w))
        out[3] = max(out[1] + 1, min(out[3], frame_h))
        return (out[0], out[1], out[2], out[3])

    def box(self, name: str, frame_size) -> tuple[int, int, int, int]:
        return self.scale(self.boxes[name], *frame_size)

    def group(self, name: str, frame_size) -> list[dict]:
        """Expanded repeated group (odds slots, shop cards, scoreboard rows, trait rows)."""
        fw, fh = frame_size
        return [{k: self.scale(b, fw, fh) for k, b in slot.items()}
                for slot in self.groups.get(name, ())]

    def panel_of(self, field_name: str) -> str | None:
        return self.field_panel.get(field_name)


def _expand_group(spec) -> list[dict]:
    """``{"slots": [{box map}, ...]}`` (explicit) or ``{"first", "step", "count"}``."""
    if not isinstance(spec, dict):
        raise ValueError(f"group must be an object: {_short(spec)}")
    slots = spec.get("slots")
    if slots is not None:
        if not isinstance(slots, list) or not 1 <= len(slots) <= MAX_GROUP_SLOTS:
            raise ValueError(f"group 'slots' must be a list of 1..{MAX_GROUP_SLOTS} box maps")
        return [_box_map(slot, "each group slot") for slot in slots]
    base = _box_map(spec.get("first"), "group 'first'")
    step = spec.get("step", [0, 0])
    if not isinstance(step, (list, tuple)) or len(step) != 2:
        raise ValueError("group 'step' must be [dx, dy]")
    dx, dy = _num(step[0], "group step"), _num(step[1], "group step")
    count = spec.get("count")
    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= MAX_GROUP_SLOTS:
        raise ValueError(f"group 'count' must be an int 1..{MAX_GROUP_SLOTS}")
    return [{k: _shift(b, dx * i, dy * i) for k, b in base.items()} for i in range(count)]


def _probe(v) -> Probe:
    if not isinstance(v, dict):
        raise ValueError(f"probe must be an object: {_short(v)}")
    rgb = v.get("rgb")
    if not isinstance(rgb, (list, tuple)) or len(rgb) != 3:
        raise ValueError(f"probe rgb must be [r, g, b]: {_short(v)}")
    tol = _num(v.get("tol", 20), "probe tol")
    if tol < 0:
        raise ValueError(f"probe tol must be >= 0: {_short(tol)}")
    max_std = v.get("max_std")
    if max_std is not None:
        max_std = _num(max_std, "probe max_std")
        if max_std < 0:
            raise ValueError(f"probe max_std must be >= 0: {_short(max_std)}")
    return Probe(
        box=_box(v.get("box")),
        rgb=tuple(_num(c, "probe rgb") for c in rgb),
        tol=tol,
        max_std=max_std,
    )


def _probe_list(v, what: str) -> tuple[Probe, ...]:
    if not isinstance(v, (list, tuple)):
        raise ValueError(f"panel {what!r} must be a list of probes: {_short(v)}")
    return tuple(_probe(p) for p in v)


def _panel(v) -> PanelSpec:
    if not isinstance(v, dict):
        raise ValueError(f"panel must be an object: {_short(v)}")
    probes = _probe_list(v.get("probes", ()), "probes")
    cover = _probe_list(v.get("cover", ()), "cover")
    min_match = _int(v.get("min_match", len(probes)), "panel min_match")
    cover_min = _int(v.get("cover_min", len(cover) and 1), "panel cover_min")
    if probes and not 1 <= min_match <= len(probes):
        raise ValueError("panel min_match out of range")
    if cover and not 1 <= cover_min <= len(cover):
        raise ValueError("panel cover_min out of range")
    return PanelSpec(probes=probes, min_match=min_match if probes else 0,
                     cover=cover, cover_min=cover_min if cover else 0)


def _on_canvas(box, bw: int, bh: int, what: str) -> None:
    lft, top, rgt, bot = box
    if lft < 0 or top < 0 or rgt > bw or bot > bh:
        raise ValueError(f"{what} lies off the {bw}x{bh} base canvas: {_short(box)}")


def parse_profile(data: dict, *, exact: bool = True, source: str = "") -> Profile:
    """Validate a profile document and build a ``Profile``; raises ValueError only.

    Nothing here recurses into the document; a deeply nested value reaches an
    error message only through the depth-capped ``_short``.
    """
    if not isinstance(data, dict):
        raise ValueError("profile document must be an object")
    base = data.get("base")
    if not isinstance(base, (list, tuple)) or len(base) != 2:
        raise ValueError("profile 'base' must be [W, H]")
    bw, bh = _int(base[0], "profile base"), _int(base[1], "profile base")
    if not (0 < bw <= MAX_DIM and 0 < bh <= MAX_DIM):
        raise ValueError(f"profile base must be 1..{MAX_DIM}: {_short(base)}")
    ui_scale = _num(data.get("ui_scale", 1.0), "profile ui_scale")
    if ui_scale <= 0:
        raise ValueError(f"profile ui_scale must be > 0: {_short(ui_scale)}")
    fields = data.get("fields")
    if not isinstance(fields, dict):
        raise ValueError("profile 'fields' must be an object")
    boxes: dict = {}
    groups: dict = {}
    field_panel: dict = {}
    for name, spec in fields.items():
        if not isinstance(spec, dict):
            raise ValueError(f"field {_short(name)} must be an object")
        if "box" in spec and "group" in spec:
            raise ValueError(f"field {_short(name)} has both 'box' and 'group'")
        if "box" in spec:
            boxes[name] = _box(spec["box"])
        elif "group" in spec:
            groups[name] = _expand_group(spec["group"])
        else:
            raise ValueError(f"field {_short(name)} needs 'box' or 'group'")
        panel = spec.get("panel")
        if panel is not None:
            if not isinstance(panel, str) or not panel:
                raise ValueError(f"field {_short(name)} panel must be a name: {_short(panel)}")
            field_panel[name] = panel
    missing = [f for f in _SIMPLE_FIELDS if f not in boxes]
    missing += [g for g in _GROUP_FIELDS if g not in groups]
    if missing:
        raise ValueError(f"profile is missing fields: {missing}")
    panels_raw = data.get("panels", {})
    if not isinstance(panels_raw, dict):
        raise ValueError("profile 'panels' must be an object")
    panels = {k: _panel(v) for k, v in panels_raw.items()}
    unknown = sorted({p for p in field_panel.values() if p not in panels})
    if unknown:
        raise ValueError(f"fields name undeclared panels: {unknown}")
    for name, b in boxes.items():
        _on_canvas(b, bw, bh, f"field {_short(name)}")
    for name, slots in groups.items():
        for i, slot in enumerate(slots):
            for k, b in slot.items():
                _on_canvas(b, bw, bh, f"group {_short(name)} slot {i} {_short(k)}")
    for name, spec in panels.items():
        for p in spec.probes + spec.cover:
            _on_canvas(p.box, bw, bh, f"panel {_short(name)} probe")
    key = data.get("profile")
    if key is None or key == "":
        key = f"{bw}x{bh}@ui{ui_scale:g}"
    elif not isinstance(key, str):
        raise ValueError(f"profile key must be a string: {_short(key)}")
    return Profile(key=key, base_w=bw, base_h=bh, ui_scale=ui_scale, exact=exact,
                   boxes=boxes, groups=groups, panels=panels,
                   field_panel=field_panel, source=source)


def _read_doc(path: Path) -> dict | None:
    # json.loads accepts NaN / Infinity tokens; _num rejects them at every
    # numeric field, so a non-finite number still never loads.
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        _log.warning("TFT region profile %s unreadable: %s", path.name,
                     str(exc)[:200] or type(exc).__name__)
        return None
    return data if isinstance(data, dict) else None


def _resolution(resolution) -> tuple[int, int] | None:
    """(W, H) as ints within 1..MAX_DIM, or None for any other input."""
    if not isinstance(resolution, (list, tuple)) or len(resolution) != 2:
        return None
    out = []
    for v in resolution:
        try:
            n = _int(v, "resolution")
        except ValueError:
            return None
        if not 0 < n <= MAX_DIM:
            return None
        out.append(n)
    return (out[0], out[1])


def _profile_dims(path: Path) -> tuple[int, int] | None:
    m = _PROFILE_NAME.match(path.name)
    return (int(m.group(1)), int(m.group(2))) if m else None


def load_profile(resolution=None, ui_scale: float = 1.0, *,
                 config_dir: Path | None = None) -> Profile | None:
    """The profile for a client running at ``resolution`` (default 2560x1440).

    Exact file first, then a same-aspect profile (scaled, ``exact=False``),
    else None (fields read absent). Never raises: a bad file logs and is
    skipped, and a junk ``resolution`` or ``ui_scale`` returns None.
    """
    d = Path(config_dir) if config_dir is not None else CONFIG_DIR
    res = _resolution(resolution if resolution is not None else BASE_RESOLUTION)
    if res is None:
        return None
    try:
        # A non-positive scale needs no check here: parse_profile rejects
        # ui_scale <= 0, so no loaded profile can match one.
        want_scale = _num(ui_scale, "ui_scale")
    except ValueError:
        return None
    w, h = res
    exact_path = d / f"{w}x{h}.json"
    candidates: list[tuple[Path, bool]] = []
    if exact_path.is_file():
        candidates.append((exact_path, True))
    try:
        others = sorted(p for p in d.glob("*.json")
                        if p.name != exact_path.name and _profile_dims(p) is not None)
    except OSError:
        others = []
    candidates.extend((p, False) for p in others)
    for path, exact in candidates:
        data = _read_doc(path)
        if data is None:
            continue
        try:
            prof = parse_profile(data, exact=exact, source=path.name)
        except ValueError as exc:
            _log.warning("TFT region profile %s invalid: %s", path.name, exc)
            continue
        if (prof.base_w, prof.base_h) != _profile_dims(path):
            _log.warning("TFT region profile %s invalid: base %dx%d disagrees with its name",
                         path.name, prof.base_w, prof.base_h)
            continue
        if abs(prof.ui_scale - want_scale) > 1e-6:
            continue
        if exact:
            return prof
        if prof.fits(w, h):
            return prof
    return None


_INI_KEY = re.compile(r"^\s*(ResolutionSizeX|ResolutionSizeY)\s*=\s*([0-9]+)\s*$", re.ASCII)


def resolution_from_ini(text: str) -> tuple[int, int] | None:
    """(W, H) from the client's GameUserSettings.ini text, or None.

    X and Y are paired from ONE section (the first that carries both keys; a
    repeated key within it, last wins), digits are ASCII only, and each side
    must be 1..MAX_DIM. Any other input reads None.
    """
    if not isinstance(text, str):
        return None
    sections: dict = {}
    section = None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            section = s
            continue
        m = _INI_KEY.match(line)
        if m:
            sections.setdefault(section, {})[m.group(1)] = m.group(2)
    for found in sections.values():
        if "ResolutionSizeX" in found and "ResolutionSizeY" in found:
            try:
                w, h = int(found["ResolutionSizeX"]), int(found["ResolutionSizeY"])
            except ValueError:  # beyond the int digit limit
                return None
            return (w, h) if 0 < w <= MAX_DIM and 0 < h <= MAX_DIM else None
    return None


_UI_SCALE_SECTION = "[/Script/TFTSettings.TFTUserSettings]"
_UI_SCALE_FIELD = re.compile(
    r"^\s*GraphicsSettings\s*=\s*\((?:.*,)?\s*UIScale\s*=\s*([0-9]+(?:\.[0-9]+)?)\s*[,)]",
    re.ASCII)
# Largest UI scale accepted; a larger value is junk input.
MAX_UI_SCALE = 4.0


# Read only from the ``GraphicsSettings=(...)`` struct of the TFT user settings
# section (a repeated struct: last wins). ASCII digits, above 0 and at most
# ``MAX_UI_SCALE``; any other input reads None.
def ui_scale_from_ini(text: str) -> float | None:
    """Return the client's UI scale from its GameUserSettings.ini text, or None."""
    if not isinstance(text, str):
        return None
    found = None
    section = None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            section = s
        elif section == _UI_SCALE_SECTION:
            found = _UI_SCALE_FIELD.match(line) or found
    scale = float(found.group(1)) if found else 0.0
    return scale if 0 < scale <= MAX_UI_SCALE else None


def _decode_ini(raw: bytes) -> str:
    """Ini bytes -> text, honouring a UTF-16 / UTF-8 byte-order mark."""
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return raw.decode("utf-16", errors="replace")
    if raw.startswith(codecs.BOM_UTF8):
        return raw.decode("utf-8-sig", errors="replace")
    return raw.decode("utf-8", errors="replace")


def client_ini_path() -> Path | None:
    base = os.environ.get("LOCALAPPDATA")
    return Path(base) / CLIENT_INI_RELPATH if base else None


def client_ini_signature() -> tuple[int, int] | None:
    """Return (mtime_ns, size) of the client's settings file, or None if unseen."""
    path = client_ini_path()
    try:
        st = path.stat() if path is not None else None
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size) if st is not None else None


def load_client_profile(ini_path: Path | None = None, *,
                        config_dir: Path | None = None) -> Profile | None:
    """Profile for the resolution and UI scale the local client is set to (passive read).

    An absent or unreadable ini, or one without a sane resolution, falls back
    to the 2560x1440 default; one without a sane UI scale falls back to 1.0. A
    UI scale no profile file is authored at has no profile (None).
    """
    path = ini_path if ini_path is not None else client_ini_path()
    text = ""
    if path is not None:
        try:
            text = _decode_ini(Path(path).read_bytes())
        except OSError:
            text = ""
    scale = ui_scale_from_ini(text)
    return load_profile(resolution_from_ini(text), 1.0 if scale is None else scale,
                        config_dir=config_dir)
