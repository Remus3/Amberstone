# arch: DS champion-profile aggregate backend | section=dashboard | frozen=no
"""GET /api/ds-profile - a champion "profile" radar over eight DS scorers.

Thin, additive, read-only dashboard wire that aggregates eight EXISTING pure
per-champion DS scorers - mobility / sustain / scaling / waveclear /
threatrange / zonecontrol / objdamage / extendedduel - into one ordered
"profile" for the locked champ. NO engine math change, NO new dependency, NO
schema lift; every scorer fn is pure, never raises, and returns a dataclass
with a ``.to_dict()``. This route only reads their headline scalars and a
couple of guaranteed breakdown fields, then normalises each axis to a 0-100
percentile against the leaguewide per-axis max.

Mirrors the discipline of routes_ds_sweep.py exactly: the same
StubHandler-compatible ``_send`` contract, the 5-min response cache
(``_CACHE`` / ``_CACHE_TTL_S`` / ``_CACHE_LOCK``), the numeric-DDragon-key ->
slug resolver (``_load_id_to_slug`` / ``_resolve_champion``), the ImportError
-> 503 / compute-Exception -> 503 fail-soft, and the ``_reset_caches()`` test
hook.

Request shape:
  GET /api/ds-profile?champion=<slug-or-numeric>[&mode=SR]

  champion : canonical DDragon id ("Vayne") OR numeric LCU key (67).
             Numeric keys are resolved to the slug via the DDragon map.
  mode     : SR | ARAM | ARENA | BRAWL. Defaults SR, uppercased. Carried on
             the result for parity; the four scorers are target-independent so
             mode does not change the numbers today.

Response shape (ok):
  {
    "ok": true,
    "champion": "Vayne",
    "mode": "SR",
    "axes": [
      {"key":"mobility","label":"Mobility","score":<float r2>,"pct":<int>,
       "tier":"LOW|MED|HIGH","detail":<str>},
      {"key":"sustain", ...},
      {"key":"scaling", ...,"slope":<float r2>,"trajectory":"UP|EVEN|DOWN"},
      {"key":"waveclear", ...,"ranged_shove":<bool>},
      {"key":"threatrange", ...,"is_artillery":<bool>},
      {"key":"zonecontrol", ...,"controls_terrain":<bool>},
      {"key":"objdamage", ...,"pressures_structures":<bool>},
      {"key":"extendedduel", ...,"ramps":<bool>}
    ],
    "elapsed_ms": <int>,
    "cached": <bool>
  }

  axes is an ORDERED list (mobility, sustain, scaling, waveclear,
  threatrange, zonecontrol, objdamage, extendedduel). Each axis:
    score = headline scalar rounded to 2.
    pct   = round(min(score / axis_max, 1.0) * 100), where axis_max is the MAX
            headline across ALL registered champions (computed once, lazily,
            module-global). axis_max is floored at a tiny epsilon so a degenerate
            axis cannot div-by-zero; axis_max <= 0 yields pct = 0.
    tier  = pct >= 66 HIGH, pct >= 33 MED, else LOW.
    detail= a short, defensively-derived label from GUARANTEED fields only
            (fallback "-"): the dominant spell/source kind for mobility/sustain,
            a trajectory phrase for scaling, top_kind for waveclear, top_band
            for threatrange, top_kind for zonecontrol/objdamage/extendedduel.
  scaling additionally carries slope (round 2) + trajectory; waveclear carries
  ranged_shove. The four added axes each carry one extra bool flag:
  threatrange is_artillery, zonecontrol controls_terrain, objdamage
  pressures_structures, extendedduel ramps.

Failure modes (mirror routes_ds_sweep):
  - 400  champion param missing / blank.
  - 400  ``{"ok": false, "error": "invalid champion param"}`` when the
         champion is not 1..64 printable ASCII characters (a control
         character, a non-ASCII name or digit, an over-long value;
         S144-T-2497 / S144-T-2498). The value is never echoed, resolved,
         computed or cached. Only an ASCII digit string of at most 9 digits
         is read as an LCU key.
  - 400  mode outside the four above (or not ASCII, S144-T-2499), with a
         fixed text and the supported list (RM-1330); the scorers are not
         called and nothing is cached.
  - 200  ok=false reason=no_profile axes=[] when the resolved champion has ZERO
         entries across ALL eight scorers (every headline == 0 AND every result
         carries empty spells/sources). Unknown champion lands here.
  - 503  ImportError or any compute Exception (raw text logged; body carries
         a generic degraded-mode message, never the raw trace). This
         includes an ok profile asked for before the DDragon mirror has
         ever been read (no champion universe for the axis maxima,
         S144-Q-236), and any numeric champion asked for then (the key
         cannot be resolved, S144-T-3185); nothing is cached and the next
         request retries.
  - 500  fixed ``{"ok": false, "error": "ds-profile failed - see logs"}``
         when the payload holds a non-finite number (an infinite headline,
         a non-finite scaling slope) or a non-JSON value (every reply is
         dumped with ``allow_nan=False``, S144-R-37); such a payload is
         never cached.

5-min TTL in-process cache keyed (champion, mode), bounded at ``_CACHE_MAX``
entries (expired entries dropped on write), aged on the monotonic clock
(S144-T-3186). cached flag + elapsed_ms on
every 200. _reset_caches() clears the response cache (the leaguewide axis-max
cache is intentionally not cleared: it is recomputed only when the champion
universe from the DDragon mirror changes).
"""
from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from dashboard._dispatch import equals
from dashboard._errors import send_error

