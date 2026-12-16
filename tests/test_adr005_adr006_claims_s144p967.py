"""S144-P-967 - the file and module claims in ADR-005 and ADR-006 are pinned against the tree.

``docs/adr/README.md`` sends every session to the ADRs before it re-litigates a choice, and
``test_adr_index_matches_adrs_s144p917`` pins the index to the records. Nothing pinned what a record SAYS about
the tree. Read against the tree (2026-11-14):

  * ADR-005 said the per-host Tailscale hostnames "are configured in ``ops/local_paths.json``" and that a node
    rename must be followed by updating that file "on both live machines (Legion + Peer)". ``ops/local_paths.json``
    is the decommissioned bridge's shared-secret file (ADR-012; its own template says so); the per-host network
    identity lives in the gitignored ``ops/local_hosts.json``, read by ``core/local_hosts.py``. And Peer left the
    pipeline with ADR-011, so there is one machine to update, not two.
  * ADR-006 names ``API-Key-Riot.txt``, the single module ``core/riot_api.py`` and the SQLite cache at
    ``data/riot_api_cache.db`` as its constraints; all three are true and were unpinned.

Pinned here, every fact read from the code and never from the record:
  * ADR-005 names ``ops/local_hosts.json`` and ``core/local_hosts.py`` as the hostname config, names
    ``ops/local_paths.json`` only inside its dated Update section, and no longer says "both live machines";
  * ``core/local_hosts.PATH`` is ``ops/local_hosts.json``, that path is gitignored, its template is tracked, and
    ADR-012 still records the bridge's decommission and ``ops/local_paths.json`` stays gitignored (its
    template was retired by S144-P-1253, whose guard pins that nothing reads the file);
  * ADR-006's key file, cache path and "one module" rule hold: ``core/riot_api._API_KEY_FILE`` and
    ``core/riot_api_cache._DEFAULT_DB_PATH`` are the named paths, both gitignored, and no tracked non-test ``.py``
    other than ``core/riot_api.py`` names a ``riotgames.com`` host while using an HTTP client.

Not pinned (named so a gap is not read as covered): ADR-006's TTL figures and rate-limit numbers, and ADR-002's
claim about which coach modes call Daemon Slayer first.
"""
from __future__ import annotations

import re
import subprocess

from core import local_hosts, riot_api, riot_api_cache
from tests._repo_walk import REPO_ROOT

_ADR5 = "docs/adr/ADR-005-tailscale-magicdns.md"
_ADR6 = "docs/adr/ADR-006-riot-api-key-policy.md"
_HTTP_CLIENT = re.compile(r"urlopen|urllib\.request|requests\.(?:get|post|request)|httpx|aiohttp")
# s185 C31b (CodeQL py/incomplete-url-substring-sanitization 117): a Riot
# host is matched ANCHORED on host boundaries, never as a bare substring:
# riotgames.com or a dotted subdomain of it (an f-string placeholder such as
# "{region}" counts as a label), not preceded by a host character and not
# followed by one (so "notriotgames.com" and "riotgames.com.evil.example"
# are not Riot hosts).
_RIOT_HOST = re.compile(
    r"(?<![A-Za-z0-9.-])(?:[A-Za-z0-9{}_-]+\.)*riotgames\.com(?!\.?[A-Za-z0-9-])")


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _split_update(text: str) -> tuple[str, str]:
    """Return (body before the first '## Update' heading, the rest); the rest is '' when there is none."""
    m = re.search(r"^## Update\b", text, re.M)
    return (text[: m.start()], text[m.start():]) if m else (text, "")


def _git(*args: str) -> str:
    out = subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
    return out.stdout


def _is_ignored(rel: str) -> bool:
    out = subprocess.run(["git", "check-ignore", "-q", rel], cwd=REPO_ROOT, check=False)
    return out.returncode == 0


def test_adr005_names_the_real_hostname_config():
    body, update = _split_update(_read(_ADR5))
    assert "ops/local_hosts.json" in body and "core/local_hosts.py" in body
    assert "ops/local_paths.json" not in body, "the bridge secret file is not the hostname config"
    assert update, "ADR-005 must carry a dated Update section recording the correction"
    assert "S144-P-967" in update and "ops/local_paths.json" in update


def test_adr005_no_longer_sends_a_rename_to_two_machines():
    text = _read(_ADR5)
    assert "both live machines" not in text
    assert "Legion + Peer" not in _split_update(text)[0].split("**Watch for:**", 1)[-1]


def test_local_hosts_is_the_gitignored_hostname_file():
    assert local_hosts.PATH == REPO_ROOT / "ops" / "local_hosts.json"
    assert _is_ignored("ops/local_hosts.json")
    assert (REPO_ROOT / "ops" / "local_hosts.example.json").is_file()
    assert "ops/local_hosts.example.json" in _git("ls-files", "ops/local_hosts.example.json")


def test_local_paths_json_is_still_the_decommissioned_bridge_file():
    # S144-P-1253 retired the template that said so; ADR-012 still records the decommission,
    # and tests/test_local_paths_template_retired_s144p1253.py pins that nothing reads the file.
    assert "decommission" in _read("docs/adr/ADR-012-bridge-decommissioned.md").lower()
    assert _is_ignored("ops/local_paths.json")


def test_adr006_key_file_and_cache_paths_are_the_named_ones():
    text = _read(_ADR6)
    assert "API-Key-Riot.txt" in text and "data/riot_api_cache.db" in text
    assert riot_api._API_KEY_FILE == REPO_ROOT / "API-Key-Riot.txt"
    assert riot_api_cache._DEFAULT_DB_PATH == REPO_ROOT / "data" / "riot_api_cache.db"
    assert _is_ignored("API-Key-Riot.txt") and _is_ignored("data/riot_api_cache.db")


def _riot_http_files() -> list[str]:
    """Tracked non-test .py files naming a riotgames.com host AND using an HTTP client."""
    hits = []
    for rel in _git("ls-files", "*.py").splitlines():
        if rel.startswith("tests/") or "_archive" in rel:
            continue
        text = _read(rel)
        if _RIOT_HOST.search(text) and _HTTP_CLIENT.search(text):
            hits.append(rel)
    return hits


def test_riot_host_matcher_is_anchored_on_host_boundaries():
    for s in ("https://americas.api.riotgames.com/lol",
              'f"https://{region}.api.riotgames.com"',
              "riotgames.com", "see riotgames.com."):
        assert _RIOT_HOST.search(s), s
    for s in ("https://notriotgames.com/x", "https://riotgames.com.evil.example/",
              "https://riotgames.community/", "https://evil.example/riotgames-com"):
        assert not _RIOT_HOST.search(s), s


def test_adr006_only_core_riot_api_talks_to_riot():
    assert "core/riot_api.py" in _read(_ADR6)
    assert _riot_http_files() == ["core/riot_api.py"]


def test_probe_is_live():
    """The scan must see a positive control, or an empty result would pass for any reason."""
    assert _HTTP_CLIENT.search("urllib.request.urlopen(u)")
    assert not _HTTP_CLIENT.search("riot_api._call(label, url)")
    assert _split_update("a\n## Update 1\nb") == ("a\n", "## Update 1\nb")
    assert _split_update("no update here") == ("no update here", "")
