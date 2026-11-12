"""True-audit of agents/agent2_backend/pipeline/orchestrator.py (S144-T-1064..1067).

The orchestrator scrapes two build sites per (champion, mode) and writes the
per-mode coach-cache bundle ``data/coach_cache/<mode>.json``. These tests drive
it with in-memory fake scrapers and a fake DDragon, so nothing touches the
network, the real cache dir or the real curated dir.

Findings pinned here (each was red on the pre-fix file):

- S144-T-1064: the curated lookup built its path from ``champ.lower()``. A
  non-str champion raised AttributeError AFTER both sources had degraded, which
  aborted the whole mode refresh (nothing written); a "c:zz" name made a
  drive-relative path and "../x" walked out of the curated dir; the recorded
  path was this machine's absolute path while every other path in the bundle is
  repo-relative; exists() was called twice (present True with path None on a
  race) and a DIRECTORY named <champ>.json counted as a curated file.
- S144-T-1065: ``refresh_mode`` input. A str ``champs`` was scraped one
  CHARACTER at a time; an empty explicit iterable either scraped the whole
  roster ([]) or wrote a 0-champion bundle over the good cache (an exhausted
  iterator); ``limit`` 0 / negative / bool silently emptied or truncated the
  roster and still overwrote the cache; a duplicate champion was scraped twice;
  a non-str champion reached the network layer and the bundle as a null key;
  the CLI accepted ``--limit 0`` and ``--limit -3``.
- S144-T-1066: an OSError other than PermissionError (disk full, a socket
  timeout) or a ValueError (a bad decode) from ONE source aborted the whole
  mode refresh and lost every champion already scraped.
- S144-T-1067: ``elapsed_sec`` used the wall clock (negative when the clock
  steps back); a supported mode with no scraper mapping raised KeyError
  mid-loop after network work instead of being refused up front.
"""
from __future__ import annotations

import errno
import json
from pathlib import Path

import pytest

from agents.agent2_backend.pipeline import orchestrator as orch_mod
from tests._module_view import bind_module_view


class _FakeScraper:
    """Records fetches; ``fail`` maps a champion to the exception to raise."""

    def __init__(self, root: Path, fail: dict | None = None) -> None:
        self._root = root
        self.calls: list[tuple[object, str]] = []
        self.fail = fail or {}

    def fetch_champion(self, champ, mode="sr"):
        self.calls.append((champ, mode))
        exc = self.fail.get(champ)
        if exc is not None:
            raise exc
        # Mirror the real scraper: a non-str / bad name is refused (InvalidTarget
        # is a RuntimeError) before any I/O.
        orch_mod.champion_slug(champ)
        return "<html>" + str(champ) + "</html>"

    def cache_path(self, name, ext="html"):
        return self._root / f"{name}.{ext}"


class _FakeDDragon:
    version = "99.1.1"

    def __init__(self, roster=("Ahri", "Darius", "Lux")) -> None:
        self._roster = roster

    def champions(self):
        return {"data": {c: {} for c in self._roster}}


@pytest.fixture
def env(tmp_path, monkeypatch):
    cache_dir = tmp_path / "coach_cache"
    curated_dir = tmp_path / "curated"
    monkeypatch.setattr(orch_mod, "COACH_CACHE_DIR", cache_dir)
    monkeypatch.setattr(orch_mod, "CURATED_DIR", curated_dir)
    orch = object.__new__(orch_mod.PipelineOrchestrator)
    orch._site_d = _FakeScraper(tmp_path / "site_d")
    orch._site_b = _FakeScraper(tmp_path / "site_b")
    orch._ddragon = _FakeDDragon()
    return orch, cache_dir, curated_dir


def _seed_good_cache(cache_dir: Path, mode: str) -> bytes:
    cache_dir.mkdir(parents=True, exist_ok=True)
    good = json.dumps({"mode": mode, "champion_count": 3, "champions": {"Ahri": {}}})
    target = cache_dir / f"{mode}.json"
    target.write_bytes(good.encode("ascii"))
    return target.read_bytes()


# ---------------------------------------------------------------- characterize

def test_characterize_full_roster_bundle(env):
    orch, cache_dir, _ = env
    bundle = orch.refresh_mode("aram")
    assert bundle["mode"] == "aram"
    assert bundle["ddragon_version"] == "99.1.1"
    assert bundle["champion_count"] == 3
    assert list(bundle["champions"]) == ["Ahri", "Darius", "Lux"]
    ahri = bundle["champions"]["Ahri"]
    assert ahri["scraper_mode"] == "aram"
    assert ahri["sources"]["site_d"]["status"] == "ok"
    assert ahri["sources"]["site_b"]["status"] == "ok"
    assert ahri["sources"]["curated"] == {"present": False, "path": None}
    on_disk = json.loads((cache_dir / "aram.json").read_text(encoding="utf-8"))
    assert on_disk["champion_count"] == 3