log = logging.getLogger("rc.web_dashboard")

# 5-min response TTL mirrors routes_ds_sweep / routes_cc_conditional_pressure.
_CACHE_TTL_S = 300.0
_CACHE: dict[tuple, tuple[float, dict]] = {}
_CACHE_LOCK = threading.Lock()
# RM-1329: the TTL was only checked on read and nothing bounded the size,
# and the key carries the caller's champion strings, so every distinct request
# stayed resident for the process lifetime.
_CACHE_MAX = 256

# RM-1330: the scorers only carry the mode on the result, so the route echoed
# any label with ok=true. Same set as routes_ds_sweep (RM-1327).
_SUPPORTED_MODES: tuple[str, ...] = ("SR", "ARAM", "ARENA", "BRAWL")

# S144-T-2497 / S144-T-2498: the champion query value is a trust boundary.
# A token is at most _CHAMPION_MAX_LEN printable ASCII characters (0x20-0x7E);
# anything else (a control character, a non-ASCII name, a 60000-char value)
# is a fixed 400, never echoed and never a cache key. Only an ASCII digit
# string is an LCU key: str.isdigit() is True for superscripts, fullwidth
# and Arabic-Indic digits, which raised out of int() (a 500) or resolved to a
# real champion. DDragon ids are ASCII letters and digits (173 of 173 in the
# mirror), so 64 is generous.
_CHAMPION_MAX_LEN = 64
_CHAMPION_TOKEN_RE = re.compile(rf"[\x20-\x7e]{{1,{_CHAMPION_MAX_LEN}}}")
_ASCII_DIGITS_RE = re.compile(r"[0-9]+")
# The longest digit string read as an LCU key (DDragon keys are 1-3 digits).
_MAX_KEY_DIGITS = 9
# S144-T-2500: the shape a DDragon mirror entry must have to enter the id
# map: a "key" of 1..9 ASCII digits (or a non-bool int in that range) and an
# "id" slug of ASCII letters and digits starting with a letter.
_SLUG_RE = re.compile(r"[A-Za-z][A-Za-z0-9]{0,31}")
_MAX_LCU_KEY = 999_999_999

# Floor for a per-axis maximum so the pct normalisation never divides by zero
# on a degenerate / all-empty axis.
_AXIS_MAX_EPSILON = 1e-9

# Tier cut-points on the 0-100 pct scale.
_TIER_HIGH = 66
_TIER_MED = 33

