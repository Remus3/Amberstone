r"""RM-1744 (RM-481 residual) - no text-mode file writer in the production tree emits CRLF by default.

On Windows a text-mode ``open(p, "w")`` / ``Path.write_text`` / ``os.fdopen(fd, "w")`` translates every ``\n`` to
``\r\n`` unless ``newline="\n"`` (or ``""``) is passed, and ``csv.writer`` ends rows with ``\r\n`` on every OS
unless ``lineterminator=`` is set. RM-481 / RM-441 swept the writers one family at a time
(tests/test_tracked_writer_lf_sweep.py covers a NAMED list of regenerators). This module is the tree-wide ratchet the
per-family guards lacked: every tracked, non-test Python module is scanned with ``ast``.

Measured 2026-11-06 over the tracked tree (tests, ``agents/agent3_testing`` suite code and the vendored fleet kit
excluded): 10 offending calls in 6 files, ALL in files this lane may not edit - frozen (``core/log_setup.py``,
``ops/rc_dev_runtime.py``, ``ops/rc_supervisor.py``) or PKG-owned (``ops/launcher/service_host.py``,
``ops/loop/slots.py`` - byte-pinned across repos, ``tools/run_packaged_smoke.py``). They are the baseline below, which
only shrinks. Any other file with such a call fails ``test_no_new_default_newline_text_writer``.

Cycle 462 widened the shapes to ``gzip`` / ``bz2`` / ``lzma`` ``.open(p, "wt")`` and the stock ``logging`` file
handlers (``FileHandler`` and its rotating siblings, which take no ``newline``): measured over the same tree,
zero production calls of either shape, so the baseline did not move.

S144-P-1021 closed the computed-mode blind spot: ``open(p, mode_var)`` (builtin ``open``, ``io.open``,
``os.fdopen``, the tempfile constructors) with a mode the scan cannot read and no ``newline=`` is now a hit.
Measured 2026-12-03 over the same tree: zero production calls of that shape, so the baseline did not move.
S144-P-1071 closed the second logging blind spot: ``logging.basicConfig(filename=...)`` builds a stock
``FileHandler`` inside the stdlib and takes no ``newline``, so it is a hit. Measured 2026-12-04 over the same tree:
every production ``basicConfig`` call sets level / format / handlers / stream only (zero ``filename=``), so the
baseline did not move.
S144-P-1122 closed the newline-value blind spot: the scan read only whether a ``newline=`` keyword was present, so
``newline=None`` (the default translation) and a literal ``"\r"`` / ``"\r\n"`` passed as LF-safe, while the
named-list sweep in tests/test_tracked_writer_lf_sweep.py had read the value since RM-1725. ``_newline_translates``
now gives both guards one reading. Measured 2026-12-14 over the same tree: no production writer passes a
``newline=`` other than ``""`` or ``"\n"``, so the baseline did not move.
S144-P-1126 closed two ``io`` / ``codecs`` readings, each backed by a byte measurement in its test: an
``io.TextIOWrapper`` over a binary file opened for writing translates like ``open`` and was not scanned at all (now a
hit unless its buffer is the console, a process pipe, an inline read-only open or a seeded ``BytesIO``), and
``codecs.open`` with an encoding adds ``"b"`` to the mode and writes LF, yet was flagged with no way to silence it
(``codecs.open`` takes no ``newline=``). Measured 2026-12-14 over the same tree: zero production ``codecs.open``
calls and one ``TextIOWrapper`` (``tools/run_phase2_smoke.py``, over ``sys.stdout.buffer`` - the console, quiet), so
the baseline did not move.
S144-P-1127 closed the ``os.linesep`` and csv-terminator-value blind spots: ``newline=os.linesep`` passed as a value
the scan cannot read, yet it is ``"\r\n"`` on Windows, and the csv check read only whether ``lineterminator=`` was
present, so a literal ``"\r\n"`` / ``"\r"`` or ``os.linesep`` passed too. Each is now a hit (the named-list sweep in
tests/test_tracked_writer_lf_sweep.py reads them the same way). Measured 2026-12-14 over the same tree: no production
writer passes ``os.linesep`` and every production csv writer passes ``lineterminator="\n"``, so the baseline did
not move.
PowerShell ``Set-Content`` / ``Add-Content`` / ``Out-File`` write CRLF by design and are not a Python writer shape
(filed, not scanned here).

A scan is a claim about its own pattern, so ``test_scanner_is_live`` proves each shape is reported and each LF-safe
spelling is quiet.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

_WRITE_CHARS = "wax+"
_MODE_RE = re.compile(r"^[rwxabt+U]+$")  # a bare mode string, not a path or "w:gz" archive mode
# tempfile constructors take (mode, ...) first; Path.open(mode) is handled by the receiver check below.
_MODE_FIRST = ("NamedTemporaryFile", "TemporaryFile", "SpooledTemporaryFile")

# file -> count of offending calls. Frozen (CLAUDE.md) or PKG-owned or cross-repo byte-pinned: not a repo-lane edit.
_BASELINE = {
    "core/log_setup.py": 2,
    "ops/launcher/service_host.py": 1,
    "ops/loop/slots.py": 2,
    "ops/rc_dev_runtime.py": 3,
    "ops/rc_supervisor.py": 1,
    "tools/run_packaged_smoke.py": 1,
}

# gzip / bz2 / lzma .open(file, "wt") wrap a TextIOWrapper with the same default newline translation as open().
_COMPRESSION_MODULES = ("gzip", "bz2", "lzma")
# The stock logging file handlers open their stream with the default newline and take no newline argument, so a
# plain one is always CRLF on Windows. core.log_rotation's LF* classes are different names and stay quiet.
_STOCK_FILE_HANDLERS = ("FileHandler", "RotatingFileHandler", "TimedRotatingFileHandler", "WatchedFileHandler")

_OUT_OF_SCOPE_PREFIXES = ("tests/", "ops/fleet_kit/", "agents/agent3_testing/")


def _in_scope(rel: str) -> bool:
    return not (rel.startswith(_OUT_OF_SCOPE_PREFIXES) or "/tests/" in rel)


def _const_str(node: ast.AST | None):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def scan_source(src: str) -> list[tuple[int, str]]:
    """(line, shape) of every default-newline text-mode writer call in ``src``."""
    hits: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(src)):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        name = fn.id if isinstance(fn, ast.Name) else fn.attr if isinstance(fn, ast.Attribute) else None
        kws = {k.arg: k.value for k in node.keywords}
        if name == "write_text":
            if _newline_translates(kws):
                hits.append((node.lineno, "write_text"))
            continue
        if name in _STOCK_FILE_HANDLERS:
            hits.append((node.lineno, name))
            continue
        if name == "basicConfig":
            # basicConfig(filename=...) builds a stock FileHandler internally and takes no newline argument.
            if "filename" in kws:
                hits.append((node.lineno, "basicConfig filename"))
            continue
        if name == "TextIOWrapper":
            if _newline_translates(kws) and not _wrapper_buffer_is_quiet(node, kws):
                hits.append((node.lineno, "TextIOWrapper"))
            continue
        if name in ("open", "fdopen", "NamedTemporaryFile", "TemporaryFile", "SpooledTemporaryFile"):
            if _is_codecs_open_with_encoding(node, fn, kws):
                continue  # codecs.open adds "b" to the mode once an encoding is given: no translation
            mode = _literal_mode(node, fn, name, kws)
            if (mode and _MODE_RE.match(mode) and "b" not in mode and any(c in mode for c in _WRITE_CHARS)
                    and _newline_translates(kws)):
                if (isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name)
                        and fn.value.id in _COMPRESSION_MODULES and "t" not in mode):
                    continue  # gzip / bz2 / lzma "w" / "a" are BINARY there; only "wt" / "at" translate
                hits.append((node.lineno, f"{name} {mode}"))
            elif mode is None and _has_computed_mode(node, fn, name, kws) and _newline_translates(kws):
                # A mode the scan cannot read (a variable or a conditional) may be text-mode write: flag it.
                hits.append((node.lineno, f"{name} <computed mode>"))
            continue
        if (name in ("writer", "DictWriter") and isinstance(fn, ast.Attribute)
                and isinstance(fn.value, ast.Name) and fn.value.id == "csv"
                and _csv_terminator_is_crlf(kws)):
            hits.append((node.lineno, f"csv.{name}"))
    return hits


def _is_os_linesep(node: ast.AST) -> bool:
    r"""``os.linesep`` - ``"\r\n"`` on Windows, so a writer handed it emits CRLF there (S144-P-1127)."""
    return (isinstance(node, ast.Attribute) and node.attr == "linesep" and isinstance(node.value, ast.Name)
            and node.value.id == "os")


def _newline_translates(kws: dict) -> bool:
    r"""True unless the call passes a ``newline=`` that stops LF -> CRLF on write (S144-P-1122).

    No keyword and ``newline=None`` are the default universal translation; a literal ``"\r"`` / ``"\r\n"`` writes
    those separators, and so does ``os.linesep`` on Windows (S144-P-1127). Only ``""`` / ``"\n"``, or another value
    the AST cannot read (``chr(10)``, a name), stop it - the same reading as tests/test_tracked_writer_lf_sweep.py
    ``_newline_stops_translation`` (RM-1725)."""
    if "newline" not in kws:
        return True
    value = kws["newline"]
    if _is_os_linesep(value):
        return True
    return isinstance(value, ast.Constant) and value.value not in ("", "\n")


def _csv_terminator_is_crlf(kws: dict) -> bool:
    r"""True when a csv writer ends rows with a carriage return (S144-P-1127).

    No ``lineterminator=`` is the csv default ``"\r\n"`` on every OS; a literal holding ``"\r"`` or ``os.linesep``
    (``"\r\n"`` on Windows) writes it too. A value the AST cannot read stays quiet, as for ``newline=``."""
    if "lineterminator" not in kws:
        return True
    value = kws["lineterminator"]
    if _is_os_linesep(value):
        return True
    return isinstance(value, ast.Constant) and isinstance(value.value, str) and "\r" in value.value


def _literal_mode(node: ast.Call, fn: ast.AST, name: str, kws: dict):
    """The literal mode of a file-opening call, or None when absent or computed."""
    mode = _const_str(kws.get("mode"))
    if mode is None and node.args:
        # builtin open(file, mode) / os.fdopen(fd, mode) / Path.open(mode)
        pos = 0 if (name in _MODE_FIRST or (isinstance(fn, ast.Attribute) and name == "open"
                                            and not _is_module_name(fn.value))) else 1
        if len(node.args) > pos:
            mode = _const_str(node.args[pos])
    return mode


def _is_codecs_open_with_encoding(node: ast.Call, fn: ast.AST, kws: dict) -> bool:
    """``codecs.open(file, mode, encoding)`` with an encoding that is not a literal None (S144-P-1126)."""
    if not (isinstance(fn, ast.Attribute) and fn.attr == "open" and isinstance(fn.value, ast.Name)
            and fn.value.id == "codecs"):
        return False
    enc = kws.get("encoding", node.args[2] if len(node.args) > 2 else None)
    return enc is not None and not (isinstance(enc, ast.Constant) and enc.value is None)


_CONSOLE_STREAMS = ("stdout", "stderr", "stdin", "__stdout__", "__stderr__", "__stdin__")
_PIPE_ATTRS = ("stdout", "stderr", "stdin")


def _wrapper_buffer_is_quiet(node: ast.Call, kws: dict) -> bool:
    """True when a ``TextIOWrapper``'s buffer is certainly not a file being written (S144-P-1126).

    Quiet: the console (``sys.stdout.buffer`` and siblings), a process pipe (``<x>.stdout`` / ``.stderr`` /
    ``.stdin``), an inline open / ``Path.open`` / ``os.fdopen`` with a literal read-only mode, and a ``BytesIO``
    seeded with bytes to read. Anything else - an inline write open, a variable, an empty ``BytesIO`` - may be a
    file written later, so it counts."""
    buf = kws.get("buffer", node.args[0] if node.args else None)
    if isinstance(buf, ast.Attribute):
        inner = buf.value
        if (buf.attr == "buffer" and isinstance(inner, ast.Attribute) and inner.attr in _CONSOLE_STREAMS
                and isinstance(inner.value, ast.Name) and inner.value.id == "sys"):
            return True
        return buf.attr in _PIPE_ATTRS
    if isinstance(buf, ast.Call):
        bfn = buf.func
        bname = bfn.id if isinstance(bfn, ast.Name) else bfn.attr if isinstance(bfn, ast.Attribute) else None
        if bname == "BytesIO":
            return bool(buf.args or buf.keywords)
        if bname in ("open", "fdopen"):
            mode = _literal_mode(buf, bfn, bname, {k.arg: k.value for k in buf.keywords})
            return bool(mode and _MODE_RE.match(mode) and not any(c in mode for c in _WRITE_CHARS))
    return False


def _has_computed_mode(node: ast.Call, fn: ast.AST, name: str, kws: dict) -> bool:
    """True when a file-opening call passes a mode that is not a string literal.

    Only receivers that are certainly a file open count: builtin ``open``, ``io.open``, ``os.fdopen`` and the
    tempfile constructors. ``Path.open`` / ``opener.open(req)`` / ``Image.open(x)`` / ``os.open(p, flags)`` take a
    non-mode second argument or no receiver certainty, and stay quiet (measured 2026-12-03: zero production
    computed-mode text opens in the tree, so this widening moves no baseline)."""
    if name in _MODE_FIRST:
        pos = 0
    elif ((name == "fdopen" and isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name)
           and fn.value.id == "os")
          or (name == "open" and (isinstance(fn, ast.Name)
                                  or (isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name)
                                      and fn.value.id == "io")))):
        pos = 1
    else:
        return False
    if "mode" in kws:
        return _const_str(kws["mode"]) is None
    return len(node.args) > pos and _const_str(node.args[pos]) is None


def _is_module_name(node: ast.AST) -> bool:
    """``io.open`` / ``os.fdopen``-style receivers take (file, mode); a Path receiver takes (mode)."""
    return isinstance(node, ast.Name) and node.id in ("io", "os", "codecs", "tempfile", *_COMPRESSION_MODULES)


def _tree_counts() -> dict[str, int]:
    files = [(relative_posix(p), p) for p in repo_files(REPO_ROOT, ("*.py",))]
    assert len(files) > 200, "the tracked-file walk returned almost nothing"
    counts: dict[str, int] = {}
    for rel, path in files:
        if not _in_scope(rel):
            continue
        try:
            src = Path(path).read_text(encoding="utf-8")
            hits = scan_source(src)
        except (SyntaxError, UnicodeDecodeError, OSError):
            continue
        if hits:
            counts[rel] = len(hits)
    return counts


def test_no_new_default_newline_text_writer():
    counts = _tree_counts()
    new = {rel: n for rel, n in counts.items() if n > _BASELINE.get(rel, 0)}
    assert not new, (
        'text-mode writers without newline= (CRLF on Windows) - pass newline="\\n" '
        f'(csv: lineterminator="\\n"), file: count: {new}'
    )


def test_baseline_is_exact():
    """A baseline entry that no longer offends (or offends less) must be lowered / dropped: it only shrinks."""
    counts = _tree_counts()
    stale = {rel: (n, counts.get(rel, 0)) for rel, n in _BASELINE.items() if counts.get(rel, 0) != n}
    assert not stale, f"baseline entries out of date, file: (baseline, measured): {stale}"


def test_scanner_is_live():
    bad = {
        'open(p, "w")': "open(p, 'w')",
        'open(p, mode="a")': "open(p, mode='a')",
        "Path.open": "p.open('w')",
        "io.open": "import io\nio.open(p, 'w')",
        "fdopen": "import os\nos.fdopen(fd, 'w')",
        "write_text": "p.write_text('x')",
        "NamedTemporaryFile": "import tempfile\ntempfile.NamedTemporaryFile(mode='w')",
        "csv.writer": "import csv\ncsv.writer(f)",
        "csv.DictWriter": "import csv\ncsv.DictWriter(f, fieldnames=[])",
        "gzip.open wt": "import gzip\ngzip.open(p, 'wt')",
        "bz2.open at": "import bz2\nbz2.open(p, mode='at')",
        "lzma.open wt": "import lzma\nlzma.open(p, 'wt')",
        "builtin open, computed mode": "open(p, mode_var)",
        "builtin open, computed mode kw": "open(p, mode=m)",
        "io.open, computed mode": "import io\nio.open(p, 'w' if x else 'a')",
        "fdopen, computed mode": "import os\nos.fdopen(fd, m)",
        "NamedTemporaryFile, computed mode": "import tempfile\ntempfile.NamedTemporaryFile(mode=m)",
        "logging.FileHandler": "import logging\nlogging.FileHandler(p)",
        "RotatingFileHandler": "from logging.handlers import RotatingFileHandler\nRotatingFileHandler(p)",
        "TimedRotatingFileHandler": "import logging.handlers as h\nh.TimedRotatingFileHandler(p)",
        "basicConfig filename": "import logging\nlogging.basicConfig(filename=p, level=10)",
        "basicConfig filename, bare name": "from logging import basicConfig\nbasicConfig(filename='x.log')",
    }
    for label, src in bad.items():
        assert scan_source(src), f"scanner missed {label}"
    good = [
        "open(p)",
        "open(p, 'r')",
        "open(p, 'rb')",
        "open(p, 'wb')",
        "open(p, 'w', newline='\\n')",
        "p.open('w', newline='')",
        "os.fdopen(fd, 'wb')",
        "os.fdopen(fd, 'w', newline='\\n')",
        "p.write_text('x', newline='\\n')",
        "import csv\ncsv.writer(f, lineterminator='\\n')",
        "import tempfile\ntempfile.NamedTemporaryFile(mode='wb')",
        "import tempfile\ntempfile.NamedTemporaryFile()",
        "import gzip\ngzip.open(p, 'wb')",
        "import gzip\ngzip.open(p, 'w')",
        "import bz2\nbz2.open(p, mode='a')",
        "import gzip\ngzip.open(p, 'rt')",
        "import gzip\ngzip.open(p, 'wt', newline='\\n')",
        "open(p, mode_var, newline='\\n')",
        "opener.open(req, timeout=3)",
        "Image.open(io.BytesIO(raw))",
        "zf.open(info)",
        "RoundStore.open(path, readonly=True)",
        "os.open(p, os.O_WRONLY | os.O_CREAT)",
        "from core.log_rotation import LFRotatingFileHandler\nLFRotatingFileHandler(p)",
        "from core.log_rotation import LFFileHandler\nLFFileHandler(p)",
        "import logging\nlogging.basicConfig(level=10)",
        "import logging\nlogging.basicConfig(handlers=[h], level=10)",
        "import logging\nlogging.basicConfig(stream=sys.stderr)",
    ]
    for src in good:
        assert not scan_source(src), f"scanner flagged an LF-safe spelling: {src!r}"


def test_a_newline_value_that_still_translates_is_a_hit():
    r"""S144-P-1122: a bare ``newline=`` keyword is not enough. ``newline=None`` is the default (universal
    translation, LF becomes CRLF on Windows) and a literal ``"\r"`` / ``"\r\n"`` writes those separators on purpose,
    so each is a hit; only ``""`` / ``"\n"`` or a value the AST cannot read (``chr(10)``, a name) stay quiet. The
    named-list sweep (tests/test_tracked_writer_lf_sweep.py, RM-1725) already reads the value; this tree ratchet
    read only the keyword's presence."""
    bad = {
        "open, newline=None": "open(p, 'w', newline=None)",
        "open, newline CRLF": "open(p, 'w', newline='\\r\\n')",
        "open, newline CR": "open(p, 'a', newline='\\r')",
        "Path.open, newline=None": "p.open('w', newline=None)",
        "write_text, newline=None": "p.write_text('x', newline=None)",
        "write_text, newline CRLF": "p.write_text('x', newline='\\r\\n')",
        "fdopen, newline=None": "import os\nos.fdopen(fd, 'w', newline=None)",
        "NamedTemporaryFile, newline CRLF": "import tempfile\ntempfile.NamedTemporaryFile('w', newline='\\r\\n')",
        "gzip.open wt, newline=None": "import gzip\ngzip.open(p, 'wt', newline=None)",
        "computed mode, newline=None": "open(p, mode_var, newline=None)",
    }
    for label, src in bad.items():
        assert scan_source(src), f"scanner missed {label}"
    good = [
        "open(p, 'w', newline='')",
        "open(p, 'w', newline='\\n')",
        "open(p, 'w', newline=chr(10))",
        "open(p, 'w', newline=NL)",
        "p.write_text('x', newline='')",
        "open(p, 'r', newline=None)",
        "open(p, 'wb', newline=None)",
        "open(p, mode_var, newline=NL)",
    ]
    for src in good:
        assert not scan_source(src), f"scanner flagged an LF-safe spelling: {src!r}"


