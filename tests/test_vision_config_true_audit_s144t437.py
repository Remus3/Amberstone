"""s144 true-audit (S144-T-1566..1569) - vision_server/_config.py.

The module runs at IMPORT inside the :8889 vision server (a pythonw child the
RC vision watchdog spawns by file path), so an exception raised while it is
imported kills the whole server - the Live Client and LCU relays included -
with no console to print the traceback into. The audit found four weaknesses,
each pinned here by a test that was RED before the fix:

  S144-T-1566  ``SYNC_DIR.mkdir`` at import raised when the sync inbox could not
               be created (the path is held by a file, or the OS refuses it),
               so the import, and the server, died. Now it logs a warning and
               the server serves without the inbox; the /sync routes already
               turn a missing directory into a per-request OSError.
  S144-T-1567  The log ``LFFileHandler`` was opened at import, so a log target
               the OS refuses (a missing directory under RC_VISION_SERVER_LOG,
               a directory where the file should be) killed the import too.
               Now the server logs without a file and says so once.
  S144-T-1568  ``logging.basicConfig`` ignores its ``handlers`` when the root
               logger is already configured, but the file handler was BUILT
               (and so opened - the log file created and held) before that
               no-op. Now nothing is built when root already has handlers. And
               a ``StreamHandler`` was built on ``sys.stdout`` even when it is
               None (pythonw with no redirected handle), a handler whose every
               emit raised into handleError; it is now skipped.
  S144-T-1569  ``_get_client`` re-read an empty key and then built an
               ``anthropic.Anthropic(api_key="")`` anyway and CACHED it: every
               later call returned that dead client (each request a TypeError)
               even after a usable key appeared. Now no client is built or
               cached without a usable key; ``NoApiKeyError`` is raised and the
               next call reads the key again.

Import-time behaviour is measured in a child interpreter (cwd = tmp_path, the
suite's env roots inherited), the shape tests/test_live_log_isolation_rm812.py
and tests/test_vision_sync_dir_rm828c.py already use.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0

# Synthetic, never a real key: the core/anthropic_key.py shape (prefix, ASCII,
# no whitespace) so usable_key() accepts it.
_FAKE_KEY = "sk-ant-api03-" + "x" * 40


def _child(code: str, cwd: Path, **env_over: str) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.update(env_over)
    return subprocess.run(
        [sys.executable, "-c", f"import sys; sys.path.insert(0, r'{REPO}')\n" + code],
        cwd=str(cwd), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=120, creationflags=_FLAGS,
        check=False)


def _last_json(proc: subprocess.CompletedProcess):
    assert proc.returncode == 0, (
        f"child failed rc={proc.returncode}:\n{proc.stderr[-2000:]}")
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    assert lines, f"child printed nothing:\n{proc.stderr[-1500:]}"
    return json.loads(lines[-1])


# Collects every root handler's class, file and stream state, then the warning
# records the import emitted (a capture handler added BEFORE the import would
# make root "configured", so the import's own records are read back from the
# module's problem list instead).
_REPORT = (
    "import json, logging\n"
    "root = logging.getLogger()\n"
    "hs = [[type(h).__name__, getattr(h, 'baseFilename', None),\n"
    "       (getattr(h, 'stream', 0) is None)] for h in root.handlers]\n"
    "out = {'handlers': hs, 'problems': list(c.IMPORT_PROBLEMS),\n"
    "       'sync_dir': str(c.SYNC_DIR)}\n"
    "logging.shutdown()\n"
)


# ---------------------------------------------------------------------------
# S144-T-1566 - the sync inbox cannot be created
# ---------------------------------------------------------------------------

def test_import_survives_a_sync_dir_held_by_a_file(tmp_path):
    blocker = tmp_path / "inbox_is_a_file"
    blocker.write_bytes(b"not a directory")
    proc = _child(
        "from vision_server import _config as c\n" + _REPORT
        + "print(json.dumps(out))\n",
        cwd=tmp_path, RC_VISION_SYNC_DIR=str(blocker),
        RC_VISION_SERVER_LOG=str(tmp_path / "v.log"))
    out = _last_json(proc)
    assert Path(out["sync_dir"]) == blocker
    assert blocker.is_file(), "the blocker was replaced"
    assert any("sync inbox" in p for p in out["problems"]), out["problems"]
    # The warning reached the server log too, so the operator can see it.
    assert "sync inbox" in (tmp_path / "v.log").read_text(encoding="utf-8")


def test_a_creatable_sync_dir_is_still_created_and_reported_clean(tmp_path):
    inbox = tmp_path / "inbox"
    proc = _child(
        "from vision_server import _config as c\n" + _REPORT
        + "print(json.dumps(out))\n",
        cwd=tmp_path, RC_VISION_SYNC_DIR=str(inbox),
        RC_VISION_SERVER_LOG=str(tmp_path / "v.log"))
    out = _last_json(proc)
    assert inbox.is_dir()
    assert out["problems"] == []


# ---------------------------------------------------------------------------
# S144-T-1567 - the log file cannot be opened
# ---------------------------------------------------------------------------

def test_import_survives_a_log_target_in_a_missing_directory(tmp_path):
    target = tmp_path / "no_such_dir" / "v.log"
    proc = _child(
        "from vision_server import _config as c\n"
        "c.log.warning('after-import')\n" + _REPORT
        + "print(json.dumps(out))\n",
        cwd=tmp_path, RC_VISION_SERVER_LOG=str(target),
        RC_VISION_SYNC_DIR=str(tmp_path / "inbox"))
    out = _last_json(proc)
    assert not target.exists()
    files = [h[1] for h in out["handlers"] if h[1]]
    assert files == [], out["handlers"]
    # Still logging somewhere: the stdout stream handler survived.
    assert [h[0] for h in out["handlers"]] == ["StreamHandler"], out["handlers"]
    assert "after-import" in proc.stdout
    probs = [p for p in out["problems"] if "log file" in p]
    assert len(probs) == 1, out["problems"]
    # Names the variable and the error type, never the full machine path.
    assert "RC_VISION_SERVER_LOG" in probs[0]
    assert str(tmp_path) not in probs[0]


def test_import_survives_a_log_target_that_is_a_directory(tmp_path):
    target = tmp_path / "logdir"
    target.mkdir()
    proc = _child(
        "from vision_server import _config as c\n" + _REPORT
        + "print(json.dumps(out))\n",
        cwd=tmp_path, RC_VISION_SERVER_LOG=str(target),
        RC_VISION_SYNC_DIR=str(tmp_path / "inbox"))
    out = _last_json(proc)
    assert target.is_dir()
    assert [h[1] for h in out["handlers"] if h[1]] == []
    assert any("log file" in p for p in out["problems"]), out["problems"]


def test_a_good_log_target_still_gets_exactly_one_lf_file_handler(tmp_path):
    target = tmp_path / "v.log"
    proc = _child(
        "from vision_server import _config as c\n"
        "c.log.info('one')\nc.log.info('two')\n" + _REPORT
        + "print(json.dumps(out))\n",
        cwd=tmp_path, RC_VISION_SERVER_LOG=str(target),
        RC_VISION_SYNC_DIR=str(tmp_path / "inbox"))
    out = _last_json(proc)
    assert [h[0] for h in out["handlers"]] == ["StreamHandler", "LFFileHandler"]
    assert [Path(h[1]) for h in out["handlers"] if h[1]] == [target]
    assert out["problems"] == []
    data = target.read_bytes()
    assert b"one" in data and b"two" in data
    assert b"\r\n" not in data


# ---------------------------------------------------------------------------
# S144-T-1568 - an already-configured root, and a None stdout
# ---------------------------------------------------------------------------

def test_no_log_file_is_opened_when_root_logging_is_already_configured(tmp_path):
    target = tmp_path / "v.log"
    proc = _child(
        "import logging, sys\n"
        "pre = logging.StreamHandler(sys.stdout)\n"
        "logging.basicConfig(handlers=[pre], level=logging.WARNING)\n"
        "from vision_server import _config as c\n"
        "kinds = sorted({type(h).__name__ for h in logging._handlerList\n"
        "                if h() is not None})\n" + _REPORT
        + "out['all_kinds'] = kinds\n"
        "out['level'] = logging.getLogger().level\n"
        "print(json.dumps(out))\n",
        cwd=tmp_path, RC_VISION_SERVER_LOG=str(target),
        RC_VISION_SYNC_DIR=str(tmp_path / "inbox"))
    out = _last_json(proc)
    assert not target.exists(), "a log file was opened for a handler never attached"
    assert "LFFileHandler" not in out["all_kinds"], out["all_kinds"]
    # The importer's configuration is left exactly as it was.
    assert len(out["handlers"]) == 1
    assert out["level"] == 30


def test_no_stream_handler_is_built_on_a_none_stdout(tmp_path):
    target = tmp_path / "v.log"
    proc = _child(
        "import json, logging\n"
        "_out, _err = sys.stdout, sys.stderr\n"
        "sys.stdout = None\nsys.stderr = None\n"
        "from vision_server import _config as c\n"
        "c.log.info('quiet')\n"
        "sys.stdout, sys.stderr = _out, _err\n" + _REPORT
        + "print(json.dumps(out))\n",
        cwd=tmp_path, RC_VISION_SERVER_LOG=str(target),
        RC_VISION_SYNC_DIR=str(tmp_path / "inbox"))
    out = _last_json(proc)
    dead = [h for h in out["handlers"] if h[2]]
    assert dead == [], f"a handler with no stream: {out['handlers']}"
    assert [h[0] for h in out["handlers"]] == ["LFFileHandler"]
    assert "quiet" in target.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# S144-T-1569 - a keyless client is never built or cached
# ---------------------------------------------------------------------------

@pytest.fixture
def cfg(monkeypatch):
    from vision_server import _config as c
    monkeypatch.setattr(c, "_client", None)
    monkeypatch.setattr(c, "_API_KEY", "")
    return c


def test_no_client_is_built_without_a_usable_key(cfg, monkeypatch):
    reads = []
    monkeypatch.setattr(cfg, "_load_key", lambda app_dir=None: reads.append(1) or "")
    with pytest.raises(cfg.NoApiKeyError) as exc:
        cfg._get_client()
    assert cfg._client is None, "a keyless client was cached"
    assert reads == [1], "the key was not re-read before refusing"
    assert "API key" in str(exc.value)
    assert isinstance(exc.value, RuntimeError)
    assert cfg.api_key_present() is False
    # A second call reads the key again instead of returning a cached client.
    with pytest.raises(cfg.NoApiKeyError):
        cfg._get_client()
    assert reads == [1, 1]


def test_a_key_that_appears_later_builds_the_client_then(cfg, monkeypatch):
    keys = iter(["", _FAKE_KEY])
    monkeypatch.setattr(cfg, "_load_key", lambda app_dir=None: next(keys))
    with pytest.raises(cfg.NoApiKeyError):
        cfg._get_client()
    client = cfg._get_client()
    assert client is not None
    assert client.api_key == _FAKE_KEY
    assert cfg.api_key_present() is True
    # Built once, then cached.
    assert cfg._get_client() is client


def test_a_key_present_at_import_builds_once_without_a_reread(cfg, monkeypatch):
    monkeypatch.setattr(cfg, "_API_KEY", _FAKE_KEY)
    monkeypatch.setattr(cfg, "_load_key",
                        lambda app_dir=None: pytest.fail("re-read a present key"))
    client = cfg._get_client()
    assert client.api_key == _FAKE_KEY
    assert str(client.base_url).rstrip("/") == "https://api.anthropic.com"
    assert cfg._get_client() is client


def test_the_refusal_never_carries_a_key(cfg, monkeypatch):
    # A key the shared lookup rejects never reaches _API_KEY (it returns "");
    # the refusal text is fixed, so nothing key-shaped can ride in it.
    monkeypatch.setattr(cfg, "_load_key", lambda app_dir=None: "")
    with pytest.raises(cfg.NoApiKeyError) as exc:
        cfg._get_client()
    text = str(exc.value) + repr(exc.value)
    assert "sk-ant" not in text
