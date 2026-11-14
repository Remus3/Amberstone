"""S144-P-937 - the claims in ``docs/SKINS_CHROMAS.md`` are pinned against the code, the ROADMAP and the tree.

The page said the UI was "not built (see ROADMAP row text in the s156 report)", a pointer to a report that is not in the
repo, and said the CDragon chroma cache is "fetched at runtime" though nothing calls ``refresh_cdragon_cache``. It also
left out the https-final rule, the size cap and the keep-the-cache rule the s144 true-audit added. Pinned here, each
value read from the files and never from the doc:
  * the Status section names the open follow-up ids and each is a real open ROADMAP row;
  * ``refresh_cdragon_cache`` has no production caller (the doc says so; a caller makes the claim false);
  * the cache path, the URL scheme, the timeout and the cap the page states are the code's;
  * the cache file is gitignored and no skins asset is tracked;
  * the route payload keys and the 1-40 slug rule match the code;
  * the two test files the page cites exist.
"""
from __future__ import annotations

import re
import subprocess

from core import skins
from dashboard import routes_skins
from tests._repo_walk import REPO_ROOT

_DOC = REPO_ROOT / "docs" / "SKINS_CHROMAS.md"
_TEXT = _DOC.read_text(encoding="utf-8")


def _status() -> str:
    m = re.search(r"^Status:.*$", _TEXT, re.M)
    assert m, "the page has no Status line"
    return m.group(0)


def test_status_names_the_open_follow_ups_and_each_is_an_open_roadmap_row():
    ids = set(re.findall(r"RM-\d{4}", _status()))
    assert ids == {"RM-2058", "RM-2059", "RM-2060", "RM-2061"}
    roadmap = (REPO_ROOT / "ROADMAP.md").read_text(encoding="utf-8")
    assert "RM-2058..RM-2081" in roadmap  # the range row that carries all four
    backlog = (REPO_ROOT / "BACKLOG.md").read_text(encoding="utf-8")
    for rid in sorted(ids):
        assert re.search(rf"\*\*{rid} (?:OPEN|CLOSED|SHIPPED)", backlog), rid


def test_the_page_no_longer_points_at_a_report_outside_the_repo():
    assert "s156 report" not in _TEXT


def test_refresh_cdragon_cache_has_no_production_caller_as_the_page_says():
    assert "no caller yet" in _TEXT
    out = subprocess.run(
        ["git", "grep", "-l", "-e", "refresh_cdragon_cache", "--", "*.py", "*.js", "*.ps1", ":!tests/**"],
        cwd=REPO_ROOT, capture_output=True, text=True, check=False).stdout.split()
    assert out == ["core/skins.py"], out


def test_no_reader_function_is_called_outside_core_skins_and_the_route():
    out = subprocess.run(
        ["git", "grep", "-l", "-E", r"selected_skin_from_lcu|chromas_for|skins_for", "--", "*.py", "*.js",
         ":!tests/**"], cwd=REPO_ROOT, capture_output=True, text=True, check=False).stdout.split()
    assert sorted(out) == ["core/skins.py", "dashboard/routes_skins.py"], out


def test_stated_fetch_constants_are_the_codes():
    assert skins.CDRAGON_URL.startswith("https://")
    assert "15 s timeout" in _TEXT
    assert "15.0" in re.search(r"def refresh_cdragon_cache.*?\) -> bool", (REPO_ROOT / "core" / "skins.py")
                               .read_text(encoding="utf-8"), re.S).group(0)
    assert "64 MiB" in _TEXT and skins._FETCH_CAP == 64 * 1024 * 1024
    assert skins.CDRAGON_CACHE.relative_to(REPO_ROOT).as_posix() == "data/cache/cdragon_skins.json"
    assert "`data/cache/cdragon_skins.json`" in _TEXT


def test_the_cache_is_gitignored_and_no_skin_asset_is_tracked():
    chk = subprocess.run(["git", "check-ignore", "-q", "data/cache/cdragon_skins.json"], cwd=REPO_ROOT,
                         check=False)
    assert chk.returncode == 0
    tracked = subprocess.run(["git", "ls-files", "--", "data/cache/cdragon_skins.json"], cwd=REPO_ROOT,
                             capture_output=True, text=True, check=True).stdout
    assert tracked == ""


def test_route_keys_and_slug_rule_match_the_page(tmp_path):
    assert "`{champion, count, skins[], chromas[]}`" in _TEXT
    payload = routes_skins.build_payload({"champion": ["Nope"]}, detail_dir=tmp_path)
    assert list(payload) == ["champion", "count", "skins", "chromas"]
    assert payload["chromas"] == []  # no skin param -> empty chromas, as the page says
    assert "1-40 ASCII letters / digits" in _TEXT
    assert skins.skins_for("A" * 40, detail_dir=tmp_path) == []
    assert skins._NAME_RE.fullmatch("A" * 40) and not skins._NAME_RE.fullmatch("A" * 41)
    assert not skins._NAME_RE.fullmatch("")


def test_cited_test_files_exist():
    for name in re.findall(r"`(tests/test_[a-z0-9_]+\.py)`", _TEXT):
        assert (REPO_ROOT / name).is_file(), name
    assert "tests/test_skins_s156.py" in _TEXT and "tests/test_skins_hardening_s144t640.py" in _TEXT
