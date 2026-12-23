"""coaches/experimental_builder.py - auto-adapting experimental ARAM builds.

Generates and persistently iterates on off-meta "funky" builds for each
champion in ARAM Mayhem (and ARAM). The user opts in via the variant
dropdown - picking "U+2697 Experimental" applies whatever this module's
current iteration says. After the game ends, the user's grade feeds
back here and the module either keeps the build (good result) or
generates the next iteration (poor result), exploring different
keystones / item combinations toward a clear win pattern.

State lives on disk at `data/experimental_builds.json` so iterations
persist across RC restarts. Schema:

    {
      "<Champion>": {
        "current": {
          "iteration": int,         # 1, 2, 3, ...
          "label": str,
          "rationale": str,
          "runes": {keystone, primary, secondary},
          "summoners": [int, int],
          "items": [str, ...],
          "created_at": float,
          "validated": bool         # true if a prior result was S/A
        },
        "history": [
          {
            ...same shape as current...,
            "result": {grade, kda_str, kp_pct, gold_per_min, notes[]},
            "verdict": "validated|tweak_items|regen|scrap",
            "ended_at": float
          }
        ]
      }
    }

Public API:
    get_current(champion)              -> dict | None
    generate(champion, api_key)        -> dict (current build)
    adapt(champion, api_key)           -> dict (new current build)
    record_result(champion, grade, gs) -> dict (verdict + optional next iter)
    mark_active(champion, mode)        -> writes data/experimental_active.json
    consume_active()                   -> reads + deletes the marker
    clear(champion)                    -> wipe one champ's experimental data

None of them raises on a junk store, a junk argument or a failed write: the
store is hand-editable JSON and the caller is the post-game rating save.
A blank or non-string champion or API key is treated as missing, so it never
spends a Haiku call or writes a key. A failed store write is logged and
reported (None / False / verdict "save_failed"), never raised.
(s144 true-audit, S144-T-1313..1318.)

The Haiku prompt is 7-bit ASCII, and every stored history field and the
champion reach it through core.prompt_sanitize with a length cap, so a
hand edit or a model-written label cannot forge a prompt line or carry an
override phrase in (second pass, S144-T-2623..2626).
"""
from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
from pathlib import Path
from typing import Any

from core.polled_json import atomic_write_json, atomic_write_text
from core.prompt_sanitize import clean, clean_iter

logger = logging.getLogger("rc.coaches.experimental")

# Prompt caps (S144-T-2624): a stored label / item / champion, a short
# stored token (iteration, grade, kda, kp, verdict, rune name) and one whole
# history line. 60 matches the label cap _parse_haiku already applies.
_FIELD_CAP = 60
_SHORT_FIELD_CAP = 24
_LINE_CAP = 400
# The longest item display name is well under this; a longer Items token is
# a sentence the model wrote, not an item (S144-T-2626).
_ITEM_NAME_CAP = 60

# Serialises every load-modify-save of the builds store inside this process.
# Never held across the Haiku call: _create_iteration reloads after it.
_STORE_LOCK = threading.RLock()

_ROOT = Path(__file__).resolve().parent.parent
_BUILDS_PATH = _ROOT / "data" / "experimental_builds.json"
_ACTIVE_PATH = _ROOT / "data" / "experimental_active.json"

_MODEL = "claude-haiku-4-5-20251001"
_MAX_TOKENS = 480