def test_characterize_selected_champs_and_limit(env):
    orch, _, _ = env
    bundle = orch.refresh_mode("sr_draft", champs=["Lux", "Ahri"], limit=1)
    assert list(bundle["champions"]) == ["Lux"]
    assert bundle["champions"]["Lux"]["scraper_mode"] == "sr"


def test_characterize_unsupported_mode_refused_before_network(env):
    orch, cache_dir, _ = env
    with pytest.raises(ValueError, match="unsupported mode"):
        orch.refresh_mode("tft")
    assert orch._site_d.calls == []
    assert not cache_dir.exists()


def test_every_supported_mode_has_a_scraper_mapping():
    assert set(orch_mod.SUPPORTED_MODES) <= set(orch_mod.MODE_TO_SCRAPER_MODE)


# ------------------------------------------------------------ S144-T-1064 curated

def test_curated_present_is_reported_repo_relative(env, monkeypatch, tmp_path):
    orch, _, curated_dir = env
    (curated_dir / "aram").mkdir(parents=True)
    (curated_dir / "aram" / "ahri.json").write_text("{}", encoding="ascii")
    monkeypatch.setattr(orch_mod, "_PROJECT_ROOT", tmp_path.resolve())
    cur = orch._scrape_one("Ahri", "aram")["sources"]["curated"]
    assert cur == {"present": True, "path": "curated/aram/ahri.json"}


def test_curated_directory_is_not_a_curated_file(env):
    orch, _, curated_dir = env
    (curated_dir / "aram" / "ahri.json").mkdir(parents=True)
    cur = orch._scrape_one("Ahri", "aram")["sources"]["curated"]
    assert cur == {"present": False, "path": None}


def test_curated_presence_is_read_once(env, monkeypatch):
    """A file that vanishes between two existence checks must not be reported
    as present with no path. The race is staged on a Path SUBCLASS bound to
    this module's CURATED_DIR only - never on the shared pathlib class."""
    orch, _, curated_dir = env
    calls = {"n": 0}

    class _VanishingPath(type(curated_dir)):
        def _probe(self):
            calls["n"] += 1
            return calls["n"] == 1

        def exists(self, *a, **kw):
            return self._probe()

        def is_file(self, *a, **kw):
            return self._probe()

    monkeypatch.setattr(orch_mod, "CURATED_DIR", _VanishingPath(curated_dir))
    cur = orch._scrape_one("Ahri", "aram")["sources"]["curated"]
    assert cur["present"] is True
    assert cur["path"] is not None


@pytest.mark.parametrize("bad", [None, 7, ("Ahri",)])
def test_non_str_champion_degrades_instead_of_aborting(env, bad):
    orch, _, _ = env
    out = orch._scrape_one(bad, "aram")
    assert out["sources"]["site_d"]["status"] == "error"
    assert out["sources"]["site_b"]["status"] == "error"
    assert out["sources"]["curated"] == {"present": False, "path": None}


@pytest.mark.parametrize(("bad", "planted"), [
    ("../x", "curated/x.json"),
    ("../../outside", "outside.json"),
    ("a/b", "curated/aram/a/b.json"),
    ("ahri#", "curated/aram/ahri#.json"),
])
def test_curated_lookup_never_reads_outside_the_slug_name(env, tmp_path, bad, planted):
    """A name the shared slug refuses never finds a curated file, even one
    planted exactly where the raw name points."""
    orch, _, _ = env
    target = tmp_path / planted
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("{}", encoding="ascii")
    out = orch._scrape_one(bad, "aram")
    assert out["sources"]["curated"] == {"present": False, "path": None}


def test_curated_name_uses_the_shared_slug(env):
    orch, _, curated_dir = env
    (curated_dir / "aram").mkdir(parents=True)
    (curated_dir / "aram" / "kaisa.json").write_text("{}", encoding="ascii")
    cur = orch._scrape_one("Kai'Sa", "aram")["sources"]["curated"]
    assert cur["present"] is True


# --------------------------------------------------- S144-T-1065 refresh_mode input

def test_str_champs_is_refused_not_split_into_characters(env):
    orch, cache_dir, _ = env
    good = _seed_good_cache(cache_dir, "aram")
    with pytest.raises(TypeError):
        orch.refresh_mode("aram", champs="Ahri")
    assert orch._site_d.calls == []
    assert (cache_dir / "aram.json").read_bytes() == good


@pytest.mark.parametrize("empty", [[], (), iter([])])
def test_empty_explicit_champs_is_refused_and_cache_kept(env, empty):
    orch, cache_dir, _ = env
    good = _seed_good_cache(cache_dir, "aram")
    with pytest.raises(ValueError):
        orch.refresh_mode("aram", champs=empty)
    assert orch._site_d.calls == []
    assert (cache_dir / "aram.json").read_bytes() == good


def test_none_champs_still_means_the_whole_roster(env):
    orch, _, _ = env
    bundle = orch.refresh_mode("aram", champs=None)
    assert bundle["champion_count"] == 3


