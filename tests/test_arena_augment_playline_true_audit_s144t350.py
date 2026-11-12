# arch: true-audit regressions for the Arena augment play-line | section=tests | frozen=no
"""s144 true-audit cycle 350 regressions for core.arena_augment_playline.

core.arena_deterministic_coach.build_block calls ``play_line`` on every live
Arena coaching tick with ``state["augments"]``. Each test below was written
RED against the pre-audit module and pins one finding:

- S144-T-1059: ``play_line`` documents "NEVER raises", yet an infinite
  ``max_augments`` raised OverflowError and an iterable raising anything
  outside TypeError / ValueError / AttributeError escaped.
- S144-T-1060: the input was materialised with ``list()`` before the cap
  applied, so an endless iterable hung the tick.
- S144-T-1061: one augment named twice (apiName plus display name, or a
  repeat) was served twice and spent the cap.
- S144-T-1062: the display name was served raw - a ``|`` inside it split the
  SEPARATOR-joined line, markup and newlines reached the player, and a
  non-str name was served as its repr.
- S144-T-1063: the loader read a BOM-prefixed current.txt as a patch that
  does not exist, joined a path-segment patch token unchecked, let a
  RecursionError out of json.loads, and cached a table with no ``augments``
  list as a silent success.

Every fixture is a synthetic table under tmp_path; the live data file is
never touched.
"""
from __future__ import annotations

import itertools
import json
import logging
from pathlib import Path

import pytest

from core import arena_augment_playline as apl

_PATCH = "99.1.1"


@pytest.fixture(autouse=True)
def _clear_cache():
    apl.reset_cache()
    yield
    apl.reset_cache()


def _table(tmp_path: Path, rows: object, *, patch_text: str = _PATCH,
           raw: str | None = None) -> Path:
    """Plant a synthetic DS dir: current.txt plus <patch>/arena_augments.json."""
    (tmp_path / "current.txt").write_text(patch_text, encoding="utf-8")
    patch_dir = tmp_path / _PATCH
    patch_dir.mkdir(exist_ok=True)
    body = raw if raw is not None else json.dumps({"augments": rows})
    (patch_dir / "arena_augments.json").write_text(body, encoding="utf-8")
    return tmp_path


_ROWS = [
    {"apiName": "TankEngine", "name": "Tank Engine",
     "desc": "Gain bonus health after every round you win."},
    {"apiName": "Sniper", "name": "Sniper",
     "desc": "Deal more damage to enemies far away from you."},
    {"apiName": "Juiced", "name": "Juiced",
     "desc": "Your abilities refund mana when they hit."},
]


@pytest.fixture
def ds(tmp_path, monkeypatch):
    monkeypatch.setattr(apl, "_DS_DIR", _table(tmp_path, _ROWS))
    return tmp_path


# --- S144-T-1059: NEVER raises -------------------------------------------


@pytest.mark.parametrize("cap", [float("inf"), 10**400])
def test_unbounded_cap_falls_back_to_default_without_raising(ds, cap):
    feed = ["TankEngine", "Sniper", "Juiced", "TankEngine"]
    expected = apl.play_line(feed)
    assert expected.count("Playing ") == apl._MAX_AUGMENTS
    assert apl.play_line(feed, max_augments=cap) == expected


def test_negative_infinite_cap_describes_nothing(ds):
    assert apl.play_line(["TankEngine"], max_augments=float("-inf")) == ""


def test_nan_cap_falls_back_to_default(ds):
    assert apl.play_line(["Sniper"], max_augments=float("nan")).startswith(
        "Playing Sniper")


class _Boom(RuntimeError):
    pass


def _exploding():
    yield "TankEngine"
    raise _Boom("payload-text-that-must-not-be-logged")


def test_iterable_raising_unexpected_error_returns_empty_and_logs_class(
        ds, caplog):
    caplog.set_level(logging.WARNING, logger=apl.__name__)
    assert apl.play_line(_exploding()) == ""
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "_Boom" in text
    assert "payload-text-that-must-not-be-logged" not in text


def test_unexpected_error_warning_is_throttled(ds, caplog):
    caplog.set_level(logging.WARNING, logger=apl.__name__)
    for _ in range(5):
        assert apl.play_line(_exploding()) == ""
    hits = [r for r in caplog.records if "_Boom" in r.getMessage()]
    assert len(hits) == 1


