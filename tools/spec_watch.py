# arch: game-data spec / patch watch - key and field diff of the DDragon index, idempotent post, exit 2 on fetch/parse failure | section=tools | frozen=no
"""Spec / patch watch over the game-data version feed and data index (P1-3).

Keeps a standing promise without anyone remembering it: "when Riot ships a
new patch, or a new champion / item / field appears in the official data, that
is recorded as a fact once". Each run:

1. fetches the version feed (Data Dragon ``versions.json``) and, for the
   newest version, the champion and item data index;
2. reduces them to a SNAPSHOT: the version string, the champion ids, the item
   ids and the union of field paths per entity kind (top-level keys plus one
   nested level, e.g. ``stats.hp``, ``gold.total``);
3. diffs the snapshot against the stored one; a change gets an idempotency
   MARKER (sha256 of the change, 16 hex) and is posted ONCE to the tracking
   feed ``ops/runtime/spec_watch_events.jsonl``.

Rules:
- the first run is a BASELINE: it stores the snapshot and posts nothing
  (history is not news);
- a marker already posted, or present in the tracking feed with any status
  (``open`` or ``closed`` - a closed tracker also counts as said), is never
  posted again;
- the stored snapshot advances only after delivery is confirmed, so a failed
  delivery re-offers the same change next run (exit 1);
- if the feed or the index cannot be fetched or parsed the run FAILS with exit
  2 and writes nothing - it never passes quietly. The same holds for a newest
  version that is not dotted digits (it is spliced into a CDN url and into the
  state; S144-T-2854), for a feed whose newest version is OLDER than the
  stored one (a stale CDN edge, never a "downgrade" fact; S144-T-2855), and
  for a stored state that cannot be read or has the wrong shape (outcome
  ``state-unreadable``; S144-T-2856);
- a manual run is a DRY RUN unless ``--apply`` is given. The daily
  RC-UpstreamDriftCheck task runs it with apply via
  ``upstream_drift_check.py --spec-watch``.

Network: the game-data pipeline's client (lib/game_data/fetch.live_client):
one in-process client, blocklist, 1 request/second per host, environment
proxies ignored. Three requests per run.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.polled_json import atomic_write_bytes  # noqa: E402
from lib.game_data.sources import DDRAGON_VERSIONS_URL, SourceParseError, parse_versions  # noqa: E402

STATE_PATH = ROOT / "ops" / "runtime" / "spec_watch_state.json"
EVENTS_PATH = ROOT / "ops" / "runtime" / "spec_watch_events.jsonl"
_INDEX = "https://ddragon.leagueoflegends.com/cdn/{v}/data/en_US/{name}.json"
# A patch version as Data Dragon publishes it ("16.19.1"). Anything else would be
# spliced into the CDN url and the stored state (S144-T-2854).
_VERSION_RE = re.compile(r"[0-9]{1,6}(?:\.[0-9]{1,6}){1,3}")


class SpecUnavailable(RuntimeError):
    """The upstream document could not be fetched or parsed."""


def _version_key(version: object) -> tuple[int, ...] | None:
    """Return the numeric ordering key of a dotted-digit version, else None."""
    if not isinstance(version, str) or _VERSION_RE.fullmatch(version) is None:
        return None
    return tuple(int(part) for part in version.split("."))


def _get_json(client: Any, url: str) -> Any:
    try:
        resp = client.get(url)
    except Exception as exc:  # any transport failure is "unavailable"
        raise SpecUnavailable(f"fetch failed: {url}: {exc.__class__.__name__}") from exc
    if getattr(resp, "status", 200) != 200:
        raise SpecUnavailable(f"HTTP {resp.status}: {url}")
    body = getattr(resp, "body", None)
    if not isinstance(body, (bytes, bytearray)):  # S144-T-2859: not a traceback
        msg = f"body is not bytes ({type(body).__name__}): {url}"
        raise SpecUnavailable(msg)
    try:
        return json.loads(bytes(body).decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise SpecUnavailable(f"not JSON: {url}") from exc


def _field_paths(entities: dict) -> list[str]:
    paths: set[str] = set()
    for ent in entities.values():
        if not isinstance(ent, dict):
            raise SpecUnavailable("entity is not an object")
        for key, val in ent.items():
            paths.add(key)
            if isinstance(val, dict):
                paths.update(f"{key}.{sub}" for sub in val)
    return sorted(paths)


def take_snapshot(client: Any) -> dict:
    """Fetch and reduce the spec. Raises SpecUnavailable on any fetch/parse failure."""
    try:
        resp = client.get(DDRAGON_VERSIONS_URL)
        if getattr(resp, "status", 200) != 200:
            raise SpecUnavailable(f"HTTP {resp.status}: {DDRAGON_VERSIONS_URL}")
        version = parse_versions(resp.body)[0]
    except SourceParseError as exc:
        raise SpecUnavailable(str(exc)) from exc
    except SpecUnavailable:
        raise
    except Exception as exc:  # transport failure
        raise SpecUnavailable(f"fetch failed: {DDRAGON_VERSIONS_URL}: {exc.__class__.__name__}") from exc
    if _version_key(version) is None:  # refuse before it reaches a url (S144-T-2854)
        msg = f"newest version is not dotted digits: {version[:40]!r}"
        raise SpecUnavailable(msg)
    snap: dict[str, Any] = {"version": version, "fields": {}}
    for kind, name in (("champion", "champion"), ("item", "item")):
        blob = _get_json(client, _INDEX.format(v=version, name=name))
        data = blob.get("data") if isinstance(blob, dict) else None
        if not isinstance(data, dict) or not data:
            raise SpecUnavailable(f"{name}.json for {version}: no data map")
        snap[f"{kind}s"] = sorted(data)
        snap["fields"][kind] = _field_paths(data)
    return snap


def _added_removed(old: list, new: list) -> dict:
    return {"added": sorted(set(new) - set(old)), "removed": sorted(set(old) - set(new))}


def diff_snapshots(prev: dict, cur: dict) -> Optional[dict]:
    change = {
        "from_version": prev.get("version"),
        "to_version": cur["version"],
        "champions": _added_removed(prev.get("champions", []), cur["champions"]),
        "items": _added_removed(prev.get("items", []), cur["items"]),
        "fields": {
            k: _added_removed(prev.get("fields", {}).get(k, []), cur["fields"][k]) for k in ("champion", "item")
        },
    }
    moved = change["from_version"] != change["to_version"] or any(
        v for part in (change["champions"], change["items"], *change["fields"].values()) for v in part.values()
    )
    return change if moved else None


def marker_of(change: dict) -> str:
    canon = json.dumps(change, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode("ascii")).hexdigest()[:16]


def _tracked_markers(events_path: Path) -> set[str]:
    out: set[str] = set()
    if not events_path.is_file():
        return out
    # A stray non-UTF-8 byte cannot carry a marker; it must not hide the others
    # behind a UnicodeDecodeError traceback (S144-T-2857).
    for line in events_path.read_bytes().decode("utf-8", errors="replace").splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict) and isinstance(rec.get("marker"), str):
            out.add(rec["marker"])
    return out


def _str_list(val: object) -> bool:
    return isinstance(val, list) and all(isinstance(x, str) for x in val)


def _snapshot_fault(snap: object) -> str | None:
    """Name what is wrong with a stored snapshot, or None when its shape holds."""
    # A snapshot may predate a key (items, fields, one kind in fields): that
    # reads as empty, as diff_snapshots always did. A key that IS present must
    # have the right type, so corruption fails loudly here, not deep in a diff.
    if not isinstance(snap, dict):
        return "snapshot is not an object"
    if not isinstance(snap.get("version"), str):
        return "snapshot version is not a string"
    if not all(_str_list(snap[k]) for k in ("champions", "items") if k in snap):
        return "snapshot champions / items is not a list of strings"
    fields = snap.get("fields", {})
    if not isinstance(fields, dict) or not all(_str_list(v) for v in fields.values()):
        return "snapshot fields is not a map of string lists"
    return None


def _read_state(path: Path) -> tuple[dict, str | None]:
    """Return (state, fault); an absent file is ``({}, None)``, a bad one has a fault (S144-T-2856)."""
    if not path.is_file():
        return {}, None
    try:
        state = json.loads(path.read_bytes().decode("ascii"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return {}, f"{path.name}: {exc.__class__.__name__}"
    if not isinstance(state, dict):
        fault: str | None = "not an object"
    elif not isinstance(state.get("posted", {}), dict):
        fault = "posted is not an object"
    elif state.get("snapshot") is not None:
        fault = _snapshot_fault(state["snapshot"])
    else:
        fault = None
    return (state, None) if fault is None else ({}, f"{path.name}: {fault}")


def _gather(client: object, state_path: Path) -> tuple[dict, dict, tuple[str, str] | None]:
    """Return (snapshot, state, refusal); refusal is (outcome, detail) for an exit-2 run."""
    try:
        cur = take_snapshot(client)
    except SpecUnavailable as exc:
        return {}, {}, ("fetch-failed", str(exc))
    state, fault = _read_state(state_path)
    if fault is not None:
        return cur, {}, ("state-unreadable", fault)
    prev = state.get("snapshot")
    old_key = _version_key(prev["version"]) if prev is not None else None
    if old_key is not None and _version_key(cur["version"]) < old_key:
        # S144-T-2855: a stale CDN edge, never posted as a "downgrade" fact.
        return cur, {}, ("fetch-failed", f"feed version {cur['version']} is older than the stored {prev['version']}")
    return cur, state, None


def _write_state(path: Path, state: dict) -> None:
    """Through core.polled_json (RM-258): per-writer scratch name, fsync, a
    bounded WinError 5 retry for a reader's share lock, scratch removed on
    failure. Bytes, so the file stays ASCII with LF line ends."""
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(path, (json.dumps(state, indent=1, sort_keys=True) + "\n").encode("ascii"))


def append_event(events_path: Path, record: dict) -> dict:
    """Default delivery: one JSON line appended to the tracking feed."""
    events_path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, sort_keys=True) + "\n"
    with events_path.open("a+b") as fh:
        # A last line torn by a crash mid-append gets a line break first, so the
        # new record is not glued onto the fragment and lost (S144-T-2858).
        if fh.seek(0, 2) > 0:
            fh.seek(-1, 2)
            if fh.read(1) != b"\n":
                line = "\n" + line
        fh.write(line.encode("ascii"))
    return {"ok": True, "detail": str(events_path.name)}


def run(
    *,
    apply: bool = False,
    client: Any = None,
    state_path: Path = STATE_PATH,
    events_path: Path = EVENTS_PATH,
    deliver: Optional[Callable[[dict], dict]] = None,
    now: Optional[str] = None,
) -> tuple[int, dict]:
    """Returns (exit_code, summary). 0 ok, 1 delivery failed, 2 spec or state unreadable."""
    if client is None:
        from lib.game_data.fetch import live_client

        client = live_client()
    summary: dict[str, Any] = {"dry_run": not apply}
    cur, state, refusal = _gather(client, state_path)
    if cur:
        summary["version"] = cur["version"]
    if refusal is not None:
        summary.update(outcome=refusal[0], detail=refusal[1])
        return 2, summary
    prev = state.get("snapshot")
    if prev is None:
        summary["outcome"] = "baseline"
        if apply:
            _write_state(state_path, {"snapshot": cur, "posted": {}})
        return 0, summary
    change = diff_snapshots(prev, cur)
    if change is None:
        summary["outcome"] = "nothing-new"
        return 0, summary
    marker = marker_of(change)
    summary.update(marker=marker, change=change)
    posted = dict(state.get("posted") or {})
    if marker in posted or marker in _tracked_markers(events_path):
        summary["outcome"] = "already-said"
        if apply:
            _write_state(state_path, {"snapshot": cur, "posted": posted})
        return 0, summary
    if not apply:
        summary["outcome"] = "would-post"
        return 0, summary
    stamp = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    record = {"marker": marker, "status": "open", "posted_at": stamp, "change": change}
    sink = deliver if deliver is not None else (lambda rec: append_event(events_path, rec))
    try:
        result = sink(record)
    except Exception as exc:  # noqa: BLE001 - a raising sink is a failed delivery
        result = {"ok": False, "detail": f"{exc.__class__.__name__}: {exc}"}
    if not (isinstance(result, dict) and result.get("ok") is True):
        summary.update(outcome="deliver-failed", detail=(result or {}).get("detail") if isinstance(result, dict) else None)
        return 1, summary
    posted[marker] = {"posted_at": stamp, "to_version": change["to_version"]}
    _write_state(state_path, {"snapshot": cur, "posted": posted})
    summary["outcome"] = "posted"
    return 0, summary


def _parse_args(argv: Optional[list[str]]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Game-data spec / patch watch (dry run unless --apply).")
    ap.add_argument("--apply", action="store_true", help="write state and post (the scheduled run passes this)")
    return ap.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    args = _parse_args(argv)
    code, summary = run(apply=args.apply)
    print(json.dumps({k: v for k, v in summary.items() if k != "change"}, sort_keys=True))
    if "change" in summary:
        print(json.dumps(summary["change"], indent=1, sort_keys=True))
    return code


if __name__ == "__main__":
    sys.exit(main())
