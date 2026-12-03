"""DDragon icon downloader.

Fetches PNG assets from:
  https://ddragon.leagueoflegends.com/cdn/<ver>/img/champion/<Name>.png
  https://ddragon.leagueoflegends.com/cdn/<ver>/img/spell/<SpellId>.png
  https://ddragon.leagueoflegends.com/cdn/<ver>/img/item/<itemId>.png
  https://ddragon.leagueoflegends.com/cdn/img/perk-images/Styles/<icon>      (runes - version-less)

Caches to ``data/icons/<kind>/<file>.png`` with atomic writes. Idempotent:
skips already-cached files unless ``force=True``.

Robustness contract (true-audit s144t448, S144-T-1629..1632): a name that is
unsafe on Windows is rejected, a malformed DDragon row is skipped with a
WARNING instead of ending the run, a failed write is one failed icon (logged,
counted as not downloaded), and only image extensions reach the cache.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

# RM-258: core.polled_json, not a hand-rolled `<dest>.tmp` + os.replace - a
# per-writer scratch name, a bounded retry on a transient WinError 5, and
# no scratch file left behind (LEDGER 1350 noted the old writer orphaned
# its `.tmp` whenever os.replace failed). Also RM-251 (b)'s re-roll here.
from core.polled_json import atomic_write_bytes as _atomic_write_bytes
from lib.ddragon import DDragon
from lib.http import HttpError, get_client
import string

logger = logging.getLogger("lib.icons")

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
ICONS_ROOT = _PROJECT_ROOT / "data" / "icons"

DDRAGON_CDN = "https://ddragon.leagueoflegends.com/cdn"

# S144-T-1629: characters Win32 refuses in a file name. ':' is the dangerous
# one - "Ahri.png:x" is not a new file but a hidden NTFS stream ON Ahri.png,
# and "C:x.png" is drive-relative; neither is a DDragon name.
_WIN_INVALID_CHARS = frozenset('<>:"|?*')
# DOS device names are reserved in every directory and with any extension
# ("CON.png", "nul.tar.png"); Win32 opens the device instead of a file.
_WIN_RESERVED_STEMS = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {"COM" + c for c in string.digits + chr(0xB9) + chr(0xB2) + chr(0xB3)}
    | {"LPT" + c for c in string.digits + chr(0xB9) + chr(0xB2) + chr(0xB3)}
)
# S144-T-1632: the cache holds icons only (the dashboard serves them as
# image/png); DDragon icon names are .png, art assets may be .jpg.
_IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg"})


def _safe_basename(img: str) -> str | None:
    """AUDIT 2026-04-28 (P-audit4-m01): defense-in-depth for DDragon icon
    filenames. A future Riot CDN regression - or an attacker who
    successfully MITMs DDragon (TLS bypass) - could return ``image.full``
    of ``../../../etc/x.png``. We accept ONLY a plain basename: no path
    separators, no leading dot, no drive letter.

    S144-T-1629 widened it to names that are unsafe on WINDOWS, whatever the
    host: any of ``<>:"|?*`` (':' covers NTFS streams and drive-relative
    names), a reserved DOS device stem (CON, PRN, AUX, NUL, COM0-9, LPT0-9,
    any case, any extension) and a trailing dot or space (Win32 strips it, so
    ``Ahri.png.`` would alias ``Ahri.png``).

    Returns the validated basename, or None to reject."""
    if not img or not isinstance(img, str):
        return None
    if "/" in img or "\\" in img:
        return None
    if img in (".", "..") or img.startswith("."):
        return None
    # Strip control chars + null bytes; reject if anything was stripped.
    cleaned = "".join(ch for ch in img if ch.isprintable() and ch != "\x00")
    if cleaned != img:
        return None
    if any(ch in _WIN_INVALID_CHARS for ch in img):
        return None
    if img.endswith((".", " ")):
        return None
    if img.split(".", 1)[0].rstrip(" ").upper() in _WIN_RESERVED_STEMS:
        return None
    # Final sanity: basename must equal input. With '/', '\' and ':' already
    # refused this holds on Windows and on the Linux CI alike; it stays as a
    # backstop should a later edit loosen the character checks above.
    if os.path.basename(img) != img:
        return None
    return img


def _row_image_full(meta: object) -> object:
    """``meta["image"]["full"]`` of one DDragon row, or None when the row is
    not shaped like one (S144-T-1630: a null / string / list row used to
    raise AttributeError and end the whole run)."""
    if not isinstance(meta, dict):
        return None
    image = meta.get("image")
    if not isinstance(image, dict):
        return None
    return image.get("full")


def _envelope_rows(data: object, kind: str) -> list[tuple[object, object]]:
    """The ``data`` mapping of a DDragon champion / summoner / item bundle as
    (key, row) pairs; [] with a WARNING when the envelope is not a dict
    carrying a dict ``data`` (S144-T-1630)."""
    rows = data.get("data") if isinstance(data, dict) else None
    if not isinstance(rows, dict):
        logger.warning("%s icons: DDragon bundle has no data mapping (%s) - "
                       "nothing downloaded", kind, type(data).__name__)
        return []
    return list(rows.items())


def _safe_relpath(rel: str | None) -> str | None:
    """Validate a MULTI-SEGMENT relative asset path (RM-359: rune icons).

    DDragon rune icons are referenced like
    ``perk-images/Styles/Domination/Electrocute/Electrocute.png``, so
    ``_safe_basename`` cannot be applied to the whole string - it rejects
    every separator and would reduce ``runes()`` to a permanent no-op.
    Instead require every SEGMENT to pass ``_safe_basename``, which rejects
    ``.``, ``..``, dotfiles, backslashes, control characters and drive
    prefixes wherever they appear in the path.

    This mirrors ``tools/ddragon_mirror_refresh.py:_safe_relpath``, the live
    twin that already guards the mirror refresh; only this library copy had
    been left without it.

    Returns the validated relative path, or None to reject.
    """
    if not rel or not isinstance(rel, str):
        return None
    if "\\" in rel or rel.startswith("/"):
        return None
    parts = rel.split("/")
    if not parts:
        return None
    for p in parts:
        if _safe_basename(p) is None:
            return None
    return "/".join(parts)


_IMAGE_MAGIC = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")


def _looks_like_image(body: bytes) -> bool:
    return bool(body) and body.startswith(_IMAGE_MAGIC)


class IconDownloader:
    def __init__(self, version: str | None = None) -> None:
        self._client = get_client()
        self._dd = DDragon(version=version)
        self._version = self._dd.version

    @property
    def version(self) -> str:
        return self._version

    def _download(self, url: str, target: Path, force: bool) -> bool:
        # S144-T-1632: only image files land in the icon cache, checked
        # before the fetch so a refused name costs no request.
        if target.suffix.lower() not in _IMAGE_SUFFIXES:
            logger.warning("icon %s: refusing non-image file name %r",
                           url, target.name)
            return False
        # S144-T-1631: is_file, not exists - a DIRECTORY squatting on the
        # icon name is not a cached icon; the write below fails and is logged.
        if target.is_file() and not force:
            return False
        try:
            resp = self._client.get(url)
        except HttpError as e:
            logger.warning("icon %s: %s", url, e)
            return False
        if resp.status != 200:
            logger.warning("icon %s: HTTP %d", url, resp.status)
            return False
        # RM-373: a 200 is not proof of an image - an error page or an
        # interstitial would be written over a good icon (force=True path).
        # Judge the BYTES before the write; DDragon icons are PNG (JPEG
        # tolerated for art assets). Binary payload, so magic bytes - not the
        # lib/scrapers HTML marker list.
        if not _looks_like_image(resp.body):
            logger.warning("icon %s: 200 body is not an image (%d bytes) - "
                           "keeping the existing file", url, len(resp.body))
            return False
        # S144-T-1631: a failed write (PermissionError, a directory at the
        # target, disk full, a name the filesystem refuses) is ONE failed icon,
        # logged, not an exception that ends the run. Only OSError: anything
        # else is a bug and still raises.
        try:
            _atomic_write_bytes(target, resp.body)
        except OSError as e:
            logger.warning("icon %s: write failed for %s: %s", url, target.name, e)
            return False
        return True

    def _bundle(self, data: object, kind: str, force: bool) -> int:
        """Download every icon of one champion / spell / item bundle."""
        out = ICONS_ROOT / kind
        out.mkdir(parents=True, exist_ok=True)
        n = 0
        for key, meta in _envelope_rows(data, kind):
            img = _row_image_full(meta)
            bn = _safe_basename(img) if isinstance(img, str) else None
            if not bn:
                if img:
                    logger.warning("rejecting suspicious %s icon name %r for %s",
                                   kind, img, key)
                elif not isinstance(meta, dict) or not isinstance(meta.get("image"), dict):
                    logger.warning("skipping malformed %s row %r (%s)",
                                   kind, key, type(meta).__name__)
                continue
            url = f"{DDRAGON_CDN}/{self._version}/img/{kind}/{bn}"
            if self._download(url, out / bn, force):
                n += 1
        return n

    def champions(self, force: bool = False) -> int:
        return self._bundle(self._dd.champions(), "champion", force)

    def spells(self, force: bool = False) -> int:
        return self._bundle(self._dd.summoner_spells(), "spell", force)

    def items(self, force: bool = False) -> int:
        return self._bundle(self._dd.items(), "item", force)

    def _rune_icon(self, icon: object, out: Path, force: bool, what: str) -> bool:
        if not icon:
            return False
        rel = _safe_relpath(icon) if isinstance(icon, str) else None
        if not rel:
            logger.warning("rejecting suspicious %s icon path %r", what, icon)
            return False
        url = f"{DDRAGON_CDN}/img/{rel}"
        return self._download(url, out / Path(rel).name, force)

    def runes(self, force: bool = False) -> int:
        data = self._dd.runes()
        out = ICONS_ROOT / "rune"
        out.mkdir(parents=True, exist_ok=True)
        if not isinstance(data, list):
            logger.warning("rune icons: DDragon runesReforged is not a list (%s) "
                           "- nothing downloaded", type(data).__name__)
            return 0
        n = 0
        # S144-T-1630: every level is shape-checked; a malformed tree, slot or
        # rune is skipped, never an AttributeError out of the run.
        for tree in data:
            if not isinstance(tree, dict):
                logger.warning("skipping malformed rune tree (%s)", type(tree).__name__)
                continue
            if self._rune_icon(tree.get("icon"), out, force, "rune tree"):
                n += 1
            slots = tree.get("slots")
            for slot in slots if isinstance(slots, list) else ():
                runes = slot.get("runes") if isinstance(slot, dict) else None
                for rune in runes if isinstance(runes, list) else ():
                    icon = rune.get("icon") if isinstance(rune, dict) else None
                    if self._rune_icon(icon, out, force, "rune"):
                        n += 1
        return n


def download_all(force: bool = False, version: str | None = None) -> dict:
    dl = IconDownloader(version=version)
    return {
        "version": dl.version,
        "champions": dl.champions(force=force),
        "spells": dl.spells(force=force),
        "items": dl.items(force=force),
        "runes": dl.runes(force=force),
    }
