"""s144 true-audit cycle 626 - rc.* records teed into supervisor.log are scrubbed.

agents/_supervisor_common.py ``_install_rc_log_tee`` (called by
``agents.supervisor.main()``) adds the "supervisor" logger's HANDLERS to the
"rc" logger, so every rc.* record raised inside the supervisor process
(decision_detector, liveclient_cache, ...) is written to
logs/agents/supervisor.log and stderr.

Cycle 625 put ``core.log_scrub.ScrubFilter`` on the "supervisor" LOGGER
(S144-T-2568). A logger's filters see only the records created on that
logger, never a propagated child's, so an rc.* record reached the shared
handlers unscrubbed (S144-T-2570, filed by cycle 625). MEASURED on HEAD in a
fresh interpreter with RC_PHASE3_LOG_DIR at a temp dir: a record from a fresh
"rc.probe" logger carrying ESC, CR LF plus a forged line, BEL and an
``sk-ant-`` key left a raw ESC, CR and BEL in supervisor.log, a line starting
with the forged text, and the key unredacted; the same held for an rc.*
``log.exception`` whose exception text carried them.

Characterization tests (benign rc.* text, the supervisor's own records) are
green at HEAD; the hardening tests were red at HEAD.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest

from core.log_scrub import ScrubFilter

REPO = Path(__file__).resolve().parents[1]
_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
_CONTROLS = {chr(c) for c in range(0x20) if c != 0x0A} | {"\x7f"}
_FORGED = "FAKE 2026-01-01 00:00:00,000 rc.probe INFO forged"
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
    "for h in c.log.handlers:\n"
    "    h.flush()\n"
    "raw = (c.LOG_ROOT / 'supervisor.log').read_bytes()\n"
    "print(json.dumps({'log': raw.decode('utf-8')}))\n"
)

_HOSTILE_RC = (
    "rc = logging.getLogger('rc.probe')\n"
    f"rc.warning('lcu said: %s', 'x\\x1b[31mRED\\x07\\r\\n{_FORGED} key {_KEY}')\n"
    "try:\n"
    f"    raise ValueError('bad \\x1b]0;title\\x07\\r\\n{_FORGED} {_KEY}')\n"
    "except ValueError as e:\n"
    "    rc.exception('poll raised: %s', e)\n"
)

_TEED = (
    "import json, logging\n"
    "import agents._supervisor_common as c\n"
    "c._install_rc_log_tee()\n"
    + _HOSTILE_RC
    + _READ_LOG
)

# The non-default path: the "supervisor" logger already had a handler when
# the module was imported, so _build_logger returned early and made none of
# its own; the tee shares that foreign handler and must still scrub through it.
_PRECONFIGURED = (
    "import json, logging, os\n"
    "from pathlib import Path\n"
    "root = Path(os.environ['RC_PHASE3_LOG_DIR'])\n"
    "root.mkdir(parents=True, exist_ok=True)\n"
    "h = logging.FileHandler(root / 'supervisor.log', encoding='utf-8')\n"
    "h.setFormatter(logging.Formatter('%(name)s %(levelname)s %(message)s'))\n"
    "logging.getLogger('supervisor').addHandler(h)\n"
    "import agents._supervisor_common as c\n"
    "assert c.log.handlers == [h], c.log.handlers\n"
    "c._install_rc_log_tee()\n"
    + _HOSTILE_RC
    + _READ_LOG
)


@pytest.fixture(scope="module")
def teed(tmp_path_factory):
    """One child run shared by the hostile rc.* assertions."""
    return _child(_TEED, tmp_path_factory.mktemp("rc_tee_hostile"))


@pytest.fixture(scope="module")
def preconfigured(tmp_path_factory):
    return _child(_PRECONFIGURED, tmp_path_factory.mktemp("rc_tee_preconf"))


# ---------------------------------------------------------------- characterization


def test_a_benign_rc_record_is_written_verbatim(tmp_path):
    out = _child(
        "import json, logging\n"
        "import agents._supervisor_common as c\n"
        "c._install_rc_log_tee()\n"
        "logging.getLogger('rc.probe').info('cache refreshed: %d rows in %s', 12, "
        "r'C:\\x\\y')\n"
        "logging.getLogger('rc.probe').debug('not written at INFO')\n"
        + _READ_LOG,
        tmp_path)
    lines = [ln for ln in out["log"].split("\n") if "rc.probe" in ln]
    assert len(lines) == 1, lines
    assert lines[0].endswith(r" rc.probe INFO cache refreshed: 12 rows in C:\x\y"), lines[0]
    assert "INFO cache refreshed: 12 rows" in out["stderr"]


def test_the_tee_is_a_no_op_when_rc_already_has_handlers(tmp_path):
    """Unchanged contract (RM-909 (d)): a configured "rc" logger is left as
    it is - the tee neither adds the supervisor handlers nor touches its own."""
    out = _child(
        "import json, logging\n"
        "import agents._supervisor_common as c\n"
        "own = logging.NullHandler()\n"
        "logging.getLogger('rc').addHandler(own)\n"
        "c._install_rc_log_tee()\n"
        "print(json.dumps({'handlers': len(logging.getLogger('rc').handlers),\n"
        "                  'own_filters': len(own.filters)}))\n",
        tmp_path)
    assert out["handlers"] == 1
    assert out["own_filters"] == 0


def test_a_supervisor_record_is_escaped_once_not_twice(tmp_path):
    """The supervisor's own records now pass the logger filter AND the
    handler filter; scrub_controls is idempotent, so ESC reads as one
    backslash-x1b escape, never a doubled one."""
    out = _child(
        "import json, logging\n"
        "import agents._supervisor_common as c\n"
        "c._install_rc_log_tee()\n"
        "c.log.warning('ws said: %s', 'a\\x1bb')\n"
        + _READ_LOG,
        tmp_path)
    line = next(ln for ln in out["log"].split("\n") if "ws said" in ln)
    assert line.endswith("WARNING ws said: a\\x1bb"), line


# ---------------------------------------------------------------- S144-T-2570


def test_no_raw_control_character_from_an_rc_record_reaches_the_log(teed):
    found = sorted({repr(ch) for ch in teed["log"] if ch in _CONTROLS})
    assert found == [], found


def test_an_rc_record_cannot_forge_a_line(teed):
    forged = [ln for ln in teed["log"].split("\n") if ln.startswith("FAKE")]
    assert forged == [], forged
    assert _FORGED in teed["log"], "the text itself must still be logged, escaped"


def test_an_rc_record_cannot_leak_a_key(teed):
    assert _KEY not in teed["log"]
    assert _KEY not in teed["stderr"]
    assert "[redacted]" in teed["log"]


def test_an_rc_exception_text_is_scrubbed_in_the_traceback(teed):
    tb = [ln for ln in teed["log"].split("\n") if ln.startswith("ValueError")]
    assert len(tb) == 1, tb
    assert "\\x1b]0;title\\x07" in tb[0], tb[0]


def test_stderr_gets_the_scrubbed_rc_text(teed):
    found = sorted({repr(ch) for ch in teed["stderr"] if ch in _CONTROLS - {"\r"}})
    assert found == [], found
    assert not any(ln.startswith("FAKE") for ln in teed["stderr"].splitlines())


def test_a_preconfigured_supervisor_handler_is_scrubbed_through_the_tee(preconfigured):
    """Guard on the non-default path: the builder made no handler of its
    own, so only the tee can put the filter on the shared one. A plain
    FileHandler writes CR LF on Windows, so each line's own terminator is
    folded to LF first; a raw CR from the message would still be left."""
    log = preconfigured["log"].replace("\r\n", "\n")
    assert "rc.probe WARNING lcu said:" in log, log[:400]
    assert sorted({repr(ch) for ch in log if ch in _CONTROLS}) == []
    assert not any(ln.startswith("FAKE") for ln in log.split("\n"))
    assert _KEY not in log


def test_every_shared_handler_carries_exactly_one_scrub_filter():
    """In-process: after the tee (twice) each supervisor handler carries one
    ScrubFilter, and the builder's own handlers carry it from the start."""
    from agents import _supervisor_common as c
    rc_lg = logging.getLogger("rc")
    saved_handlers, saved_level = list(rc_lg.handlers), rc_lg.level
    saved_filters = {h: list(h.filters) for h in c.log.handlers}
    try:
        for h in saved_handlers:
            rc_lg.removeHandler(h)
        c._install_rc_log_tee()
        for h in list(rc_lg.handlers):
            rc_lg.removeHandler(h)
        c._install_rc_log_tee()
        assert rc_lg.handlers == c.log.handlers
        for h in c.log.handlers:
            assert sum(isinstance(f, ScrubFilter) for f in h.filters) == 1, h
    finally:
        for h in list(rc_lg.handlers):
            rc_lg.removeHandler(h)
        for h in saved_handlers:
            rc_lg.addHandler(h)
        rc_lg.setLevel(saved_level)
        for h, filters in saved_filters.items():
            for f in list(h.filters):
                h.removeFilter(f)
            for f in filters:
                h.addFilter(f)


def test_the_builder_puts_the_filter_on_each_handler_it_makes(tmp_path):
    out = _child(
        "import json\n"
        "import agents._supervisor_common as c\n"
        "from core.log_scrub import ScrubFilter\n"
        "print(json.dumps({'counts': [sum(isinstance(f, ScrubFilter) for f in h.filters)\n"
        "                             for h in c.log.handlers]}))\n",
        tmp_path)
    assert out["counts"] == [1, 1], out["counts"]
