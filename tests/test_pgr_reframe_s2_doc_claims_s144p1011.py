"""S144-P-1011 - the claims in ``docs/PGR_REFRAME_S2.md`` are pinned against the tree.

The page is the Post-Game Review reframe design spec plus its S2-S5 staging log. No test named it. Read against the tree
(2026-12-03) it had drifted three ways:
  * the S5 loadout bullet located its producers by position - ``last_match.js:50/442`` and ``index.html:1753`` - and both
    had moved (the import is still near the top, the call is elsewhere, the mount is hundreds of lines further down);
  * it pointed at "spec line 85", a line number inside the page itself, which is the line carrying the cite;
  * the S2 and S5 staging bullets named two commit shas (``77c3cc3``, ``b9c926d0``) that no object in this repository
    resolves: both predate the filter-repo rewrite. The live commits are the item-275 S2 strip and the PGR1 S5 per-player
    gold@10 / cs@10 commit.

Pinned here, every value read from the code or the object store, never from the page:
  * ASCII / LF only, no ``name.ext:NNN`` cite and no "line NN" cite (with positive controls);
  * every backticked repo path is a tracked file, and every named ``/api`` route is registered by the routes module the
    page names for it;
  * every backticked symbol is defined where the page reads it, and the PGR panels last_match.js wires are wired;
  * every commit sha the page cites resolves to a commit whose subject is the work the bullet describes;
  * the numeric claims the page quotes (the 5-min route caches, the shrink primitive, the S4 slot-pairing rule).
"""
from __future__ import annotations

import re
import subprocess

from tests._repo_walk import REPO_ROOT

_DOC = "docs/PGR_REFRAME_S2.md"
_TEXT = (REPO_ROOT / _DOC).read_text(encoding="utf-8")
_FLAT = " ".join(_TEXT.split())

_CITE_RE = re.compile(r"[\w/]+\.(?:js|css|py|mjs|html|json):\d+")
_LINE_RE = re.compile(r"\b(?:spec |page )?lines? \d+\b", re.I)


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _commit_subject(sha: str) -> str | None:
    r = subprocess.run(
        ["git", "log", "-1", "--format=%s", sha + "^{commit}"],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=60, check=False,
    )
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None


def test_cite_regexes_have_positive_controls():
    assert _CITE_RE.search("wired last_match.js:50/442")
    assert _CITE_RE.search("mount index.html:1753")
    assert not _CITE_RE.search("`last_match.js` import")
    assert _LINE_RE.search("(spec line 85)")
    assert _LINE_RE.search("page lines 3-4")
    assert not _LINE_RE.search("the S5 timeline of the match")


def test_the_page_carries_no_file_line_or_page_line_citation():
    assert not _CITE_RE.findall(_TEXT), _CITE_RE.findall(_TEXT)
    assert not _LINE_RE.findall(_TEXT), _LINE_RE.findall(_TEXT)


