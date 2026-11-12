"""/api/draft-score follows a DS patch flip without a restart (S144-Q-236).

Defect (measured at lane/queue 433cc5834): ``dashboard/routes_draft_score.py``
``_KitDamageResolver._snap`` memoized ``DataSnapshot.load()`` in the class
attribute ``_snapshot`` for the process lifetime, and the route's 5 min
response cache ``_CACHE`` carried no record of the DS patch an entry was
computed from. ``tools/daemon_slayer_extract.py`` rewrites
``data/daemon_slayer/current.txt`` from another process, so after an extract
the damage-balance layer kept classifying champions from the OLD patch's kit
until RC restarted, and a cached score from the old patch was served for up
to the TTL after the flip (same root as S144-R-34 (f) / S144-Q-235).

Contract pinned here:
  * the kit resolver follows a flip of current.txt on its next call, with no
    ``_reset_caches()`` call, and its classification moves with the data;
  * an unchanged pointer does not re-load the snapshot;
  * a failed rebuild keeps serving the loaded snapshot, warns once per
    failure streak and backs off through a FailedLoadGate (RM-443 shape);
  * an unreadable or blank pointer keeps serving the loaded snapshot;
  * a snapshot assigned to ``_KitDamageResolver._snapshot`` from outside (the
    test seam) is served as set;
  * with nothing loaded, a failed load leaves that champion unclassified
    (None, fail-soft), exactly as before;
  * a cached score computed while current.txt named patch A is a miss once it
    names patch B - including an entry whose computation straddled the flip
    (the tag is read BEFORE the compute) - and a hit while it is unchanged.

The temp DS tree holds two patch directories built from the four files
``DataSnapshot.load`` requires, copied from the real current patch; patch B
raises Annie's base attack damage so her kit-only mix turns physical
(measured: 0.20 physical share on A, 0.91 on B).

ASCII only - use " - " for a clause break (repo hard rule).
"""
from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path

import pytest

from core import draft_score
from core.failed_load_gate import FailedLoadGate
from dashboard import routes_draft_score as rds

_REAL_DS = Path(__file__).resolve().parent.parent / "data" / "daemon_slayer"
_REQUIRED = ("manifest.json", "champions.json", "items.json", "scenarios.json")
_PATCH_A = "91.1.1"
_PATCH_B = "91.2.1"
_MISSING = "91.9.1"
_CHAMP = "Annie"
_CHAMP_ID = 1
_BOOSTED_AD = 3000


class _Handler:
    def __init__(self, query: str):
        self.path = f"/api/draft-score?{query}"
        self.sent: list[tuple[int, dict]] = []

    def _send(self, status, body, content_type):
        self.sent.append((status, json.loads(body.decode("utf-8"))))


@pytest.fixture(scope="module")
def ds_tree(tmp_path_factory) -> Path:
    real_patch = (_REAL_DS / "current.txt").read_text(encoding="utf-8").strip()
    src = _REAL_DS / real_patch
    root = tmp_path_factory.mktemp("ds_flip_draft")
    for patch in (_PATCH_A, _PATCH_B):
        dst = root / patch
        dst.mkdir()
        for name in _REQUIRED:
            shutil.copyfile(src / name, dst / name)
    champs_b = root / _PATCH_B / "champions.json"
    doc = json.loads(champs_b.read_text(encoding="utf-8"))
    doc["data"][_CHAMP]["stats"]["attackdamage"] = _BOOSTED_AD
    champs_b.write_bytes(json.dumps(doc).encode("utf-8"))
    return root


def _point(root: Path, patch: str) -> None:
    (root / "current.txt").write_bytes(patch.encode("ascii") + b"\n")


@pytest.fixture
def route(ds_tree, monkeypatch):
    """The route module pointed at the temp tree, caches clear, pointer A.

    The loader's own default root is pointed there too, so the pre-fix
    resolver (which had no ``_DS_DIR`` and no gate; hence ``raising=False``)
    loads the temp tree and fails these tests on behaviour, not on setup.
    """
    from agents.daemon_slayer import data_loader

    monkeypatch.setattr(data_loader, "_DEFAULT_DATA_ROOT", ds_tree)
    monkeypatch.setattr(rds, "_DS_DIR", ds_tree, raising=False)
    monkeypatch.setattr(rds._KitDamageResolver, "_gate", FailedLoadGate(),
                        raising=False)
    _point(ds_tree, _PATCH_A)
    rds._reset_caches()
    yield rds
    rds._reset_caches()
    _point(ds_tree, _PATCH_A)


