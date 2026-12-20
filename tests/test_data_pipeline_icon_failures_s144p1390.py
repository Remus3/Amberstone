"""S144-P-1390: a failed icon download reaches the result of the pipeline step.

``cmd_runes`` and ``cmd_icons`` in ``scripts/data_pipeline.py`` counted an icon
that could not be downloaded as "already existed" and returned True, so the
weekly RC-PatchRefresh task exited 0 and session start had nothing to name.

No network and no real repo file: every path is redirected into tmp_path and
``_fetch_bytes`` / ``_fetch_json`` are stubbed.
"""
from __future__ import annotations

import json
import logging
import urllib.error

import pytest

import scripts.data_pipeline as dp

_LIVE = "16.18.1"
_PNG = b"\x89PNG\r\n\x1a\nicon"


def _meta_doc(*names: str) -> dict:
    return {"version": _LIVE, "data": {
        name: {"id": name, "key": str(n), "name": name, "image": {"full": f"{name}.png"}}
        for n, name in enumerate(names, 1)}}


@pytest.fixture
def pipeline(tmp_path, monkeypatch):
    """Two champions, one spell, one rune tree; returns (meta, icons, down, asked)."""
    meta, icons = tmp_path / "meta", tmp_path / "icons"
    meta.mkdir()
    down, asked = set(), []

    def _fetch_bytes(url, timeout=30):
        name = url.rsplit("/", 1)[-1]
        asked.append(name)
        if name in down:
            raise urllib.error.URLError("no route")
        return _PNG

    def _no_json(url, timeout=15):
        pytest.fail(f"unexpected JSON fetch: {url}")

    monkeypatch.setattr(dp, "META", meta)
    monkeypatch.setattr(dp, "ICONS", icons)
    monkeypatch.setattr(dp, "_get_live_version", lambda: _LIVE)
    monkeypatch.setattr(dp, "_fetch_bytes", _fetch_bytes)
    monkeypatch.setattr(dp, "_fetch_json", _no_json)
    monkeypatch.setattr(dp.time, "sleep", lambda _s: None)
    _store(meta / "ddragon_champions.json", _meta_doc("Ahri", "Garen"))
    _store(meta / "ddragon_summoner_spells.json", _meta_doc("SummonerFlash"))
    _store(meta / "ddragon_runes_version.json", {"version": _LIVE})
    _store_runes(meta, "perk-images/Conqueror.png")
    return meta, icons, down, asked


def _store(path, doc):
    path.write_bytes(json.dumps(doc).encode("utf-8"))


def _store_runes(meta, rune_icon):
    _store(meta / "ddragon_runes.json", [
        {"name": "Precision", "icon": "perk-images/Precision.png",
         "slots": [{"runes": [{"name": "Conqueror", "icon": rune_icon}]}]}])


_STEPS = [
    pytest.param("cmd_icons", "Garen.png", "Champion icons: 1 downloaded, 0 already existed, 1 failed",
                 id="champion"),
    pytest.param("cmd_icons", "SummonerFlash.png",
                 "Spell icons: 0 downloaded, 0 already existed, 1 failed", id="spell"),
    pytest.param("cmd_runes", "Precision.png",
                 "Rune icons: 1 downloaded, 0 already existed, 1 failed", id="rune_tree"),
    pytest.param("cmd_runes", "Conqueror.png",
                 "Rune icons: 1 downloaded, 0 already existed, 1 failed", id="rune"),
]


@pytest.mark.parametrize(("step", "lost", "tally"), _STEPS)
def test_a_failed_icon_fails_the_step_and_the_next_run_gets_it(pipeline, step, lost, tally, caplog):
    _, icons, down, asked = pipeline
    down.add(lost)
    with caplog.at_level(logging.INFO, logger="data_pipeline"):
        assert getattr(dp, step)() is False
    assert tally in caplog.text
    assert lost in caplog.text
    assert not list(icons.rglob(lost))

    down.clear()
    del asked[:]
    assert getattr(dp, step)() is True
    assert asked == [lost]
    assert [p.read_bytes() for p in icons.rglob(lost)] == [_PNG]


@pytest.mark.parametrize(("step", "tally"), [
    ("cmd_icons", "Champion icons: 0 downloaded, 2 already existed, 0 failed"),
    ("cmd_icons", "Spell icons: 0 downloaded, 1 already existed, 0 failed"),
    ("cmd_runes", "Rune icons: 0 downloaded, 2 already existed, 0 failed"),
])
def test_icons_already_on_disk_are_not_failures(pipeline, step, tally, caplog):
    _, _, _, asked = pipeline
    assert getattr(dp, step)() is True
    del asked[:]
    with caplog.at_level(logging.INFO, logger="data_pipeline"):
        assert getattr(dp, step)() is True
    assert asked == []
    assert tally in caplog.text


def test_a_failed_champion_icon_does_not_stop_the_icons_after_it(pipeline):
    _, icons, down, asked = pipeline
    down.add("Ahri.png")
    assert dp.cmd_icons() is False
    assert asked == ["Ahri.png", "Garen.png", "SummonerFlash.png"]
    assert (icons / "spells" / "SummonerFlash.png").is_file()


@pytest.mark.parametrize("table", ["ddragon_champions.json", "ddragon_summoner_spells.json"])
def test_an_icon_name_that_is_no_file_name_fails_the_step(pipeline, table):
    meta, _, _, _ = pipeline
    doc = _meta_doc("Evil")
    doc["data"]["Evil"]["image"]["full"] = ".."
    _store(meta / table, doc)
    assert dp.cmd_icons() is False


def test_a_rune_icon_name_that_is_no_file_name_is_named_and_fails_the_step(pipeline, caplog):
    meta, _, _, asked = pipeline
    _store_runes(meta, "..")
    with caplog.at_level(logging.WARNING, logger="data_pipeline"):
        assert dp.cmd_runes() is False
    assert "Conqueror" in caplog.text
    assert asked == ["Precision.png"]


def test_a_rune_that_names_no_icon_is_not_a_failure(pipeline):
    meta, _, _, asked = pipeline
    _store_runes(meta, "")
    assert dp.cmd_runes() is True
    assert asked == ["Precision.png"]


def test_the_full_run_reports_a_failed_icon_and_still_runs_every_step(pipeline, monkeypatch):
    _, _, down, _ = pipeline
    down.add("Conqueror.png")
    reached = []
    for step in ("cmd_ddragon", "cmd_items_index", "cmd_champions_index", "cmd_spells_index",
                 "cmd_aram_builds", "cmd_rank_tiers"):
        monkeypatch.setattr(dp, step, lambda step=step: reached.append(step) or True)
    assert not dp.cmd_all()
    assert reached[-2:] == ["cmd_aram_builds", "cmd_rank_tiers"]