_LEGACY_PHASE_RUSH = "Phase Rush"
_PHASE_RUSH_NOW = "Stormraider's Surge"
_KEYSTONES = (
    "Press the Attack", "Lethal Tempo", "Fleet Footwork", "Conqueror",
    "Electrocute", "Dark Harvest", "Hail of Blades",
    "Summon Aery", "Arcane Comet", "Stormraider's Surge",
    "Grasp of the Undying", "Aftershock", "Guardian",
    "Glacial Augment", "Unsealed Spellbook", "First Strike",
    "Deathfire Touch",
)
_TREES = ("Precision", "Domination", "Sorcery", "Inspiration", "Resolve")
# A keystone lives in exactly one tree, and that tree IS the page's primary
# tree. The model's "Primary:" line is advisory; a Conqueror page on a Sorcery
# primary cannot be built in the client.
_KEYSTONE_TREE = {
    "Press the Attack": "Precision", "Lethal Tempo": "Precision",
    "Fleet Footwork": "Precision", "Conqueror": "Precision",
    "Electrocute": "Domination", "Dark Harvest": "Domination",
    "Hail of Blades": "Domination",
    "Summon Aery": "Sorcery", "Arcane Comet": "Sorcery",
    "Stormraider's Surge": "Sorcery",
    "Grasp of the Undying": "Resolve", "Aftershock": "Resolve", "Guardian": "Resolve",
    "Glacial Augment": "Inspiration", "Unsealed Spellbook": "Inspiration",
    "First Strike": "Inspiration",
    "Deathfire Touch": "Sorcery",
}
_SUMMONERS = {
    "flash": 4, "snowball": 32, "mark": 32, "heal": 7, "ignite": 14,
    "exhaust": 3, "cleanse": 1, "ghost": 6, "barrier": 21, "teleport": 12,
    "smite": 11, "clarity": 13,
}

_SYSTEM_PROMPT = """You design EXPERIMENTAL ARAM Mayhem builds - off-meta
but coherent. Goal: leverage the champion's underused stats / ability
quirks / item synergies in a way that explores territory the standard
build doesn't. Break the meta idea but stay grounded - the build must
be playable, not parody.

ARAM Mayhem context: faster respawns, ult haste buff, Mark/Snowball
required as one summoner, no recall. Favor snowballing/early-power
items; slightly less defensive than standard ARAM.

If prior attempts are listed with their results:
- A grade-S or grade-A result MEANS that direction worked - propose
  refinements (swap one item, try a different secondary tree).
- A grade-B result MEANS keep most of it, change 1-2 items.
- A grade-C/D MEANS the premise was off - try a substantially different
  approach (different damage profile or playstyle).
- A grade-F MEANS the build was broken - pick a completely different
  premise from the failed one.
- Do NOT repeat a build that already failed at C-or-worse.

Output EXACTLY 7 labelled lines, no markdown, no extras:
Label: <short build name, e.g. "On-Hit Tank Hybrid">
Rationale: <one short sentence on the premise>
Keystone: <one of: """ + ", ".join(_KEYSTONES) + """>
Primary: <one tree from Precision|Domination|Sorcery|Inspiration|Resolve>
Secondary: <one tree, different from Primary>
Summoners: <D, F - two names from: Flash, Snowball, Heal, Ignite, Exhaust, Cleanse, Ghost, Barrier, Teleport>
Items: <6 item display names, comma-separated, in build order>"""


def _clean_str(value: Any) -> str:
    """A non-blank str, stripped; anything else (None, bytes, int) is ""."""
    return value.strip() if isinstance(value, str) else ""


def _as_iteration(value: Any) -> int:
    """A stored iteration number, or 0 when it is not a positive int.
    A bool is not a count, and a float / str / NaN came from a hand edit."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return 0
    return value


def _finite_or_zero(value: Any) -> float | int:
    """A finite int / float as given, else 0 (bool, str, None, NaN, inf)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    if isinstance(value, float) and not math.isfinite(value):
        return 0
    return value


def _load() -> dict:
    """The builds store as a dict; a missing, unreadable, non-JSON or
    non-object file reads as {}. Only I/O, decode and nesting-depth errors
    are swallowed."""
    try:
        if not _BUILDS_PATH.exists():
            return {}
        data = json.loads(_BUILDS_PATH.read_text(encoding="utf-8"))
    # ValueError covers JSON + UTF-8 decode; RecursionError is what json
    # raises on a document nested a few thousand levels deep.
    except (OSError, ValueError, RecursionError) as exc:
        logger.warning("experimental load failed: %s", exc)
        return {}
    if not isinstance(data, dict):
        logger.warning("experimental store is a %s, not an object - ignored",
                       type(data).__name__)
        return {}
    return data