@pytest.fixture
def load_count(monkeypatch):
    from agents.daemon_slayer.data_loader import DataSnapshot

    calls = {"n": 0}
    orig = DataSnapshot.load.__func__

    def _counting(cls, *a, **kw):
        calls["n"] += 1
        return orig(cls, *a, **kw)

    monkeypatch.setattr(DataSnapshot, "load", classmethod(_counting))
    return calls


@pytest.fixture
def scorer(monkeypatch):
    """compute_draft_score replaced by a counting stub (no rewind db read)."""
    calls = {"n": 0, "during": None}

    def _stub(ally, enemy_ids=None, *, queue_ids=None, **_kw):
        calls["n"] += 1
        if calls["during"] is not None:
            calls["during"]()
        return {"ok": True, "score": 50.0 + calls["n"], "confidence": "MED",
                "layers": []}

    monkeypatch.setattr(draft_score, "compute_draft_score", _stub)
    return calls


def _serve(mod, query: str = "ally=1,2,3,4,5") -> dict:
    h = _Handler(query)
    mod._serve_draft_score(h)
    assert len(h.sent) == 1
    status, body = h.sent[0]
    assert status == 200, body
    return body


# --- the kit damage resolver ------------------------------------------------

def test_patch_flip_serves_new_snapshot_without_reset(route, ds_tree):
    res = route._KitDamageResolver()
    first = res._snap()
    assert first.patch == _PATCH_A
    _point(ds_tree, _PATCH_B)
    second = route._KitDamageResolver()._snap()
    assert second.patch == _PATCH_B
    assert second.champions[_CHAMP]["stats"]["attackdamage"] == _BOOSTED_AD


def test_kit_class_follows_the_flip(route, ds_tree):
    assert route._KitDamageResolver()(_CHAMP_ID) == "magical"
    _point(ds_tree, _PATCH_B)
    assert route._KitDamageResolver()(_CHAMP_ID) == "physical"


def test_unchanged_pointer_loads_once(route, load_count):
    a = route._KitDamageResolver()._snap()
    b = route._KitDamageResolver()._snap()
    assert a is b
    assert load_count["n"] == 1


def test_first_load_strips_pointer_whitespace(route, ds_tree, load_count):
    (ds_tree / "current.txt").write_bytes(
        b"  " + _PATCH_A.encode("ascii") + b" \r\n")
    a = route._KitDamageResolver()._snap()
    b = route._KitDamageResolver()._snap()
    assert a is b and a.patch == _PATCH_A
    assert load_count["n"] == 1


def test_failed_rebuild_serves_loaded_and_backs_off(route, ds_tree, load_count,
                                                    caplog):
    res = route._KitDamageResolver()
    loaded = res._snap()
    _point(ds_tree, _MISSING)  # no such directory
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        assert res._snap() is loaded
        assert res._snap() is loaded
    assert load_count["n"] == 2  # the first load + ONE failed rebuild
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(warnings) == 1
    # The kit class is still answered from the loaded patch.
    assert res(_CHAMP_ID) == "magical"


def test_failed_rebuild_recovers_when_gate_reopens(route, ds_tree, monkeypatch,
                                                   caplog):
    monkeypatch.setattr(route._KitDamageResolver, "_gate",
                        FailedLoadGate(retry_after_s=0))
    res = route._KitDamageResolver()
    loaded = res._snap()
    _point(ds_tree, _MISSING)
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        assert res._snap() is loaded
        assert res._snap() is loaded  # retried: the gate is open
    # One warning per failure streak, not one per failed attempt.
    assert len([r for r in caplog.records if r.levelno >= logging.WARNING]) == 1
    _point(ds_tree, _PATCH_B)
    assert res._snap().patch == _PATCH_B


