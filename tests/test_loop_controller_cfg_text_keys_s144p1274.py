"""S144-P-1274: the loop controller reads its two free-text config keys through a vetted shape.

Measured 2026-12-17 at lane/repo HEAD 1cebf9129d (ops/loop/loop_controller.py).
Two CFG keys were read raw and used as text:

- ``directive_suffix``: ``build_director_context`` did
  ``ctx += "\\n\\n" + DIRECTIVE_SUFFIX_HEADER + "\\n" + suffix``, so any truthy
  non-str value (a list, a number, an object) raised TypeError. ``director()``
  does not catch it, so every director cycle died the same way.
- ``session_jsonl``: ``session_files`` did ``Path(pin)`` on any truthy value, so a
  number or a list raised TypeError out of ``meter()``, which ``main()`` calls
  every cycle with no try.

The fix: ``cfg_text`` returns a str value verbatim, reads an absent key or null
as "" silently, and reads any other value as "" with one log line naming the
key. Both call sites and ``main()``'s session pin go through it.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_SRC = _ROOT / "ops" / "loop" / "loop_controller.py"

_JUNK = [123, 1.5, True, ["a"], {"a": 1}, [], 0]


def _load():
    name = "loop_controller_uut_s144p1274"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, _SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def lc(monkeypatch):
    mod = _load()
    lines: list[str] = []
    monkeypatch.setattr(mod, "log", lines.append)
    mod._test_log = lines
    return mod


@pytest.mark.parametrize("raw", _JUNK, ids=repr)
def test_cfg_text_reads_a_non_str_value_as_empty_and_logs_it(lc, raw):
    lines: list[str] = []
    assert lc.cfg_text({"directive_suffix": raw}, "directive_suffix", lines.append) == ""
    assert len(lines) == 1
    assert "directive_suffix" in lines[0]


def test_cfg_text_absent_or_null_is_empty_and_silent(lc):
    lines: list[str] = []
    assert lc.cfg_text({}, "session_jsonl", lines.append) == ""
    assert lc.cfg_text({"session_jsonl": None}, "session_jsonl", lines.append) == ""
    assert lines == []


def test_cfg_text_keeps_a_str_verbatim(lc):
    lines: list[str] = []
    assert lc.cfg_text({"k": "  a b\n"}, "k", lines.append) == "  a b\n"
    assert lc.cfg_text({"k": ""}, "k", lines.append) == ""
    assert lines == []


def test_cfg_text_shortens_a_long_junk_value_in_its_log_line(lc):
    lines: list[str] = []
    lc.cfg_text({"k": list(range(500))}, "k", lines.append)
    assert len(lines) == 1
    assert len(lines[0]) < 200


@pytest.mark.parametrize("raw", [123, ["a"], {"a": 1}], ids=repr)
def test_director_context_survives_a_junk_directive_suffix(lc, monkeypatch, tmp_path, raw):
    monkeypatch.setitem(lc.CFG, "directive_suffix", raw)
    ctx = lc.build_director_context({}, "", root=tmp_path, ctl=tmp_path)
    assert lc.DIRECTIVE_SUFFIX_HEADER not in ctx
    assert any("directive_suffix" in m for m in lc._test_log)


def test_director_context_still_carries_a_text_suffix(lc, monkeypatch, tmp_path):
    monkeypatch.setitem(lc.CFG, "directive_suffix", "SUFFIX-MARKER-1274")
    ctx = lc.build_director_context({}, "", root=tmp_path, ctl=tmp_path)
    assert lc.DIRECTIVE_SUFFIX_HEADER + "\nSUFFIX-MARKER-1274" in ctx
    assert lc._test_log == []


@pytest.mark.parametrize("raw", [5, ["x.jsonl"], {"p": 1}, True], ids=repr)
def test_session_files_survives_a_junk_pin(lc, monkeypatch, tmp_path, raw):
    (tmp_path / "newest.jsonl").write_bytes(b"{}\n")
    monkeypatch.setattr(lc, "_transcript_dir", lambda: tmp_path)
    monkeypatch.setitem(lc.CFG, "session_jsonl", raw)
    assert lc.session_files() == [tmp_path / "newest.jsonl"]
    assert any("session_jsonl" in m for m in lc._test_log)


def test_session_files_keeps_a_text_pin(lc, monkeypatch, tmp_path):
    pin = tmp_path / "pinned.jsonl"
    sub = tmp_path / "pinned" / "subagents"
    sub.mkdir(parents=True)
    (sub / "a.jsonl").write_bytes(b"{}\n")
    monkeypatch.setattr(lc, "_transcript_dir", lambda: tmp_path)
    monkeypatch.setitem(lc.CFG, "session_jsonl", str(pin))
    assert lc.session_files() == [pin, sub / "a.jsonl"]
    assert lc._test_log == []


def test_meter_survives_a_junk_pin(lc, monkeypatch, tmp_path):
    monkeypatch.setattr(lc, "_transcript_dir", lambda: tmp_path)
    monkeypatch.setitem(lc.CFG, "session_jsonl", 42)
    assert lc.meter(0.0) == 0.0