def test_os_linesep_and_a_crlf_csv_terminator_are_hits(tmp_path):
    r"""S144-P-1127: ``newline=os.linesep`` is an attribute the AST cannot read, so it passed as LF-safe, yet it is
    ``"\r\n"`` on Windows and writes CRLF there. The csv check read only whether ``lineterminator=`` was present, so
    a literal ``"\r\n"`` / ``"\r"`` or ``os.linesep`` passed too. Each is now a hit; an unreadable name stays quiet
    (the computed-value precedent above). The bytes below are the measurement the reading rests on."""
    import csv
    import io
    import os

    out = tmp_path / "linesep.txt"
    with out.open("w", encoding="utf-8", newline=os.linesep) as fh:
        fh.write("a\nb\n")
    assert out.read_bytes() == ("a" + os.linesep + "b" + os.linesep).encode()
    buf = io.StringIO()
    csv.writer(buf, lineterminator=os.linesep).writerow(["a", "b"])
    assert buf.getvalue() == "a,b" + os.linesep
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\r\n").writerow(["a", "b"])
    assert buf.getvalue() == "a,b\r\n"

    bad = {
        "open, newline=os.linesep": "import os\nopen(p, 'w', newline=os.linesep)",
        "Path.open, newline=os.linesep": "import os\np.open('w', newline=os.linesep)",
        "write_text, newline=os.linesep": "import os\np.write_text('x', newline=os.linesep)",
        "TextIOWrapper, newline=os.linesep": "import io, os\nio.TextIOWrapper(fh, newline=os.linesep)",
        "computed mode, newline=os.linesep": "import os\nopen(p, mode_var, newline=os.linesep)",
        "csv.writer, CRLF terminator": "import csv\ncsv.writer(f, lineterminator='\\r\\n')",
        "csv.writer, CR terminator": "import csv\ncsv.writer(f, lineterminator='\\r')",
        "csv.DictWriter, os.linesep terminator": (
            "import csv, os\ncsv.DictWriter(f, fieldnames=[], lineterminator=os.linesep)"),
    }
    for label, src in bad.items():
        assert scan_source(src), f"scanner missed {label}"
    good = [
        "open(p, 'w', newline=linesep)",
        "open(p, 'w', newline=cfg.linesep)",
        "import os\nopen(p, 'r', newline=os.linesep)",
        "import csv\ncsv.writer(f, lineterminator='\\n')",
        "import csv\ncsv.writer(f, lineterminator=TERM)",
        "import csv\ncsv.DictWriter(f, fieldnames=[], lineterminator=cfg.linesep)",
    ]
    for src in good:
        assert not scan_source(src), f"scanner flagged an LF-safe spelling: {src!r}"


