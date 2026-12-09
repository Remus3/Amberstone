"""S144-P-954 - the claims in ``docs/RENAME_SWEEP_AMBERSTONE.md`` are pinned against the tree.

The page is the 2026-08-11 plan for the product rename. Read against the tree (2026-11-14) it was stale in six places:
its Status said "Tiers 1-3 not started" although Tier 1 landed the same day; a paragraph still called the GitHub repo
rename and the updater-feed move "STILL OPERATOR-GATED" although both ran (the guard test says so and
``publish.repo`` reads the new slug); the Tier-0 table said the disclaimer "does not exist today" although
``README.md`` carries it; it sent the HEXCORE pages through a mini-sweep although both were deleted on 2026-09-14; its
verification list named ``tools/ds_share_sync.py`` which left with the ``Share/`` package; and it cited
``electron-builder.yml`` and ``package.json`` by line, every cite wrong.

``tests/test_rename_amberstone_guard.py`` already guards the Tier-0 files and the named Tier-1 header files. This file
binds what the page states about the tree. Pinned here, every value read from the tree and never from the page:
  * the page carries no ``file:NNN`` line cite;
  * the Status section exists, names this id and this file, and says Tier 0 and Tier 1 are done;
  * the stale phrases are gone from the page;
  * every backticked repo path resolves, apart from the ones the page names as GONE (which must not resolve) and runtime state;
  * the updater feed, ``appId``, ``productName``, the README disclaimer and ``tools/ci_watchdog.py`` read the new name;
  * the two guard exemptions the page calls deleted are absent from the guard test's code;
  * the ledger entry the page cites exists and names the four commit ids;
  * the old-name residue the page recites is a ceiling: the count and file count measured over the tracked tree may
    fall but never rise (the carve-out set is the page's own, read here as a constant).
"""
from __future__ import annotations

import json
import re

import pytest

from tests._repo_walk import REPO_ROOT, tracked_relpaths

_DOC = "docs/RENAME_SWEEP_AMBERSTONE.md"
_TEXT = (REPO_ROOT / _DOC).read_text(encoding="utf-8")
_SELF = "tests/test_rename_sweep_doc_claims_s144p954.py"
_GUARD = "tests/test_rename_amberstone_guard.py"
# Built from pieces so this file never carries the old product name itself (it would count against its own ceiling).
_OLD_NAME_RE = re.compile("riot" + "[ _-]?" + "commander", re.IGNORECASE)
_CARVE_OUT_PREFIXES = ("docs/_archive/", "agents/agent6_auditor/reports/")
_CARVE_OUT_FILES = frozenset({"docs/LEDGER.md", "docs/history_notes.md", "docs/ROADMAP_HISTORY.md"})
_GONE = ("docs/HEXCORE.html", "docs/HEXCORE_offline.html", "tools/ds_share_sync.py", "tests/test_hexcore_offline_dust.py")
# Runtime state (gitignored) and the glob shorthand the page uses for the two HEXCORE pages.
_NOT_TRACKED = frozenset({"ops/runtime/health.json"})
_MAX_SCAN_BYTES = 8_000_000


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _status() -> str:
    m = re.search(r"^## Status \(.*?\)\n(.*?)^---$", _TEXT, re.S | re.M)
    assert m, "the page has lost its Status section"
    return " ".join(m.group(1).split())


def test_the_page_carries_no_line_cite():
    hits = re.findall(r"[\w/.-]+\.(?:py|md|js|css|mjs|json|html|ps1|yml|bat):\d+", _TEXT)
    assert not hits, f"the page cites file:line (cite by symbol or key): {hits}"
    assert not re.findall(r"(?<!\w)[A-Za-z_]\w*:\d{2,4}\b", _TEXT), "a symbol:line cite is back"


def test_the_status_section_names_this_id_and_its_pin():
    heading = re.search(r"^## Status \(.*?\)$", _TEXT, re.M)
    assert heading and "S144-P-954" in heading.group(0)
    status = _status()
    assert _SELF in status
    assert (REPO_ROOT / _SELF).is_file()
    for needle in ("Tier 0: EXECUTED", "Tier 1: LANDED", "Tier 2: DEFERRED", "Tier 3: DO NOT", "HEXCORE", "ds_share_sync"):
        assert needle in status, f"the Status lost {needle!r}"


def test_the_stale_phrases_are_gone():
    assert "Tiers 1-3 not started" in _status(), "the Status must name the claim it retires, once"
    body = _TEXT.split("\n---\n", 1)[1]
    for stale in (
        "TIER 0 EXECUTED 2026-08-11** (except",
        "**STILL OPERATOR-GATED, and they must move together:**",
        "Both are deliberately left pointing at the old slug",
        "(ADD, does not exist today)",
        "now 8 passed / 16 subtests",
        "`_LIVE_HALF_DIGEST` re-pinned",
        "electron-builder.yml:35-36",
        "electron-builder.yml:16",
        "package.json:4",
    ):
        assert stale not in body, f"stale phrase is back: {stale!r}"
    assert "`tools/ds_share_sync.py --check`; that tool left" in body


