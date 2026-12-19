"""S144-P-920 - what NOTICE says about the tree is pinned against the tree.

NOTICE is the licence record an outsider reads first, and it states facts about
files: which paths exist, which scraped snapshots are tracked, which are not, how
big the replay fixture is. Name and count tests exist for its font and TFT
sections; the rest was prose with no join to the tree. Measured 2026-11-14:

- NOTICE says the external augment snapshots are gitignored, and the reader
  (``core/augment_external_source.py``) writes one per mode in ``_ENDPOINTS`` -
  ``mayhem`` AND ``arena`` - but ``.gitignore`` named only the mayhem file, so the
  arena snapshot a live ARENA game writes sat untracked-but-not-ignored, one
  ``git add`` from redistributing a vendor's dataset.
- ``ops/audit/lolmath_ds_sweep/.gitignore`` held ONE line with a literal
  backslash-n between the patterns and a CRLF end, so it matched nothing it named.

This file pins each claim to a check against git or the tree. It asks git, not the
filesystem, where tracking is the question.
"""
from __future__ import annotations

import fnmatch
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
_GIT = shutil.which("git")
NOTICE = REPO_ROOT / "NOTICE"
SWEEP_DIR = "ops/audit/lolmath_ds_sweep"
FIXTURE_DIR = REPO_ROOT / "tests" / "fixtures" / "game_data_replay"

pytestmark = pytest.mark.skipif(_GIT is None, reason="git not on PATH: COULD-NOT-CHECK")


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [_GIT, *args], cwd=REPO_ROOT, capture_output=True, text=True, check=False, timeout=60
    )


def _tracked() -> list[str]:
    proc = _git("ls-files")
    assert proc.returncode == 0, proc.stderr[-300:]
    return [line for line in proc.stdout.splitlines() if line]


def _notice() -> str:
    return NOTICE.read_text(encoding="utf-8")


def _bullet(start: str) -> str:
    """The NOTICE bullet whose first line starts ``* <start>`` (to the next bullet or rule)."""
    text = _notice()
    m = re.search(r"^\* " + re.escape(start) + r".*?(?=^\* |^={5,}|\Z)", text, re.S | re.M)
    assert m, f"NOTICE has no bullet starting {start!r}"
    return m.group(0)


def _ignored(rel: str) -> bool:
    # --no-index: answer from the ignore rules alone, an index entry cannot mask a missing rule.
    proc = _git("check-ignore", "-q", "--no-index", "--", rel)
    assert proc.returncode in (0, 1), proc.stderr[-300:]
    return proc.returncode == 0


# --- the external augment snapshots are gitignored, for EVERY mode the reader fetches ----------

def _modes() -> list[str]:
    from core import augment_external_source as ext

    modes = sorted(ext._ENDPOINTS)
    assert {"mayhem", "arena"} <= set(modes), modes  # anchored: an empty list must not pass
    return modes


def test_notice_says_the_augment_snapshots_are_gitignored_and_not_cached_in_the_repo():
    flat = " ".join(_bullet("An external augment-statistics endpoint").split())
    assert "core/augment_external_source.py" in flat
    assert "gitignored" in flat


def test_every_fetched_mode_has_its_snapshot_ignored():
    patch = "16.99.1"  # any patch directory: the rule is a glob over it
    unignored = [
        m for m in _modes() if not _ignored(f"data/daemon_slayer/{patch}/{m}_augment_stats.json")
    ]
    assert unignored == [], (
        f"NOTICE promises the external augment snapshots are gitignored; these modes' "
        f"snapshots are not: {unignored}"
    )


def test_no_augment_snapshot_is_tracked():
    tracked = [p for p in _tracked() if p.endswith("_augment_stats.json")]
    assert tracked == [], tracked


# --- the lolmath directory: NOTICE splits it into third-party snapshots and our own work -----------

def _sweep_split() -> tuple[set[str], set[str]]:
    """(named third-party snapshots, named own-work data files) read from the NOTICE bullet."""
    block = _bullet("lolmath")
    names = re.findall(r"`([^`]+)`", block)
    paragraphs = block.split("\n\n")
    third = next(p for p in paragraphs if "build-order snapshots scraped" in p)
    head, _, rest = third.partition("The rest of that directory")
    assert rest, "NOTICE no longer carries the 'rest of that directory' sentence"
    own = {n for n in re.findall(r"`([^`]+)`", rest) if "." in n}
    scraped = {n for n in re.findall(r"`([^`]+)`", head) if "." in n}
    assert names and scraped and own
    return scraped, own


def test_the_scraped_files_notice_names_are_tracked_and_the_own_data_files_too():
    scraped, own = _sweep_split()
    tracked = set(_tracked())
    for name in sorted(scraped | own):
        assert f"{SWEEP_DIR}/{name}" in tracked, f"NOTICE names {name} but it is not tracked"


