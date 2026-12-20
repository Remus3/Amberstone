"""DS feed provenance index - content-addressed body hashes + declared stamps.

Three design points that MUST survive any later "simplification":

(a) The index is CONTENT-ADDRESSED and is deliberately NOT a payload-patch
    compare. The sanctioned patch-refresh ritual sed-flips `_patch` on
    copied-forward wiki_stats / wiki_ability_stats, so a stamp-only compare
    passes a feed whose body never actually moved. Only a body hash that
    ignores the stamp can tell "refreshed" from "relabelled".

(b) For AUTHORED files the correct invariant is "body changed implies stamp
    changed" - NOT "stamp equals directory". An authored feed can sit
    unchanged and correct in a newer patch dir while still declaring the
    patch it was authored against. That is why enchanter_items.json is
    exception-listed in known_stamp_lag rather than reported red.

(c) An unchanged BODY is likewise not a defect on its own - only an unchanged
    body under a REWRITTEN vintage stamp is. KNOWN_STATIC_BODY is the
    reasoned-innocent set for the former, and it carries a per-row remedy so it
    cannot decay into a decorative allowlist. Its hygiene tests live in
    tests/test_ds_feed_index.py and are what force a row back out again.

Modes:
    python tools/ds_feed_index.py --write    regenerate the index
    python tools/ds_feed_index.py --check    recompute + diff, exit 1 on any
                                             disagreement

Read-only in --check. Exit 0 = in sync, exit 1 = drift, exit 2 = bad usage
or a current.txt that is not one patch name (nothing written).
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_DATA = ROOT / "data" / "daemon_slayer"
_CURRENT_TXT = _DATA / "current.txt"
_INDEX_PATH = _DATA / "ds_feed_index.json"

SEMVER_DIR = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")

# Stripped BY KEY NAME ONLY. Never a value-shape regex: wiki_ability_stats
# carries bare numeric strings (speed_raw='1800', cast_time_raw fractions) that
# any "looks like a version or a number" matcher would eat.
_WALL_CLOCK = (
    "fetched_at", "generated_at", "extracted_at", "_generated_at",
    "source_generated_at", "timestamp",
)
_PROSE = ("generated_note", "_note")
_STAMP = (
    "version", "patch", "_patch", "rc_patch", "source_patch", "ddragon_version",
    "patch_segment", "_patch_segment", "meraki_content_patch",
    "_meraki_content_patch", "content_patch",
)
_STRIP = frozenset(_WALL_CLOCK + _PROSE + _STAMP)

# Measured facts, each verified against the live dir on disk.
#
# EMPTY since 2026-09-20 (DS refresh 16.15.1 -> 16.18.1). Its last row,
# cherry_augments.json "declares rc_patch 16.10.1 ... body has not moved", was
# a copy-forward, NOT an upstream fact: the CDragon cherry-augments feed HAD
# moved (90 augments added, 92 removed by 16.18.1), but
# core/augment_external_source._refresh_meta only fetched when the file was
# ABSENT and every refresh copied the old file into the new dir, so the fetch
# never ran. The fetch now also re-runs when the file's rc_patch differs from
# its dir (tests/test_cherry_augments_patch_stamp.py), and 16.18.1 was
# refetched. The 16.10.1 .. 16.15.1 copies still declare 16.10.1; that is
# historical-dir lag, which this list does not track.
#
# Re-added 2026-11-08 for the 16.21.1 -> 16.22.1 pair (RM-1338, s156), by a
# distinct adjudicator's call (C+): ability_staleness.json is a CONSENT-BLOCKED
# copy-forward, not an upstream fact. Its generator
# (tools/ds_wiki_staleness_check.py --full --write) fetches the wiki, which
# RM-1227 (ruling 51) refuses without a consent record, so it could not be
# regenerated. Restamping its _patch with no run behind it is the founding
# defect class (see KNOWN_STATIC_BODY's note), and dropping it would clear the
# RM-81 stale flag for every champion (core/daemon_slayer_client.py
# _champion_is_stale fails soft to "not stale" on an absent report), so it is
# carried with its TRUE vintage: _patch 16.21.1, _generated_at 2026-10-23.
# Reverses if: a wiki consent record lands - then regenerate with
# ds_wiki_staleness_check.py --full --write, restamp to the live patch and
# drop this row and its KNOWN_STATIC_BODY row.
KNOWN_STAMP_LAG: dict[str, str] = {
    "ability_staleness.json": (
        "declares _patch 16.21.1 in the 16.24.1 dir: wiki consent absent "
        "(RM-1227), carried forward unregenerated, regen pending"
    ),
}
# mayhem_augment_stats.json was dropped 2026-09-07: the six snapshots were
# untracked and purged from history ahead of the public flip (a vendor's dataset
# this repo has no right to redistribute - the Share package's own licence had
# already said so). The file is now a LOCAL cache that core/augment_external_
# source.py fetches and degrades without, so it is not a shipped feed and cannot
# carry an index row. Its old entry read: "declares rc_patch 16.10.1 - Mayhem
# augment stats sourced at 16.10 and carried forward; event-mode feed with no
# newer upstream."
# enchanter_items.json was dropped 2026-07-26: the 16.14.1 copy declares
# _meta.patch 16.14.1 (restamped at ENGINE 1.230.0, commit f7c49de5), so it is
# no longer lagging and the guard test correctly rejected the stale entry. The
# 16.10.1 through 16.13.1 copies still declare 16.9.1; that is historical-dir
# lag, which this list does not track.

# An UNCHANGED canonical body is not by itself a defect - it is only a defect
# when the feed's vintage stamp was rewritten with no re-run behind it. This
# registry is the reasoned-innocent set: the feeds whose static body is the
# CORRECT result. Everything not listed is reported red.
#
# The body-identical set splits three ways and only the third needs an
# exemption. Re-derive it from the enforcing group in
# tests/test_ds_feed_index.py rather than trusting a census written here - a
# recited count goes stale on the next regen, which is exactly how the previous
# version of this comment became wrong inside a single session.
#
# NOT listed, deliberately, and each for a different reason:
#
#   champion_abilities.json / items_meraki.json - innocent and PROVABLE from
#     their own body, so there is nothing to exempt. fetched_at moved
#     2026-07-16 -> 2026-07-30 in both, i.e. a genuine re-run that returned
#     identical bytes. A moved vintage stamp is exactly the evidence the
#     pending-vintage rows below cannot produce.
#
#   ability_staleness.json - the FOUNDING instance of the defect class, and no
#     longer a live finding. Its generator tools/ds_wiki_staleness_check.py
#     writes _generated_at in the SAME dict literal as _patch (around :454-455),
#     so the stamp cannot be absent from a real run - yet at 16.15.1 it sat
#     frozen at 2026-07-18T11:59:22Z across both dirs. A frozen stamp from a
#     generator that always stamps is positive proof of a copy-forward, not
#     absence of proof. Exempting it would have been dishonest, so it was
#     REGENERATED instead (2026-08-16, RM-213); it now carries a moved stamp and
#     needs no entry. It is named here because it is why this registry exists,
#     NOT because it is currently red - if it ever reads frozen again, that is a
#     regression and the answer is another regen, never an exemption.
KNOWN_STATIC_BODY: dict[str, tuple[str, str]] = {
    # filename: (kind, remedy)
    #   kind in {"authored", "upstream-static", "pending-vintage"}
    #   remedy: "none" for authored / upstream-static, else the repo-relative
    #           generator path that must start emitting a vintage key.
    #
    # EMPTY since 2026-09-20: every former row genuinely re-generated at
    # 16.18.1, so none of them has a static body against 16.15.1 any more -
    # scenarios / wiki_stats / wiki_ability_stats / cdragon_spell_stats were
    # FRESH extracts (not copy-forwards), cherry_augments.json was refetched
    # (its old "upstream-static, no newer upstream" reading was wrong - see
    # KNOWN_STAMP_LAG above), and enchanter_items.json had three Arena
    # heal-and-shield-power rows re-measured from DDragon 16.18.1. The former
    # rows, and the pending-vintage REMEDIES they carried (no extractor above
    # stamps a vintage key yet), are frozen in tests/test_ds_feed_index.py as
    # _HISTORICAL_STATIC_BODY, which keeps the hygiene group exercised on the
    # 16.14.1 -> 16.15.1 pair. Re-add a row here the next time a feed is
    # legitimately carried forward unchanged.
    #
    # Re-added 2026-10-04 for the 16.18.1 -> 16.19.1 pair (RM-522). The three
    # pending-vintage rows were FRESH runs, not copy-forwards - the batch logs
    # record each run: daemon_slayer_extract (scenarios 173 from the
    # re-discovered chunks), cdragon_spell_extract (cdragon=16.19, 171 champs,
    # errors 0) and wiki_stats_extract (source=both, cast measured 170/171,
    # errors 0) - and upstream returned identical bytes. Their generators
    # still stamp no vintage, so the body cannot prove that by itself; that is
    # the pending remedy. enchanter_items.json is hand-curated and was
    # restamped only: none of its 34 item rows changed in DDragon 16.19.1.
    #
    # Re-measured 2026-10-09 for the 16.19.1 -> 16.20.1 pair (RM-680): two
    # rows dropped because their bodies MOVED this time - wiki_stats.json and
    # cdragon_spell_stats.json read 'body-moved' (fresh runs: source=both cast
    # measured 170/171 errors 0; cdragon=16.20, 171 champs, errors 0), so they
    # need no exemption. scenarios.json stays: a FRESH daemon_slayer_extract
    # run (scenarios 173 from the re-discovered chunks, lanes 5) returned
    # identical bytes and its generator still stamps no vintage.
    # enchanter_items.json stays: copied forward and restamped only - DDragon
    # 16.20.1 changed the description of four items (1221, 1222, 3152, 223152)
    # and none of them is one of its 34 rows.
    #
    # Re-measured 2026-10-22 for the 16.20.1 -> 16.21.1 pair (RM-766).
    # wiki_stats.json is re-added: a FRESH wiki_stats_extract run
    # (source=both, cast measured 170/171, errors 0) returned a body identical
    # to 16.20.1 apart from its _patch stamp, and its generator still stamps
    # no vintage. scenarios.json stays: a FRESH daemon_slayer_extract run
    # (scenarios 173, now merged from the lazily loaded scenario chunk plus the
    # root chunk's default champion) returned a body content-identical under
    # sort_keys (key order changed: Aatrox moved from index 0 to 172, because
    # its record now comes from the root chunk, parsed after the lazy one).
    # enchanter_items.json stays: copied forward and restamped only - DDragon
    # 16.21.1 moved the gold of 3008 and 3168 and dropped seven 55xxxx
    # cosmetics, none of them one of its 34 rows.
    #
    # Re-measured 2026-10-24 for the same 16.20.1 -> 16.21.1 pair after the
    # lolmath 26.21 refresh (`daemon_slayer_extract.py --lolmath-only --patch
    # 16.21.1`, chunks resolved live from the lolmath.net root + lazy crawl).
    # scenarios.json is DROPPED: its body MOVED (body_md5 877c4bf8, the 16.20.1
    # body, -> e2552d9e;
    # lolmath reworked Varus - 'AD Caster Varus' became 'Poke Varus' and both
    # Varus variants' settings changed), so it reads 'body-moved' against
    # 16.20.1 and needs no exemption. Its generator still stamps no vintage, so
    # the row comes back the next time a fresh run returns identical bytes; the
    # pending-vintage remedy stays exercised by _HISTORICAL_STATIC_BODY in
    # tests/test_ds_feed_index.py. enchanter_items.json and wiki_stats.json are
    # untouched by that refresh and stay.
    #
    # Re-measured 2026-11-08 for the 16.21.1 -> 16.22.1 pair (RM-1338, s156;
    # rows per a distinct adjudicator's call). FRESH runs that returned
    # identical bytes: scenarios.json (daemon_slayer_extract, scenarios 173,
    # chunks re-discovered by content after lolmath renamed them; the
    # --lolmath-only re-run also matched) and cdragon_spell_stats.json
    # (cdragon=16.22, 171 champs, errors 0). CONSENT-BLOCKED copy-forwards
    # (RM-1227: no wiki request without a consent record), NOT fresh runs:
    # wiki_stats.json and wiki_ability_stats.json (restamped per the sanctioned
    # wiki ritual; neither generator stamps a vintage) and ability_staleness.json
    # (kept at its true 16.21.1 vintage and listed in KNOWN_STAMP_LAG above;
    # "upstream-static" is the only kind whose hygiene test fits a generator
    # that DOES stamp _generated_at - here the frozen vintage is a consent
    # block, not an upstream fact). enchanter_items.json stays: restamped
    # only - DDragon 16.22.1 changed 1086 and 2501, neither one of its 34 rows.
    #
    # Re-measured 2026-11-26 for the 16.22.1 -> 16.23.1 pair (RM-2126, s172).
    # scenarios.json is DROPPED: its body MOVED (a FRESH daemon_slayer_extract
    # run after the minified-export enum fix; lolmath changed Azir W onHit and
    # Xerath's R casts), so it reads 'body-moved' and needs no exemption.
    # cdragon_spell_stats.json stays: a FRESH run (cdragon=16.23, 171 champs,
    # errors 0) returned an identical body. wiki_stats.json,
    # wiki_ability_stats.json and ability_staleness.json stay as the same
    # CONSENT-BLOCKED copy-forwards (RM-1227); ability_staleness keeps its true
    # 16.21.1 vintage. enchanter_items.json stays: restamped only - DDragon
    # 16.23.1 changed no item beyond the version string.
    #
    # Re-measured 2026-12-09 for the 16.23.1 -> 16.24.1 pair (s186).
    # cdragon_spell_stats.json is DROPPED: a FRESH run (cdragon=16.24, 171
    # champs, errors 0) MOVED its body (Milio Q gained the immobilizing CC
    # tag), so it reads 'body-moved' and needs no exemption. scenarios.json is
    # RE-ADDED: a FRESH daemon_slayer_extract run (scenarios 173, the damage
    # and skill-order chunks re-discovered by content after a rename) returned
    # a content-identical body. wiki_stats.json, wiki_ability_stats.json and
    # ability_staleness.json stay as the same CONSENT-BLOCKED copy-forwards
    # (RM-1227); ability_staleness keeps its true 16.21.1 vintage.
    # enchanter_items.json stays: restamped only - DDragon 16.24.1 changed
    # Iceborn Gauntlet's ability haste, not one of its 34 rows.
    "ability_staleness.json": ("upstream-static", "none"),
    "enchanter_items.json": ("authored", "none"),
    "scenarios.json": ("pending-vintage", "tools/daemon_slayer_extract.py"),
    "wiki_ability_stats.json": ("pending-vintage", "tools/daemon_slayer_wiki_ability_extract.py"),
    "wiki_stats.json": ("pending-vintage", "tools/daemon_slayer_wiki_stats_extract.py"),
}


# current.txt does not hold one patch directory name (S144-Q-490). Its own
# type, so main() maps only this refusal to exit 2: a feed that fails to parse
# (json.JSONDecodeError is a ValueError too) still raises.
class _PointerError(ValueError):
    pass


def _require_patch_name(text: str) -> str:
    # S144-Q-490: the pointer must be one patch directory name by the rule the
    # index applies to the dirs it walks (SEMVER_DIR); anything else (empty,
    # path-shaped, two names) is refused rather than stamped into the index as
    # if it named a patch.
    if not SEMVER_DIR.fullmatch(text):
        msg = f"current.txt is not one patch name: {text!a:.40}"
        raise _PointerError(msg)
    return text


def live_patch() -> str:
    """Default patch, resolved from current.txt. NEVER a literal."""
    # S144-Q-490: utf-8-sig, because a pointer saved with a BOM keeps U+FEFF
    # through strip(): --check then reported the pointer as drifted against an
    # index built from the same patch, and --write stamped the BOM into the
    # tracked index.
    return _require_patch_name(_CURRENT_TXT.read_text(encoding="utf-8-sig").strip())


def semver_dirs(root: Path, retired: frozenset[str]) -> list[str]:
    """Top-level semver dirs only. iterdir(), never rglob().

    This is what keeps data/daemon_slayer/build_orders/ and the LFS-tracked
    data/daemon_slayer/laning_scenarios/ out of the index.
    """
    return sorted(
        p.name for p in root.iterdir()
        if p.is_dir() and SEMVER_DIR.match(p.name) and p.name not in retired
    )


def canonical_body(obj):
    """Recursively drop wall-clock, prose, and stamp keys by NAME."""
    if isinstance(obj, dict):
        return {k: canonical_body(v) for k, v in obj.items() if k not in _STRIP}
    if isinstance(obj, list):
        return [canonical_body(v) for v in obj]
    return obj


def body_md5(obj) -> str:
    """8-hex body hash. JSON values hash their canonical form (stamps stripped).

    RM-668: ``bytes`` hash VERBATIM - a fetched upstream chunk is not JSON and
    has no stamp keys to strip, and tools/ds_feed_watch.py records that hash
    per data block in the manifest. Bytes were a TypeError before, so this
    changes no existing hash; a ``str`` is still a JSON value.
    """
    if isinstance(obj, (bytes, bytearray)):
        return hashlib.md5(bytes(obj), usedforsecurity=False).hexdigest()[:8]
    blob = json.dumps(canonical_body(obj), sort_keys=True, separators=(",", ":"))
    return hashlib.md5(blob.encode("utf-8"), usedforsecurity=False).hexdigest()[:8]


def extract_stamp(obj) -> tuple[str | None, str | None]:
    """Computed, not tabulated: the declared patch stamp and the key it came from.

    Collects every stamp-group key at the top level plus one level down (this
    is what reaches _meta.patch and meraki_items.content_patch), keeps only
    values with exactly 3 dot-separated segments, and tie-breaks
    lexicographically by key name. Measured: zero ties across all 20 feeds.
    """
    if not isinstance(obj, dict):
        return None, None
    found: dict[str, str] = {}
    for key, val in obj.items():
        if key in _STAMP and isinstance(val, str):
            found[key] = val
        if isinstance(val, dict):
            for k2, v2 in val.items():
                if k2 in _STAMP and isinstance(v2, str):
                    found[f"{key}.{k2}"] = v2
    ok = {k: v for k, v in found.items() if len(v.split(".")) == 3}
    if not ok:
        return None, None
    name = min(ok)
    return name, ok[name]


def _tracked_feeds() -> set[str]:
    """Repo-relative posix paths of the feed files git actually tracks.

    The index is a provenance baseline for what this repository SHIPS, so it
    must enumerate tracked files rather than whatever happens to be on this
    disk. An untracked feed is a local cache - it exists on the machine that
    fetched it and nowhere else - and indexing one makes `--check` pass locally
    and fail in CI, where the file was never checked out. That is exactly what
    happened when the vendor augment snapshots were untracked ahead of the
    public flip.

    Returns an empty set if git cannot answer, and the caller then falls back to
    the on-disk enumeration: degrading to the old behaviour is better than
    emitting an EMPTY index, which would read as "no drift" forever.
    """
    try:
        # RM-830: -z, so a non-ASCII feed name is not C-quoted; UTF-8 decode.
        out = subprocess.run(
            ["git", "-C", str(ROOT), "ls-files", "-z", "data/daemon_slayer"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            check=True, timeout=60,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    return {p for p in out.split("\0") if p.strip()}


def build_index() -> dict:
    sys.path.insert(0, str(ROOT / "tests"))
    from test_ds_fixture_policy import RETIRED_FIXTURES  # type: ignore[import]

    tracked = _tracked_feeds()
    dirs: dict[str, dict] = {}
    for patch in semver_dirs(_DATA, frozenset(RETIRED_FIXTURES)):
        feeds: dict[str, dict] = {}
        for path in sorted((_DATA / patch).glob("*.json")):
            if tracked and path.relative_to(ROOT).as_posix() not in tracked:
                continue
            obj = json.loads(path.read_text(encoding="utf-8"))
            field, declared = extract_stamp(obj)
            feeds[path.name] = {
                "body_md5": body_md5(obj),
                "stamp_field": field,
                "declared_patch": declared,
            }
        dirs[patch] = feeds
    return {
        "generated_from_current_txt": live_patch(),
        "known_stamp_lag": dict(KNOWN_STAMP_LAG),
        # Emitted as LISTS, not tuples, and that is load-bearing rather than
        # stylistic: --check compares the stored index (parsed from JSON, where
        # a tuple has already become a list) against this freshly built one. A
        # dict of tuples would therefore never compare equal and the guard
        # below would report drift on every single run, which is the same as
        # having no guard at all.
        "known_static_body": {k: list(v) for k, v in KNOWN_STATIC_BODY.items()},
        "dirs": dirs,
    }


def _dump(index: dict) -> str:
    return json.dumps(index, indent=2, sort_keys=True) + "\n"


def _fresh_index(mode: str) -> dict | str:
    # The fresh index, or the reason the run exits 2: bad usage, or a pointer
    # live_patch refused (nothing is written either way).
    if mode not in ("--write", "--check"):
        return f"usage: {Path(__file__).name} [--write|--check]"
    try:
        return build_index()
    except _PointerError as exc:
        return f"{exc} - nothing written"


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "--check"
    fresh = _fresh_index(mode)
    if isinstance(fresh, str):
        print(fresh, file=sys.stderr)
        return 2

    rows = sum(len(v) for v in fresh["dirs"].values())

    if mode == "--write":
        # RM-258: through core.polled_json (per-writer scratch, fsync, bounded
        # WinError 5 retry), never a hand-rolled `<dest>.json.tmp` rename.
        # Bytes, never a text-mode write, so Python does NOT translate to CRLF
        # on Windows. The index is a tracked .json and .gitattributes pins it to
        # eol=lf, so a CRLF write makes tests/test_text_line_endings.py red on
        # the machine that regenerated it - measured 2026-09-07, one --write did
        # exactly that.
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from core.polled_json import atomic_write_bytes

        atomic_write_bytes(_INDEX_PATH, _dump(fresh).encode("utf-8"))
        print(f"WROTE {_INDEX_PATH.name}: {len(fresh['dirs'])} dirs, {rows} rows")
        return 0

    if not _INDEX_PATH.exists():
        print(f"NO index at {_INDEX_PATH} - run --write", file=sys.stderr)
        return 1
    stored = json.loads(_INDEX_PATH.read_text(encoding="utf-8"))

    drift: list[str] = []
    if stored.get("generated_from_current_txt") != fresh["generated_from_current_txt"]:
        drift.append(
            f"  current.txt: stored={stored.get('generated_from_current_txt')} "
            f"-> live={fresh['generated_from_current_txt']}"
        )
    if stored.get("known_stamp_lag") != fresh["known_stamp_lag"]:
        drift.append("  known_stamp_lag: stored differs from tool-declared")
    if stored.get("known_static_body") != fresh["known_static_body"]:
        drift.append("  known_static_body: stored differs from tool-declared")

    s_dirs, f_dirs = stored.get("dirs", {}), fresh["dirs"]
    for patch in sorted(set(s_dirs) | set(f_dirs)):
        s_feeds, f_feeds = s_dirs.get(patch, {}), f_dirs.get(patch, {})
        for feed in sorted(set(s_feeds) | set(f_feeds)):
            s_row, f_row = s_feeds.get(feed), f_feeds.get(feed)
            if s_row is None:
                drift.append(f"  {patch}/{feed}: MISSING from index")
            elif f_row is None:
                drift.append(f"  {patch}/{feed}: in index, gone from disk")
            elif s_row != f_row:
                drift.append(f"  {patch}/{feed}: {s_row} -> {f_row}")

    print(f"index {len(f_dirs)} dirs / {rows} rows | patch {fresh['generated_from_current_txt']}")
    if drift:
        print("\n-- DRIFT --")
        for line in drift:
            print(line)
    print("\nRESULT:", "DRIFT" if drift else "IN SYNC")
    return 1 if drift else 0


if __name__ == "__main__":
    raise SystemExit(main())
