"""core/anthropic_client.py true-audit hardening (S144-T-1759..1763).

Each test is named for the weakness it pins:

- S144-T-1759: a missing / blank / non-str / whitespace-carrying api_key
  reached anthropic.Anthropic(api_key=...). None makes SDK 1.x fall back to
  ambient credentials (the ANTHROPIC_API_KEY environment variable or a
  credentials file) - a different key than the one RC's key file names, with
  no error. The shim now refuses such a key at construction, and the refusal
  never echoes the key.
- S144-T-1760: a blank or non-str purpose was accepted and booked under
  "_unspecified" (or a non-str ledger key). The shim now refuses it.
- S144-T-1761: default_model OUTRANKED the response's own .model, the
  reverse of the docstring ("fallback ... if model= is omitted AND the
  response object has no .model"). The served model now wins.
- S144-T-1762: a stream=True call returned a Stream with no usage, and the
  shim booked it as a zero-token call - a phantom row that inflates the
  call count while recording no spend. A stream call is no longer recorded.
- S144-T-1763: the wrapper hid the SDK method's metadata (__wrapped__,
  __doc__, __name__); it now carries functools.wraps.
"""
from __future__ import annotations

import sys
import tempfile
import types
from pathlib import Path
from unittest import mock

import pytest

from core import cost_tracker

_KEY = "sk-ant-test-synthetic-0000"  # rc-credential-scan: allow-fixture


def _usage(tin=100, tout=50):
    return types.SimpleNamespace(
        input_tokens=tin, output_tokens=tout,
        cache_read_input_tokens=0, cache_creation_input_tokens=0)


@pytest.fixture
def tracker(monkeypatch):
    td = tempfile.mkdtemp()
    t = cost_tracker.CostTracker(config_provider=dict, spend_dir=Path(td))
    monkeypatch.setattr(cost_tracker, "get_tracker", lambda: t)
    return t


@pytest.fixture
def fake_sdk(monkeypatch):
    """Install a stand-in `anthropic` module; returns a state namespace.

    `state.resp` is what messages.create returns; `state.constructed`
    records every Anthropic(...) construction.
    """
    state = types.SimpleNamespace(
        resp=types.SimpleNamespace(usage=_usage(), model="claude-served-1"),
        constructed=[], calls=[])

    def original_create(*args, **kwargs):
        """Original SDK create docstring."""
        state.calls.append(kwargs)
        return state.resp

    class FakeMessages:
        pass

    class FakeClient:
        def __init__(self, api_key=None, base_url=None):
            state.constructed.append({"api_key": api_key, "base_url": base_url})
            self.messages = FakeMessages()
            self.messages.create = original_create

    mod = types.ModuleType("anthropic")
    mod.Anthropic = FakeClient
    monkeypatch.setitem(sys.modules, "anthropic", mod)
    state.original_create = original_create
    return state


def _shim():
    from core.anthropic_client import tracked_anthropic
    return tracked_anthropic


# -- S144-T-1759: api_key validation -----------------------------------------

@pytest.mark.parametrize("bad", [None, "", "   ", 12345, b"sk-ant-bytes"])
def test_missing_or_non_str_key_is_refused_before_construction(
        fake_sdk, monkeypatch, bad):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-ambient-env-key")  # rc-credential-scan: allow-fixture
    with pytest.raises((TypeError, ValueError)):
        _shim()(bad, purpose="lane")
    assert fake_sdk.constructed == []


@pytest.mark.parametrize("bad", [
    "sk-ant-SECRETVALUE\n",  # rc-credential-scan: allow-fixture
    " sk-ant-SECRETVALUE",  # rc-credential-scan: allow-fixture
    "sk-ant-SECRET VALUE",
    "sk-ant-SECRET\tVALUE",
    "sk-ant-SECRET\x00VALUE",
    "sk-ant-SECR\u00e9TVALUE",
])
def test_malformed_key_is_refused_without_echoing_it(fake_sdk, bad):
    with pytest.raises(ValueError) as ei:
        _shim()(bad, purpose="lane")
    assert fake_sdk.constructed == []
    for text in (str(ei.value), repr(ei.value), repr(ei.value.args)):
        assert "SECRET" not in text
        assert "SECR" not in text


def test_well_formed_key_passes_through_unchanged(fake_sdk, tracker):
    _shim()(_KEY, purpose="lane")
    assert fake_sdk.constructed == [
        {"api_key": _KEY, "base_url": "https://api.anthropic.com"}]