# --- S144-T-1060: bounded iteration ---------------------------------------


class _Endless:
    """An "endless" iterable that counts what it hands out.

    It stops itself at a hard ceiling so a regression fails fast instead of
    hanging the run or eating memory; the assertion is on ``pulled``.
    """

    _CEILING = 100_000

    def __init__(self, source):
        self._source = source
        self.pulled = 0

    def __iter__(self):
        for item in itertools.islice(self._source, self._CEILING):
            self.pulled += 1
            yield item


@pytest.mark.parametrize("source", [
    lambda: itertools.repeat("not-an-augment"),
    itertools.count,
    lambda: itertools.cycle(["TankEngine", "Sniper"]),
], ids=["unresolvable", "non-str", "repeating-resolvable"])
def test_endless_iterable_is_read_only_up_to_the_bound(ds, source):
    feed = _Endless(source())
    line = apl.play_line(feed)
    assert feed.pulled <= apl._MAX_INSPECT
    assert line.count("Playing ") <= 2


@pytest.mark.parametrize("cap", [1, 2])
def test_reaching_the_cap_pulls_no_further_entry(ds, cap):
    feed = _Endless(itertools.chain(
        ["Sniper", "Juiced"], itertools.repeat("not-an-augment")))
    line = apl.play_line(feed, max_augments=cap)
    assert line.count("Playing ") == cap
    assert feed.pulled == cap


def test_entries_past_the_inspection_bound_are_not_read(ds):
    junk = ["x"] * apl._MAX_INSPECT
    assert apl.play_line([*junk, "TankEngine"]) == ""
    assert apl.play_line([*junk[1:], "TankEngine"]).startswith(
        "Playing Tank Engine")


# --- S144-T-1061: one augment, one segment ---------------------------------


def test_apiname_and_display_name_of_one_augment_serve_one_segment(ds):
    line = apl.play_line(["TankEngine", "Tank Engine", "tank engine"])
    assert line.count("Playing Tank Engine") == 1
    assert apl.SEPARATOR not in line


def test_duplicates_do_not_spend_the_cap(ds):
    line = apl.play_line(["Sniper", "Sniper", "Sniper", "Juiced"],
                         max_augments=2)
    assert line.split(apl.SEPARATOR) == [
        apl.play_line(["Sniper"]), apl.play_line(["Juiced"])]


# --- S144-T-1062: the name is sanitised like the effect --------------------


def _one(tmp_path, monkeypatch, row):
    monkeypatch.setattr(apl, "_DS_DIR", _table(tmp_path, [row]))
    return apl.play_line([row.get("apiName", "")])


def test_pipe_in_name_cannot_split_the_line(tmp_path, monkeypatch):
    line = _one(tmp_path, monkeypatch, {
        "apiName": "FireIce", "name": "Fire | Ice",
        "desc": "Burn and chill enemies you hit."})
    assert line
    assert len(line.split(apl.SEPARATOR)) == 1
    assert "|" not in line


def test_markup_and_newlines_in_name_are_not_served(tmp_path, monkeypatch):
    line = _one(tmp_path, monkeypatch, {
        "apiName": "Bold", "name": "<b>Bold</b>\n  Move",
        "desc": "Dash further after you cast."})
    assert line.startswith("Playing Bold Move: ")
    assert "<" not in line
    assert "\n" not in line


@pytest.mark.parametrize("name", [123, ["Tank"], {"n": "Tank"}, True])
def test_non_str_name_is_not_served_as_its_repr(tmp_path, monkeypatch, name):
    line = _one(tmp_path, monkeypatch, {
        "apiName": "Odd", "name": name,
        "desc": "Gain health and armor every round."})
    assert line == ""


def test_markup_only_name_is_not_served(tmp_path, monkeypatch):
    line = _one(tmp_path, monkeypatch, {
        "apiName": "Empty", "name": "<i></i>",
        "desc": "Gain health and armor every round."})
    assert line == ""


@pytest.mark.parametrize("desc", [["Gain armor and health."],
                                  {"text": "Gain armor and health."}, 42])
def test_non_str_desc_degrades_to_name_only(tmp_path, monkeypatch, desc):
    line = _one(tmp_path, monkeypatch, {
        "apiName": "Plain", "name": "Plain", "desc": desc})
    assert line == "Playing Plain."


# --- S144-T-1063: the loader ---------------------------------------------


