# arch: REL-3 gap b - every service child installs the log redaction | section=tests | frozen=no
"""REL-3 gap b (ADR-021 D4, s185 C45a): the services the host spawns are
separate interpreters, so the main process's install_root_redaction
(dashboard/__init__.py, coach_integration/__init__.py) never reaches them.
Each entrypoint installs core.log_scrub's redaction on its own handlers.

Each case runs the REAL entrypoint's logging setup in a fresh interpreter
with a token VALUE in RC_DASH_TOKEN (64 hex chars, no secret SHAPE, so only
the registered-value path can catch it - proof the install ran in that
process), logs it through the service's own logger, and reads the service's
own log file (under a tmp state root, core/runtime_paths.py). Positive
control in the same process: a non-propagating logger with a plain,
unredacted handler must leak the value, or the case proves nothing.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SECRET = "c0ffee" * 10 + "abcd"   # 64 hex chars: no key / bearer shape

_CONTROL = (
    "import logging\n"
    "ctl = logging.getLogger('c45a.control')\n"
    "ctl.propagate = False\n"
    "h = logging.FileHandler(CONTROL, encoding='utf-8')\n"
    "ctl.addHandler(h)\n"
    "ctl.warning('control %s', SECRET)\n"
    "h.close()\n"
)


def _run(tmp_path: Path, body: str, extra_env: dict | None = None) -> Path:
    state = tmp_path / "state"
    control = tmp_path / "control.log"
    env = dict(os.environ)
    for name in ("RC_LIVECLIENT_RELAY_LOG", "RC_VISION_SERVER_LOG", "RC_DS_LOG_FILE",
                 "RC_SHELL_TOKEN", "RC_VISION_TOKEN"):
        env.pop(name, None)
    env.update({"RC_STATE_ROOT": str(state), "RC_DASH_TOKEN": SECRET,
                "RC_VISION_TOKEN": "v" * 32, "PYTHONIOENCODING": "utf-8"})
    env.update(extra_env or {})
    code = (f"import sys\nsys.path.insert(0, {str(ROOT)!r})\n"
            f"SECRET = {SECRET!r}\nCONTROL = {str(control)!r}\n"
            + body + "\n" + _CONTROL + "\nimport logging\nlogging.shutdown()\n")
    out = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), env=env,
                         capture_output=True, text=True, timeout=180, check=False)
    assert out.returncode == 0, out.stderr[-3000:]
    text = control.read_text(encoding="utf-8")
    assert SECRET in text, "positive control: an unredacted handler must leak"
    return state


def _assert_redacted(log: Path) -> None:
    assert log.is_file(), f"the service log was not written: {log}"
    text = log.read_text(encoding="utf-8")
    assert "LEAKCHECK" in text, "the record reached the service log"
    assert SECRET not in text, f"{log.name} leaked the token value"
    assert "[redacted]" in text


def test_lcu_agent_redacts(tmp_path):
    state = _run(tmp_path, "import tools.lcu_agent as a\n"
                           "a.log.warning('LEAKCHECK %s', SECRET)\n")
    _assert_redacted(state / "logs" / "lcu_agent.log")


@pytest.mark.skipif(os.name != "nt", reason="the hotkey listener binds user32 at import")
def test_hotkey_listener_redacts(tmp_path):
    state = _run(tmp_path, "import tools.hotkey_listener as hk\n"
                           "hk.log.warning('LEAKCHECK %s', SECRET)\n")
    _assert_redacted(state / "logs" / "hotkey_listener.log")


def test_liveclient_relay_redacts(tmp_path):
    state = _run(tmp_path, "from tools import liveclient_relay as r\n"
                           "r.log.warning('LEAKCHECK %s', SECRET)\n")
    _assert_redacted(state / "logs" / "liveclient_relay.log")


def test_vision_server_redacts(tmp_path):
    state = _run(tmp_path, "from vision_server import _config as c\n"
                           "c.log.warning('LEAKCHECK %s', SECRET)\n")
    _assert_redacted(state / "moon_vision_server.log")


def test_daemon_slayer_redacts(tmp_path):
    body = (
        "from agents.daemon_slayer import server as s\n"
        "def _boom(**_kw):\n"
        "    raise s.SnapshotNotFound('LEAKCHECK ' + SECRET)\n"
        "s.start_server = _boom\n"
        "assert s.serve_forever() == 2\n"
    )
    state = _run(tmp_path, body)
    _assert_redacted(state / "logs" / "daemon_slayer.log")


def test_phase3_supervisor_redacts(tmp_path):
    logs = tmp_path / "agents"
    body = (
        "import agents.supervisor as s\n"
        "async def _fake():\n"
        "    s.log.warning('LEAKCHECK %s', SECRET)\n"
        "    return 0\n"
        "s._run = _fake\n"
        "assert s.main() == 0\n"
    )
    _run(tmp_path, body, {"RC_PHASE3_LOG_DIR": str(logs)})
    _assert_redacted(logs / "supervisor.log")


def test_every_spawned_service_is_covered():
    """The host's manifest names no service this module does not test."""
    doc = json.loads((ROOT / "ops" / "launcher" / "services.json").read_text(encoding="utf-8"))
    entry = {s["name"]: s["argv"][0] if s["argv"][0] != "-m" else s["argv"][1]
             for s in doc["services"]}
    covered = {"supervisor": "ops/rc_supervisor.py",   # frozen: its child main.py
               "lcu_agent": "tools/lcu_agent.py",      # is covered by dashboard/__init__
               "liveclient_relay": "tools/liveclient_relay.py",
               "hotkey_listener": "tools/hotkey_listener.py",
               "phase3_supervisor": "agents.supervisor"}
    assert entry == covered