def test_scope_is_not_vacuous():
    """The scope keeps production code and drops test code; the baseline files are all inside it and tracked."""
    assert _in_scope("core/polled_json.py")
    assert not _in_scope("tests/test_x.py")
    assert not _in_scope("agents/daemon_slayer/tests/test_x.py")
    assert not _in_scope("agents/agent3_testing/suite/test_round12.py")
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    for rel in _BASELINE:
        assert rel in tracked and _in_scope(rel), rel


def test_codecs_open_with_an_encoding_is_quiet_and_without_one_is_a_hit(tmp_path):
    r"""S144-P-1126: ``codecs.open`` adds ``"b"`` to the mode whenever an encoding is given, so it writes ``\n`` as
    LF; with no encoding it falls through to the builtin text-mode ``open`` and translates. The scan flagged both, and
    ``codecs.open`` takes no ``newline=`` argument, so the LF-safe spelling could not be silenced. The bytes below
    are the measurement the reading rests on."""
    import codecs
    import os
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)  # codecs.open is deprecated in 3.14, still callable
        enc = tmp_path / "enc.txt"
        with codecs.open(str(enc), "w", encoding="utf-8") as fh:
            fh.write("a\nb\n")
        bare = tmp_path / "bare.txt"
        with codecs.open(str(bare), "w", encoding=None) as fh:  # None = the default: plain text mode
            fh.write("a\nb\n")
    assert enc.read_bytes() == b"a\nb\n"
    assert bare.read_bytes() == ("a" + os.linesep + "b" + os.linesep).encode()

    for src in (
        "import codecs\ncodecs.open(p, 'w')",
        "import codecs\ncodecs.open(p, mode='a')",
        "import codecs\ncodecs.open(p, 'w', None)",
        "import codecs\ncodecs.open(p, 'w', encoding=None)",
    ):
        assert scan_source(src), f"scanner missed {src!r}"
    for src in (
        "import codecs\ncodecs.open(p, 'w', encoding='utf-8')",
        "import codecs\ncodecs.open(p, 'w', 'utf-8')",
        "import codecs\ncodecs.open(p, mode='a', encoding=enc)",
        "import codecs\ncodecs.open(p, 'r')",
    ):
        assert not scan_source(src), f"scanner flagged an LF-safe spelling: {src!r}"


