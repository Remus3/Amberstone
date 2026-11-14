"""S144-P-941 - the claims in ``docs/REPLAY_FRAME_ANALYSIS_SPEC.md`` are pinned against the tree.

The page is a dated (2026-07-26) measurement record of what a ``.rofl`` can and cannot answer. No test file named it
(only ``core/replay_analysis.py`` and a companion doc cite it). Read against the tree (2026-11-14) it had drifted:
  * it cited ``riot_api.py:394`` for ``get_replay_urls`` and ``riot_api.py:211`` for the limiter, and ``ROADMAP.md:29``
    for RM-106b; all three had moved (docs/CITE_BY_SYMBOL.md: cite by symbol);
  * it said ``/replays`` works for ANY puuid and never said the route is entitled to the product key and that a 403 is
    now a handled, named state in ``tools/replay_roster_pull.py``;
  * it never said the block-chain walk and the zstd decode it measures are not implemented in the product.

Pinned here, every value read from the code and never from the page:
  * the page carries no ``file:NNN`` line cite;
  * the Status section exists and names this id;
  * every backticked repo path and every companion doc resolves;
  * every symbol the Status names is defined where the page says;
  * B7's "100 per 120 s" equals the ``_BUCKET`` the code builds;
  * no tracked non-test module imports a zstd decoder (the Status says none does);
  * CLAUDE.md still carries the ``.rofl`` full-parse fence the page defers to.
"""
from __future__ import annotations

import re

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

_DOC = "docs/REPLAY_FRAME_ANALYSIS_SPEC.md"
_TEXT = (REPO_ROOT / _DOC).read_text(encoding="utf-8")
_FLAT = " ".join(_TEXT.split())


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _status() -> str:
    m = re.search(r"^## Status \(.*?\)\n(.*?)^\*\*Question asked", _TEXT, re.S | re.M)
    assert m, "the page has lost its Status section"
    return m.group(1)


def test_the_page_carries_no_file_line_citation():
    hits = re.findall(r"[\w/]+\.(?:py|md|js|css|mjs):\d+", _TEXT)
    assert not hits, f"the page cites file:line (cite by symbol): {hits}"


def test_the_status_section_names_this_id_and_its_pin():
    assert "S144-P-941" in _TEXT.split("**Question asked", 1)[0]
    assert "tests/test_replay_frame_analysis_spec_doc_claims_s144p941.py" in _status()
    assert (REPO_ROOT / "tests/test_replay_frame_analysis_spec_doc_claims_s144p941.py").is_file()


def test_every_backticked_repo_path_resolves():
    paths = set(re.findall(r"`((?:core|tools|docs|tests|lib)/[\w./-]+\.(?:py|md))`", _TEXT))
    assert {"tools/replay_roster_pull.py", "docs/REPLAY_T2_PARSE_CRITERIA.md"} <= paths, paths
    missing = sorted(p for p in paths if not (REPO_ROOT / p).is_file())
    assert not missing, f"the page names paths that are not on disk: {missing}"
    assert "`core/riot_api.get_replay_urls`" in _TEXT


def test_the_symbols_the_page_names_are_defined_where_it_says():
    riot = _read("core/riot_api.py")
    assert re.search(r"^def get_replay_urls\(", riot, re.M)
    assert re.search(r"^_BUCKET = DualBucket\(", riot, re.M)
    rofl = _read("core/rofl_archive.py")
    assert re.search(r"^def extract_stats\(", rofl, re.M)
    assert re.search(r"^_BLOB_ANCHOR = ", rofl, re.M)
    body = rofl.split("def extract_stats(", 1)[1].split("\ndef ", 1)[0]
    assert "_BLOB_ANCHOR" in body, "extract_stats no longer reads the tail by _BLOB_ANCHOR"
    pull = _read("tools/replay_roster_pull.py")
    for sym in ("replays_forbidden", "def _blocked_acknowledged(", "BLOCKED: /replays answered 403"):
        assert sym in pull, f"{sym} is gone from tools/replay_roster_pull.py"
    for sym in ("get_replay_urls", "_BUCKET", "extract_stats", "_BLOB_ANCHOR", "_blocked_acknowledged",
                "replays_forbidden", "RM-106b"):
        assert sym in _TEXT, f"the page no longer names {sym}"
    assert re.search(r"\*\*RM-106b\*\*", _read("ROADMAP.md")), "RM-106b is gone from ROADMAP.md"


def test_the_entitlement_the_status_states_is_what_the_code_says():
    doc = _read("core/riot_api.py").split("def get_replay_urls(", 1)[1].split('"""', 2)[1]
    assert "PRODUCT app" in doc, "get_replay_urls no longer documents the product-key entitlement"
    assert "PRODUCT app key only" in _FLAT


def test_b7_limiter_numbers_equal_the_bucket_the_code_builds():
    m = re.search(r"^_BUCKET = DualBucket\(short_n=(\d+), short_window_s=([\d.]+),\s*long_n=(\d+), long_window_s=([\d.]+)\)",
                  _read("core/riot_api.py"), re.M)
    assert m, "core/riot_api.py _BUCKET is no longer a literal DualBucket(...)"
    long_n, long_window = int(m.group(3)), int(float(m.group(4)))
    assert f"| RC's own limiter, {long_n} per {long_window} s |" in _TEXT, (long_n, long_window)
    assert f"({long_n} per {long_window} s long" in _FLAT


def test_no_tracked_non_test_module_imports_a_zstd_decoder():
    scanned = 0
    offenders = []
    for path in repo_files(REPO_ROOT, ("*.py",)):
        rel = relative_posix(path)
        if rel.startswith(("tests/", "ops/fleet_kit/")) or "/tests/" in rel:
            continue
        scanned += 1
        src = path.read_text(encoding="utf-8", errors="replace")
        if re.search(r"^\s*(?:import|from)\s+(?:compression\.zstd|zstandard|zstd|pyzstd)\b", src, re.M):
            offenders.append(rel)
    assert scanned > 200, "the tracked-file walk returned almost nothing"
    assert not offenders, f"the Status says no module decodes zstd; these import one: {offenders}"


def test_the_layer_two_fence_the_page_defers_to_is_still_in_claude_md():
    assert "`.rofl` full parse out of scope" in _read("CLAUDE.md")
    assert "Re-opening the fence remains an operator decision" in _FLAT
    parse = _read("docs/REPLAY_T2_PARSE_CRITERIA.md")
    assert re.search(r"^### 9\.4 BLOCKED", parse, re.M)
    assert "(section 9.4)" in _status()


def test_the_page_is_ascii_and_lf_only():
    raw = (REPO_ROOT / _DOC).read_bytes()
    assert b"\r" not in raw
    raw.decode("ascii")
