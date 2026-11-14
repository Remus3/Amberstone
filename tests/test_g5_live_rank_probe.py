"""Hermetic tests for ops/audit/lolmath_ds_sweep/g5_live_rank_probe.py (S144-T true-audit).

The probe is a durable "re-run any cycle" live-engine check (LEDGER 424). It is
loaded by path (an audit tool, not a package) with the DS client's
``rank_for_primary_archetype`` replaced by a recorder, so no test ever reaches
the live engine. Each test pins one audit finding:

  * importing the probe must not fire engine calls (it used to run all four
    cases at import time);
  * an unreachable engine must exit non-zero (it used to print and exit 0, so a
    dead DS read as a completed probe run);
  * an item missing from a ranking that was cut at ``top`` must not read as
    absent from the pool (the probe's whole question is pool membership);
  * a kit-less fallback ranking must be labelled, not read as the requested
    archetype's ranking;
  * the docstring must not name the retired :8893 port.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

import core.daemon_slayer_client as ds_client

_PROBE = (
    Path(__file__).resolve().parent.parent
    / "ops" / "audit" / "lolmath_ds_sweep" / "g5_live_rank_probe.py"
)


def _load(monkeypatch, calls):
    def _recorder(*args, **kwargs):
        calls.append((args, kwargs))
        return None

    monkeypatch.setattr(ds_client, "rank_for_primary_archetype", _recorder)
    spec = importlib.util.spec_from_file_location("g5_live_rank_probe_under_test", _PROBE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def probe(monkeypatch):
    return _load(monkeypatch, [])


def _ok(ranked, *, scorer="burst", fell_back=False):
    return {"ok": True, "scorer": scorer, "archetype": "assassin",
            "ranked": ranked, "fell_back": fell_back}


def _rows(names):
    return [{"item_id": str(1000 + i), "item_name": n} for i, n in enumerate(names)]


def test_import_makes_no_engine_call(monkeypatch):
    calls = []
    _load(monkeypatch, calls)
    assert calls == []


def test_main_calls_each_case_with_the_documented_probe_shape(probe, capsys):
    seen = []

    def rank(champ, arch, **kw):
        seen.append((champ, arch, kw))
        return _ok(_rows(["X"]))

    assert probe.main(rank=rank) == 0
    assert [(c, a) for c, a, _ in seen] == [(c, a) for c, a, _ in probe.CASES]
    for _, _, kw in seen:
        assert kw["level"] == 11
        assert list(kw["item_ids"]) == []
        assert kw["mode"] == "SR"
        assert kw["top"] == probe.TOP
        assert kw["filter_shared_uniques"] is True


def test_unreachable_engine_exits_nonzero(probe, capsys):
    assert probe.main(rank=lambda *a, **k: None) == 1
    assert "ENGINE UNREACHABLE" in capsys.readouterr().out


def test_one_unreachable_case_still_exits_nonzero(probe, capsys):
    def rank(champ, arch, **kw):
        return None if champ == "Lux" else _ok(_rows(["X"]))

    assert probe.main(rank=rank) == 1


def test_non_dict_reply_is_unreachable_not_a_crash(probe, capsys):
    assert probe.main(rank=lambda *a, **k: "garbage") == 1
    assert "ENGINE UNREACHABLE" in capsys.readouterr().out


def test_all_ok_exits_zero_and_reports_rank(probe, capsys):
    def rank(champ, arch, **kw):
        return _ok(_rows(["Hubris", "Lich Bane"]))

    assert probe.main(rank=rank) == 0
    out = capsys.readouterr().out
    assert "Hubris" in out and "rank #1" in out


def test_first_occurrence_rank_wins_for_a_repeated_name(probe, capsys):
    def rank(champ, arch, **kw):
        return _ok(_rows(["Filler", "Hubris", "Hubris"]))

    probe.main(rank=rank)
    line = [ln for ln in capsys.readouterr().out.splitlines()
            if "Hubris" in ln and "->" in ln][0]
    assert "rank #2" in line


def test_missing_item_in_truncated_ranking_is_not_called_absent(probe, capsys):
    full = _rows([f"Filler {i}" for i in range(probe.TOP)])

    def rank(champ, arch, **kw):
        return _ok(full)

    probe.main(rank=rank)
    lines = [ln for ln in capsys.readouterr().out.splitlines()
             if "Hubris" in ln and "->" in ln]
    assert lines
    for ln in lines:
        assert "ABSENT" not in ln
        assert f"beyond top {probe.TOP}" in ln


def test_missing_item_in_complete_ranking_reads_absent(probe, capsys):
    def rank(champ, arch, **kw):
        return _ok(_rows(["Filler"]))

    probe.main(rank=rank)
    lines = [ln for ln in capsys.readouterr().out.splitlines()
             if "Hubris" in ln and "->" in ln]
    assert lines and all("ABSENT" in ln for ln in lines)


def test_fallback_ranking_is_labelled(probe, capsys):
    def rank(champ, arch, **kw):
        return _ok(_rows(["X"]), scorer="dps", fell_back=True)

    probe.main(rank=rank)
    out = capsys.readouterr().out
    assert "FELL BACK" in out


def test_docstring_names_the_client_port_not_the_retired_one(probe):
    doc = probe.__doc__ or ""
    assert "8893" not in doc
    assert str(ds_client.DEFAULT_PORT) in doc
