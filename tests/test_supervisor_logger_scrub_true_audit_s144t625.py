"""s144 true-audit cycle 625 - the "supervisor" logger is scrubbed and bounded.

agents/_supervisor_common.py ``_build_logger`` builds the "supervisor" logger
that every Phase 3 supervisor module logs on (agents/supervisor.py,
agents/_supervisor_http.py, agents/_supervisor_ephemeral.py) and that
``_install_rc_log_tee`` shares with the "rc" logger in the supervisor process.
It writes logs/agents/supervisor.log (3 MB x 3 backups) and stderr.

MEASURED on HEAD (a fresh interpreter, RC_PHASE3_LOG_DIR at a temp dir): an
exception whose text carried ESC / CR / LF and 100000 characters, logged with
``log.exception("analyze raised: %s", e)``, plus a warning carrying an OSC
title sequence and BEL, plus a secret-shaped value, left in supervisor.log a
raw ESC, a raw CR, a raw BEL, a line starting with the forged text after the
CR LF, a 100033-character line and the secret-shaped value unredacted. The
logger had no ``core.log_scrub.ScrubFilter`` (S144-T-2568) and nothing bounded
a message line (S144-T-2569).

Characterization tests (benign text, format, level, handlers) are green at
HEAD; the hardening tests were red at HEAD.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest

from core.log_scrub import MAX_LINE_CHARS, ScrubFilter

REPO = Path(__file__).resolve().parents[1]
_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
_CONTROLS = {chr(c) for c in range(0x20) if c != 0x0A} | {"\x7f"}
_MARKER_SLACK = len(" [... 9999999 chars cut]")
_FORGED = "FAKE 2026-01-01 00:00:00,000 supervisor INFO forged"
_KEY = "sk-ant-" + "Q" * 30


def _child(code: str, log_dir: Path) -> dict:
    """Run ``code`` in a fresh interpreter whose supervisor log root is
    ``log_dir``; return the last stdout line parsed as JSON, with the
    child's stderr under "stderr"."""
    env = dict(os.environ)
    env["RC_PHASE3_LOG_DIR"] = str(log_dir)
    proc = subprocess.run(
        [sys.executable, "-c", f"import sys; sys.path.insert(0, r'{REPO}');\n" + code],
        cwd=str(log_dir), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=120, check=False,
        creationflags=_FLAGS)
    assert proc.returncode == 0, f"child failed rc={proc.returncode}:\n{proc.stderr[-1500:]}"
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    assert lines, f"child printed nothing:\n{proc.stderr[-1500:]}"
    out = json.loads(lines[-1])
    out["stderr"] = proc.stderr
    return out


_READ_LOG = (
    "for h in log.handlers:\n"
    "    h.flush()\n"
    "raw = (c.LOG_ROOT / 'supervisor.log').read_bytes()\n"
    "print(json.dumps({'log': raw.decode('utf-8')}))\n"
)

_HOSTILE = (
    "import json\n"
    "import agents._supervisor_common as c\n"
    "log = c.log\n"
    "try:\n"
    f"    raise ValueError('bad \\x1b[31mRED\\r\\n{_FORGED} ' + 'A' * 100000)\n"
    "except ValueError as e:\n"
    "    log.exception('analyze raised: %s', e)\n"
    "log.warning('warm session failed: %s', 'x\\x1b]0;title\\x07 ' + 'B' * 50000)\n"
    f"log.warning('key %s', '{_KEY}')\n"
    + _READ_LOG
)


@pytest.fixture(scope="module")
def hostile(tmp_path_factory):
    """One child run shared by the hostile-input assertions."""
    return _child(_HOSTILE, tmp_path_factory.mktemp("sup_hostile"))


# ---------------------------------------------------------------- characterization


def test_a_benign_record_is_written_verbatim_with_the_documented_format(tmp_path):
    out = _child(
        "import json\n"
        "import agents._supervisor_common as c\n"
        "log = c.log\n"
        "log.info('supervisor started: ws=:%d web=:%d xmachine=%s', 8891, 8890, False)\n"
        "log.debug('not written at INFO')\n"
        + _READ_LOG,
        tmp_path)
    lines = [ln for ln in out["log"].split("\n") if ln]
    assert len(lines) == 1, lines
    assert lines[0].endswith(
        " supervisor INFO supervisor started: ws=:8891 web=:8890 xmachine=False")
    assert "\r" not in out["log"]
    assert "INFO supervisor started: ws=:8891" in out["stderr"]


def test_a_message_of_exactly_the_cap_is_not_cut(tmp_path):
    out = _child(
        "import json\n"
        "import agents._supervisor_common as c\n"
        "from core.log_scrub import MAX_LINE_CHARS\n"
        "log = c.log\n"
        "log.info('%s', 'M' * (MAX_LINE_CHARS - 80))\n"
        + _READ_LOG,
        tmp_path)
    assert "M" * (MAX_LINE_CHARS - 80) in out["log"]
    assert "chars cut]" not in out["log"]


def test_the_logger_shape_is_unchanged():
    from agents import _supervisor_common as c
    assert c.log is logging.getLogger("supervisor")
    assert c.log.level == logging.INFO
    assert c.log.handlers, "the supervisor logger has no handler"


def test_the_task_log_redactor_is_unchanged():
    from agents._supervisor_common import _redact_secrets
    assert _redact_secrets(f"k={_KEY}") == "k=[REDACTED-SECRET]"
    assert _redact_secrets("") == ""


