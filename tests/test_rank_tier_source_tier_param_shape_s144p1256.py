"""S144-P-1256: a non-string ``tier_param`` in config/rank_tier_source.json reads as
absent, so the tier rides in the default ``tier`` query key.

core/rank_tier_source.py fed ``str(cfg.get("tier_param", ""))`` to ``_build_url``, so a
config written as ``"tier_param": null`` built the query key ``None`` (``?None=gold``),
``5`` built ``5``, ``true`` built ``True`` and a list built its repr - a live fetch
against the wrong parameter, while the template's _doc promised "empty = tier". Only a
string is honoured (and trimmed); anything else counts as empty, exactly like a blank
string. ``_config_identity`` reads the key the same way, so a null and an empty
tier_param share one cache identity, while two different string keys still do not.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core import rank_tier_source as RTS  # noqa: E402

_ENDPOINT = "https://agg.example/agg"


@pytest.fixture(autouse=True)
def _reset_cache():
    RTS._reset_cache_for_tests()
    yield
    RTS._reset_cache_for_tests()


def _fetch_url(tmp_path, monkeypatch, tier_param) -> str:
    """Run fetch_rows against a config carrying ``tier_param`` and return the one URL
    the HTTP seam was handed."""
    cfg_path = tmp_path / "rank_tier_source.json"
    cfg_path.write_bytes(json.dumps(
        {"endpoint": _ENDPOINT, "tier_param": tier_param, "enabled": True}).encode("utf-8"))
    monkeypatch.setattr(RTS, "_CONFIG_PATH", cfg_path)
    calls: list[str] = []

    def _fake(url, timeout_s=RTS._TIMEOUT_S):
        calls.append(url)
        return {"schema": 1, "tier": "gold", "mode": "SR", "data": [
            {"role": "all", "bracket": "early", "metric": "cs", "avg": 150.0}]}

    monkeypatch.setattr(RTS, "_http_get_json", _fake)
    rows = RTS.fetch_rows("gold", "SR")
    assert rows, "the stub payload should validate - the seam was not reached"
    assert len(calls) == 1
    return calls[0]


@pytest.mark.parametrize("tier_param", [None, 5, 1.5, True, False, ["rank"], {"k": "v"}, "", "   "])
def test_non_string_or_blank_tier_param_uses_the_default_key(tmp_path, monkeypatch, tier_param):
    url = _fetch_url(tmp_path, monkeypatch, tier_param)
    assert url == f"{_ENDPOINT}?tier=gold&mode=SR", url


def test_string_tier_param_is_honoured_and_trimmed(tmp_path, monkeypatch):
    # Positive control: the reader still reads a real string key.
    url = _fetch_url(tmp_path, monkeypatch, "  rank  ")
    assert url == f"{_ENDPOINT}?rank=gold&mode=SR", url


def test_identity_treats_non_string_tier_param_as_empty():
    base = {"endpoint": _ENDPOINT, "enabled": True}
    empty = RTS._config_identity({**base, "tier_param": ""})
    for odd in (None, 5, True, ["rank"]):
        assert RTS._config_identity({**base, "tier_param": odd}) == empty, odd
    # Anti-vacuous: two different string keys are still two identities, and so
    # are two endpoints.
    assert RTS._config_identity({**base, "tier_param": "rank"}) != empty
    assert RTS._config_identity({**base, "endpoint": _ENDPOINT + "2", "tier_param": ""}) != empty


def test_template_doc_says_a_non_string_tier_param_counts_as_empty():
    doc = json.loads((_ROOT / "config" / "rank_tier_source.example.json").read_bytes())["_doc"]
    assert "non-string tier_param" in doc
