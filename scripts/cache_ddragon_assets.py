"""Pull item + champion icons from DDragon CDN into web/data/ddragon/<ver>/
so the dashboard never depends on the CDN during a live match.

Run idempotently: an icon already present AS AN IMAGE (PNG / JPEG magic) is
skipped; a file at the icon path that is not an image - an HTML error page or
a captive-portal body an older run wrote - is fetched again (S144-T-1252).
Total download is ~5-10 MB on a cold run.

Exit status: 0 when every icon is mirrored, 1 when any icon failed or was
skipped (unsafe name, malformed row), so a caller can tell a partial mirror
from a complete one (S144-T-1256). A malformed _index.json, item.json or
champion.json raises ValueError before any directory is created or any
request is made.
"""
from __future__ import annotations

import http.client
import json
import re
import sys
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request

ROOT = Path(__file__).resolve().parent.parent
VERSION_DIR = ROOT / "data" / "meta_build" / "ddragon"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
# RM-379: the RM-359 filename validator, applied before every join below.
# RM-373: the PNG / JPEG magic check the live icon downloader already applies.
from lib.icons.downloader import _looks_like_image, _safe_basename  # noqa: E402
# RM-1130: per-writer scratch, fsync and a bounded WinError 5 retry. The
# RC-DDragonMirror task (tools/ddragon_mirror_refresh.py) writes the same
# web/data/ddragon/<ver>/img/ tree through the same helper.
from core.polled_json import atomic_write_bytes  # noqa: E402
# RM-1441 (ruling 51): every icon GET opens through the consent opener, so a
# Data Dragon url answering 3xx into the League wiki host is refused before a
# wiki socket opens (urlopen's default opener followed it with no consent).
from lib.wiki_consent import WikiFetchRefused, open_consented  # noqa: E402

# RM-372: the same shape as tools/ddragon_mirror_refresh.py VERSION_RE /
# validate_version (fullmatch, so a trailing newline is refused). Kept local
# because this script runs as `python scripts/...` with no repo root on
# sys.path; tests/test_cache_ddragon_assets_version_rm372.py pins agreement.
_VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")

# S144-T-1255: an icon name is both a url path segment and a filename. Plain
# ASCII word characters only, so no '?', '#', '%' or space can make the url
# and the file disagree, and no character Windows refuses in a filename.
# Every item and champion image.full DDragon 16.22.1 ships matches (measured).
_ICON_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*\.(?:png|jpg|jpeg)",
                           re.IGNORECASE | re.ASCII)

# S144-T-1253: one DDragon item / champion icon is a few KB. The read is
# bounded so a hostile or broken origin cannot stream an unbounded body into
# memory; an oversize body is refused, not truncated.
MAX_ICON_BYTES = 2 * 1024 * 1024

_BASE_URL = "https://ddragon.leagueoflegends.com/cdn/{version}/img"
_KINDS = (("item", "item.json"), ("champion", "champion.json"))
# HTTP statuses worth a retry; any other 4xx (a removed icon) is permanent.
_RETRYABLE_4XX = (408, 429)


def is_valid_version(version) -> bool:
    return (isinstance(version, str) and not isinstance(version, bool)
            and _VERSION_RE.fullmatch(version) is not None)


def latest_version() -> str:
    """`latest_pulled` from `_index.json`, validated BEFORE it is joined into
    any path (RM-372): main() turns it into two created directories, and a
    hand-edit, a third writer or an old backup could carry `../..` or a
    non-version string. Raises ValueError rather than creating anything."""
    idx = json.loads((VERSION_DIR / "_index.json").read_text(encoding="utf-8"))
    version = idx.get("latest_pulled") if isinstance(idx, dict) else None
    if not is_valid_version(version):
        raise ValueError(
            f"refusing unsafe DDragon version {version!r} from _index.json - "
            "expected <major>.<minor>.<patch>")
    return version


def icon_name(raw) -> str | None:
    """The validated icon filename, or None. RM-379's ``_safe_basename``
    (separators, dot names, control characters, drive prefixes) AND the
    S144-T-1255 plain-name shape."""
    name = _safe_basename(raw) if isinstance(raw, str) else None
    if name is None or _ICON_NAME_RE.fullmatch(name) is None:
        return None
    return name


