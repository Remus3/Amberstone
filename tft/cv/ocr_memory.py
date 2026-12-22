# arch: remembers OCR answers by the exact picture Tesseract was given | section=tft | frozen=no
"""OCR memory: an engine that never asks Tesseract the same question twice (RM-2244)."""
# The key is the whole question: every pixel of the prepared black-on-white image,
# its size, the allowed characters and the page mode. Tesseract gives the same text
# for the same question, so an answer from here is the answer a new call would give.
# There is no tolerance: a change that alters one pixel Tesseract would have seen is
# a new question, and one that alters none could not have been read before either.
#
# The prepared image, not the raw crop, because the raw crop almost never repeats:
# JPEG noise and the moving scene behind the HUD left 20-23 percent of unchanged
# stage / level crops equal byte for byte, 94-96 percent of them once prepared.
#
# An answer is kept only when the field it was read for came out with a value
# (``settle``). A failed call (an empty text), junk, or two recipes that disagree
# is asked again.
#
# Everything around the call still runs on every frame: the panel check, the text
# check on the crop and the glyph count. So a blank or covered box reads absent
# however much is remembered about it.
from __future__ import annotations

import threading
from collections.abc import Container
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PIL import Image

    from tft.cv.ocr_fields import OcrEngine

#: Answers kept per field, oldest use dropped first. About 12 KB each.
MAX_PER_FIELD = 64

_Question = tuple[bytes, tuple[int, int], str, str, int]


class OcrMemory:
    """``engine`` with a memory; the same ``read`` call as the engine itself."""

    def __init__(self, engine: OcrEngine) -> None:
        """Wrap ``engine``, remembering nothing yet."""
        self._engine = engine
        self._lock = threading.Lock()  # read_frame reads two fields at once
        self._known: dict[str, dict[_Question, str]] = {}
        self._asked: dict[str, dict[_Question, str]] = {}  # this frame, not yet settled

    def read(self, img: Image.Image, *, field: str, allowlist: str = "", psm: int = 7) -> str:
        """Return the text of ``img``, from memory when this exact question was answered."""
        question = (img.tobytes(), img.size, img.mode, allowlist, psm)
        with self._lock:
            known = self._known.get(field, {})
            if question in known:
                known[question] = text = known.pop(question)  # now the most recent use
                return text
        text = self._engine.read(img, field=field, allowlist=allowlist, psm=psm)
        with self._lock:
            self._asked.setdefault(field, {})[question] = text
        return text

    def settle(self, good: Container[str]) -> None:
        """Keep the answers of this frame for the fields in ``good``; drop the others."""
        with self._lock:
            for field, answers in self._asked.items():
                if field not in good:
                    continue
                known = self._known.setdefault(field, {})
                known.update((question, text) for question, text in answers.items() if text)
                for question in list(known)[:-MAX_PER_FIELD]:
                    del known[question]
            self._asked.clear()

    def clear(self) -> None:
        """Forget everything."""
        with self._lock:
            self._known.clear()
            self._asked.clear()

    def count(self, field: str) -> int:
        """Return how many answers are remembered for ``field``."""
        with self._lock:
            return len(self._known.get(field, ()))
