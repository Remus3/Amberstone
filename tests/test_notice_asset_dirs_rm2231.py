"""Guard (RM-2231): every tracked asset directory of third-party origin is named
in NOTICE, and no tracked raster directory is unclassified.

WHY
---
RC is Apache-2.0 and PUBLIC. NOTICE is the licence record an outsider reads
first. Until s200 it named data files (DDragon, CommunityDragon, Meraki, ...) but
not the image directories under ``data/icons``, ``web/icons`` and two test-fixture
folders, all of Riot origin. The s200 licence-gate enumeration
(``docs/AMBERSTONE_PUBLIC_APP.md`` section 2d) found seven directories NOTICE did
not name. This guard keeps the ledger of directories in this file and checks it
against NOTICE and against the git index.

THE THREE CLASSES (decision recorded 2026-12-19, RM-2231)
---------------------------------------------------------
- THIRD_PARTY_ASSET_DIRS: Riot-origin art or client captures. Each directory
  path must appear in NOTICE, and the directory must still hold at least
  ``min_files`` tracked files (a moved or emptied directory fails loudly instead
  of leaving a stale entry).
- OWN_WORK_ASSET_DIRS: RC's own drawings or screenshots of RC's own pages. They
  need no NOTICE line. ``assets/wards`` is eight flat 40x40 images of exactly
  five colours each (drawn, not captured); ``site/assets/screenshots`` are
  captures of the public-app renderer over SYNTHETIC demo data
  (``data/demo/README.md``) with initials, never Riot art.
- UNREVIEWED_RASTER_DIRS: raster-bearing directories nobody has measured yet.
  This set only SHRINKS: a new raster directory must be classified into one of
  the first two sets, not appended here.

EMPTY IS NEVER CLEAN
--------------------
Every enumeration here is anchored: the walker must reach at least
``_MIN_TRACKED_RASTER`` raster files, and each listed directory must reach its
own floor, so an empty walk (git absent, a wrong root) fails instead of passing.
"""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import pytest

from tests import _repo_walk

REPO_ROOT = _repo_walk.REPO_ROOT
NOTICE = REPO_ROOT / "NOTICE"

RASTER_PATTERNS = ("*.png", "*.jpg", "*.jpeg", "*.webp", "*.gif", "*.bmp")

# dir (repo-relative, forward slashes) -> minimum tracked raster files measured 2026-12-19
THIRD_PARTY_ASSET_DIRS: dict[str, int] = {
    "data/icons": 458,
    "web/icons/positions": 6,
    "web/icons/lobby": 1,
    "tests/fixtures/vision_template": 2,
    "tests/fixtures/tft_cv_ocr": 2,
}

OWN_WORK_ASSET_DIRS: dict[str, int] = {
    "assets/wards": 8,
    "site/assets/screenshots": 8,
}

# Measured 2026-12-19: raster files whose origin this row has not measured.
UNREVIEWED_RASTER_DIRS = frozenset({
    "assets/brand",
    "assets/brand/png",
    "docs/assets",
    "ops/audit",
})

# The cap on UNREVIEWED_RASTER_DIRS: pinned so "only shrinks" is enforced, not a comment.
_MAX_UNREVIEWED = 4

# 458 + 6 + 1 + 3 + 2 + 8 + 8 + 8 + 8 + 1 + 1 = 504 measured; a floor well below it.
_MIN_TRACKED_RASTER = 400


def _notice() -> str:
    return NOTICE.read_text(encoding="utf-8")


def _raster_by_dir() -> Counter:
    rels = [
        _repo_walk.relative_posix(p)
        for p in _repo_walk.repo_files(REPO_ROOT, RASTER_PATTERNS)
    ]
    return Counter(str(Path(r).parent.as_posix()) for r in rels)


def _under(counts: Counter, directory: str) -> int:
    prefix = directory + "/"
    return sum(n for d, n in counts.items() if d == directory or d.startswith(prefix))


@pytest.fixture(scope="module")
def counts() -> Counter:
    c = _raster_by_dir()
    total = sum(c.values())
    assert total >= _MIN_TRACKED_RASTER, (
        f"enumeration collapsed: only {total} tracked raster files; an empty "
        "walk must fail, not pass"
    )
    return c


def test_walker_not_vacuous() -> None:
    _repo_walk.self_check()


@pytest.mark.parametrize("directory", sorted(THIRD_PARTY_ASSET_DIRS))
def test_third_party_asset_dir_still_tracked(counts: Counter, directory: str) -> None:
    floor = THIRD_PARTY_ASSET_DIRS[directory]
    assert _under(counts, directory) >= floor, (
        f"{directory} holds fewer than {floor} tracked raster files: moved, emptied "
        "or the walk is vacuous - update this ledger, do not relax the floor silently"
    )


@pytest.mark.parametrize("directory", sorted(THIRD_PARTY_ASSET_DIRS))
def test_third_party_asset_dir_named_in_notice(directory: str) -> None:
    pattern = r"(?<![A-Za-z0-9_./-])" + re.escape(directory) + r"(?:/|\b)"
    assert re.search(pattern, _notice()), (
        f"NOTICE does not name the third-party-origin asset directory {directory!r}; "
        "add it with its source and terms to the THIRD-PARTY DATA section"
    )


@pytest.mark.parametrize("directory", sorted(OWN_WORK_ASSET_DIRS))
def test_own_work_asset_dir_still_tracked(counts: Counter, directory: str) -> None:
    assert _under(counts, directory) >= OWN_WORK_ASSET_DIRS[directory]


def test_every_raster_dir_is_classified(counts: Counter) -> None:
    classified = (
        set(THIRD_PARTY_ASSET_DIRS) | set(OWN_WORK_ASSET_DIRS) | set(UNREVIEWED_RASTER_DIRS)
    )

    def covered(d: str) -> bool:
        return any(d == c or d.startswith(c + "/") for c in classified)

    stray = sorted(d for d in counts if not covered(d))
    assert not stray, (
        "tracked raster directories with no provenance class: "
        f"{stray}. Measure the origin, then add each to THIRD_PARTY_ASSET_DIRS "
        "(and NOTICE) or OWN_WORK_ASSET_DIRS"
    )


def test_unreviewed_set_has_no_stale_entries(counts: Counter) -> None:
    gone = sorted(d for d in UNREVIEWED_RASTER_DIRS if _under(counts, d) == 0)
    assert not gone, f"UNREVIEWED_RASTER_DIRS names directories with no raster: {gone}"


def test_unreviewed_set_only_shrinks() -> None:
    assert len(UNREVIEWED_RASTER_DIRS) <= _MAX_UNREVIEWED, (
        f"UNREVIEWED_RASTER_DIRS has {len(UNREVIEWED_RASTER_DIRS)} entries, cap "
        f"{_MAX_UNREVIEWED}: the set may only shrink. Adding a directory means "
        "measuring its provenance and classifying it, not appending it here. "
        "Lower the cap when an entry is classified."
    )