def test_every_backticked_repo_path_is_a_tracked_file():
    tracked = set(
        subprocess.run(["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, text=True, timeout=60, check=False).stdout.split("\n")
    )
    checked = []
    for tok in sorted(set(re.findall(r"`([^`\s]+)`", _TEXT))):
        if not re.match(r"(?:web|core|dashboard|data|tests|tools)/[\w./-]+\.(?:py|js|json|html|css|db)$", tok):
            continue
        if tok.startswith("data/"):
            continue  # gitignored runtime store (rewind_history.db), named as a source not a file to ship
        assert tok in tracked, f"the page names {tok!r}, which is not a tracked file"
        checked.append(tok)
    assert len(checked) >= 8, checked  # an empty walk would pass


def test_every_bare_route_module_the_page_names_exists():
    mods = sorted(set(re.findall(r"`(routes_\w+\.py)`", _TEXT)))
    assert mods == ["routes_last_match.py", "routes_post_game_rubric.py", "routes_post_game_wpa.py"], mods
    for m in mods:
        assert (REPO_ROOT / "dashboard" / m).is_file(), m


def test_the_named_api_routes_are_registered_by_the_named_modules():
    owners = {
        "/api/last-match": "dashboard/routes_last_match.py",
        "/api/post-game-rubric": "dashboard/routes_post_game_rubric.py",
        "/api/post-game-wpa": "dashboard/routes_post_game_wpa.py",
        "/api/item-wpa": None,
        "/api/skill-wpa": None,
    }
    routes_src = "\n".join(p.read_text(encoding="utf-8") for p in (REPO_ROOT / "dashboard").glob("routes_*.py"))
    for route, owner in owners.items():
        assert f"`{route}`" in _TEXT, f"the page no longer names {route}"
        assert route in routes_src, f"{route} is not registered by any dashboard routes module"
        if owner:
            assert route in _read(owner), f"{route} is not registered in {owner}"


def test_the_named_symbols_are_defined_where_the_page_reads_them():
    defs = {
        "_setHeroScore": ("web/js/panels/historical_pgr.js", r"^function _setHeroScore\("),
        "_enrich_match_timeline": ("dashboard/builders_lcu_enrich.py", r"^def _enrich_match_timeline\("),
        "_fold_at_n_into_roster": ("dashboard/builders_lcu_enrich.py", r"^def _fold_at_n_into_roster\("),
        "core/smoothed_rates.shrink": ("core/smoothed_rates.py", r"^def shrink\("),
    }
    for sym, (rel, pat) in defs.items():
        assert sym in _TEXT, f"the page no longer names {sym}"
        assert re.search(pat, _read(rel), re.M), f"{sym} is not defined in {rel}"
    # the total_score the hero band reuses is what the rubric route serves
    assert "total_score" in _read("dashboard/routes_post_game_rubric.py")


def test_last_match_wires_the_four_pgr_panels_the_staging_log_ships():
    src = _read("web/js/panels/last_match.js")
    for fn, mod in (
        ("renderPgrBuildWpa", "pgr_build_wpa"),
        ("renderPgrWinprob", "pgr_winprob"),
        ("renderPgrLaneCompare", "pgr_lane_compare"),
        ("renderPgrLoadout", "pgr_loadout"),
    ):
        assert re.search(r"^import \{[^}]*\b" + fn + r"\b[^}]*\} from './" + mod + r"\.js';", src, re.M), fn
        assert len(re.findall(r"\b" + fn + r"\(", src)) >= 1, f"{fn} is imported but never called"
        assert f"`web/js/panels/{mod}.js`" in _TEXT, f"the page no longer names {mod}.js"
    assert 'id="pgr-loadout-mount"' in _read("web/index.html")
    assert "pgr-loadout-mount" in _TEXT, "the page does not name the loadout mount by id"


def test_the_ui_mock_fixtures_the_page_names_exist_and_are_read_by_their_panels():
    for panel, fixture in (("pgr_winprob", "pgr_winprob.json"), ("pgr_lane_compare", "pgr_lane_compare.json")):
        assert f"web/data/ui_mock/{fixture}" in _TEXT
        assert (REPO_ROOT / "web/data/ui_mock" / fixture).is_file()
        assert f"/data/ui_mock/{fixture}" in _read(f"web/js/panels/{panel}.js")


def test_every_cited_commit_resolves_and_is_the_work_the_bullet_describes():
    shas = re.findall(r"\bcommit `?([0-9a-f]{7,40})\b|\(item 275, `([0-9a-f]{7,40})`\)", _TEXT)
    flat = sorted({a or b for a, b in shas})
    assert len(flat) == 2, flat  # S2 strip + PGR1 per-player @N
    expect = {"S2": "item 275 PGR S2", "PGR1": "PGR1 S5"}
    subjects = []
    for sha in flat:
        subj = _commit_subject(sha)
        assert subj, f"commit {sha} cited by the page does not resolve in this repository"
        subjects.append(subj)
    for want in expect.values():
        assert any(want in s for s in subjects), (want, subjects)


def test_the_numeric_claims_the_page_quotes_hold():
    assert "5-min route caches" in _FLAT
    assert "min_n=20" in _read("web/js/panels/pgr_build_wpa.js")
    # S4 slot pairing: pid i <-> i +/- 5
    assert "pid i <-> i +/- 5" in _FLAT
    lc = _read("web/js/panels/pgr_lane_compare.js")
    assert re.search(r"pid <= 5 \? pid \+ 5 : pid - 5", lc)
    # S5 per-player @N fields
    for field in ("gold_at_n", "cs_at_n", "at_n_minute"):
        assert field in _TEXT
        assert f'entry["{field}"]' in _read("dashboard/builders_lcu_enrich.py")


def test_the_page_is_ascii_and_lf_only():
    raw = (REPO_ROOT / _DOC).read_bytes()
    assert b"\r" not in raw
    assert not [b for b in raw if b > 127]
