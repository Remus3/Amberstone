"""s144 true-audit cycle 858: dashboard/routes_diag.py (S144-T-3370, S144-T-3372).

* S144-T-3370 - /api/vision-state served data/vision_state.json whatever its
  age. core/vision_tracker.py leaves the file behind when a game ends, so the
  Active Match map painted a past game's enemies as live until its own 10 s
  stall check tripped. A file older than _VISION_PAST_GAME_S is now {}. The
  limit is longer than the page's 10 s stall cut on purpose: within it the
  page still needs the document to say "vision feed stalled at <clock>".
  A read refused while the tracker replaces the file was also {}, which reads
  as "no enemy vision yet" for a tick; it is tried again.
* S144-T-3372 - /api/ocr aged the relay `ts` by hand, so a `ts` from the
  future (a clock stepped back) read as fresh however old it was, and nine
  OCR fields were dropped for a relay that was not answering for them.
"""
from __future__ import annotations

import io
import json
import time
from pathlib import Path
from unittest import mock

import pytest

import core.laning_cv_overrides as lco
import dashboard.routes_diag as rd


class _H:
    path = "/api/vision-state"

    def __init__(self):
        self.sent = None

    def _send(self, status, payload, ctype):
        self.sent = (status, payload, ctype)

    def body(self):
        assert self.sent is not None, "_send was never called"
        assert self.sent[0] == 200, self.sent
        return json.loads(self.sent[1])


def _doc(t_now):
    return {"t_now": t_now, "game_time": 587.0, "game_mode": "CLASSIC",
            "enemies": {"Ahri": {"champion": "Ahri", "visible": True}},
            "summary": {"visible_count": 1}}


@pytest.fixture
def state_file(tmp_path, monkeypatch):
    path = tmp_path / "vision_state.json"
    monkeypatch.setattr(lco, "_VISION_STATE_PATH", path)
    return path


def _serve():
    h = _H()
    rd._serve_vision_state(h)
    return h.body()


# -- S144-T-3370: a past game's fog ------------------------------------------

@pytest.mark.parametrize("age", [0.0, 5.0, 30.0])
def test_live_or_recently_stalled_state_is_served_unchanged(state_file, age):
    """30 s is a mid-game stall: the page needs the document to name it."""
    doc = _doc(time.time() - age)
    state_file.write_text(json.dumps(doc), encoding="utf-8")
    assert _serve() == doc


@pytest.mark.parametrize("age", [90.0, 3600.0, -3600.0])
def test_past_game_state_is_served_as_empty(state_file, age):
    state_file.write_text(json.dumps(_doc(time.time() - age)), encoding="utf-8")
    assert _serve() == {}


@pytest.mark.parametrize("t_now", [None, "x", True, float("nan")])
def test_state_without_a_usable_stamp_is_served_as_empty(state_file, t_now):
    state_file.write_text(json.dumps(_doc(t_now)), encoding="utf-8")
    assert _serve() == {}


@pytest.mark.parametrize("raw", [None, "", "[1]", "{"])
def test_absent_or_unusable_file_is_served_as_empty(state_file, raw):
    if raw is not None:
        state_file.write_text(raw, encoding="utf-8")
    assert _serve() == {}


def test_past_game_limit_outlasts_the_page_stall_cut():
    """web/js/panels/active_match.js _AM_MAP_STALE_S is 10: below it the page
    would get {} before it could ever say the feed stalled."""
    js = Path(rd.APP_DIR, "web/js/panels/active_match.js").read_text(encoding="utf-8")
    cut = float(js.split("const _AM_MAP_STALE_S = ", 1)[1].split(";", 1)[0])
    assert 3 * cut <= rd._VISION_PAST_GAME_S


def test_refused_read_is_tried_again(state_file):
    doc = _doc(time.time())
    state_file.write_text(json.dumps(doc), encoding="utf-8")
    real_text, real_bytes, refused = Path.read_text, Path.read_bytes, []

    def once(real):
        def read(self, *a, **k):
            if self == state_file and not refused:
                refused.append(1)
                raise PermissionError(5, "Access is denied")
            return real(self, *a, **k)
        return read

    with mock.patch.object(Path, "read_text", once(real_text)), \
            mock.patch.object(Path, "read_bytes", once(real_bytes)):
        assert _serve() == doc
    assert refused


def test_loader_default_limit_is_unchanged(state_file):
    """The coaching readers keep the 8 s limit; only the route widens it."""
    state_file.write_text(json.dumps(_doc(time.time() - 30)), encoding="utf-8")
    assert lco.load_vision_state() == {}
    assert lco.load_vision_state(max_age_s=60)["game_time"] == 587.0


# -- S144-T-3372: the OCR relay age ------------------------------------------

_REGIONS = {"cs": 1, "gold": 1, "ward_count": 1}


def _ocr_fields(relay_ts):
    """The field names /api/ocr asks Tesseract for, given the relay's ts."""
    from core import vision_tesseract as vt

    def fake_open(req, timeout):
        doc = ({"ts": relay_ts} if req.full_url.endswith("/latest-liveclient")
               else {"b64": "", "ts": time.time()})
        return io.BytesIO(json.dumps(doc).encode())

    h = _H()
    with mock.patch.object(rd, "open_local", fake_open), \
            mock.patch.object(vt, "_regions", return_value=dict(_REGIONS)), \
            mock.patch.object(vt, "read_fast_fields", return_value={}) as ocr:
        rd._serve_ocr(h)
    h.body()
    return set(ocr.call_args.kwargs["fields"])


def test_fresh_relay_still_drops_the_fields_it_owns():
    assert _ocr_fields(time.time()) == {"ward_count"}


@pytest.mark.parametrize("shift", [-60.0, 3600.0])
def test_stale_or_future_relay_drops_nothing(shift):
    assert _ocr_fields(time.time() + shift) == set(_REGIONS)