def _save(data: dict) -> bool:
    """Atomic write - overlays may poll mid-write. False (logged) when the
    write fails: a reader holding the file, a full disk, an unencodable value,
    or a value nested deep enough to overflow the encoder (RecursionError)."""
    try:
        atomic_write_json(_BUILDS_PATH, data)
    except (OSError, TypeError, ValueError, RecursionError) as exc:
        logger.warning("experimental save failed: %s", exc)
        return False
    return True


def _entry(data: dict, champion: str) -> dict | None:
    """The champion's entry when it is a dict, else None (also for a
    non-string champion, which may not even be hashable)."""
    if not isinstance(champion, str):
        return None
    entry = data.get(champion)
    return entry if isinstance(entry, dict) else None


def _current_of(entry: dict | None) -> dict | None:
    cur = entry.get("current") if entry else None
    return cur if isinstance(cur, dict) and cur else None


def _history_of(entry: dict | None) -> list[dict]:
    hist = entry.get("history") if entry else None
    if not isinstance(hist, list):
        return []
    return [h for h in hist if isinstance(h, dict)]


def get_current(champion: str) -> dict | None:
    return _current_of(_entry(_load(), champion))


def get_history(champion: str) -> list[dict]:
    return _history_of(_entry(_load(), champion))


def _parse_haiku(raw: str) -> dict:
    """Parse the 7-line output into a structured build dict.

    The result is always buildable when a keystone parsed: the primary tree
    is the keystone's own tree, the secondary differs from it, the two
    summoners differ, and no item repeats."""
    fields = {"label": "", "rationale": "", "keystone": "",
              "primary": "", "secondary": "", "summoners": "", "items": ""}
    for line in (raw if isinstance(raw, str) else "").splitlines():
        s = line.strip()
        if not s or ":" not in s:
            continue
        label, _, val = s.partition(":")
        key = label.strip().lower()
        if key in fields:
            fields[key] = val.strip()
    # Keystone validation
    ks_raw = fields["keystone"].lower()
    # RM-2065: 8230 was renamed Phase Rush -> Stormraider's Surge in DDragon.
    if ks_raw == _LEGACY_PHASE_RUSH.lower():
        ks_raw = _PHASE_RUSH_NOW.lower()
    keystone = next((k for k in _KEYSTONES if k.lower() == ks_raw), "")
    primary = next((t for t in _TREES if t.lower() == fields["primary"].lower()), "")
    if keystone:
        primary = _KEYSTONE_TREE[keystone]
    secondary = next((t for t in _TREES if t.lower() == fields["secondary"].lower()), "")
    if primary and secondary in ("", primary):
        secondary = next(t for t in _TREES if t != primary)
    # Summoners: two DIFFERENT spells ("Mark" and "Snowball" are one spell).
    summ_ids: list[int] = []
    for tok in re.split(r"[,/+]", fields["summoners"]):
        nm = tok.strip().lower()
        if nm in _SUMMONERS and _SUMMONERS[nm] not in summ_ids:
            summ_ids.append(_SUMMONERS[nm])
        if len(summ_ids) >= 2:
            break
    while len(summ_ids) < 2:
        summ_ids.append(4 if 4 not in summ_ids else 32)
    # Items (split on comma), first occurrence of each kept; a token longer
    # than any item name is prose, not an item (S144-T-2626).
    items: list[str] = []
    for tok in fields["items"].split(","):
        name = tok.strip()
        if name and len(name) <= _ITEM_NAME_CAP and name not in items:
            items.append(name)
    items = items[:6]
    return {
        "label":     fields["label"][:60] or "Experimental Build",
        "rationale": fields["rationale"][:240] or "(no rationale)",
        "runes":     {"keystone": keystone, "primary": primary, "secondary": secondary},
        "summoners": summ_ids[:2],
        "items":     items,
    }