def test_every_backticked_repo_path_resolves():
    paths = set(re.findall(
        r"`((?:core|tools|docs|tests|data|config|ops|web|scripts|rc-shell|agents|\.github)/[\w./*-]+"
        r"\.(?:py|md|json|js|ps1|yml|html|bat))`", _TEXT))
    paths.update(re.findall(r"`(README\.md|atlas\.html)`", _TEXT))
    assert len(paths) >= 12, f"path extraction went vacuous: {sorted(paths)}"
    missing = sorted(p for p in paths
                     if p not in _GONE and p not in _NOT_TRACKED and "*" not in p and not (REPO_ROOT / p).is_file())
    assert not missing, f"the page names paths that do not exist: {missing}"


@pytest.mark.parametrize("rel", _GONE)
def test_the_files_the_page_calls_gone_are_gone(rel):
    assert not (REPO_ROOT / rel).exists(), f"{rel} is back, so the page's GONE claim is false"
    assert rel in _TEXT, f"the page stopped naming {rel}"


def test_the_hexcore_offline_test_became_the_atlas_test():
    assert (REPO_ROOT / "tests/test_atlas_dust.py").is_file()
    assert not (REPO_ROOT / "tests/test_hexcore_offline_dust.py").exists()
    assert (REPO_ROOT / "atlas.html").is_file()


def test_the_updater_feed_and_the_install_identity_read_the_new_name():
    yml = _read("rc-shell/electron-builder.yml")
    assert re.search(r"^\s+owner: Remus3$", yml, re.M)
    assert re.search(r"^\s+repo: Amberstone$", yml, re.M)
    assert "appId: com.amberstone.shell" in yml
    assert re.search(r"^productName: Amberstone$", yml, re.M)  # s185 C38 dropped " Shell"
    pkg = json.loads(_read("rc-shell/package.json"))
    assert pkg["author"] == "Amberstone" and pkg["description"].startswith("Amberstone ")
    assert 'REPO = "Remus3/Amberstone"' in _read("tools/ci_watchdog.py")


def test_the_disclaimer_and_the_h1_exist():
    readme = _read("README.md")
    assert readme.startswith("# Amberstone")
    # s185: the README carries Riot's boilerplate verbatim ("isn't endorsed").
    assert re.search(r"^.*Amberstone (?:is not|isn't) endorsed by Riot Games.*$", readme, re.M)


def test_the_guard_exemptions_the_page_calls_deleted_are_not_code():
    code = [ln for ln in _read(_GUARD).splitlines() if not ln.lstrip().startswith("#")]
    joined = "\n".join(code)
    for name in ("_GITHUB_URL_RE", "_PUBLISH_SLUG_RE"):
        assert name in _TEXT
        assert name not in joined, f"{name} is code again, so the page's 'deleted' claim is false"
    assert "TIER1_HEADER_FILES" in joined and "TIER1_HEADER_FILES" in _TEXT


def test_the_ledger_entry_the_page_cites_names_the_four_commits():
    entry = next((ln for ln in _read("docs/LEDGER.md").splitlines() if ln.startswith("1239. DONE")), None)
    assert entry, "LEDGER entry 1239 is gone"
    assert "the product rename" in entry
    for sha in ("48710a4a", "0cabf0ee", "4e1f91ab"):
        assert sha in entry, f"LEDGER 1239 no longer names {sha}"
    for sha in ("0cabf0ee", "4e1f91ab", "d3f49e945b", "86f124a6fe"):
        assert f"`{sha}`" in _TEXT, f"the page stopped citing {sha}"
    assert "142 hits / 95 files" in entry


def _residue() -> tuple[int, int]:
    tracked = tracked_relpaths()
    assert tracked is not None and len(tracked) > 500, "no tracked-file list; the census would be vacuous"
    hits = files = scanned = 0
    for rel in sorted(tracked):
        if rel.startswith(_CARVE_OUT_PREFIXES) or rel in _CARVE_OUT_FILES:
            continue
        path = REPO_ROOT / rel
        if not path.is_file() or path.stat().st_size > _MAX_SCAN_BYTES:
            continue
        scanned += 1
        n = len(_OLD_NAME_RE.findall(path.read_bytes().decode("utf-8", errors="ignore")))
        if n:
            hits += n
            files += 1
    assert scanned > 500, f"only {scanned} files scanned; the census went vacuous"
    return hits, files


def test_the_old_name_residue_is_a_ceiling_the_page_recites():
    m = re.search(r"Residue measured [\d-]+: (\d+)\s+occurrences .*? in (\d+) tracked files", _status())
    assert m, "the Status stopped reciting the residue figures"
    ceil_hits, ceil_files = int(m.group(1)), int(m.group(2))
    hits, files = _residue()
    assert hits <= ceil_hits, f"{hits} old-name occurrences, ceiling {ceil_hits}: a new one landed outside the carve-out"
    assert files <= ceil_files, f"{files} files carry the old name, ceiling {ceil_files}"
    # A residue that has fallen a long way means the page undersells the sweep: restate it.
    assert hits >= ceil_hits // 2, f"only {hits} left against {ceil_hits} recited: update the Status figures"


def test_the_residue_scanner_is_live():
    assert _OLD_NAME_RE.search("the " + "Riot" + " " + "Commander" + " shell")
    assert _OLD_NAME_RE.search("riot" + "-" + "commander")
    assert _OLD_NAME_RE.search("Riot" + "Commander")
    assert _OLD_NAME_RE.search("riot" + "_" + "commander")
    assert not _OLD_NAME_RE.search("Riot Games")
    assert not _OLD_NAME_RE.search("commander of riot")
