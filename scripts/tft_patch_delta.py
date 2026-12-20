"""What changed in one TFT set between two CommunityDragon patch directories (RM-894).

Diffs two RAW raw.communitydragon.org/<dir>/cdragon/tft/en_us.json payloads
for one set mutator (default TFTSet18) and writes a CLIENT-FILE DELTA, not
patch notes: every field the extract of scripts/fetch_cdragon_tft.py keeps - unit
name / role / cost / trait list / stats / ability, trait name / text /
breakpoints, augment and item name / text / effects, an augment's associated
traits and an item's composition (S144-R-108) - including changes the official
notes leave out, and nothing the files do not carry. Fields the extract drops
(icons, tags, unique, from, incompatibleTraits) are not compared. Current-set
ability numbers are absent from every CDragon source (BACKLOG RM-894 cycle 6
closed negative), so the output says so in `ability_values` rather than
reporting "no change".

    python scripts/tft_patch_delta.py 16.20 16.21
    python scripts/tft_patch_delta.py latest pbe --mutator TFTSet18
    python scripts/tft_patch_delta.py 16.20 16.21 --old-source a.json --new-source b.json
    python scripts/tft_patch_delta.py 16.20 16.21 --old-source a.json --old-version 16.20.1

A directory is `latest`, `pbe` or a numbered patch directory (`16.21`);
anything else is refused before any fetch or path is built. Reads go through
scripts/fetch_cdragon_tft.py `_http_get`. A numbered directory's raw payload is
cached under the gitignored data/tft/cdragon_raw/ with the content version it
was read at. CommunityDragon can re-cut a directory under the same name, so its
small content-metadata.json is re-read every run and another version (or a
cached payload with none) is a cache miss (RM-2068); when that version cannot
be read the cached payload is used and stderr says it was not checked. A
moving branch is re-read every run. The delta goes to the gitignored
data/tft/patch_delta/, never to tracked data/meta/ (the tree tracks reduced
extracts only). Values are the payload's own, verbatim (float32 noise such as
0.8500000238418579 kept); hashed trait keys are passed through verbatim, never
renamed or guessed; the one exception is an exact `bin_hash` equality between a
hashed key on one side and a name on the other (CDragon's hash table learned the
name), which is a key RESOLUTION, counted in `_counts["resolved_keys"]` and
listed under `resolved_keys`, not a value change (RM-1158). A local --old-source / --new-source payload takes its
content version from --old-version / --new-version, else from a
content-metadata.json in the source's own directory (the shape the cache
keeps), else None; a version flag without its source is refused, because a
fetched or cached directory carries its own metadata. Display use is pre-game or post-game only (RM-892).

Malformed input (S144-T-1983..1987): a payload that is not UTF-8 JSON, or is
nested past the parser's depth, is one error line naming the url or file and
exit 1, nothing written. A refused (wiki-consent) or unreadable metadata hop
reads version None; a refused payload GET is one error line. Only a payload
that parsed to a JSON object is cached, and only metadata carrying a version
string; a cached payload that does not parse to an object is a cache miss,
re-fetched and overwritten. A compared value nested deeper than
_MAX_VALUE_DEPTH makes the payload malformed (the reasoned empty delta), and
an apiName that is not a string names nothing.

Data terms: CommunityDragon, credited in NOTICE ("CommunityDragon (CDragon)");
no third-party stat or patch-note site.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from functools import partial
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.polled_json import atomic_write_bytes  # noqa: E402
from lib.wiki_consent import WikiFetchRefused  # noqa: E402
from scripts import fetch_cdragon_tft as fct  # noqa: E402

DEFAULT_MUTATOR = "TFTSet18"
BRANCHES = fct.BRANCHES
SECTIONS = ("units", "traits", "augments", "items")
ABILITY_NOT_CARRIED = "not carried by source"
DEFAULT_CACHE = ROOT / "data" / "tft" / "cdragon_raw"
# A numbered patch directory; [0-9] so no non-ASCII digit passes.
_PATCH_DIR_RE = re.compile(r"[0-9]{1,2}\.[0-9]{1,2}")
# CDragon's unresolved key form: `{%08x}` (fct.bin_hash).
_HASHED_KEY_RE = re.compile(r"\{[0-9a-f]{8}\}")
# A mutator becomes an output file-name segment, so it is held to this.
_MUTATOR_RE = re.compile(r"[A-Za-z0-9_]{1,64}")
# A stated content version: printable ASCII, no space, bounded.
_VERSION_RE = re.compile(r"[!-~]{1,128}")
# Game values are a number or a flat list of numbers; a compared value nested
# deeper than this is malformed, so `_value` never recurses toward the
# interpreter limit and the written delta never nests past it.
_MAX_VALUE_DEPTH = 32
_NOTE = ("Client-file delta between two CommunityDragon payloads, not patch "
         "notes: it lists what the game files changed (unit stats, costs, "
         "traits, roles and ability text, trait breakpoints, augment and item "
         "effects, associated traits and compositions, and every name and "
         "text), including changes the official notes omit, and cannot show "
         "what the files do not carry (see ability_values). Icons, tags and "
         "other fields the set extract drops are not compared. Values "
         "verbatim; hashed keys verbatim, never renamed.")


def check_directory(directory) -> str:
    if isinstance(directory, str) and (directory in BRANCHES
                                       or _PATCH_DIR_RE.fullmatch(directory)):
        return directory
    raise ValueError(f"directory must be one of {BRANCHES} or a numbered patch "
                     f"directory such as 16.21, got {directory!r}")


def check_mutator(mutator) -> str:
    if isinstance(mutator, str) and _MUTATOR_RE.fullmatch(mutator):
        return mutator
    raise ValueError(f"mutator must match {_MUTATOR_RE.pattern}, got {mutator!r}")


def check_version(version) -> str:
    if isinstance(version, str) and _VERSION_RE.fullmatch(version):
        return version
    raise ValueError(f"content version must match {_VERSION_RE.pattern}, got {version!r}")


def patch_url(directory) -> str:
    return f"{fct.CDRAGON_BASE}/{check_directory(directory)}/cdragon/tft/en_us.json"


def patch_metadata_url(directory) -> str:
    return f"{fct.CDRAGON_BASE}/{check_directory(directory)}/content-metadata.json"


def default_out(mutator: str, old: str, new: str, root: Path = ROOT) -> Path:
    return (Path(root) / "data" / "tft" / "patch_delta"
            / f"{check_mutator(mutator)}_{check_directory(old)}_{check_directory(new)}.json")


def _value(v, depth: int = 0):
    """JSON-safe comparable form: nan / inf / bools-as-numbers never leak.
    A list or object nested past _MAX_VALUE_DEPTH is a ValueError."""
    if isinstance(v, (list, dict)) and depth >= _MAX_VALUE_DEPTH:
        raise ValueError("value nested too deeply")
    if isinstance(v, list):
        return [_value(x, depth + 1) for x in v]
    if isinstance(v, dict):
        return {str(k): _value(x, depth + 1) for k, x in v.items()}
    if isinstance(v, str):
        return fct._text(v)
    if v is None or isinstance(v, bool):
        return v
    return fct._number(v)


def _dict(v) -> dict:
    return v if isinstance(v, dict) else {}


def _rows(v) -> list:
    return [r for r in v if isinstance(r, dict)] if isinstance(v, list) else []


def _strs(v) -> list:
    return [fct._text(x) for x in v if isinstance(x, str)] if isinstance(v, list) else []


def _resolution_pairs(old: dict, new: dict) -> dict:
    """{hashed key: named key} for each key CDragon's hash table named between
    the two payloads: the hashed spelling only on one side and a name whose
    `fct.bin_hash` equals it only on the other. Exact hash equality only, never
    a guess (RM-1158)."""
    only_old = set(old) - set(new)
    only_new = set(new) - set(old)
    pairs = {}
    for hashed_side, named_side in ((only_old, only_new), (only_new, only_old)):
        by_hash = {fct.bin_hash(n): n for n in sorted(named_side, key=str)
                   if isinstance(n, str) and not _HASHED_KEY_RE.fullmatch(n)}
        for h in hashed_side:
            if isinstance(h, str) and h in by_hash:
                pairs[h] = by_hash[h]
    return pairs


def _delta(old: dict, new: dict, resolved: dict | None = None) -> dict:
    """{key: {"old", "new"}} for every key whose value differs (absent = None).

    A hash-to-name resolution (`_resolution_pairs`) is not a value change: with
    equal values the pair is recorded in `resolved` ({name: hashed key}) and
    left out; with different values it is ONE change under the named key,
    carrying the hashed key as `hashed_key`. Both spellings stay verbatim."""
    out = {}
    skip, named = set(), {}
    for h, n in _resolution_pairs(old, new).items():
        skip.update((h, n))
        a_key, b_key = (h, n) if h in old else (n, h)
        a, b = _value(old.get(a_key)), _value(new.get(b_key))
        if a == b:
            if resolved is not None:
                resolved[n] = h
        else:
            named[n] = {"old": a, "new": b, "hashed_key": h}
    for k in sorted(set(old) | set(new), key=str):
        if k in skip:
            continue
        a, b = _value(old.get(k)), _value(new.get(k))
        if a != b:
            out[str(k)] = {"old": a, "new": b}
    out.update(named)
    return dict(sorted(out.items()))


def _by_api(rows) -> dict:
    out: dict = {}
    for r in _rows(rows):
        raw_api = r.get("apiName")
        # A non-string apiName names nothing: str() of a number or an object
        # would mint a junk key that reads as an added / removed row.
        api = fct._text(raw_api) if isinstance(raw_api, str) else ""
        if api:
            out.setdefault(api, r)
    return out


def _set_row(raw, mutator: str):
    for r in _rows(_dict(raw).get("setData")):
        if r.get("mutator") == mutator:
            return r
    return None


def _ability_vars(champ: dict) -> dict:
    return fct._ability(champ.get("ability"))["variables"]


def _changed(a: dict, b: dict, readers: dict) -> dict:
    """Return {field: {"old", "new"}} for each field whose reader gives two values."""
    pairs = {k: (read(a.get(k)), read(b.get(k))) for k, read in readers.items()}
    return {k: {"old": x, "new": y} for k, (x, y) in pairs.items() if x != y}


def _unit_entry(a: dict, b: dict, resolved: dict) -> dict:
    e = _changed(a, b, {"name": fct._text, "role": fct._role, "cost": _value, "traits": _strs})
    texts = _changed(fct._ability(a.get("ability")), fct._ability(b.get("ability")),
                     {"name": fct._text, "desc": fct._text})
    e.update({f"ability_{k}": change for k, change in texts.items()})
    stats = _delta(_dict(a.get("stats")), _dict(b.get("stats")), resolved)
    if stats:
        e["stats"] = stats
    ability = _delta(_ability_vars(a), _ability_vars(b), resolved)
    if ability:
        e["ability"] = ability
    return e


def _breakpoints(a: dict, b: dict, resolved: dict) -> list:
    ea, eb = _rows(a.get("effects")), _rows(b.get("effects"))
    out = []
    for i in range(max(len(ea), len(eb))):
        x = ea[i] if i < len(ea) else None
        y = eb[i] if i < len(eb) else None
        cur = y if y is not None else x
        entry = {"index": i, "minUnits": _value(cur.get("minUnits")),
                 "maxUnits": _value(cur.get("maxUnits"))}
        if x is None:
            entry["added"] = True
        elif y is None:
            entry["removed"] = True
        else:
            bounds = _delta({k: x.get(k) for k in ("minUnits", "maxUnits")},
                            {k: y.get(k) for k in ("minUnits", "maxUnits")})
            if bounds:
                entry["bounds"] = bounds
        variables = _delta(_dict((x or {}).get("variables")), _dict((y or {}).get("variables")),
                           resolved)
        if variables:
            entry["variables"] = variables
        if len(entry) > 3:
            out.append(entry)
    return out


def _trait_entry(a: dict, b: dict, resolved: dict) -> dict:
    e = _changed(a, b, {"name": fct._text, "desc": fct._text})
    bps = _breakpoints(a, b, resolved)
    if bps:
        e["breakpoints"] = bps
    return e


def _item_entry(list_field: str, a: dict, b: dict, resolved: dict) -> dict:
    """Compare one augment or item row; `list_field` is the name list its extract row keeps."""
    e = _changed(a, b, {"name": fct._text, "desc": fct._text, list_field: _strs})
    effects = _delta(_dict(a.get("effects")), _dict(b.get("effects")), resolved)
    if effects:
        e["effects"] = effects
    return e


def _section(old: dict, new: dict, entry) -> tuple[dict, list, list, dict]:
    """(changed, added, removed, resolved): `resolved` is {api: {name: hashed
    key}} for the entries that carried a hash-to-name resolution (RM-1158)."""
    changed, resolved = {}, {}
    for api in sorted(set(old) & set(new)):
        pairs: dict = {}
        e = entry(old[api], new[api], pairs)
        if e:
            changed[api] = e
        if pairs:
            resolved[api] = dict(sorted(pairs.items()))
    return changed, sorted(set(new) - set(old)), sorted(set(old) - set(new)), resolved


def _ability_note(old_units: dict, new_units: dict) -> str:
    # Trait-bearing rows only: the other champion rows are armory / anvil /
    # monster rows the extract's `units` rule also leaves out (RM-1158 b).
    apis = {api for api in set(old_units) | set(new_units)
            if _strs(old_units.get(api, {}).get("traits"))
            or _strs(new_units.get(api, {}).get("traits"))}
    carried = sum(1 for api in apis
                  if _ability_vars(old_units.get(api, {})) or _ability_vars(new_units.get(api, {})))
    if not carried:
        return ABILITY_NOT_CARRIED
    return f"carried for {carried} of {len(apis)} units; the rest {ABILITY_NOT_CARRIED}"


def _skeleton(mutator, old_label, new_label, old_version, new_version) -> dict:
    return {
        "_kind": "client_file_delta",
        "_mutator": mutator,
        "_old": {"directory": old_label, "content_version": old_version},
        "_new": {"directory": new_label, "content_version": new_version},
        "_source": "CommunityDragon cdragon/tft/en_us.json (game data mirror; "
                   "terms: CommunityDragon's, Riot's underneath - see NOTICE)",
        "_note": _NOTE,
        "ability_values": ABILITY_NOT_CARRIED,
        "reason": None,
        "_counts": dict.fromkeys((*SECTIONS, "added", "removed", "resolved_keys"), 0),
        **{k: {} for k in SECTIONS},
        "resolved_keys": {k: {} for k in SECTIONS},
        "added": {k: [] for k in SECTIONS},
        "removed": {k: [] for k in SECTIONS},
    }


def diff_set(old_raw, new_raw, mutator: str = DEFAULT_MUTATOR, *, old_label=None,
             new_label=None, old_version=None, new_version=None) -> dict:
    """Delta of one set mutator between two raw payloads. Never raises: a
    payload without the mutator (or not a payload) gives an empty delta whose
    `reason` says which side lacked it."""
    d = _skeleton(mutator, old_label, new_label, old_version, new_version)
    rows = {"old": _set_row(old_raw, mutator), "new": _set_row(new_raw, mutator)}
    missing = [side for side, row in rows.items() if row is None]
    if missing:
        d["reason"] = f"mutator {mutator} not in the {' and '.join(missing)} payload"
        return d
    try:
        a, b = rows["old"], rows["new"]
        units = (_by_api(a.get("champions")), _by_api(b.get("champions")))
        items = (_by_api(_dict(old_raw).get("items")), _by_api(_dict(new_raw).get("items")))
        sections = {
            "units": _section(*units, _unit_entry),
            "traits": _section(_by_api(a.get("traits")), _by_api(b.get("traits")), _trait_entry),
        }
        for key, list_field in (("augments", "associatedTraits"), ("items", "composition")):
            sections[key] = _section({api: _dict(items[0].get(api)) for api in _strs(a.get(key))},
                                     {api: _dict(items[1].get(api)) for api in _strs(b.get(key))},
                                     partial(_item_entry, list_field))
        for key, (changed, added, removed, resolved) in sections.items():
            d[key] = changed
            d["added"][key] = added
            d["removed"][key] = removed
            d["resolved_keys"][key] = resolved
            d["_counts"][key] = len(changed)
        d["_counts"]["resolved_keys"] = sum(len(pairs) for per_api in d["resolved_keys"].values()
                                            for pairs in per_api.values())
        d["_counts"]["added"] = sum(len(v) for v in d["added"].values())
        d["_counts"]["removed"] = sum(len(v) for v in d["removed"].values())
        d["ability_values"] = _ability_note(*units)
    except (TypeError, ValueError, AttributeError) as exc:  # malformed payload
        reasoned = _skeleton(mutator, old_label, new_label, old_version, new_version)
        reasoned["reason"] = f"malformed payload: {type(exc).__name__}"
        return reasoned
    return d


def _write_bytes_atomic(path: Path, data: bytes) -> None:
    """Cache write through core.polled_json: a per-writer scratch, fsync, a
    bounded WinError 5 retry and no scratch left behind (RM-1126)."""
    atomic_write_bytes(path, data)


def _parse(data: bytes, label: str):
    """UTF-8 JSON bytes parsed; any failure (not UTF-8, not JSON, nested past
    the parser's depth) is a ValueError naming `label` (a url or a file)."""
    try:
        return fct._load_json(data)
    except ValueError as exc:
        raise ValueError(f"{label}: {exc}") from exc


def _version(meta_bytes) -> str | None:
    """The version string of content-metadata bytes, else None (absent, not
    JSON, too deep, not an object, no string version)."""
    if meta_bytes is None:
        return None
    try:
        return fct._version_of(fct._load_json(meta_bytes))
    except ValueError:
        return None


def _cached_payload(raw_path: Path):
    """The cached payload if it parses to a JSON object, else None (a miss).
    A cache written before S144-T-1985 may hold a body that never parsed."""
    try:
        raw = fct._load_json(raw_path.read_bytes())
    except ValueError:
        return None
    return raw if isinstance(raw, dict) else None


def _cached_version(meta_path: Path) -> str | None:
    try:
        return _version(meta_path.read_bytes()) if meta_path.is_file() else None
    except OSError:
        return None


def _live_version(directory: str) -> str | None:
    """Return the content version the directory has now, or None if it cannot be read."""
    try:
        return _version(fct._http_get(patch_metadata_url(directory)))
    except (OSError, ValueError, WikiFetchRefused):
        return None


def _write_cache(cache: Path, raw_bytes: bytes, version: str | None) -> None:
    """Write a payload and the content version it was read at into `cache`."""
    cache.mkdir(parents=True, exist_ok=True)
    meta_path = cache / "content-metadata.json"
    # The old version goes first: a write cut short leaves a payload with no
    # version (a miss), never new bytes under the old version.
    meta_path.unlink(missing_ok=True)
    _write_bytes_atomic(cache / "en_us.json", raw_bytes)
    if version is not None:
        _write_bytes_atomic(meta_path, json.dumps({"version": version}).encode("ascii"))


def load_payload(directory: str, *, cache_dir: Path = DEFAULT_CACHE) -> tuple:
    """(raw payload, content version) for one directory; a moving branch is
    always fetched, a numbered directory's cached payload is used while its
    content version is the live one or the live one cannot be read (RM-2068).
    The version is read before the payload: a re-cut between the two leaves the
    older version on the newer bytes, which the next run re-fetches.
    Only a payload that parsed to a JSON object is cached (and a version only
    when there is one), so a bad body is never served again."""
    d = check_directory(directory)
    numbered = d not in BRANCHES
    cache = Path(cache_dir) / d
    raw_path = cache / "en_us.json"
    version = _live_version(d)
    if numbered and raw_path.is_file():
        cached_version = _cached_version(cache / "content-metadata.json")
        if version is None or version == cached_version:
            raw = _cached_payload(raw_path)
            if raw is not None:
                if version is None:
                    sys.stderr.write(f"tft_patch_delta: {d}: live content version not readable; "
                                     f"using the cached payload ({cached_version}), not "
                                     "checked for a re-cut\n")
                return raw, cached_version
    url = patch_url(d)
    raw_bytes = fct._http_get(url)
    raw = _parse(raw_bytes, url)
    if numbered and isinstance(raw, dict):
        _write_cache(cache, raw_bytes, version)
    return raw, version


def load_source(source: Path, version=None) -> tuple:
    """(raw payload, content version) for a local en_us.json: the stated
    version, else a content-metadata.json beside it, else None."""
    source = Path(source)
    raw = _parse(source.read_bytes(), str(source))
    if version is not None:
        return raw, check_version(version)
    return raw, fct.local_content_version(source)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("old", help="latest, pbe or a patch directory such as 16.20")
    ap.add_argument("new", help="latest, pbe or a patch directory such as 16.21")
    ap.add_argument("--mutator", default=DEFAULT_MUTATOR)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE)
    ap.add_argument("--old-source", type=Path, default=None,
                    help="read a local en_us.json for OLD instead of the network")
    ap.add_argument("--new-source", type=Path, default=None,
                    help="read a local en_us.json for NEW instead of the network")
    ap.add_argument("--old-version", default=None,
                    help="content version of --old-source (default: its content-metadata.json)")
    ap.add_argument("--new-version", default=None,
                    help="content version of --new-source (default: its content-metadata.json)")
    args = ap.parse_args(argv)
    try:
        old, new = check_directory(args.old), check_directory(args.new)
        mutator = check_mutator(args.mutator)
        sides = (("old", old, args.old_source, args.old_version),
                 ("new", new, args.new_source, args.new_version))
        for side, _, source, version in sides:
            if version is not None:
                check_version(version)
                if source is None:
                    raise ValueError(f"--{side}-version needs --{side}-source")
        loaded = []
        for _, directory, source, version in sides:
            if source is not None:
                loaded.append(load_source(source, version))
            else:
                loaded.append(load_payload(directory, cache_dir=args.cache_dir))
        delta = diff_set(loaded[0][0], loaded[1][0], mutator, old_label=old, new_label=new,
                         old_version=loaded[0][1], new_version=loaded[1][1])
        target = args.out if args.out is not None else default_out(mutator, old, new)
        target.parent.mkdir(parents=True, exist_ok=True)
        fct.write_atomic(target, delta)
    except (OSError, ValueError, WikiFetchRefused) as exc:
        print(f"tft_patch_delta: {exc}", file=sys.stderr)
        return 1
    c = delta["_counts"]
    print(f"{mutator} {old} -> {new}: changed {c['units']} units, {c['traits']} traits, "
          f"{c['augments']} augments, {c['items']} items; added {c['added']}, "
          f"removed {c['removed']}; key resolutions {c['resolved_keys']} -> {target}")
    if delta["reason"]:
        print(f"tft_patch_delta: {delta['reason']}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