def _prompt_field(value: object, cap: int = _FIELD_CAP) -> str:
    """One stored value as a prompt-safe single line, "?" when empty.

    The store is hand-editable and its labels, runes and items were written
    by the model, so a value may carry a newline, an override phrase or any
    length (S144-T-2624).
    """
    return clean(value, max_len=cap) or "?"


def _build_history_block(history: list[dict]) -> str:
    """Format prior attempts compactly so Haiku can reason about them.

    One ASCII line per attempt (S144-T-2623). Every field is cleaned and
    capped on its own, then the lines go through clean_iter, which also
    catches an override phrase split across two fields, two items or two
    attempts - the caller joins the lines with a newline, the separator
    clean_iter checks with (S144-T-2624).
    """
    if not history:
        return "  (none - this is the first attempt)"
    lines = []
    entries = [h for h in history if isinstance(h, dict)]
    for entry in entries[-6:]:           # last 6 attempts is plenty of context
        it = _prompt_field(entry.get("iteration"), _SHORT_FIELD_CAP)
        label = _prompt_field(entry.get("label"))
        runes = entry.get("runes")
        runes = runes if isinstance(runes, dict) else {}
        items = entry.get("items")
        items = items if isinstance(items, list) else []
        result = entry.get("result")
        result = result if isinstance(result, dict) else {}
        grade = _prompt_field(result.get("grade"), _SHORT_FIELD_CAP)
        kda = _prompt_field(result.get("kda_str"), _SHORT_FIELD_CAP)
        kp = _prompt_field(result.get("kp_pct"), _SHORT_FIELD_CAP)
        verdict = _prompt_field(entry.get("verdict"), _SHORT_FIELD_CAP)
        keystone = _prompt_field(runes.get("keystone"), _SHORT_FIELD_CAP)
        primary = _prompt_field(runes.get("primary"), _SHORT_FIELD_CAP)
        item_short = ", ".join(_prompt_field(i) for i in items[:4])
        item_short += ", ..." if len(items) > 4 else ""
        lines.append(
            f"  it.{it} ({label}): {keystone}/{primary} "
            f"-> {item_short} | grade={grade} kda={kda} kp={kp}% verdict={verdict}"
        )
    return "\n".join(clean_iter(lines, max_len=_LINE_CAP)) or (
        "  (none - this is the first attempt)")


def _reply_text(resp: Any) -> str:
    """Join every text block. Reading content[0] alone missed a reply whose
    first block is not text (a thinking block, for one)."""
    parts = []
    for block in getattr(resp, "content", None) or []:
        text = getattr(block, "text", None)
        if isinstance(text, str):
            parts.append(text)
    return "\n".join(parts)


