"""Second true-audit pass of agents/agent2_backend/pipeline/orchestrator.py.

First pass: tests/test_pipeline_orchestrator_true_audit_s144t1064.py
(S144-T-1064..1067). Findings pinned here, each red on the pre-fix file:

- S144-T-2683: the roster was de-duplicated on the RAW name, so one champion
  spelled two ways ("Ahri" / "ahri" / " Ahri ", "Lee Sin" / "LeeSin",
  "Kai'Sa" / "KaiSa") - which the scrapers' own slug maps to ONE page - was
  fetched once per spelling and written as two bundle entries.
- S144-T-2684: a run where EVERY site source failed for EVERY champion (the
  network down, the circuit breaker open, a robots block) still wrote its
  all-error bundle over the mode's good coach cache. Such a run is refused
  now and the previous cache is left intact; one usable source anywhere
  still writes.
- S144-T-2685: the CLI silently ignored conflicting or unused flags:
  ``--all --mode aram`` ran every mode, ``--ddragon-only --mode aram`` only
  refreshed DDragon and exited 0, and ``--champs`` / ``--limit`` were dropped
  without a word when no ``--mode`` consumed them. They are usage errors
  (exit 2, nothing built) now.
- S144-T-2686: ``--all`` exited 0 even when every mode failed (refresh_all
  records a per-mode ``error`` and returns); it exits 1 when any mode failed.
  A malformed DDragon champion bundle ({"data": None}, a list) raised a bare
  AttributeError from champion_roster; it is a ValueError naming the bundle.
"""
from __future__ import annotations

import errno
import json
from pathlib import Path

import pytest

from agents.agent2_backend.pipeline import orchestrator as orch_mod


class _FakeScraper:
    """Records fetches; ``fail`` maps a champion (or "*") to an exception."""

    def __init__(self, root: Path, fail: dict | None = None) -> None:
        self._root = root
        self.calls: list[tuple[object, str]] = []
        self.fail = fail or {}

    def fetch_champion(self, champ, mode="sr"):
        self.calls.append((champ, mode))
        exc = self.fail.get(champ, self.fail.get("*"))
        if exc is not None:
            raise exc
        orch_mod.champion_slug(champ)
        return "<html>" + str(champ) + "</html>"

    def cache_path(self, name, ext="html"):
        return self._root / f"{name}.{ext}"


class _FakeDDragon:
    version = "99.1.1"

    def __init__(self, champions=None) -> None:
        self._champions = champions if champions is not None else {
            "data": {"Ahri": {}, "Darius": {}, "Lux": {}}}

    def champions(self):
        return self._champions


@pytest.fixture
def env(tmp_path, monkeypatch):
    cache_dir = tmp_path / "coach_cache"
    monkeypatch.setattr(orch_mod, "COACH_CACHE_DIR", cache_dir)
    monkeypatch.setattr(orch_mod, "CURATED_DIR", tmp_path / "curated")
    orch = object.__new__(orch_mod.PipelineOrchestrator)
    orch._site_d = _FakeScraper(tmp_path / "site_d")
    orch._site_b = _FakeScraper(tmp_path / "site_b")
    orch._ddragon = _FakeDDragon()
    return orch, cache_dir


def _seed_good_cache(cache_dir: Path, mode: str) -> bytes:
    cache_dir.mkdir(parents=True, exist_ok=True)
    target = cache_dir / f"{mode}.json"
    target.write_bytes(b'{"mode": "aram", "champion_count": 1, "champions": {"Ahri": {}}}')
    return target.read_bytes()


# ------------------------------------------------- S144-T-2683 slug duplicates

def test_one_champion_spelled_several_ways_is_scraped_once(env):
    orch, _ = env
    bundle = orch.refresh_mode("aram", champs=[
        "Ahri", "ahri", " Ahri ", "Lee Sin", "LeeSin", "Kai'Sa", "KaiSa", "Lux"])
    assert list(bundle["champions"]) == ["Ahri", "Lee Sin", "Kai'Sa", "Lux"]
    assert bundle["champion_count"] == 4
    assert [c for c, _ in orch._site_d.calls] == ["Ahri", "Lee Sin", "Kai'Sa", "Lux"]
    assert [c for c, _ in orch._site_b.calls] == ["Ahri", "Lee Sin", "Kai'Sa", "Lux"]


def test_slug_dedupe_happens_before_the_limit(env):
    orch, _ = env
    bundle = orch.refresh_mode("aram", champs=["Ahri", "ahri", "Lux"], limit=2)
    assert list(bundle["champions"]) == ["Ahri", "Lux"]


def test_names_the_slug_refuses_are_still_kept_by_raw_value(env):
    """A refused name has no slug; it is de-duplicated on its raw value and
    still degrades per source (first pass behaviour)."""
    orch, _ = env
    bundle = orch.refresh_mode("aram", champs=["Ahri", "Dr. Mundo", "Dr. Mundo", "Dr.Mundo"])
    assert list(bundle["champions"]) == ["Ahri", "Dr. Mundo", "Dr.Mundo"]
    assert bundle["champions"]["Dr. Mundo"]["sources"]["site_d"]["status"] == "error"


# ------------------------------------------ S144-T-2684 all-error overwrite

