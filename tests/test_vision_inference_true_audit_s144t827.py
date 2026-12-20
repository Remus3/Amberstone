"""True-audit, second pass, of vision_server/_inference.py (s144 lane 8, cycle 827).

The first pass is tests/test_vision_server_inference_hardening.py. One group
per finding; each test named for a fault failed on the file before this cycle,
and the ones named "control" pin behaviour that must not change. No test
reaches the network: the Anthropic client is a stub, or built and never called.
"""
from __future__ import annotations

import base64
import io
import json
import types

import pytest

from vision_server import _config, _inference as inf

Image = pytest.importorskip("PIL.Image")

_OK_TEXT = '{"gold": 5}'


def _block(text):
    return types.SimpleNamespace(type="text", text=text)


@pytest.fixture
def api(monkeypatch):
    """A stub client plus the stats and ledger calls the handlers made."""
    seen = types.SimpleNamespace(
        calls=[], records=[], ledger=[], content=[_block(_OK_TEXT)], usage=None)

    def _create(**kw):
        seen.calls.append(kw)
        return types.SimpleNamespace(content=seen.content, usage=seen.usage)

    client = types.SimpleNamespace(messages=types.SimpleNamespace(create=_create))
    tracker = types.SimpleNamespace(
        gate_disabled=lambda _gate: False,
        record_call=lambda **kw: seen.ledger.append(kw))
    monkeypatch.setattr(inf, "_get_client", lambda: client)
    monkeypatch.setattr(inf, "_record",
                        lambda kind, ms, **kw: seen.records.append((kind, ms, kw)))
    monkeypatch.setattr("core.cost_tracker.get_tracker", lambda: tracker)
    monkeypatch.delenv("RC_VISION_NO_CROP", raising=False)
    return seen


def _vision(**body):
    return inf.handle_vision(json.dumps({"image_b64": "x", **body}).encode())


def _coach(**body):
    return inf.handle_coach(json.dumps({"prompt": "hi", **body}).encode())


def _frame(w, h, fmt="PNG", mode="RGB"):
    buf = io.BytesIO()
    Image.new(mode, (w, h)).save(buf, format=fmt)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _opened(b64):
    return Image.open(io.BytesIO(base64.b64decode(b64)))


# --- F1: the model id shape ------------------------------------------------

@pytest.mark.parametrize("call", [_vision, _coach])
def test_f1_a_model_id_with_a_final_newline_is_refused(api, call):
    assert call(model="claude-x\n") == {"error": "bad_model"}
    assert api.calls == []


@pytest.mark.parametrize("model", ["claude-sonnet-4-6", "a" * 128])
def test_f1_control_a_plain_model_id_is_forwarded(api, model):
    assert _vision(model=model)["ok"] is True
    assert api.calls[0]["model"] == model


def test_f1_control_129_characters_are_refused(api):
    assert _vision(model="a" * 129) == {"error": "bad_model"}


# --- F2: a stitched frame JPEG cannot store, and the media type ------------

@pytest.mark.parametrize("mode", ["RGBA", "P", "LA"])
def test_f2_a_stitched_frame_with_alpha_or_palette_is_cropped(api, mode):
    out, media_type = inf._crop_to_primary(_frame(3840, 1080, mode=mode))
    assert media_type == "image/jpeg"
    assert _opened(out).size == (1920, 1080)


@pytest.mark.parametrize(("fmt", "expected"), [("WEBP", "image/webp"), ("GIF", "image/gif")])
def test_f2_a_small_frame_is_labelled_with_its_own_format(api, fmt, expected):
    frame = _frame(64, 36, fmt=fmt)
    assert inf._crop_to_primary(frame) == (frame, expected)


def test_f2_a_format_the_api_does_not_take_is_re_encoded(api):
    out, media_type = inf._crop_to_primary(_frame(64, 36, fmt="BMP"))
    assert media_type == "image/jpeg"
    assert _opened(out).format == "JPEG"
    assert _opened(out).size == (64, 36)


@pytest.mark.parametrize(("fmt", "expected"), [("PNG", "image/png"), ("JPEG", "image/jpeg")])
def test_f2_control_a_small_frame_is_sent_byte_for_byte(api, fmt, expected):
    frame = _frame(1920, 1080, fmt=fmt)
    assert inf._crop_to_primary(frame) == (frame, expected)


def test_f2_control_an_unreadable_frame_is_still_forwarded(api):
    assert inf._crop_to_primary("/9j/AAAA") == ("/9j/AAAA", "image/jpeg")
    assert inf._crop_to_primary("AAAA") == ("AAAA", "image/png")


# --- F3: a reply whose token counts are missing ----------------------------