def _call_haiku(champion: str, history: list[dict], api_key: str) -> dict | None:
    """Returns parsed build dict on success, None on failure."""
    try:
        # Spend-gate: champ-select Anthropic calls off via Settings kill-switch.
        from core.cost_tracker import get_tracker as _gt
        if _gt().gate_disabled("champ_select"):
            return None
    # A gate that cannot be read stays open, as at every other gate_disabled
    # site, but it is logged: the operator may believe this switch is off
    # (S144-T-2625; champ_select_coach does the same).
    except Exception as exc:  # noqa: BLE001
        logger.warning("experimental: spend gate unreadable: %s",
                       type(exc).__name__)
    client = None
    try:
        import anthropic
        prompt = (
            f"Champion: {_prompt_field(champion)}\n"
            f"Mode: ARAM Mayhem (queue 920) / ARAM (queue 450)\n\n"
            f"Prior attempts:\n{_build_history_block(history)}\n\n"
            f"Design the next experimental build."
        )
        # max_retries=0: the SDK default of 2 retries a timeout, so one call
        # could block the post-game rating save for three 15 s timeouts plus
        # backoff, and every retry is billed. The client is closed below.
        client = anthropic.Anthropic(api_key=api_key, base_url="https://api.anthropic.com", max_retries=0)
        resp = client.messages.create(
            model=_MODEL, max_tokens=_MAX_TOKENS,
            system=[
                {"type": "text", "text": _SYSTEM_PROMPT,
                 "cache_control": {"type": "ephemeral"}},
            ],
            messages=[{"role": "user", "content": prompt}],
            timeout=15,
        )
        # AUDIT 2026-05-23 (cost-trace gap C): feed cost_tracker.
        try:
            from core.cost_tracker import record_anthropic_response
            record_anthropic_response(resp, model=_MODEL, purpose="experimental_builder")
        except Exception as exc:  # noqa: BLE001
            logger.debug("cost_tracker record: %s", exc)
        raw = _reply_text(resp)
        parsed = _parse_haiku(raw)
        if not parsed["runes"]["keystone"] or not parsed["items"]:
            logger.warning("experimental: parse incomplete for %s: %s", champion, parsed)
            return None
        parsed["raw"] = raw[:1500]
        return parsed
    except Exception as exc:  # noqa: BLE001
        logger.warning("experimental Haiku call failed for %s: %s", champion, exc)
        return None
    finally:
        if client is not None:
            try:
                client.close()
            except Exception as exc:  # noqa: BLE001 - a close failure must not mask the result
                logger.debug("experimental: client close: %s", type(exc).__name__)


def _call_args(champion: Any, api_key: Any, what: str) -> tuple[str, str] | None:
    """(champion, key) stripped, or None (logged) when either is blank or not
    a str - a None champion used to spend a call and write a "null" key."""
    champ = _clean_str(champion)
    key = _clean_str(api_key)
    if not champ:
        logger.info("experimental: no champion - skipping %s", what)
        return None
    if not key:
        logger.info("experimental: no API key - skipping %s for %s", what, champ)
        return None
    return champ, key


def generate(champion: str, api_key: str | None) -> dict | None:
    """Generate the FIRST experimental build for a champion. No history."""
    args = _call_args(champion, api_key, "generation")
    if args is None:
        return None
    return _create_iteration(args[0], history=[], api_key=args[1], premise="initial")


def adapt(champion: str, api_key: str | None) -> dict | None:
    """Generate the NEXT iteration - Haiku considers full history."""
    args = _call_args(champion, api_key, "adapt")
    if args is None:
        return None
    history = get_history(args[0])
    return _create_iteration(args[0], history=history, api_key=args[1], premise="adapt")


def _create_iteration(champion: str, history: list[dict],
                      api_key: str, premise: str) -> dict | None:
    parsed = _call_haiku(champion, history, api_key)
    if not parsed:
        return None
    with _STORE_LOCK:
        data = _load()
        champ_entry = _entry(data, champion)
        if champ_entry is None:
            champ_entry = {"current": None, "history": []}
            data[champion] = champ_entry
        hist = _history_of(champ_entry)
        cur = _current_of(champ_entry)
        # The next number follows the highest valid one seen; a junk stored
        # iteration ("2", NaN, true) counts as none rather than raising.
        # With no current build the history length is a floor too, as before
        # (history rows written without an iteration still count).
        seen = [_as_iteration(h.get("iteration")) for h in hist]
        if cur is not None:
            seen.append(_as_iteration(cur.get("iteration")))
        else:
            seen.append(len(hist))
        next_iter = max(seen) + 1
        parsed.update({
            "iteration":  next_iter,
            "created_at": time.time(),
            "validated":  False,
        })
        champ_entry["current"] = parsed
        if not _save(data):
            return None
    logger.info("experimental: %s iteration %d created (%s)",
                champion, next_iter, parsed["label"])
    return parsed


def _grade_to_verdict(grade: str) -> str:
    g = _clean_str(grade).upper()
    if g in ("S", "A"): return "validated"
    if g == "B":         return "tweak_items"
    if g in ("C", "D"):  return "regen"
    if g == "F":         return "scrap"
    return "regen"