@pytest.mark.parametrize("bad", [0, -1, True, False, 2.5, "3"])
def test_bad_limit_is_refused_and_cache_kept(env, bad):
    orch, cache_dir, _ = env
    good = _seed_good_cache(cache_dir, "aram")
    with pytest.raises((TypeError, ValueError)):
        orch.refresh_mode("aram", limit=bad)
    assert orch._site_d.calls == []
    assert (cache_dir / "aram.json").read_bytes() == good


def test_limit_larger_than_roster_is_fine(env):
    orch, _, _ = env
    assert orch.refresh_mode("aram", limit=500)["champion_count"] == 3


def test_duplicate_champion_is_scraped_once(env):
    orch, _, _ = env
    bundle = orch.refresh_mode("aram", champs=["Ahri", "Lux", "Ahri"])
    assert list(bundle["champions"]) == ["Ahri", "Lux"]
    assert [c for c, _ in orch._site_d.calls] == ["Ahri", "Lux"]


@pytest.mark.parametrize("bad", [None, 7, b"Ahri"])
def test_non_str_champion_in_champs_is_refused_before_network(env, bad):
    orch, cache_dir, _ = env
    good = _seed_good_cache(cache_dir, "aram")
    with pytest.raises(TypeError):
        orch.refresh_mode("aram", champs=["Ahri", bad])
    assert orch._site_d.calls == []
    assert (cache_dir / "aram.json").read_bytes() == good


def test_module_level_refresh_mode_skips_ddragon_only_for_explicit_champs(monkeypatch):
    seen = {"dd": 0, "args": None}

    class _Orch:
        def refresh_ddragon(self):
            seen["dd"] += 1

        def refresh_mode(self, mode, champs=None, limit=None):
            seen["args"] = (mode, champs, limit)
            return {}

    monkeypatch.setattr(orch_mod, "PipelineOrchestrator", _Orch)
    orch_mod.refresh_mode("aram", champs=["Ahri"])
    assert seen["dd"] == 0
    orch_mod.refresh_mode("aram")
    assert seen["dd"] == 1
    # An explicit empty list is the caller's error, not "refresh DDragon then
    # scrape everything": it reaches refresh_mode unchanged (which refuses it).
    orch_mod.refresh_mode("aram", champs=[])
    assert seen["dd"] == 1
    assert seen["args"] == ("aram", [], None)


@pytest.mark.parametrize("bad", ["0", "-3", "x"])
def test_cli_limit_must_be_a_positive_int(monkeypatch, bad):
    built = {"n": 0}

    class _Orch:
        def __init__(self):
            built["n"] += 1

    monkeypatch.setattr(orch_mod, "PipelineOrchestrator", _Orch)
    with pytest.raises(SystemExit) as ei:
        orch_mod.main(["--mode", "aram", "--limit", bad])
    assert ei.value.code == 2
    assert built["n"] == 0


# ------------------------------------------- S144-T-1066 per-source degradation

@pytest.mark.parametrize("exc", [
    OSError(errno.ENOSPC, "No space left on device"),
    TimeoutError("timed out"),
    UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte"),
])
def test_one_source_io_or_decode_failure_degrades_that_source_only(env, exc):
    orch, cache_dir, _ = env
    orch._site_d.fail = {"Darius": exc}
    bundle = orch.refresh_mode("aram")
    assert bundle["champion_count"] == 3
    darius = bundle["champions"]["Darius"]["sources"]
    assert darius["site_d"]["status"] == "error"
    assert darius["site_b"]["status"] == "ok"
    assert bundle["champions"]["Lux"]["sources"]["site_d"]["status"] == "ok"
    assert json.loads((cache_dir / "aram.json").read_text(encoding="utf-8"))[
        "champion_count"] == 3


def test_a_programming_error_still_surfaces(env):
    orch, cache_dir, _ = env
    orch._site_b.fail = {"Ahri": KeyError("bug")}
    with pytest.raises(KeyError):
        orch.refresh_mode("aram")
    assert not (cache_dir / "aram.json").exists()


# ------------------------------------------------- S144-T-1067 clock + mapping

def test_elapsed_is_never_negative_when_the_wall_clock_steps_back(env, monkeypatch):
    orch, _, _ = env
    ticks = iter([1_000_000.0 - 50.0 * i for i in range(1000)])
    bind_module_view(monkeypatch, orch_mod, "time", time=lambda: next(ticks))
    bundle = orch.refresh_mode("aram")
    assert bundle["elapsed_sec"] >= 0


def test_supported_mode_without_a_mapping_is_refused_before_network(env, monkeypatch):
    orch, cache_dir, _ = env
    monkeypatch.setattr(orch_mod, "SUPPORTED_MODES", (*orch_mod.SUPPORTED_MODES, "nexus"))
    with pytest.raises(ValueError, match="no scraper mapping"):
        orch.refresh_mode("nexus")
    assert orch._site_d.calls == []
    assert not cache_dir.exists()
