"""Read a text file a person saved or redirected by hand (S144-P-1311).

The drain recipes save a grader's stdout with ``>`` or ``>>``. Windows
PowerShell 5.1 writes that file as UTF-16 LE with a BOM, and Notepad can save
UTF-8 with one. Standard library only, so a grader still runs as
``python tools/<name>.py``.
"""
from __future__ import annotations

import codecs
import io
from pathlib import Path


def read_hand_saved(path: Path, errors: str = "strict") -> str:
    """Return the file's text: UTF-16 when a BOM marks it, else UTF-8.

    The BOM is dropped and line ends are read as ``Path.read_text`` reads them
    (CRLF and a lone CR become a line feed). A byte that does not decode is an
    error (a ``UnicodeDecodeError`` is a ``ValueError``), never a replaced
    character: the callers grade evidence, so a damaged file is refused. A
    JSON-lines reader that drops only the damaged line passes ``errors="replace"``.
    """
    raw = Path(path).read_bytes()
    utf16 = raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
    encoding = "utf-16" if utf16 else "utf-8-sig"
    return io.TextIOWrapper(io.BytesIO(raw), encoding=encoding, errors=errors).read()