def test_bom_prefixed_patch_pointer_still_loads(tmp_path, monkeypatch):
    monkeypatch.setattr(apl, "_DS_DIR",
                        _table(tmp_path, _ROWS, patch_text="\ufeff" + _PATCH))
    assert apl.play_line(["Sniper"]).startswith("Playing Sniper")


@pytest.mark.parametrize("token", [
    "../outside", "..", "a/b", "a\\b", "C:x", "C:", "x:", "16.22..1"])
def test_patch_resolver_refuses_every_path_segment_token(
        tmp_path, monkeypatch, token):
    """Pinned at the resolver, so no bait file outside tmp_path is needed.

    A drive-relative token such as "C:x" resolves against another drive's
    working directory; planting a table there would write outside tmp_path.
    """
    (tmp_path / "current.txt").write_text(token, encoding="utf-8")
    monkeypatch.setattr(apl, "_DS_DIR", tmp_path)
    assert apl._resolve_patch() is None


def test_patch_resolver_keeps_a_plain_patch_token(tmp_path, monkeypatch):
    (tmp_path / "current.txt").write_text(" 16.22.1\n", encoding="utf-8")
    monkeypatch.setattr(apl, "_DS_DIR", tmp_path)
    assert apl._resolve_patch() == "16.22.1"


@pytest.mark.parametrize("token", ["../outside", "..", "a/b", "a\\b"])
def test_path_segment_patch_token_is_refused(tmp_path, monkeypatch, caplog,
                                             token):
    ds_dir = tmp_path / "ds"
    ds_dir.mkdir()
    (ds_dir / "current.txt").write_text(token, encoding="utf-8")
    # A real table where the traversal would land, so a missing refusal
    # shows up as rows loaded rather than as a coincidental OSError. Only
    # targets INSIDE tmp_path are planted: a drive-relative token such as
    # "C:x" resolves against another drive's cwd, so it is never planted
    # (the refusal is asserted without the bait).
    for target in (tmp_path, tmp_path / "outside", ds_dir / "a" / "b"):
        assert target.resolve().is_relative_to(tmp_path.resolve())
        target.mkdir(parents=True, exist_ok=True)
        (target / "arena_augments.json").write_text(
            json.dumps({"augments": _ROWS}), encoding="utf-8")
    monkeypatch.setattr(apl, "_DS_DIR", ds_dir)
    caplog.set_level(logging.WARNING, logger=apl.__name__)
    assert apl._rows() == []
    assert apl._ROWS_CACHE is None


def test_deeply_nested_table_does_not_raise(tmp_path, monkeypatch):
    monkeypatch.setattr(apl, "_DS_DIR",
                        _table(tmp_path, None, raw="[" * 200000))
    assert apl._rows() == []
    assert apl.play_line(["Sniper"]) == ""
    assert apl._ROWS_CACHE is None


@pytest.mark.parametrize("raw", [
    json.dumps({"augments": {"TankEngine": _ROWS[0]}}),
    json.dumps({"rows": _ROWS}),
    json.dumps({"augments": None}),
])
def test_table_without_an_augments_list_is_a_failure_not_cached(
        tmp_path, monkeypatch, caplog, raw):
    monkeypatch.setattr(apl, "_DS_DIR", _table(tmp_path, None, raw=raw))
    caplog.set_level(logging.WARNING, logger=apl.__name__)
    assert apl._rows() == []
    assert apl._ROWS_CACHE is None
    assert any("augment" in r.getMessage() for r in caplog.records)


def test_repaired_table_is_read_after_a_shape_failure(tmp_path, monkeypatch):
    ds_dir = _table(tmp_path, None, raw=json.dumps({"augments": {}}))
    monkeypatch.setattr(apl, "_DS_DIR", ds_dir)
    assert apl._rows() == []
    (ds_dir / _PATCH / "arena_augments.json").write_text(
        json.dumps({"augments": _ROWS}), encoding="utf-8")
    apl._ROWS_GATE.reset()  # skip the backoff window, not the cache
    assert len(apl._rows()) == len(_ROWS)


def test_empty_augments_list_is_a_valid_cached_load(tmp_path, monkeypatch):
    monkeypatch.setattr(apl, "_DS_DIR", _table(tmp_path, []))
    assert apl._rows() == []
    assert apl._ROWS_CACHE == []
