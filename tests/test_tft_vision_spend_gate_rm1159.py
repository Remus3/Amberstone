"""RM-1159: the TFT board-vision scan honours the tft and vision spend gates.

Since S144-R-92 the scan has one paid path, the reader's direct call. The relay
stub below would record a call to the old first path; no gate state may reach it.
"""
import sys
import threading
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tft import tft_live_analysis as tla  # noqa: E402
from tft import tft_vision_reader as tvr  # noqa: E402


class _Tracker:
    def __init__(self, disabled=(), boom=False):
        self.disabled = set(disabled)
        self.boom = boom

    def gate_disabled(self, gate):
        if self.boom:
            raise OSError("gate unreadable")
        return gate in self.disabled


def _patch_tracker(monkeypatch, tracker):
    import core.cost_tracker as ct
    monkeypatch.setattr(ct, "get_tracker", lambda: tracker)


class _Vision:
    def __init__(self):
        self.calls = 0

    def read(self):
        self.calls += 1
        return {"board_units": ["SPECTATING"]}


def _mk_live():
    obj = object.__new__(tla.TftLiveAnalysis)
    obj._lock = threading.Lock()
    obj._vision = _Vision()
    obj._known_augments = []
    return obj


def _mk_reader(monkeypatch):
    r = object.__new__(tvr.TftVisionReader)
    r._model = "m"
    calls = []

    def _local(img):
        calls.append(img)
        return {"ok": True}

    r._extract_local = _local
    proxy_calls = []

    def _ev(*a, **k):
        proxy_calls.append(a)

    mp = types.SimpleNamespace(extract_vision=_ev, is_available=lambda: True)
    import core.moon_proxy as mpmod
    monkeypatch.setattr(mpmod, "moon_proxy", mp)
    r._proxy_calls = proxy_calls
    return r, calls


def test_tft_gate_off_makes_no_vision_call(monkeypatch):
    _patch_tracker(monkeypatch, _Tracker({"tft"}))
    obj = _mk_live()
    obj._run_cycle()
    assert obj._vision.calls == 0
    assert obj._lock.acquire(blocking=False)


def test_gates_enabled_vision_call_unchanged(monkeypatch):
    _patch_tracker(monkeypatch, _Tracker())
    obj = _mk_live()
    obj._run_cycle()
    assert obj._vision.calls == 1


def test_unreadable_gate_stays_open_in_cycle(monkeypatch):
    _patch_tracker(monkeypatch, _Tracker(boom=True))
    obj = _mk_live()
    obj._run_cycle()
    assert obj._vision.calls == 1


def test_vision_gate_off_skips_the_direct_call(monkeypatch):
    _patch_tracker(monkeypatch, _Tracker({"vision"}))
    r, calls = _mk_reader(monkeypatch)
    assert r._extract("img") is None
    assert calls == []


def test_gates_enabled_direct_call_unchanged(monkeypatch):
    _patch_tracker(monkeypatch, _Tracker())
    r, calls = _mk_reader(monkeypatch)
    assert r._extract("img") == {"ok": True}
    assert calls == ["img"]


def test_unreadable_gate_stays_open_in_extract(monkeypatch):
    _patch_tracker(monkeypatch, _Tracker(boom=True))
    r, calls = _mk_reader(monkeypatch)
    assert r._extract("img") == {"ok": True}
    assert calls == ["img"]


def test_vision_gate_off_skips_moon_proxy(monkeypatch):
    _patch_tracker(monkeypatch, _Tracker({"vision"}))
    r, calls = _mk_reader(monkeypatch)
    assert r._extract("img") is None
    assert r._proxy_calls == []
    assert calls == []


def test_tft_gate_off_skips_moon_proxy_and_the_direct_call(monkeypatch):
    _patch_tracker(monkeypatch, _Tracker({"tft"}))
    r, calls = _mk_reader(monkeypatch)
    assert r._extract("img") is None
    assert r._proxy_calls == []
    assert calls == []


def test_gates_enabled_never_calls_moon_proxy(monkeypatch):
    _patch_tracker(monkeypatch, _Tracker())
    r, calls = _mk_reader(monkeypatch)
    r._extract("img")
    assert r._proxy_calls == []
    assert calls == ["img"]


def test_unreadable_gate_never_calls_moon_proxy(monkeypatch):
    _patch_tracker(monkeypatch, _Tracker(boom=True))
    r, calls = _mk_reader(monkeypatch)
    r._extract("img")
    assert r._proxy_calls == []
    assert calls == ["img"]
