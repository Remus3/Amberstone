"""S144-R-92: the TFT board scan sends its own strip prompt and an uncut image.

`TftVisionReader._extract` tried the vision relay first. That transport carries
no prompt: the relay answers with its own fixed prompt, written for a full
screenshot, so the reader's strip map never reached the model. The relay also
cuts any frame taller than 1080 rows, and the four stacked strips were 1330
rows on a 1280x720 frame, so it cut the player HP column, and on a 1920x1080
or larger frame part or all of the board strip too.

The reader now calls the API itself, the RM-144 / RM-868 / RM-869 pattern, and
the HP strip, which no instruction read, is gone.

Synthetic frames and fake clients only: no network, no relay, no live process.
"""
from __future__ import annotations

import base64
import io
import re
import types
from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image

from tft import tft_vision_reader as tvr
from tft.tft_vision_reader import TftVisionReader

_ROOT = Path(__file__).resolve().parent.parent
_NUMBER_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5}


class _Client:
    """Records each messages.create call and answers with a fixed reply."""

    def __init__(self, text='{"board_units": ["Aatrox"]}'):
        self.calls = []
        self.messages = self
        self._text = text

    def create(self, **kwargs):
        self.calls.append(kwargs)
        block = types.SimpleNamespace(type="text", text=self._text)
        return types.SimpleNamespace(content=[block], usage=None)


class _Tracker:
    def gate_disabled(self, _gate):
        return False


@pytest.fixture
def reader(monkeypatch):
    """A reader with a fake client, open spend gates and no ledger write."""
    import core.cost_tracker as ct
    recorded = []
    monkeypatch.setattr(ct, "get_tracker", _Tracker)
    monkeypatch.setattr(ct, "record_anthropic_response",
                        lambda _resp, **kw: recorded.append(kw))
    r = TftVisionReader("sk-ant-test")
    r._client = _Client()
    r.recorded = recorded
    return r


@pytest.fixture
def relay_calls(monkeypatch):
    """The relay transport replaced by a recorder that would answer."""
    import core.moon_proxy as mp
    calls = []

    def _extract_vision(*args, **kwargs):
        calls.append((args, kwargs))
        return {"board_units": ["FromTheRelay"]}

    monkeypatch.setattr(mp.moon_proxy, "extract_vision", _extract_vision)
    return calls


def _capture(r, size):
    buf = io.BytesIO()
    Image.new("RGB", size, (128, 128, 128)).save(buf, format="PNG")
    frame = base64.b64encode(buf.getvalue()).decode("ascii")
    with patch("modes.shared_vision._capture_screen", return_value=frame):
        return r._capture_game()


def _size(b64):
    with Image.open(io.BytesIO(base64.b64decode(b64))) as img:
        return img.size


def test_extract_goes_direct_and_never_asks_the_relay(reader, relay_calls):
    with patch.object(reader, "_extract_local", return_value={"ok": 1}) as local:
        assert reader._extract("aGVsbG8=") == {"ok": 1}
    local.assert_called_once_with("aGVsbG8=")
    assert relay_calls == []


def test_a_failed_direct_call_does_not_fall_back_to_the_relay(reader, relay_calls):
    with patch.object(reader, "_extract_local", return_value=None) as local:
        assert reader._extract("aGVsbG8=") is None
    local.assert_called_once_with("aGVsbG8=")
    assert relay_calls == []


def test_the_direct_call_sends_the_strip_prompt(reader):
    reader._extract_local("aGVsbG8=")
    content = reader._client.calls[0]["messages"][0]["content"]
    assert [b["text"] for b in content if b["type"] == "text"] == [tvr._EXTRACT_PROMPT]


def test_read_sends_the_whole_composite_under_the_strip_prompt(reader, relay_calls):
    """End to end: the bytes the model gets are the composite, uncut."""
    buf = io.BytesIO()
    Image.new("RGB", (1280, 720), (128, 128, 128)).save(buf, format="PNG")
    frame = base64.b64encode(buf.getvalue()).decode("ascii")
    with patch("modes.shared_vision._capture_screen", return_value=frame):
        state = reader.read()
    assert state == {"board_units": ["Aatrox"]}
    assert relay_calls == []
    assert len(reader._client.calls) == 1
    image, text = reader._client.calls[0]["messages"][0]["content"]
    assert _size(image["source"]["data"]) == (850, 880)
    assert image["source"]["media_type"] == "image/png"
    assert text["text"] == tvr._EXTRACT_PROMPT
    # The spend row moves from vision_relay to tft_vision.
    assert [kw["purpose"] for kw in reader.recorded] == ["tft_vision"]


def test_composite_is_three_strips_and_at_most_1080_rows(reader):
    assert len(TftVisionReader._CROP_REGIONS) == 3
    heights = [bottom - top for _l, top, _r, bottom in TftVisionReader._CROP_REGIONS]
    width, height = _size(_capture(reader, (1280, 720)))
    assert (width, height) == (850, sum(heights))
    assert height <= 1080


@pytest.mark.parametrize("size", [(1920, 1080), (2560, 1440)])
def test_a_native_frame_keeps_every_strip(reader, size):
    expected = sum(
        box[3] - box[1]
        for box in (tvr._scaled_bbox(b, size) for b in TftVisionReader._CROP_REGIONS))
    assert _size(_capture(reader, size))[1] == expected


def test_no_strip_covers_the_hp_column():
    """The HP column starts at x=1100 of 1280; nothing in the prompt reads it."""
    assert max(right for _l, _t, right, _b in TftVisionReader._CROP_REGIONS) <= 1100


def test_the_prompt_names_the_strips_that_are_sent():
    prompt = tvr._EXTRACT_PROMPT
    count = re.search(r"made of (\w+) screen strips", prompt)
    assert count, prompt[:200]
    word = count.group(1)
    named = int(word) if word.isdigit() else _NUMBER_WORDS[word]
    regions = len(TftVisionReader._CROP_REGIONS)
    assert named == regions
    # The numbered strip map, and every STRIP <n> a step points at.
    head = prompt.split("===", 1)[0]
    assert [int(n) for n in re.findall(r"(?<!\w)(\d)\) ", head)] == list(range(1, regions + 1))
    assert {int(n) for n in re.findall(r"STRIP (\d)", prompt)} == set(range(1, regions + 1))
    assert "HP column" not in " ".join(prompt.split())


def test_the_reader_module_does_not_import_the_relay_transport():
    """Any route back to it, under any name, starts with this module name."""
    src = (_ROOT / "tft" / "tft_vision_reader.py").read_text(encoding="utf-8")
    assert "import moon_proxy" not in src
    assert "extract_vision(" not in src