def test_nothing_else_in_the_sweep_directory_is_data_or_a_log():
    """The 'rest of that directory is our own work' sentence holds only while every other tracked
    file is source (scraper, probe, harness) - a new scraped .json / .log would be third-party data
    the sentence licenses as Apache."""
    scraped, own = _sweep_split()
    allowed_data = scraped | own
    stray = []
    for rel in _tracked():
        if not rel.startswith(SWEEP_DIR + "/"):
            continue
        name = rel[len(SWEEP_DIR) + 1:]
        if name in allowed_data or name == ".gitignore":
            continue
        if not name.endswith((".py", ".mjs")):
            stray.append(name)
    assert stray == [], f"tracked data/log files NOTICE does not classify: {stray}"


def test_the_parity_file_holds_overlap_counts_only():
    """NOTICE: g7_comp_parity.json is 'an RC parity measurement holding overlap counts only'."""
    doc = json.loads((REPO_ROOT / SWEEP_DIR / "g7_comp_parity.json").read_text(encoding="utf-8"))
    rows = doc["rows"]
    assert len(rows) > 100  # anchored on the real file
    for row in rows:
        assert set(row) == {"champ", "frontline_heavy", "burst_heavy", "poke", "mixed"}, row
        assert all(isinstance(row[k], int) for k in row if k != "champ"), row
    for key, val in doc.items():
        assert not (isinstance(val, str) and ("item" in key or "build" in key)), key


def test_the_sweep_directorys_own_gitignore_is_real_lines():
    path = REPO_ROOT / SWEEP_DIR / ".gitignore"
    # core.autocrlf may hand a Windows checkout CRLF; the blob is LF (the tracked-blob LF guard
    # covers that), so compare on LF-normalised bytes.
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    assert b"\\n" not in raw, "a literal backslash-n: the patterns are one unmatched line"
    assert b"\r" not in raw, "a stray CR inside a line"
    assert raw.endswith(b"\n")
    lines = raw.decode("ascii").splitlines()
    assert {"node_modules/", "__pycache__/", "*.pyc"} <= set(lines), lines
    assert _ignored(f"{SWEEP_DIR}/node_modules/x")
    assert _ignored(f"{SWEEP_DIR}/__pycache__/x.pyc")


# --- the replay fixture NOTICE sizes: five champions, two items, recorded 2026-10-04 ------------------

def _entities(name: str) -> list[str]:
    doc = json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8"))
    return sorted((doc["data"] if "data" in doc and "type" in doc else doc).keys())


def test_the_fixture_has_the_five_champions_and_two_items_notice_counts():
    flat = " ".join(_bullet("The Riot-aliased League of Legends wiki").split())
    assert "(five champions, two items)" in flat
    assert "recorded 2026-10-04" in flat
    champs = ["ddragon_champion.json", "ddragon_champion_16.18.1.json", "meraki_champions.json"]
    items = ["ddragon_item.json", "ddragon_item_16.18.1.json", "meraki_items.json"]
    for name in champs:
        assert len(_entities(name)) == 5, name
    for name in items:
        assert len(_entities(name)) == 2, name
    index = json.loads((FIXTURE_DIR / "_index.json").read_text(encoding="utf-8"))
    assert "Recorded 2026-10-04" in index["_doc"]


# --- every path NOTICE backticks resolves --------------------------------------------------------------

# Runtime / gitignored locations NOTICE names on purpose: ignored, never tracked.
_IGNORED_ON_PURPOSE = ("data/tft/icon_cache/",)
# Directories named as a whole: some tracked file lives under each.
_DIR_TOKENS = (
    "data/", "tools/", "tests/fixtures/game_data_replay/", "ops/audit/lolmath_ds_sweep/",
    # RM-2231: the image directories NOTICE names under "Riot game art" (and the two it
    # names as RC's own work); tests/test_notice_asset_dirs_rm2231.py owns that ledger.
    "data/icons/", "web/icons/positions/", "web/icons/lobby/", "tests/fixtures/vision_template/",
    "tests/fixtures/tft_cv_ocr/", "assets/wards/", "site/assets/screenshots/",
)


def _path_tokens() -> list[str]:
    out = []
    for tok in re.findall(r"`([^`\n]+)`", _notice()):
        if "/" in tok or tok.endswith((".py", ".json", ".html", ".txt", ".log")):
            out.append(tok)
    return out


def test_every_path_notice_backticks_exists_or_is_ignored_on_purpose():
    tokens = _path_tokens()
    assert len(tokens) > 15  # anchored: an empty extraction must not pass
    tracked = _tracked()
    sweep_files = {p[len(SWEEP_DIR) + 1:] for p in tracked if p.startswith(SWEEP_DIR + "/")}
    missing = []
    for tok in tokens:
        if tok in _IGNORED_ON_PURPOSE:
            assert _ignored(tok + "x"), f"{tok} is named as runtime-only but is not ignored"
            assert not any(p.startswith(tok) for p in tracked), f"{tok} has tracked files"
            continue
        if tok in _DIR_TOKENS:
            if not any(p.startswith(tok) for p in tracked):
                missing.append(tok)
            continue
        if tok in sweep_files:  # NOTICE names the sweep directory's files bare
            continue
        pattern = re.sub(r"<[A-Za-z]+>", "*", tok)
        if not any(fnmatch.fnmatchcase(p, pattern) for p in tracked):
            missing.append(tok)
    assert missing == [], f"NOTICE backticks paths no tracked file matches: {missing}"