# Scaling slope -> trajectory band. A clearly positive slope "scales up", a
# clearly negative one "falls off"; the band in between is "even".
_SLOPE_UP = 0.15
_SLOPE_DOWN = -0.15

# Ordered axis specs: (key, label). The response axes list follows this order.
_AXIS_ORDER: tuple[tuple[str, str], ...] = (
    ("mobility", "Mobility"),
    ("sustain", "Sustain"),
    ("scaling", "Scaling"),
    ("waveclear", "Waveclear"),
    ("threatrange", "Range"),
    ("zonecontrol", "Zone"),
    ("objdamage", "Objective"),
    ("extendedduel", "Duel"),
)

# Lazy DDragon id->slug map + leaguewide per-axis max (S144-Q-236). The map is
# re-read when the mirror file changes, so a data_pipeline pull is picked up
# without a restart; the maxima are recomputed when the champion universe the
# map yields changes. Same id-map shape as routes_ds_sweep.
_DDRAGON_CHAMPIONS = (Path(__file__).resolve().parent.parent / "data" / "meta"
                      / "ddragon_champions.json")
_ID_TO_SLUG: dict[int, str] | None = None
# (st_mtime_ns, st_size) of the file the map was read from; None = missing.
_ID_TO_SLUG_SIG: tuple[int, int] | None = None
_ID_MAP_LOCK = threading.Lock()

_AXIS_MAX: dict[str, float] | None = None
# The sorted champion universe ``_AXIS_MAX`` was computed over.
_AXIS_MAX_SLUGS: tuple[str, ...] | None = None
_AXIS_MAX_LOCK = threading.Lock()


def _id_map_signature() -> tuple[int, int] | None:
    try:
        st = _DDRAGON_CHAMPIONS.stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def _mirror_key(raw: object) -> int | None:
    # A DDragon ``key`` as a positive int, else None (S144-T-2500). DDragon
    # writes the key as a string of ASCII digits ("67"); a non-bool int is
    # accepted too. A bool (True read as 1), a float (67.9 read as 67), a
    # signed or non-ASCII digit string and anything past 9 digits is None.
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw if 0 < raw <= _MAX_LCU_KEY else None
    if (isinstance(raw, str) and len(raw) <= _MAX_KEY_DIGITS
            and _ASCII_DIGITS_RE.fullmatch(raw)):
        key = int(raw)
        return key if key > 0 else None
    return None


def _load_id_to_slug() -> dict[int, str]:
    """DDragon ``key`` (int) -> ``id`` (slug, e.g. 'Vayne'). Mirrors
    routes_ds_sweep._load_id_to_slug; fail-soft to {} on any error.

    Re-read when the file's (mtime_ns, size) differs from the read the map
    came from (S144-Q-236), so a missing file is retried once it appears and
    a mirror refresh adds a new champion without a restart. A read that
    fails or yields no entries keeps an already-loaded non-empty map. An
    ``OSError`` (a writer holding the file) says nothing about the content,
    so it is retried on the next call even when the file does not change
    (S144-T-3183).
    """
    global _ID_TO_SLUG, _ID_TO_SLUG_SIG
    with _ID_MAP_LOCK:
        sig = _id_map_signature()
        if _ID_TO_SLUG is not None and sig == _ID_TO_SLUG_SIG:
            return _ID_TO_SLUG
        mapping: dict[int, str] = {}
        if sig is not None:
            try:
                raw = json.loads(_DDRAGON_CHAMPIONS.read_text(encoding="utf-8"))
                data = raw.get("data", raw)
                for entry in data.values():
                    if not isinstance(entry, dict):
                        continue
                    key = _mirror_key(entry.get("key"))
                    slug = entry.get("id")
                    # S144-T-2500: a bool / float key or a non-slug id is
                    # junk, never a champion (a dict's repr was a slug).
                    if key is None or not (isinstance(slug, str)
                                           and _SLUG_RE.fullmatch(slug)):
                        continue
                    mapping[key] = slug
            except Exception as exc:  # noqa: BLE001
                log.warning("ds-profile: id_to_slug load failed: %s", exc)
                if isinstance(exc, OSError):
                    sig = None
        _ID_TO_SLUG_SIG = sig
        if mapping or not _ID_TO_SLUG:
            _ID_TO_SLUG = mapping
        return _ID_TO_SLUG