@pytest.mark.parametrize("exc", [
    OSError(errno.ECONNREFUSED, "connection refused"),
    RuntimeError("HTTP 503"),
])
def test_every_source_failing_keeps_the_good_cache(env, exc):
    orch, cache_dir = env
    good = _seed_good_cache(cache_dir, "aram")
    orch._site_d.fail = {"*": exc}
    orch._site_b.fail = {"*": exc}
    with pytest.raises(RuntimeError, match="every site source failed"):
        orch.refresh_mode("aram")
    assert (cache_dir / "aram.json").read_bytes() == good


def test_a_roster_of_only_refused_names_keeps_the_good_cache(env):
    orch, cache_dir = env
    good = _seed_good_cache(cache_dir, "aram")
    with pytest.raises(RuntimeError, match="every site source failed"):
        orch.refresh_mode("aram", champs=["Dr. Mundo", "../x"])
    assert (cache_dir / "aram.json").read_bytes() == good


def test_one_usable_source_anywhere_still_writes(env):
    orch, cache_dir = env
    _seed_good_cache(cache_dir, "aram")
    orch._site_d.fail = {"*": OSError(errno.ECONNREFUSED, "refused")}
    orch._site_b.fail = {"Ahri": RuntimeError("HTTP 503"), "Darius": RuntimeError("HTTP 503")}
    bundle = orch.refresh_mode("aram")
    assert bundle["champion_count"] == 3
    on_disk = json.loads((cache_dir / "aram.json").read_text(encoding="utf-8"))
    assert on_disk["champions"]["Lux"]["sources"]["site_b"]["status"] == "ok"


def test_refresh_all_records_the_refused_mode_as_an_error(env, monkeypatch):
    orch, cache_dir = env
    orch._site_d.fail = {"*": OSError(errno.ECONNREFUSED, "refused")}
    orch._site_b.fail = {"*": OSError(errno.ECONNREFUSED, "refused")}
    monkeypatch.setattr(orch, "refresh_ddragon", lambda: {"version": "99.1.1"}, raising=False)
    results = orch.refresh_all()
    assert set(results) == set(orch_mod.SUPPORTED_MODES)
    assert all("every site source failed" in r["error"] for r in results.values())
    assert not cache_dir.exists()


# ------------------------------------------------- S144-T-2685 CLI conflicts

class _RecordingOrch:
    built = 0
    calls: list = []
    all_result: dict = {}

    def __init__(self):
        type(self).built += 1

    def refresh_ddragon(self):
        type(self).calls.append(("ddragon",))
        return {}

    def refresh_all(self, limit=None):
        type(self).calls.append(("all", limit))
        return type(self).all_result

    def refresh_mode(self, mode, champs=None, limit=None):
        type(self).calls.append(("mode", mode, champs, limit))
        return {}


@pytest.fixture
def cli(monkeypatch):
    _RecordingOrch.built = 0
    _RecordingOrch.calls = []
    _RecordingOrch.all_result = {"aram": {"mode": "aram"}}
    monkeypatch.setattr(orch_mod, "PipelineOrchestrator", _RecordingOrch)
    return _RecordingOrch


@pytest.mark.parametrize("argv", [
    ["--all", "--mode", "aram"],
    ["--ddragon-only", "--mode", "aram"],
    ["--ddragon-only", "--all"],
    ["--all", "--champs", "Ahri"],
    ["--ddragon-only", "--champs", "Ahri"],
    ["--ddragon-only", "--limit", "3"],
    ["--champs", "Ahri"],
    [],
])
def test_cli_conflicting_or_unused_flags_are_a_usage_error(cli, argv):
    with pytest.raises(SystemExit) as ei:
        orch_mod.main(argv)
    assert ei.value.code == 2
    assert cli.built == 0
    assert cli.calls == []


def test_cli_valid_combinations_still_run(cli):
    assert orch_mod.main(["--mode", "aram", "--champs", "Ahri", "--limit", "1"]) == 0
    assert cli.calls == [("ddragon",), ("mode", "aram", ["Ahri"], 1)]
    cli.calls = []
    assert orch_mod.main(["--all", "--limit", "2"]) == 0
    assert cli.calls == [("all", 2)]
    cli.calls = []
    assert orch_mod.main(["--ddragon-only"]) == 0
    assert cli.calls == [("ddragon",)]


# --------------------------------------------- S144-T-2686 exit code + roster

def test_cli_all_exits_1_when_any_mode_failed(cli):
    cli.all_result = {"aram": {"mode": "aram"}, "arena": {"error": "boom"}}
    assert orch_mod.main(["--all"]) == 1


def test_cli_all_exits_0_when_every_mode_wrote(cli):
    cli.all_result = {"aram": {"mode": "aram"}, "arena": {"mode": "arena"}}
    assert orch_mod.main(["--all"]) == 0


@pytest.mark.parametrize("champions", [
    {"data": None},
    {"data": ["Ahri"]},
    ["Ahri"],
    None,
])
def test_malformed_ddragon_champion_bundle_is_a_value_error(env, champions):
    orch, cache_dir = env
    orch._ddragon = _FakeDDragon(champions=champions)
    orch._ddragon._champions = champions
    with pytest.raises(ValueError, match="champion map"):
        orch.champion_roster()
    with pytest.raises(ValueError, match="champion map"):
        orch.refresh_mode("aram")
    assert orch._site_d.calls == []
    assert not cache_dir.exists()


def test_well_formed_roster_is_unchanged(env):
    orch, _ = env
    assert orch.champion_roster() == ["Ahri", "Darius", "Lux"]