def test_a_success_ends_the_streak_so_the_next_failure_warns(route, ds_tree,
                                                             monkeypatch,
                                                             caplog):
    monkeypatch.setattr(route._KitDamageResolver, "_gate",
                        FailedLoadGate(retry_after_s=0))
    res = route._KitDamageResolver()
    res._snap()
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        _point(ds_tree, _MISSING)
        res._snap()
        _point(ds_tree, _PATCH_B)
        assert res._snap().patch == _PATCH_B  # the rebuild succeeded
        _point(ds_tree, _MISSING)
        assert res._snap().patch == _PATCH_B  # a NEW failure streak
    assert len([r for r in caplog.records if r.levelno >= logging.WARNING]) == 2


def test_unreadable_pointer_serves_loaded(route, ds_tree, load_count):
    res = route._KitDamageResolver()
    loaded = res._snap()
    (ds_tree / "current.txt").unlink()
    assert res._snap() is loaded
    (ds_tree / "current.txt").write_bytes(b"   \n")
    assert res._snap() is loaded
    assert load_count["n"] == 1


def test_injected_snapshot_served_as_set(route, ds_tree):
    route._KitDamageResolver()._snap()
    injected = object()
    route._KitDamageResolver._snapshot = injected
    _point(ds_tree, _PATCH_B)
    assert route._KitDamageResolver()._snap() is injected


def test_nothing_loaded_and_load_fails_is_unclassified(route, ds_tree):
    _point(ds_tree, _MISSING)
    with pytest.raises(FileNotFoundError):
        route._KitDamageResolver()._snap()
    assert route._KitDamageResolver()(_CHAMP_ID) is None
    _point(ds_tree, _PATCH_A)
    assert route._KitDamageResolver()(_CHAMP_ID) == "magical"


def test_pointer_dir_is_the_loader_default_root():
    """The resolver reads the pointer from ``_DS_DIR`` and loads with
    ``data_root=_DS_DIR``; that is the loader's own default, so the patch it
    compares is the one ``DataSnapshot.load()`` would pick."""
    from agents.daemon_slayer import data_loader

    assert rds._DS_DIR.resolve() == Path(data_loader._DEFAULT_DATA_ROOT).resolve()


def test_reset_clears_the_build_record(route, ds_tree, load_count):
    route._KitDamageResolver()._snap()
    route._reset_caches()
    assert route._KitDamageResolver._snapshot is None
    assert route._KitDamageResolver._built is None
    route._KitDamageResolver()._snap()
    assert load_count["n"] == 2


# --- the response cache -----------------------------------------------------

def test_cached_score_is_a_hit_while_the_patch_is_unchanged(route, scorer):
    first = _serve(route)
    second = _serve(route)
    assert scorer["n"] == 1
    assert first["cached"] is False and second["cached"] is True


def test_cached_score_is_a_miss_after_the_flip(route, ds_tree, scorer):
    _serve(route)
    _point(ds_tree, _PATCH_B)
    body = _serve(route)
    assert scorer["n"] == 2
    assert body["cached"] is False
    assert _serve(route)["cached"] is True  # cached again under patch B
    assert scorer["n"] == 2


def test_entry_computed_across_the_flip_is_a_miss(route, ds_tree, scorer):
    """The tag is read BEFORE the compute: an entry whose computation began
    under patch A is never served as a patch-B answer."""
    scorer["during"] = lambda: _point(ds_tree, _PATCH_B)
    _serve(route)
    scorer["during"] = None
    body = _serve(route)
    assert scorer["n"] == 2
    assert body["cached"] is False


def test_unreadable_pointer_still_caches(route, ds_tree, scorer):
    (ds_tree / "current.txt").unlink()
    _serve(route)
    assert _serve(route)["cached"] is True
    assert scorer["n"] == 1
    _point(ds_tree, _PATCH_A)
    assert _serve(route)["cached"] is False
    assert scorer["n"] == 2


def test_missing_and_blank_pointer_share_one_tag(route, ds_tree, scorer):
    """Both are "no patch named": an entry made while the pointer is missing
    is a hit while it is blank, and a miss once a patch is named."""
    (ds_tree / "current.txt").unlink()
    _serve(route)
    (ds_tree / "current.txt").write_bytes(b"  \r\n")
    assert _serve(route)["cached"] is True
    assert scorer["n"] == 1