def _all_slugs() -> list[str]:
    """Every registered champion slug (the DDragon ``id`` values), the same
    source routes_ds_sweep resolves numerics from. Used once to compute the
    leaguewide per-axis max."""
    return sorted(set(_load_id_to_slug().values()))


class _NoChampionMapError(RuntimeError):
    """The DDragon mirror was never readable, so no LCU key resolves."""


def _resolve_champion(raw: str) -> str:
    """Accept either a slug or a numeric LCU key; return the slug.

    A purely-numeric token is resolved via the DDragon id->slug map (so the
    frontend may pass cs.my_champion directly). A non-numeric token is taken as
    a slug verbatim. An unresolvable numeric falls through as the original
    string (the four scorers then fail-soft to an empty profile -> no_profile).

    Numeric means ASCII digits only (S144-T-2497): ``str.isdigit`` also
    accepts superscript, fullwidth and Arabic-Indic digits, which raised out
    of ``int()`` or resolved to a real champion. A digit run longer than any
    LCU key is never converted (``int`` refuses past 4300 digits).

    Raises:
        _NoChampionMapError: a numeric key while no map has ever loaded. An
            unread map is not an unknown champion (S144-T-3185).

    """
    s = (raw or "").strip()
    if not s:
        return ""
    if len(s) <= _MAX_KEY_DIGITS and _ASCII_DIGITS_RE.fullmatch(s):
        id_to_slug = _load_id_to_slug()
        if not id_to_slug:
            raise _NoChampionMapError(s)
        return id_to_slug.get(int(s)) or s
    return s


def _valid_champion_token(s: str) -> bool:
    # True for 1.._CHAMPION_MAX_LEN printable ASCII characters (S144-T-2498).
    return bool(_CHAMPION_TOKEN_RE.fullmatch(s))


def _compute_results(champion: str, mode: str):
    """Run the eight pure scorers once for one champion. Returns an 8-tuple of
    their result dataclasses in _AXIS_ORDER sequence (mobility, sustain,
    scaling, waveclear, threatrange, zonecontrol, objdamage, extendedduel)."""
    from agents.daemon_slayer.extendedduel import compute_extendedduel
    from agents.daemon_slayer.mobility import compute_mobility
    from agents.daemon_slayer.objdamage import compute_objdamage
    from agents.daemon_slayer.scaling import compute_scaling
    from agents.daemon_slayer.sustain import compute_sustain
    from agents.daemon_slayer.threatrange import compute_threatrange
    from agents.daemon_slayer.waveclear import compute_waveclear
    from agents.daemon_slayer.zonecontrol import compute_zonecontrol

    return (
        compute_mobility(champion, mode),
        compute_sustain(champion, mode),
        compute_scaling(champion, mode),
        compute_waveclear(champion, mode),
        compute_threatrange(champion, mode),
        compute_zonecontrol(champion, mode),
        compute_objdamage(champion, mode),
        compute_extendedduel(champion, mode),
    )


def _headlines(results) -> dict[str, float]:
    """Per-axis headline scalar from the eight result dataclasses."""
    mob, sus, scl, wav, thr, zon, obj, duel = results
    return {
        "mobility": float(mob.total_mobility_score),
        "sustain": float(sus.total_sustain_score),
        "scaling": float(scl.scaling_score),
        "waveclear": float(wav.waveclear_score),
        "threatrange": float(thr.threatrange_score),
        "zonecontrol": float(zon.zonecontrol_score),
        "objdamage": float(obj.objdamage_score),
        "extendedduel": float(duel.duel_score),
    }