def test_a_text_io_wrapper_over_a_file_is_a_hit(tmp_path):
    r"""S144-P-1126: ``io.TextIOWrapper`` has the same default newline translation as ``open``, so wrapping a binary
    file opened for writing emits CRLF on Windows. The scan read no ``TextIOWrapper`` shape at all. A wrapper is
    quiet only over the console (``sys.stdout.buffer`` and its siblings), over a process pipe (``.stdout`` /
    ``.stderr`` / ``.stdin`` - the subprocess census owns pipes, not files), over an inline read-only open, over a
    ``BytesIO`` seeded with bytes to read, or with an LF-safe ``newline=``. Any other buffer may be a file being
    written, so it is a hit (the computed-mode precedent above)."""
    import io
    import os

    out = tmp_path / "wrapped.txt"
    with io.TextIOWrapper(out.open("wb"), encoding="utf-8") as fh:
        fh.write("a\nb\n")
    assert out.read_bytes() == ("a" + os.linesep + "b" + os.linesep).encode()
    lf = tmp_path / "wrapped_lf.txt"
    with io.TextIOWrapper(lf.open("wb"), encoding="utf-8", newline="\n") as fh:
        fh.write("a\nb\n")
    assert lf.read_bytes() == b"a\nb\n"

    bad = {
        "inline binary write open": "import io\nio.TextIOWrapper(open(p, 'wb'), encoding='utf-8')",
        "inline binary append, bare name": "from io import TextIOWrapper\nTextIOWrapper(open(p, 'ab'))",
        "Path.open binary write": "import io\nio.TextIOWrapper(p.open('wb'))",
        "fdopen binary write": "import io, os\nio.TextIOWrapper(os.fdopen(fd, 'wb'))",
        "a variable buffer": "import io\nio.TextIOWrapper(fh, encoding='utf-8')",
        "an empty BytesIO": "import io\nio.TextIOWrapper(io.BytesIO())",
        "newline=None": "import io\nio.TextIOWrapper(open(p, 'wb'), newline=None)",
        "buffer keyword": "import io\nio.TextIOWrapper(buffer=open(p, 'wb'))",
    }
    for label, src in bad.items():
        assert scan_source(src), f"scanner missed {label}"
    good = [
        "import io, sys\nio.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')",
        "import io, sys\nio.TextIOWrapper(sys.stderr.buffer)",
        "import io, sys\nio.TextIOWrapper(sys.__stdout__.buffer)",
        "import io\nio.TextIOWrapper(proc.stdout, encoding='utf-8')",
        "import io\nio.TextIOWrapper(open(p, 'rb'))",
        "import io\nio.TextIOWrapper(p.open('rb'))",
        "import io\nio.TextIOWrapper(io.BytesIO(raw))",
        "import io\nio.TextIOWrapper(open(p, 'wb'), newline='\\n')",
        "import io\nio.TextIOWrapper(fh, encoding='utf-8', newline='')",
    ]
    for src in good:
        assert not scan_source(src), f"scanner flagged an LF-safe spelling: {src!r}"