def record_result(champion: str, grade: str, game_state: dict | None,
                  api_key: str | None = None) -> dict:
    """Archive the current build into history with the game's result, then
    decide whether to keep, tweak, or regenerate. If regen is warranted
    and api_key is provided, immediately produces the next iteration."""
    out = {"champion": champion, "verdict": "noop", "next_iteration": None}
    champ = _clean_str(champion)
    gs = game_state if isinstance(game_state, dict) else {}
    kda = gs.get("kda")
    notes = gs.get("notes")
    result = {
        "grade":        _clean_str(grade),
        "kda_str":      kda if isinstance(kda, str) else "?",
        "kp_pct":       _finite_or_zero(gs.get("kp_pct")),
        "gold_per_min": _finite_or_zero(gs.get("gold_per_min")),
        "notes":        [n for n in notes if isinstance(n, str)]
                        if isinstance(notes, list) else [],
    }
    verdict = _grade_to_verdict(grade)
    with _STORE_LOCK:
        data = _load()
        champ_entry = _entry(data, champ) if champ else None
        cur = _current_of(champ_entry)
        if cur is None:
            out["verdict"] = "no_current"
            return out
        archived = dict(cur)
        archived.update({"result": result, "verdict": verdict, "ended_at": time.time()})
        # A non-list history (hand edit) is replaced, keeping its dict rows.
        champ_entry["history"] = _history_of(champ_entry) + [archived]
        if verdict == "validated":
            # Lock the current build - don't touch it on next pickup
            cur["validated"] = True
        # Saved before any regen so the regen sees up-to-date history. A
        # failed save stops here: regenerating would replace a current build
        # whose result never reached disk.
        if not _save(data):
            out["verdict"] = "save_failed"
            return out
    if verdict == "validated":
        out["verdict"] = "validated"
    elif api_key:
        new = adapt(champ, api_key)
        if new:
            out["next_iteration"] = new["iteration"]
            out["verdict"] = verdict + "+regenerated"
        else:
            out["verdict"] = verdict + "+regen_failed"
    else:
        out["verdict"] = verdict + "+queued"
    return out


def clear(champion: str) -> bool:
    """Wipe one champion's data. False when there was nothing to wipe or the
    write failed (the entry is then still on disk)."""
    with _STORE_LOCK:
        data = _load()
        if not isinstance(champion, str) or champion not in data:
            return False
        del data[champion]
        return _save(data)


def mark_active(champion: str, mode: str) -> None:
    """Drop a marker that the user picked experimental for this game.
    Performance tracker reads + clears this on save_rating to attribute
    the result back to this iteration. A blank or non-string champion
    writes nothing."""
    champ = _clean_str(champion)
    if not champ:
        logger.info("mark_active: no champion - marker not written")
        return
    try:
        atomic_write_text(_ACTIVE_PATH, json.dumps({
            "champion": champ, "mode": mode if isinstance(mode, str) else "",
            "marked_at": time.time(),
        }))
    except (OSError, TypeError, ValueError) as exc:
        logger.warning("mark_active failed: %s", exc)


def consume_active() -> dict | None:
    """Read the active marker and delete it. Used by performance_tracker
    after a rating is saved to figure out if the experimental was active.
    Only an object naming a non-blank string champion is returned; any other
    marker is deleted and reads as None."""
    try:
        if not _ACTIVE_PATH.exists():
            return None
        data = json.loads(_ACTIVE_PATH.read_text(encoding="utf-8"))
    # ValueError covers JSON + UTF-8 decode; RecursionError is what json
    # raises on a document nested a few thousand levels deep.
    except (OSError, ValueError, RecursionError) as exc:
        logger.warning("consume_active failed: %s", exc)
        data = None
    try:
        _ACTIVE_PATH.unlink(missing_ok=True)
    except OSError as exc:
        logger.warning("consume_active: marker not removed: %s", exc)
    if not isinstance(data, dict) or not _clean_str(data.get("champion")):
        if data is not None:
            logger.warning("consume_active: junk marker ignored")
        return None
    return data