def _axis_maxima() -> dict[str, float]:
    """Leaguewide MAX headline per axis across every registered champion.

    Computed lazily, then cached module-global until the champion universe
    (``_all_slugs()``, from the DDragon mirror) changes (S144-Q-236); the
    scorer registries are immutable engine data for a process lifetime. Each
    axis max is floored at a tiny epsilon so the pct normalisation can never
    divide by zero.

    An empty universe (mirror missing or unreadable, never loaded) raises
    RuntimeError - the route's 503 - instead of memoizing the floor, which
    answered pct 100 on every positive axis until a restart. Once the map has
    loaded, ``_load_id_to_slug`` keeps it through a failed re-read, so the
    universe does not go empty again.
    """
    global _AXIS_MAX, _AXIS_MAX_SLUGS
    slugs = tuple(_all_slugs())
    with _AXIS_MAX_LOCK:
        if _AXIS_MAX is not None and slugs == _AXIS_MAX_SLUGS:
            return _AXIS_MAX
        if not slugs:
            raise RuntimeError("ds-profile: no champion universe for the"
                               " axis maxima (DDragon mirror unreadable)")
        maxima = {key: _AXIS_MAX_EPSILON for key, _ in _AXIS_ORDER}
        for slug in slugs:
            heads = _headlines(_compute_results(slug, "SR"))
            for key, cur in maxima.items():
                head = heads[key]
                # S144-T-2501: one infinite headline for ANY champion was
                # the axis max, so every champion's pct on that axis read 0
                # until a restart. A non-finite headline is no maximum.
                if math.isfinite(head):
                    maxima[key] = max(cur, head)
        _AXIS_MAX = maxima
        _AXIS_MAX_SLUGS = slugs
        return maxima


def _pct(score: float, axis_max: float) -> int:
    """0-100 percentile of ``score`` against the leaguewide axis max."""
    # An int in 0..100 for any finite score (S144-T-2501): a negative score
    # used to give a negative pct, and a NaN max raised ValueError out of
    # round(). A non-finite or non-positive max is 0. A NaN or -inf SCORE
    # still raises ValueError / OverflowError, deliberately: that is an
    # engine fault, and ``_compute`` raising it is the route's fixed 503
    # (tests/test_routes_ds_profile_strict_json_s144q223.py pins it); a +inf
    # score reads 100 and its payload is the strict dump's fixed 500.
    if not (math.isfinite(axis_max) and axis_max > 0):
        return 0
    if math.isfinite(score) and score < 0:
        return 0
    return round(min(score / axis_max, 1.0) * 100)


def _tier(pct: int) -> str:
    if pct >= _TIER_HIGH:
        return "HIGH"
    if pct >= _TIER_MED:
        return "MED"
    return "LOW"


def _dominant_kind(spells) -> str:
    """Lowercased kind of the highest-``weighted_units`` spell/source entry;
    ``"-"`` when the breakdown list is empty. Defensive: only the guaranteed
    ``kind`` / ``weighted_units`` fields are read."""
    if not spells:
        return "-"
    try:
        top = max(spells, key=lambda s: s.weighted_units)
        return str(top.kind).lower() or "-"
    except (ValueError, AttributeError):
        return "-"


def _trajectory(slope: float) -> str:
    if slope > _SLOPE_UP:
        return "UP"
    if slope < _SLOPE_DOWN:
        return "DOWN"
    return "EVEN"


def _scaling_phrase(trajectory: str) -> str:
    if trajectory == "UP":
        return "scales up"
    if trajectory == "DOWN":
        return "falls off"
    return "even"


