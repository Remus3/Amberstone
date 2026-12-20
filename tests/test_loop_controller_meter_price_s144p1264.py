"""S144-P-1264: the loop controller's spend meter reads price_per_mtok and the
transcript usage records through vetted shapes.

Measured 2026-12-17 at lane/repo HEAD 918bd5210d:

- ``_price`` read ``CFG["price_per_mtok"][tier][field]`` raw. An absent table,
  a missing tier with no ``default`` row, or a row missing ``cache_write`` /
  ``cache_read`` raised KeyError; a non-number price or token count raised
  TypeError; a NaN price made the whole spend NaN; a usage record that was a
  list raised AttributeError; a non-string model raised AttributeError.
- ``meter`` caught each of those in its PER-FILE handler, so one bad record
  silently dropped every later record of that transcript file, and nothing
  was logged. A NaN spend reached budget.json as a bare NaN token, which is
  not JSON (a browser's JSON.parse refuses it).

The fix: ``meter_price_row(table, model)`` keeps a row only when its four
prices are finite numbers >= 0 (a bool is junk), falling back to the
``default`` row, else None. ``_price`` returns None for a record it cannot
price (no usable row, a junk token count, a non-finite or absurd product)
instead of raising; an absent or null token count reads as 0. ``meter`` skips
non-mapping lines, counts unpriced records and unreadable files, keeps
summing the rest of the file, and logs ONE line per call when it skipped any.
No price is invented: an unpriceable record adds nothing, and says so.
"""
from __future__ import annotations

import importlib.util
import json
import math
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_OPS_LOOP = _ROOT / "ops" / "loop"
_SRC = _OPS_LOOP / "loop_controller.py"

_TABLE = {
    "opus": {"input": 5.0, "output": 25.0, "cache_write": 6.25, "cache_read": 0.5},
    "sonnet": {"input": 3.0, "output": 15.0, "cache_write": 3.75, "cache_read": 0.3},
    "haiku": {"input": 1.0, "output": 5.0, "cache_write": 1.25, "cache_read": 0.1},
    "default": {"input": 3.0, "output": 15.0, "cache_write": 3.75, "cache_read": 0.3},
}
_USAGE = {"input_tokens": 1000, "output_tokens": 2000,
          "cache_creation_input_tokens": 300, "cache_read_input_tokens": 4000}


def _hand(row: dict, usage: dict) -> float:
    """The pre-fix formula, by hand, for a well-formed row and record."""
    return (usage.get("input_tokens", 0) * row["input"]
            + usage.get("output_tokens", 0) * row["output"]
            + usage.get("cache_creation_input_tokens", 0) * row["cache_write"]
            + usage.get("cache_read_input_tokens", 0) * row["cache_read"]) / 1_000_000


def _load():
    name = "loop_controller_uut_s144p1264"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, _SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def controller():
    return _load()


@pytest.fixture
def priced(controller, monkeypatch):
    """The controller with a known price table and a captured log."""
    monkeypatch.setitem(controller.CFG, "price_per_mtok", json.loads(json.dumps(_TABLE)))
    lines: list[str] = []
    monkeypatch.setattr(controller, "log", lines.append)
    return controller, lines


def _record(model: object, usage: object, ts: str = "") -> str:
    return json.dumps({"timestamp": ts, "message": {"model": model, "usage": usage}})


def _transcript(tmp_path: Path, name: str, lines: list[str]) -> Path:
    p = tmp_path / name
    p.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    return p


# ------------------------------------------------------------- _price: good
@pytest.mark.parametrize(("model", "tier"), [
    ("claude-opus-5-5", "opus"), ("claude-sonnet-5-5", "sonnet"),
    ("claude-haiku-5-5", "haiku"), ("CLAUDE-OPUS-X", "opus"),
    ("something-else", "default"), ("", "default"),
])
def test_a_usable_row_prices_as_the_old_formula(priced, model, tier):
    controller, lines = priced
    got = controller._price(model, dict(_USAGE))
    assert got == pytest.approx(_hand(_TABLE[tier], _USAGE))
    assert lines == []