@pytest.mark.parametrize("call", [_vision, _coach])
@pytest.mark.parametrize(("counts", "total"), [((None, 7), 7), ((3, None), 3), ((3, 7), 10)])
def test_f3_a_missing_token_count_keeps_the_answer_and_the_ledger_row(
        api, call, counts, total):
    api.usage = types.SimpleNamespace(input_tokens=counts[0], output_tokens=counts[1])
    assert call()["ok"] is True
    assert len(api.ledger) == 1
    assert [r[2] for r in api.records] == [{"ok": True, "tokens": total}]


# --- F4: a blank text block is not an answer -------------------------------

@pytest.mark.parametrize("text", ["", " \n\t"])
def test_f4_a_blank_coach_reply_is_an_error_not_an_empty_ok(api, text):
    api.content = [_block(text)]
    assert _coach() == {"error": "empty_response"}
    assert api.records[-1][2]["ok"] is False


def test_f4_a_blank_first_block_does_not_hide_the_answer(api):
    api.content = [_block("\n"), _block(" go mid \n")]
    assert _coach()["text"] == "go mid"
    api.content = [_block(""), _block(_OK_TEXT)]
    assert _vision()["result"] == {"gold": 5}


def test_f4_a_blank_coach_reply_is_still_booked(api):
    api.content = [_block("")]
    api.usage = types.SimpleNamespace(input_tokens=3, output_tokens=1)
    _coach()
    assert [row["purpose"] for row in api.ledger] == ["coach_relay"]


# --- F5: durations ---------------------------------------------------------

def test_f5_a_wall_clock_step_does_not_change_the_latency(api, monkeypatch):
    """S144-T-1127, the _inference.py half."""
    wall = iter(range(1_000_000, 0, -1000))
    monkeypatch.setattr(inf.time, "time", lambda: float(next(wall)))
    for reply in (_vision(), _coach()):
        assert 0 <= reply["latency_ms"] < 60_000
    inf.handle_ocr(json.dumps({"crops": {"other": "x"}}).encode())
    assert all(0 <= ms < 60_000 for _kind, ms, _kw in api.records)


@pytest.mark.parametrize("call", [_vision, _coach])
def test_f5_a_failed_call_is_timed_the_same_way_and_still_raises(api, monkeypatch, call):
    wall = iter(range(1_000_000, 0, -1000))
    monkeypatch.setattr(inf.time, "time", lambda: float(next(wall)))

    def _boom(**_kw):
        raise ConnectionError("synthetic")

    monkeypatch.setattr(inf._get_client().messages, "create", _boom)
    with pytest.raises(ConnectionError):
        call()
    assert [r[2] for r in api.records] == [{"ok": False}]
    assert 0 <= api.records[0][1] < 60_000


# --- F6: one attempt per request -------------------------------------------

def test_f6_the_shared_client_makes_one_attempt(monkeypatch):
    monkeypatch.setattr(_config, "_client", None)
    monkeypatch.setattr(_config, "_API_KEY", "synthetic-test-value")
    client = _config._get_client()
    try:
        assert client.max_retries == 0
    finally:
        client.close()


# --- F7: model text json.loads refuses in other ways -----------------------

@pytest.mark.parametrize("raw", [
    '{"gold": ' + "9" * 5000 + "}",
    '{"a": ' + "[" * 200_000,
    '{"a": ' + "[" * 200_000 + "}",
])
def test_f7_an_unreadable_model_reply_is_parse_failed_not_a_500(api, raw):
    api.content = [_block(raw)]
    assert _vision()["error"] == "parse_failed"
    assert [r[2]["ok"] for r in api.records] == [False]


def test_f7_a_non_finite_number_in_a_reply_reads_as_null(api):
    api.content = [_block('{"gold": NaN, "hp": -Infinity, "level": 5}')]
    reply = _vision()
    assert reply["result"] == {"gold": None, "hp": None, "level": 5}
    json.dumps(reply, allow_nan=False)


# --- F8: the crop switch is only a crop switch -----------------------------

def test_f8_no_crop_still_refuses_an_oversized_frame(api, monkeypatch):
    monkeypatch.setenv("RC_VISION_NO_CROP", "1")
    assert _vision(image_b64=_frame(inf._VISION_MAX_W + 1, 1)) == {"error": "frame_refused"}
    assert api.calls == []


def test_f8_control_no_crop_sends_a_stitched_frame_whole(api, monkeypatch):
    monkeypatch.setenv("RC_VISION_NO_CROP", "1")
    frame = _frame(3840, 1080)
    assert inf._crop_to_primary(frame) == (frame, "image/png")


def test_f8_control_without_the_switch_the_frame_is_cropped(api):
    out, _media_type = inf._crop_to_primary(_frame(3840, 1280))
    assert _opened(out).size == (1920, 1080)