# ---------------------------------------------------------------- S144-T-2568


def test_the_supervisor_logger_carries_the_scrub_filter():
    """In-process: the filter sits on the LOGGER, so it survives the
    conftest swap of the file handler and any handler a caller adds."""
    from agents import _supervisor_common as c
    assert any(isinstance(f, ScrubFilter) for f in c.log.filters), c.log.filters


def test_building_the_logger_again_adds_no_second_filter():
    from agents import _supervisor_common as c
    c._build_logger()
    c._build_logger()
    assert sum(isinstance(f, ScrubFilter) for f in c.log.filters) == 1


def test_a_logger_that_already_has_handlers_still_gets_the_filter():
    """The install runs before the handlers-present early return, so a
    logger someone else configured first is still covered."""
    from agents import _supervisor_common as c
    saved = list(c.log.filters)
    try:
        for f in saved:
            c.log.removeFilter(f)
        assert c.log.handlers
        c._build_logger()
        assert sum(isinstance(f, ScrubFilter) for f in c.log.filters) == 1
    finally:
        for f in list(c.log.filters):
            c.log.removeFilter(f)
        for f in saved:
            c.log.addFilter(f)


def test_no_raw_control_character_reaches_supervisor_log(hostile):
    found = sorted({repr(ch) for ch in hostile["log"] if ch in _CONTROLS})
    assert found == [], found


def test_a_crlf_in_logged_text_cannot_forge_a_line(hostile):
    forged = [ln for ln in hostile["log"].split("\n") if ln.startswith("FAKE")]
    assert forged == [], forged[:1]
    assert "\\x0d\\x0a" + _FORGED in hostile["log"]


def test_a_secret_shaped_value_is_redacted(hostile):
    assert _KEY not in hostile["log"]
    assert "[redacted]" in hostile["log"]


def test_stderr_gets_the_same_scrubbed_text(hostile):
    err = hostile["stderr"]
    assert "\x1b" not in err
    assert "\x07" not in err
    assert _KEY not in err


# ---------------------------------------------------------------- S144-T-2569


def test_no_supervisor_log_line_exceeds_the_cap(hostile):
    longest = max(hostile["log"].split("\n"), key=len)
    assert len(longest) <= MAX_LINE_CHARS + _MARKER_SLACK, len(longest)


def test_a_cut_line_keeps_its_head_and_names_the_cut(hostile):
    log_text = hostile["log"]
    head = [ln for ln in log_text.split("\n") if "warm session failed: x" in ln]
    assert len(head) == 1, len(head)
    assert head[0].endswith(" chars cut]"), head[0][-60:]
    assert "B" * 1000 in head[0]


def test_no_stderr_line_exceeds_the_cap(hostile):
    longest = max(hostile["stderr"].split("\n"), key=len)
    assert len(longest) <= MAX_LINE_CHARS + _MARKER_SLACK, len(longest)


def test_an_rc_record_teed_into_the_supervisor_handlers_is_bounded(tmp_path):
    """The tee (``_install_rc_log_tee``) shares the HANDLERS, so the bound
    lives on their formatter and covers an rc.* record as well."""
    out = _child(
        "import json, logging\n"
        "import agents._supervisor_common as c\n"
        "log = c.log\n"
        "c._install_rc_log_tee()\n"
        "logging.getLogger('rc.probe').warning('%s', 'R' * 60000)\n"
        + _READ_LOG,
        tmp_path)
    lines = [ln for ln in out["log"].split("\n") if "rc.probe" in ln]
    assert len(lines) == 1, len(lines)
    assert len(lines[0]) <= MAX_LINE_CHARS + _MARKER_SLACK, len(lines[0])
    assert lines[0].endswith(" chars cut]")


def test_the_cap_formatter_cuts_each_line_and_counts_the_cut():
    from agents._supervisor_common import _CappedFormatter
    fmt = _CappedFormatter("%(message)s")
    rec = logging.LogRecord("supervisor", logging.INFO, __file__, 1,
                            "%s", ("Z" * (MAX_LINE_CHARS + 10),), None)
    text = fmt.format(rec)
    assert text == "Z" * MAX_LINE_CHARS + " [... 10 chars cut]"
    two = logging.LogRecord("supervisor", logging.INFO, __file__, 1,
                            "%s", ("short\n" + "Y" * (MAX_LINE_CHARS + 1),), None)
    assert fmt.format(two) == "short\n" + "Y" * MAX_LINE_CHARS + " [... 1 chars cut]"
    exact = logging.LogRecord("supervisor", logging.INFO, __file__, 1,
                              "%s", ("short\n" + "X" * MAX_LINE_CHARS,), None)
    assert fmt.format(exact) == "short\n" + "X" * MAX_LINE_CHARS
    ok = logging.LogRecord("supervisor", logging.INFO, __file__, 1,
                           "%s", ("Z" * MAX_LINE_CHARS,), None)
    assert fmt.format(ok) == "Z" * MAX_LINE_CHARS


def test_every_handler_the_builder_makes_uses_the_cap_formatter(tmp_path):
    out = _child(
        "import json\n"
        "import agents._supervisor_common as c\n"
        "print(json.dumps({'kinds': [type(h.formatter).__name__ for h in c.log.handlers]}))\n",
        tmp_path)
    assert out["kinds"] == ["_CappedFormatter", "_CappedFormatter"], out["kinds"]