def test_absent_and_null_token_counts_read_as_zero(priced):
    controller, _ = priced
    usage = {"input_tokens": 1000, "output_tokens": None}
    assert controller._price("claude-haiku-5-5", usage) == pytest.approx(1000 * 1.0 / 1e6)


@pytest.mark.parametrize("model", [None, 5, ["opus"], {"m": "opus"}, b"opus"])
def test_a_non_string_model_prices_at_the_default_row(priced, model):
    controller, _ = priced
    assert controller._price(model, dict(_USAGE)) == pytest.approx(_hand(_TABLE["default"], _USAGE))


def test_a_missing_tier_falls_back_to_the_default_row(priced, monkeypatch):
    controller, _ = priced
    table = dict(_TABLE)
    del table["haiku"]
    monkeypatch.setitem(controller.CFG, "price_per_mtok", table)
    assert controller._price("claude-haiku-5-5", dict(_USAGE)) == pytest.approx(
        _hand(_TABLE["default"], _USAGE))


@pytest.mark.parametrize("field", ["input", "output", "cache_write", "cache_read"])
def test_a_junk_tier_row_falls_back_to_the_default_row(priced, monkeypatch, field):
    controller, _ = priced
    table = json.loads(json.dumps(_TABLE))
    table["opus"][field] = "abc"
    monkeypatch.setitem(controller.CFG, "price_per_mtok", table)
    assert controller._price("claude-opus-5-5", dict(_USAGE)) == pytest.approx(
        _hand(_TABLE["default"], _USAGE))


# ------------------------------------------------------------- _price: junk
@pytest.mark.parametrize("table", [
    None, [], "sonnet", 5, {},
    {"sonnet": _TABLE["sonnet"]},                       # no tier for opus, no default
    {"opus": None, "default": None},
    {"opus": [1, 2, 3, 4]},
    {"opus": {"input": 5.0, "output": 25.0}},          # the cache prices missing
    {"opus": {**_TABLE["opus"], "cache_read": float("nan")}},
    {"opus": {**_TABLE["opus"], "output": float("inf")}},
    {"opus": {**_TABLE["opus"], "input": -1.0}},
    {"opus": {**_TABLE["opus"], "input": True}},
    {"opus": {**_TABLE["opus"], "output": "25"}},
    {"opus": {**_TABLE["opus"], "cache_write": None}},
])
def test_no_usable_row_is_unpriced_not_raised(priced, monkeypatch, table):
    controller, _ = priced
    monkeypatch.setitem(controller.CFG, "price_per_mtok", table)
    assert controller._price("claude-opus-5-5", dict(_USAGE)) is None


def test_an_absent_table_is_unpriced_not_raised(priced, monkeypatch):
    controller, _ = priced
    monkeypatch.delitem(controller.CFG, "price_per_mtok")
    assert controller._price("claude-opus-5-5", dict(_USAGE)) is None


@pytest.mark.parametrize("usage", [
    [1, 2], "usage", 5,
    {"input_tokens": "1000"}, {"output_tokens": True}, {"input_tokens": -1},
    {"cache_read_input_tokens": float("nan")}, {"input_tokens": float("inf")},
    {"output_tokens": [3]}, {"input_tokens": 10**400},
    {"input_tokens": 1e308, "output_tokens": 1e308},   # finite counts, absurd product
])
def test_a_junk_usage_record_is_unpriced_not_raised(priced, usage):
    controller, _ = priced
    assert controller._price("claude-sonnet-5-5", usage) is None


# --------------------------------------------------------------- meter
def test_meter_sums_every_good_record_across_files(priced, monkeypatch, tmp_path):
    controller, lines = priced
    a = _transcript(tmp_path, "a.jsonl", [
        _record("claude-opus-5-5", _USAGE), _record("claude-haiku-5-5", _USAGE)])
    b = _transcript(tmp_path, "b.jsonl", [_record("claude-sonnet-5-5", _USAGE)])
    monkeypatch.setattr(controller, "session_files", lambda: [a, b])
    want = sum(_hand(_TABLE[t], _USAGE) for t in ("opus", "haiku", "sonnet"))
    assert controller.meter(0) == round(want, 4)
    assert lines == []


