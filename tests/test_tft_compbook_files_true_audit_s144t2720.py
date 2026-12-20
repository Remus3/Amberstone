"""True-audit pass of tft/compbook_files.py (S144-T-2720..2724; closes S144-R-74).

The module promises "Nothing here raises" and fail-soft reads. Measured gaps:
  S144-T-2720  a deeply nested comp file raised RecursionError (from the stat-key
               walk at depth 3000, from json.loads at depth 20000), which the route
               turned into a missing Comp Book; nesting is now capped and refused.
  S144-T-2721  a UTF-8 BOM copy of a good comp or selection file was rejected.
  S144-T-2722  load_selected accepted a float set_id (19.0) and a bool set number.
  S144-T-2723  save_selected wrote NaN / Infinity (not strict JSON) and raised on a
               non-numeric clock value.
  S144-T-2724  load_curated checked the size with stat() and then read the whole
               file, so a file that grew in between was read unbounded.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tft import compbook_files as cf

GOOD_SOURCE = "operator-measured: my own games, Riot set-data ids only"


def _good() -> dict:
    return {"_source": GOOD_SOURCE, "schema": 1, "set_id": 19,
            "comps": [{"comp_id": "op-x", "carry": {"unit_api": "U", "items": []},
                       "boards": {"early": ["U"], "mid": ["U"], "late": ["U"]}}]}


def _write_curated(root: Path, data: bytes) -> Path:
    p = cf.curated_path(19, root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def _nested(depth: int) -> bytes:
    inner = "[" * depth + "]" * depth
    return ('{"_source": "' + GOOD_SOURCE + '", "x": ' + inner + "}").encode("ascii")


# ------------------------------------------------------------ S144-T-2720 depth

@pytest.mark.parametrize("depth", [3000, 20000])
def test_deep_comp_file_is_refused_not_raised(tmp_path, depth):
    _write_curated(tmp_path, _nested(depth))
    assert cf.load_curated(19, tmp_path) is None


def test_shallow_control_still_loads(tmp_path):
    _write_curated(tmp_path, json.dumps(_good()).encode("utf-8"))
    assert cf.load_curated(19, tmp_path) == _good()


def test_nesting_at_the_cap_loads_and_one_past_is_refused(tmp_path):
    cap = cf.CURATED_MAX_DEPTH
    # the top-level object is depth 1, so "x" holding (cap - 1) lists reaches the cap
    _write_curated(tmp_path, _nested(cap - 1))
    assert cf.load_curated(19, tmp_path) is not None
    _write_curated(tmp_path, _nested(cap))
    assert cf.load_curated(19, tmp_path) is None


def test_curated_problems_names_deep_nesting_without_raising():
    doc = {"_source": GOOD_SOURCE, "x": json.loads("[" * 3000 + "]" * 3000)}
    probs = cf.curated_problems(doc)
    assert probs and any("nest" in p for p in probs)


def test_depth_cap_is_generous_for_a_real_comp_file():
    assert cf.CURATED_MAX_DEPTH >= 16


# ------------------------------------------------------------ S144-T-2721 BOM

def test_bom_comp_file_loads(tmp_path):
    _write_curated(tmp_path, b"\xef\xbb\xbf" + json.dumps(_good()).encode("utf-8"))
    assert cf.load_curated(19, tmp_path) == _good()


def test_bom_selection_file_loads(tmp_path):
    p = cf.selected_path(tmp_path)
    p.parent.mkdir(parents=True)
    p.write_bytes(b"\xef\xbb\xbf" + json.dumps({"set_id": 19, "comp_id": "op-x"}).encode())
    assert cf.load_selected(19, tmp_path) == "op-x"


# ------------------------------------------------------------ S144-T-2722 set typing

@pytest.mark.parametrize("stored", [19.0, True])
def test_selection_set_id_must_be_a_real_int(tmp_path, stored):
    p = cf.selected_path(tmp_path)
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({"set_id": stored, "comp_id": "op-x"}), encoding="utf-8")
    want = 1 if stored is True else 19
    assert cf.load_selected(want, tmp_path) is None


@pytest.mark.parametrize("n", [True, 0, -1, 1000, 19.0, "19", None])
def test_load_selected_bad_set_number_is_none(tmp_path, n):
    p = cf.selected_path(tmp_path)
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({"set_id": 1, "comp_id": "op-x"}), encoding="utf-8")
    assert cf.load_selected(n, tmp_path) is None


# ------------------------------------------------------------ S144-T-2723 clock

@pytest.mark.parametrize("now", [float("nan"), float("inf"), float("-inf"), "abc", object(),
                                 True, 10 ** 400])
def test_save_selected_bad_clock_refuses_and_never_raises(tmp_path, now):
    assert cf.save_selected(19, "op-x", tmp_path, now=now) is False
    assert not cf.selected_path(tmp_path).exists()


def test_save_selected_writes_strict_json(tmp_path):
    assert cf.save_selected(19, "op-x", tmp_path, now=1234.5) is True
    text = cf.selected_path(tmp_path).read_text(encoding="utf-8")

    def _reject(tok):
        raise ValueError(tok)
    doc = json.loads(text, parse_constant=_reject)
    assert doc == {"set_id": 19, "comp_id": "op-x", "at": 1234.5}


def test_save_selected_int_clock_is_accepted(tmp_path):
    assert cf.save_selected(19, None, tmp_path, now=100) is True
    assert json.loads(cf.selected_path(tmp_path).read_text(encoding="utf-8"))["at"] == 100.0


# ------------------------------------------------------------ S144-T-2724 bounded read

def test_comp_file_that_grew_past_the_cap_after_stat_is_refused(tmp_path, monkeypatch):
    """stat() reports a small file but the bytes on disk exceed the cap: the read is bounded."""
    big = _good()
    big["pad"] = "a" * (cf.CURATED_MAX_BYTES + 10)
    p = _write_curated(tmp_path, json.dumps(big).encode("utf-8"))
    real_stat = Path.stat

    class _Small:
        st_size = 10

    def fake_stat(self, *a, **k):
        if self == p:
            return _Small()
        return real_stat(self, *a, **k)
    monkeypatch.setattr(Path, "stat", fake_stat)
    assert cf.load_curated(19, tmp_path) is None


def test_selection_file_that_grew_past_the_cap_after_stat_is_refused(tmp_path, monkeypatch):
    p = cf.selected_path(tmp_path)
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({"set_id": 19, "comp_id": "op-x", "pad": "a" * 8192}),
                 encoding="utf-8")
    real_stat = Path.stat

    class _Small:
        st_size = 10

    def fake_stat(self, *a, **k):
        if self == p:
            return _Small()
        return real_stat(self, *a, **k)
    monkeypatch.setattr(Path, "stat", fake_stat)
    assert cf.load_selected(19, tmp_path) is None


def test_comp_file_exactly_at_the_cap_still_loads(tmp_path):
    doc = _good()
    base = len(json.dumps(dict(doc, pad="")).encode("utf-8"))
    doc["pad"] = "a" * (cf.CURATED_MAX_BYTES - base)
    data = json.dumps(doc).encode("utf-8")
    assert len(data) == cf.CURATED_MAX_BYTES
    _write_curated(tmp_path, data)
    assert cf.load_curated(19, tmp_path) == doc


def test_comp_file_that_is_a_directory_is_none(tmp_path):
    cf.curated_path(19, tmp_path).mkdir(parents=True)
    assert cf.load_curated(19, tmp_path) is None


def _fake_small_stat(monkeypatch, target: Path) -> None:
    real_stat = Path.stat

    class _Small:
        st_size = 10

    def fake_stat(self, *a, **k):
        if self == target:
            return _Small()
        return real_stat(self, *a, **k)
    monkeypatch.setattr(Path, "stat", fake_stat)


def test_valid_json_padded_past_the_cap_is_refused_not_truncated(tmp_path, monkeypatch):
    """A good doc padded with whitespace past the cap is refused, though its prefix parses."""
    data = json.dumps(_good()).encode("utf-8")
    data += b" " * (cf.CURATED_MAX_BYTES + 50 - len(data))
    p = _write_curated(tmp_path, data)
    _fake_small_stat(monkeypatch, p)
    assert cf.load_curated(19, tmp_path) is None


@pytest.mark.parametrize("which", ["curated", "selected"])
def test_reads_never_ask_for_more_than_cap_plus_one_byte(tmp_path, monkeypatch, which):
    if which == "curated":
        p = _write_curated(tmp_path, json.dumps(_good()).encode("utf-8"))
        cap = cf.CURATED_MAX_BYTES
    else:
        assert cf.save_selected(19, "op-x", tmp_path, now=1.0)
        p = cf.selected_path(tmp_path)
        cap = cf.SELECTED_MAX_BYTES
    sizes: list = []
    real_open = Path.open

    class _Spy:
        def __init__(self, fh):
            self._fh = fh

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self._fh.close()
            return False

        def read(self, size=-1):
            sizes.append(size)
            return self._fh.read(size)

    def spy_open(self, *a, **k):
        fh = real_open(self, *a, **k)
        return _Spy(fh) if self == p else fh
    monkeypatch.setattr(Path, "open", spy_open)
    if which == "curated":
        assert cf.load_curated(19, tmp_path) == _good()
    else:
        assert cf.load_selected(19, tmp_path) == "op-x"
    assert sizes and all(0 <= s <= cap + 1 for s in sizes)