def _build_axes(results, maxima: dict[str, float]) -> list[dict]:
    """Assemble the ordered axes list from the four results + leaguewide maxima.

    Each axis carries the common (key,label,score,pct,tier,detail) block;
    scaling adds slope+trajectory, waveclear adds ranged_shove.
    """
    mob, sus, scl, wav, thr, zon, obj, duel = results
    heads = _headlines(results)
    labels = dict(_AXIS_ORDER)

    def base(key: str, detail: str) -> dict:
        score = heads[key]
        pct = _pct(score, maxima.get(key, _AXIS_MAX_EPSILON))
        return {
            "key": key,
            "label": labels[key],
            "score": round(score, 2),
            "pct": pct,
            "tier": _tier(pct),
            "detail": detail,
        }

    axes: list[dict] = []
    axes.append(base("mobility", _dominant_kind(mob.spells)))
    axes.append(base("sustain", _dominant_kind(sus.spells)))

    trajectory = _trajectory(float(scl.scaling_slope))
    scaling_axis = base("scaling", _scaling_phrase(trajectory))
    scaling_axis["slope"] = round(float(scl.scaling_slope), 2)
    scaling_axis["trajectory"] = trajectory
    axes.append(scaling_axis)

    top_kind = str(wav.top_kind) if wav.top_kind else "-"
    waveclear_axis = base("waveclear", top_kind)
    waveclear_axis["ranged_shove"] = bool(wav.ranged_shove)
    axes.append(waveclear_axis)

    threatrange_axis = base("threatrange", (thr.top_band or "-").lower())
    threatrange_axis["is_artillery"] = bool(thr.is_artillery)
    axes.append(threatrange_axis)

    zonecontrol_axis = base("zonecontrol", (zon.top_kind or "-").lower())
    zonecontrol_axis["controls_terrain"] = bool(zon.controls_terrain)
    axes.append(zonecontrol_axis)

    objdamage_axis = base("objdamage", (obj.top_kind or "-").lower())
    objdamage_axis["pressures_structures"] = bool(obj.pressures_structures)
    axes.append(objdamage_axis)

    extendedduel_axis = base("extendedduel", (duel.top_kind or "-").lower())
    extendedduel_axis["ramps"] = bool(duel.ramps)
    axes.append(extendedduel_axis)

    return axes


def _is_empty_profile(results) -> bool:
    """True when the champion has ZERO entries across ALL eight scorers - every
    headline is 0 AND every breakdown list is empty. This is the no_profile
    branch (an unknown champion lands here too)."""
    mob, sus, scl, wav, thr, zon, obj, duel = results
    heads = _headlines(results)
    if any(v != 0 for v in heads.values()):
        return False
    return (not mob.spells and not sus.spells
            and not scl.sources and not wav.sources
            and not thr.sources and not zon.sources
            and not obj.sources and not duel.sources)


def _compute(champion: str, mode: str) -> dict:
    """Build the response payload from scratch (no cache)."""
    results = _compute_results(champion, mode)
    if _is_empty_profile(results):
        return {
            "ok": False,
            "reason": "no_profile",
            "champion": champion,
            "mode": mode,
            "axes": [],
        }
    return {
        "ok": True,
        "champion": champion,
        "mode": mode,
        "axes": _build_axes(results, _axis_maxima()),
    }


def _cache_put(key: tuple, now: float, payload: dict) -> None:
    """Store ``payload`` under ``key``, then bound the cache (RM-1329,
    the routes_ds_sweep RM-1327 discipline): drop every expired entry,
    and past ``_CACHE_MAX`` drop the oldest."""
    with _CACHE_LOCK:
        _CACHE[key] = (now, dict(payload))
        for k in [k for k, (ts, _) in _CACHE.items()
                  if (now - ts) >= _CACHE_TTL_S]:
            _CACHE.pop(k, None)
        while len(_CACHE) > _CACHE_MAX:
            oldest = min(_CACHE, key=lambda k: _CACHE[k][0])
            _CACHE.pop(oldest, None)


def _cache_get(key: tuple, now: float) -> dict | None:
    """Return a copy of the live entry for ``key``, or None."""
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if hit is None or (now - hit[0]) >= _CACHE_TTL_S:
            return None
        return dict(hit[1])