def test_one_bad_record_no_longer_drops_the_rest_of_its_file(priced, monkeypatch, tmp_path):
    controller, lines = priced
    table = json.loads(json.dumps(_TABLE))
    del table["haiku"]
    del table["default"]
    monkeypatch.setitem(controller.CFG, "price_per_mtok", table)
    f = _transcript(tmp_path, "a.jsonl", [
        _record("claude-opus-5-5", _USAGE),
        _record("claude-haiku-5-5", _USAGE),            # no row: unpriced
        _record("claude-sonnet-5-5", {"input_tokens": "x"}),  # junk count
        _record("claude-sonnet-5-5", [1, 2]),           # junk usage shape
        json.dumps([1, 2, 3]),                          # not a record
        json.dumps({"message": "text"}),                # not a message
        "not json at all",
        _record("claude-sonnet-5-5", _USAGE),
    ])
    monkeypatch.setattr(controller, "session_files", lambda: [f])
    want = _hand(_TABLE["opus"], _USAGE) + _hand(_TABLE["sonnet"], _USAGE)
    assert controller.meter(0) == round(want, 4)
    assert len(lines) == 1, lines
    assert "3 usage record" in lines[0]
    assert "price_per_mtok" in lines[0]
    assert len(lines[0]) < 200, lines[0]


def test_an_unreadable_file_is_logged_and_the_rest_still_counted(priced, monkeypatch, tmp_path):
    controller, lines = priced
    good = _transcript(tmp_path, "good.jsonl", [_record("claude-opus-5-5", _USAGE)])
    gone = tmp_path / "gone.jsonl"
    a_dir = tmp_path / "dir.jsonl"
    a_dir.mkdir()
    monkeypatch.setattr(controller, "session_files", lambda: [gone, good, a_dir])
    assert controller.meter(0) == round(_hand(_TABLE["opus"], _USAGE), 4)
    assert len(lines) == 1, lines
    assert "2 transcript file" in lines[0]


def test_meter_with_no_usable_prices_is_a_finite_zero_and_json_safe(priced, monkeypatch, tmp_path):
    controller, lines = priced
    monkeypatch.setitem(controller.CFG, "price_per_mtok",
                        {"default": {**_TABLE["default"], "input": float("nan")}})
    f = _transcript(tmp_path, "a.jsonl", [_record("x", _USAGE), _record("y", _USAGE)])
    monkeypatch.setattr(controller, "session_files", lambda: [f])
    got = controller.meter(0)
    assert got == 0.0
    assert math.isfinite(got)
    json.loads(json.dumps({"claude_usd_info": got}), parse_constant=pytest.fail)
    assert len(lines) == 1
    assert "2 usage record" in lines[0]


def test_meter_still_honours_start_ts(priced, monkeypatch, tmp_path):
    controller, lines = priced
    f = _transcript(tmp_path, "a.jsonl", [
        _record("claude-opus-5-5", _USAGE, ts="2000-01-01T00:00:00Z"),
        _record("claude-haiku-5-5", _USAGE, ts="2099-01-01T00:00:00Z"),
    ])
    monkeypatch.setattr(controller, "session_files", lambda: [f])
    start = controller._iso("2050-01-01T00:00:00")
    assert controller.meter(start) == round(_hand(_TABLE["haiku"], _USAGE), 4)
    assert lines == []


# ---------------------------------------------------- tracked configs
def test_every_tracked_config_prices_every_tier_unchanged(controller, monkeypatch):
    """No valid-config regression: each tracked ops/loop/config*.json row reads
    exactly as the pre-fix formula priced it."""
    seen = 0
    for path in sorted(_OPS_LOOP.glob("config*.json")):
        table = json.loads(path.read_text(encoding="utf-8")).get("price_per_mtok")
        if table is None:
            continue
        monkeypatch.setitem(controller.CFG, "price_per_mtok", table)
        for model, tier in (("claude-opus-5-5", "opus"), ("claude-sonnet-5-5", "sonnet"),
                            ("claude-haiku-5-5", "haiku")):
            row = table.get(tier) or table.get("default")
            assert controller._price(model, dict(_USAGE)) == pytest.approx(
                _hand(row, _USAGE)), (path.name, tier)
            seen += 1
    assert seen >= 3, "no tracked config carries a price table"