def is_cached(dest: Path) -> bool:
    """True only when ``dest`` is a readable file that starts with image
    magic. A missing path, a directory or a non-image file is not cached."""
    try:
        with Path(dest).open("rb") as f:
            head = f.read(8)
    except OSError:
        return False
    return _looks_like_image(head)


def fetch(url: str, dest: Path, *, retries: int = 2, timeout: float = 6.0) -> bool:
    """Download one icon to ``dest``. True = a new icon was written; False =
    already cached, or failed (one stderr line says which and why).

    Transport errors (any OSError - URLError, TimeoutError, a reset or TLS
    failure - and http.client.HTTPException such as IncompleteRead or
    RemoteDisconnected) and 5xx / 408 / 429 are retried with backoff; any
    other 4xx, a wiki refusal, an oversize body and a non-image body are
    final. A write failure (atomic_write_bytes exhausting its retry) raises:
    a disk that refuses one icon refuses the rest."""
    if is_cached(dest):
        return False
    for attempt in range(retries + 1):
        try:
            req = Request(url, headers={"User-Agent": "amberstone-asset-cache/1"})
            with open_consented(req, timeout=timeout) as r:
                body = r.read(MAX_ICON_BYTES + 1)
        except WikiFetchRefused as e:
            # Not a transient network error: never retried, no file written;
            # one failed icon, and the run moves on like any other failure.
            sys.stderr.write(f"refused {url}: {e}\n")
            return False
        except HTTPError as e:
            e.close()
            if e.code < 500 and e.code not in _RETRYABLE_4XX:
                sys.stderr.write(f"fail {url}: {e}\n")
                return False
            error: Exception = e
        except (OSError, http.client.HTTPException) as e:
            error = e
        else:
            if len(body) > MAX_ICON_BYTES:
                sys.stderr.write(
                    f"refused {url}: body too large (> {MAX_ICON_BYTES} bytes)\n")
                return False
            if not _looks_like_image(body):
                sys.stderr.write(
                    f"refused {url}: not an image ({len(body)} bytes, no PNG / JPEG magic)\n")
                return False
            atomic_write_bytes(dest, body)
            return True
        if attempt == retries:
            sys.stderr.write(f"fail {url}: {error}\n")
            return False
        time.sleep(0.5 * (attempt + 1))
    return False


def _load_rows(path: Path, kind: str) -> dict:
    doc = json.loads(path.read_text(encoding="utf-8"))
    rows = doc.get("data") if isinstance(doc, dict) else None
    if not isinstance(rows, dict):
        raise ValueError(f"{kind}: {path.name} has no 'data' object - "
                         "refusing a malformed DDragon envelope")
    return rows


def _mirror_kind(kind: str, rows: dict, base: str, dst_dir: Path) -> dict:
    stats = {"total": 0, "new": 0, "cached": 0, "failed": 0, "skipped": 0}
    for key, info in rows.items():
        stats["total"] += 1
        if not isinstance(info, dict):
            sys.stderr.write(f"skip {kind} {key}: row is not an object\n")
            stats["skipped"] += 1
            continue
        image = info.get("image")
        raw = image.get("full") if isinstance(image, dict) else None
        name = icon_name(raw or f"{key}.png")
        if name is None:  # RM-379 / S144-T-1255: a hostile name is never a path
            sys.stderr.write(f"skip {kind} {key}: unsafe image.full\n")
            stats["skipped"] += 1
            continue
        dst = dst_dir / name
        if is_cached(dst):
            stats["cached"] += 1
        elif fetch(f"{base}/{kind}/{name}", dst):
            stats["new"] += 1
        else:
            stats["failed"] += 1
    return stats


def main() -> int:
    version = latest_version()
    src_dir = VERSION_DIR / version
    dst_root = ROOT / "web" / "data" / "ddragon" / version
    # Validate both envelopes before the first request or directory.
    rows = {kind: _load_rows(src_dir / fname, kind) for kind, fname in _KINDS}
    base = _BASE_URL.format(version=version)

    print(f"version={version}")
    incomplete = False
    for kind, _fname in _KINDS:
        s = _mirror_kind(kind, rows[kind], base, dst_root / "img" / kind)
        incomplete = incomplete or bool(s["failed"] or s["skipped"])
        print(f"  {kind:10} total={s['total']:4}  new={s['new']}  "
              f"cached={s['cached']}  failed={s['failed']}  skipped={s['skipped']}")
    return 1 if incomplete else 0


if __name__ == "__main__":
    sys.exit(main())
