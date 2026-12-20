"""S144-P-1391 / S144-P-1392: two silent gaps of the weekly patch refresh.

``_download_icon`` in ``scripts/data_pipeline.py`` stored any 200 reply as the
icon, so an error page became ``Ahri.png`` and every later run read it as
"already on disk". ``cmd_all`` stopped at the first step that raised, and under
pythonw.exe the traceback was lost, so the log did not say why.

No network and no real repo file: every path is inside tmp_path.
"""
from __future__ import annotations

import logging

import pytest

import scripts.data_pipeline as dp

_PNG = b"\x89PNG\r\n\x1a\nicon"
_JPEG = b"\xff\xd8\xff\xe0icon"
_PAGE = b"<html>try later</html>"
_URL = "https://cdn.invalid/img/champion/Ahri.png"


@pytest.fixture
def cdn(monkeypatch):
    """Serve ``cdn["body"]`` for every icon and count the requests."""
    state = {"body": _PNG, "asked": 0}

    def _fetch_bytes(url, timeout=30):
        state["asked"] += 1
        if isinstance(state["body"], Exception):
            raise state["body"]
        return state["body"]

    monkeypatch.setattr(dp, "_fetch_bytes", _fetch_bytes)
    monkeypatch.setattr(dp.time, "sleep", lambda _s: None)
    return state


@pytest.mark.parametrize("body", [_PAGE, b"", b"\x89PNG"], ids=["page", "empty", "cut_short"])
def test_a_reply_that_is_no_image_is_a_failure_and_writes_no_file(cdn, tmp_path, body, caplog):
    cdn["body"] = body
    dest = tmp_path / "Ahri.png"
    with caplog.at_level(logging.WARNING, logger="data_pipeline"):
        assert dp._download_icon(_URL, dest, "Ahri") is None
    assert _URL in caplog.text
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("body", [_PNG, _JPEG], ids=["png", "jpeg"])
def test_an_image_is_stored_once(cdn, tmp_path, body):
    cdn["body"] = body
    dest = tmp_path / "Ahri.png"
    assert dp._download_icon(_URL, dest, "Ahri") is True
    assert dp._download_icon(_URL, dest, "Ahri") is False
    assert dest.read_bytes() == body
    assert cdn["asked"] == 1


@pytest.mark.parametrize("stored", [_PAGE, b""], ids=["page", "empty"])
def test_a_stored_file_that_is_no_image_is_downloaded_again(cdn, tmp_path, stored):
    dest = tmp_path / "Ahri.png"
    dest.write_bytes(stored)
    assert dp._download_icon(_URL, dest, "Ahri") is True
    assert dest.read_bytes() == _PNG


def test_a_stored_file_that_is_no_image_stays_a_failure_while_the_cdn_is_down(cdn, tmp_path):
    cdn["body"] = OSError("no route")
    dest = tmp_path / "Ahri.png"
    dest.write_bytes(_PAGE)
    assert dp._download_icon(_URL, dest, "Ahri") is None


_STEPS = ("cmd_ddragon", "cmd_items_index", "cmd_champions_index", "cmd_spells_index",
          "cmd_runes", "cmd_icons", "cmd_aram_builds", "cmd_rank_tiers")


@pytest.fixture
def steps(monkeypatch):
    """Replace every step; returns (results by step, steps reached)."""
    results, reached = dict.fromkeys(_STEPS, True), []

    def _stub(name):
        def _step():
            reached.append(name)
            if isinstance(results[name], Exception):
                raise results[name]
            return results[name]
        _step.__name__ = name
        return _step

    for name in _STEPS:
        monkeypatch.setattr(dp, name, _stub(name))
    return results, reached


@pytest.mark.parametrize("broken", _STEPS)
def test_a_step_that_raises_is_named_and_the_other_steps_run(steps, broken, caplog):
    results, reached = steps
    results[broken] = OSError("disk full")
    with caplog.at_level(logging.INFO, logger="data_pipeline"):
        assert dp.cmd_all() is False
    assert tuple(reached) == _STEPS
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1
    assert broken in errors[0].getMessage()
    assert "OSError: disk full" in caplog.text
    assert "Pipeline complete " not in caplog.text


def test_a_step_that_returns_false_fails_the_run_without_an_error_line(steps, caplog):
    results, reached = steps
    results["cmd_icons"] = False
    with caplog.at_level(logging.INFO, logger="data_pipeline"):
        assert dp.cmd_all() is False
    assert tuple(reached) == _STEPS
    assert not [r for r in caplog.records if r.levelno == logging.ERROR]


def test_a_clean_run_is_true(steps, caplog):
    _, reached = steps
    with caplog.at_level(logging.INFO, logger="data_pipeline"):
        assert dp.cmd_all() is True
    assert tuple(reached) == _STEPS
    assert "Pipeline complete " in caplog.text


def test_an_interrupt_still_ends_the_run(steps, monkeypatch):
    _, reached = steps

    def _interrupted():
        raise KeyboardInterrupt

    monkeypatch.setattr(dp, "cmd_runes", _interrupted)
    with pytest.raises(KeyboardInterrupt):
        dp.cmd_all()
    assert tuple(reached) == _STEPS[:4]