def _parse_request(qs: dict) -> tuple[tuple[str, str] | None, dict | None]:
    """Return ``((champion token, mode), None)`` or ``(None, 400 body)``.

    A refusal is a fixed line, never the caller's value (RM-1330,
    S144-T-2497 / S144-T-2498); nothing is resolved, computed or cached.
    """
    champ_raw = (qs.get("champion") or [""])[0].strip()
    if not champ_raw:
        return None, {"ok": False, "error": "champion param required"}
    if not _valid_champion_token(champ_raw):
        return None, {"ok": False, "error": "invalid champion param"}

    mode_raw = (qs.get("mode") or ["SR"])[0].strip()
    # S144-T-2499: ASCII before folding - str.upper() maps the long s
    # U+017F to "S", so a non-ASCII "<long s>r" used to pass as SR.
    mode = (mode_raw.upper() or "SR") if mode_raw.isascii() else ""
    if mode not in _SUPPORTED_MODES:
        return None, {"ok": False, "error": "unsupported mode",
                      "supported": list(_SUPPORTED_MODES)}
    return (champ_raw, mode), None


def _reply(h: object, status: int, payload: dict) -> None:
    """Send ``payload`` as strict JSON; a client that has gone is not an error.

    An ``OSError`` from the socket ends the request: a second reply cannot
    reach the client either (S144-T-3187).
    """
    body = _dumps(payload)
    try:
        h._send(status, body, "application/json")
    except OSError as exc:
        log.debug("api/ds-profile: client gone: %s", type(exc).__name__)


def _lookup(champ_raw: str, mode: str,
            now: float) -> tuple[tuple[str, str], dict, bool]:
    """Return the cache key, the payload, and whether it was cached."""
    key = (_resolve_champion(champ_raw), mode)
    hit = _cache_get(key, now)
    if hit is not None:
        return key, hit, True
    return key, _compute(*key), False


def _answer(h: object, champ_raw: str, mode: str, t0: float) -> None:
    """Serve a validated request from the cache or the scorers."""
    now = time.monotonic()
    try:
        key, payload, cached = _lookup(champ_raw, mode, now)
    except Exception as exc:  # noqa: BLE001
        # Raw exception text stays in the log; the UI gets the same generic
        # degraded-mode message as the sibling routes.
        missing = isinstance(exc, ImportError)
        log.warning("api/ds-profile %s: %s: %s",
                    "import" if missing else "compute",
                    type(exc).__name__, exc)
        _reply(h, 503, {"ok": False,
                        "error": ("DS engine unavailable" if missing
                                  else "DS engine compute failed")})
        return

    if not cached:
        # S144-R-37: only a payload that serialises is cached. An infinite
        # headline (round(inf, 2) is inf) or a non-finite scaling slope
        # raises here, into the outer guard's fixed 500, and is never
        # replayed for the TTL.
        _dumps(payload)
        _cache_put(key, now, payload)
    payload["cached"] = cached
    payload["elapsed_ms"] = int((time.monotonic() - t0) * 1000)
    # Sent with no lock held: one slow client must not block the others
    # (S144-T-3164).
    _reply(h, 200, payload)


def _serve_ds_profile(h) -> None:
    """GET /api/ds-profile handler."""
    t0 = time.monotonic()
    try:
        qs = parse_qs(urlparse(h.path).query or "", keep_blank_values=True)
        params, refusal = _parse_request(qs)
        if params is None:
            _reply(h, 400, refusal)
        else:
            _answer(h, *params, t0)
    except Exception as exc:  # noqa: BLE001
        # RM-835: a fixed line, never str(exc); send_error logs the cause
        # once, scrubbed, with its type name.
        try:
            send_error(h, exc, public_msg="ds-profile failed - see logs",
                       fields={"ok": False})
        except Exception:  # noqa: BLE001
            pass


def _dumps(body: dict) -> bytes:
    """Encode a reply strictly (S144-R-37): ``allow_nan=False``, so a
    non-finite number raises ValueError instead of emitting a bare
    ``NaN`` / ``Infinity`` token that the browser's JSON.parse rejects.
    Every caller dumps before ``h._send`` writes a status line, so the
    raise lands in the route's outer guard and becomes its fixed 500."""
    return json.dumps(body, allow_nan=False).encode("utf-8")


def _reset_caches() -> None:
    """Test-only: clear the response cache."""
    with _CACHE_LOCK:
        _CACHE.clear()


GET_ROUTES = [
    (equals("/api/ds-profile"), _serve_ds_profile),
]

POST_ROUTES: list = []