# -- S144-T-1760: purpose validation -----------------------------------------

@pytest.mark.parametrize("bad", ["", "   ", None, 7])
def test_blank_or_non_str_purpose_is_refused(fake_sdk, bad):
    with pytest.raises((TypeError, ValueError)):
        _shim()(_KEY, purpose=bad)
    assert fake_sdk.constructed == []


@pytest.mark.parametrize("bad", [None, 3])
def test_non_str_default_model_is_refused(fake_sdk, bad):
    with pytest.raises(TypeError):
        _shim()(_KEY, purpose="lane", default_model=bad)
    assert fake_sdk.constructed == []


# -- S144-T-1761: served model outranks default_model -------------------------

def test_served_model_outranks_default_model(fake_sdk, tracker):
    client = _shim()(_KEY, purpose="lane", default_model="claude-fallback-9")
    client.messages.create(max_tokens=1, messages=[])
    by_model = tracker.daily_spend()["by_model"]
    assert "claude-served-1" in by_model
    assert "claude-fallback-9" not in by_model


def test_requested_model_still_outranks_served_model(fake_sdk, tracker):
    client = _shim()(_KEY, purpose="lane", default_model="claude-fallback-9")
    client.messages.create(model="claude-requested-2", max_tokens=1,
                           messages=[])
    assert list(tracker.daily_spend()["by_model"]) == ["claude-requested-2"]


def test_default_model_used_when_response_has_no_model(fake_sdk, tracker):
    fake_sdk.resp = types.SimpleNamespace(usage=_usage())
    client = _shim()(_KEY, purpose="lane", default_model="claude-fallback-9")
    client.messages.create(max_tokens=1, messages=[])
    assert list(tracker.daily_spend()["by_model"]) == ["claude-fallback-9"]


def test_non_str_served_model_falls_back_to_default_model(fake_sdk, tracker):
    fake_sdk.resp = types.SimpleNamespace(usage=_usage(), model=object())
    client = _shim()(_KEY, purpose="lane", default_model="claude-fallback-9")
    client.messages.create(max_tokens=1, messages=[])
    assert list(tracker.daily_spend()["by_model"]) == ["claude-fallback-9"]


# -- S144-T-1762: streams are not booked as zero-token calls -----------------

def test_stream_call_is_not_recorded_as_a_phantom_call(fake_sdk, tracker):
    stream_obj = types.SimpleNamespace()  # a Stream carries no .usage
    fake_sdk.resp = stream_obj
    client = _shim()(_KEY, purpose="lane")
    out = client.messages.create(model="claude-requested-2", max_tokens=1,
                                 messages=[], stream=True)
    assert out is stream_obj
    assert tracker.daily_spend()["calls"] == 0


def test_stream_false_still_records(fake_sdk, tracker):
    client = _shim()(_KEY, purpose="lane")
    client.messages.create(model="claude-requested-2", max_tokens=1,
                           messages=[], stream=False)
    assert tracker.daily_spend()["calls"] == 1


# -- S144-T-1763: wrapper keeps the SDK method's metadata ---------------------

def test_wrapper_keeps_original_metadata(fake_sdk, tracker):
    client = _shim()(_KEY, purpose="lane")
    create = client.messages.create
    assert create is not fake_sdk.original_create
    assert create.__wrapped__ is fake_sdk.original_create
    assert create.__doc__ == "Original SDK create docstring."


# -- characterization kept from the existing contract -------------------------

def test_api_error_propagates_and_records_nothing(monkeypatch, tracker):
    def boom(*a, **k):
        raise RuntimeError("upstream down")

    class Msgs:
        create = staticmethod(boom)

    class C:
        def __init__(self, api_key=None, base_url=None):
            self.messages = Msgs()

    mod = types.ModuleType("anthropic")
    mod.Anthropic = C
    monkeypatch.setitem(sys.modules, "anthropic", mod)
    client = _shim()(_KEY, purpose="lane")
    with pytest.raises(RuntimeError, match="upstream down"):
        client.messages.create(model="m", max_tokens=1, messages=[])
    assert tracker.daily_spend()["calls"] == 0


def test_recording_failure_is_swallowed(fake_sdk, tracker):
    client = _shim()(_KEY, purpose="lane")
    with mock.patch.object(cost_tracker, "record_anthropic_response",
                           side_effect=RuntimeError("ledger disk full")):
        out = client.messages.create(model="m", max_tokens=1, messages=[])
    assert out is fake_sdk.resp
