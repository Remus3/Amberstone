# arch: REL-3 secure access - token gate hand-off, key-file refusal, log redaction | section=tests | frozen=no
"""REL-3 secure access (ADR-021 D4, s185 C43).

1. Token gate: the shell hands its safeStorage-held secret to the service
   host in RC_SHELL_TOKEN (rc-shell/src/launcher.js hostEnvironment). With the
   profile's dash_token_gate on (the `packaged` profile, services.json) the
   host exports it as RC_DASH_TOKEN, which turns the dashboard's X-RC-Token
   gate on (dashboard/_handler.py do_POST). RC_SHELL_TOKEN itself never
   reaches a service, and the dev profile stays open (D4 is silent on dev;
   the operator views the dashboard in a plain browser).
2. Key-file refusal: a distribution build (core/distribution.py
   is_distribution) reads no Anthropic or Riot key - not the repo-root key
   files, not an env value main.py may have copied out of one - and degrades
   to the no-key state instead of raising.
3. Log redaction: core/log_scrub.install_root_redaction puts the ScrubFilter
   on every ROOT handler (so a record from any logger is redacted) and
   redacts the live token VALUES; the service host's own log redacts too.
   Each redaction test carries a positive control: the same emit through an
   unredacted path must leak, or the test proves nothing.
"""
from __future__ import annotations

import io
import json
import logging
import re
from pathlib import Path

import pytest

from core import anthropic_key, log_scrub, riot_api
from ops.launcher import service_host as sh

ROOT = Path(__file__).resolve().parent.parent
SERVICES_JSON = ROOT / "ops" / "launcher" / "services.json"
SHELL_TOKEN = "Zm9vYmFyYmF6cXV4c2hlbGx0b2tlbjAxMjM0NTY3ODk"   # 43 chars, base64url shape
FILE_TOKEN = "f" * 64
FAKE_ANTHROPIC = "sk-ant-api03-" + "A" * 40   # rc-credential-scan: allow-fixture
FAKE_RIOT = "RGAPI-00000000-1111-2222-3333-444444444444"   # rc-credential-scan: allow-fixture


# ------------------------------------------------------------ 1. token gate


class _Proc:
    def __init__(self, pid):
        self.pid = pid
        self.returncode = None

    def poll(self):
        return self.returncode

    def terminate(self):
        self.returncode = 1

    def kill(self):
        self.returncode = 1


class _Popen:
    def __init__(self):
        self.calls = []

    def __call__(self, argv, **kw):
        self.calls.append((list(argv), dict(kw)))
        return _Proc(7000 + len(self.calls))


def _config(gate: bool):
    doc = {
        "schema": 1, "dashboard_port": 1, "tick_s": 0.5, "stop_grace_s": 0,
        "profiles": {"packaged": {"env": {}, "dash_token_gate": gate}},
        "services": [{"name": "agent_a", "argv": ["a.py"], "restart": "always"}],
    }
    return sh.parse_config(doc, "packaged")


def _start(tmp_path, monkeypatch, *, gate, shell_token, provision=None):
    root = tmp_path / "backend"
    (root / "ops").mkdir(parents=True)
    if shell_token is None:
        monkeypatch.delenv(sh.HANDOFF_ENV, raising=False)
    else:
        monkeypatch.setenv(sh.HANDOFF_ENV, shell_token)
    monkeypatch.delenv("RC_DASH_TOKEN", raising=False)
    logs: list[str] = []

    def file_token_provision(r, cfg, environ, log):
        return {"RC_DASH_TOKEN": FILE_TOKEN} if cfg.dash_token_gate else {}

    popen = _Popen()
    host = sh.ServiceHost(
        root, _config(gate), popen=popen, job_factory=lambda: None,
        clock=lambda: 1000.0, sleep=lambda s: None, parent_alive=lambda: True,
        probe=lambda: sh.Probe("owned", "probe", None, None),
        health=lambda: None, python_exe="PYEXE", log=logs.append,
        provision=provision or file_token_provision)
    host.start()
    assert popen.calls, "the service spawned"
    env = popen.calls[0][1].get("env")
    assert env is not None, "the host passes an explicit environment"
    return env, logs


def _get(env, name):
    hits = [v for k, v in env.items() if k.upper() == name]
    return hits[0] if hits else None


def test_gate_on_exports_the_shell_secret_as_the_dash_token(tmp_path, monkeypatch):
    env, logs = _start(tmp_path, monkeypatch, gate=True, shell_token=SHELL_TOKEN)
    assert _get(env, "RC_DASH_TOKEN") == SHELL_TOKEN, "the shell's secret wins over the file token"
    assert _get(env, sh.HANDOFF_ENV) is None, "the hand-off variable never reaches a service"
    assert not any(SHELL_TOKEN in line for line in logs), "never logged"


def test_gate_off_dev_stays_open_and_still_strips_the_hand_off(tmp_path, monkeypatch):
    env, _ = _start(tmp_path, monkeypatch, gate=False, shell_token=SHELL_TOKEN)
    assert _get(env, "RC_DASH_TOKEN") is None, "gate off: no RC_DASH_TOKEN, the dashboard stays open"
    assert _get(env, sh.HANDOFF_ENV) is None


def test_no_shell_secret_falls_back_to_the_file_token(tmp_path, monkeypatch):
    env, _ = _start(tmp_path, monkeypatch, gate=True, shell_token=None)
    assert _get(env, "RC_DASH_TOKEN") == FILE_TOKEN


@pytest.mark.parametrize("bad", ["has space", "tab\there", "nonascii" + chr(0xE9), ""])
def test_an_illegal_shell_secret_is_ignored(tmp_path, monkeypatch, bad):
    env, _ = _start(tmp_path, monkeypatch, gate=True, shell_token=bad)
    assert _get(env, "RC_DASH_TOKEN") == FILE_TOKEN
    assert _get(env, sh.HANDOFF_ENV) is None


def test_a_provisioning_fault_never_opens_the_gate(tmp_path, monkeypatch):
    def boom(*_a):
        raise RuntimeError("disk")

    env, logs = _start(tmp_path, monkeypatch, gate=True, shell_token=SHELL_TOKEN, provision=boom)
    assert _get(env, "RC_DASH_TOKEN") == SHELL_TOKEN, "the shell secret still gates the services"
    assert _get(env, sh.HANDOFF_ENV) is None
    assert any("provisioning failed" in line for line in logs)


def test_shipped_profiles_gate_packaged_and_keep_dev_open():
    doc = json.loads(SERVICES_JSON.read_text(encoding="utf-8"))
    assert doc["profiles"]["packaged"]["dash_token_gate"] is True
    assert doc["profiles"]["dev"]["dash_token_gate"] is False
    assert sh.load_config(SERVICES_JSON, "packaged").dash_token_gate is True
    assert sh.load_config(SERVICES_JSON, "dev").dash_token_gate is False


def test_the_shell_constant_matches_the_shell_module():
    src = (ROOT / "rc-shell" / "src" / "launcher.js").read_text(encoding="utf-8")
    assert f'const SHELL_TOKEN_ENV = "{sh.HANDOFF_ENV}";' in src


def test_host_log_redacts_token_values_and_key_shapes(tmp_path, monkeypatch):
    monkeypatch.setenv(sh.HANDOFF_ENV, SHELL_TOKEN)
    lines = [f"leak {SHELL_TOKEN}", f"key {FAKE_ANTHROPIC}", f"riot {FAKE_RIOT}",
             f"X-RC-Token: {FILE_TOKEN}"]
    # Positive control: the raw lines carry every secret.
    assert all(any(s in ln for s in (SHELL_TOKEN, FAKE_ANTHROPIC, FAKE_RIOT, FILE_TOKEN)) for ln in lines)
    log = sh.HostLog(tmp_path / "service_host.log", secrets=[SHELL_TOKEN])
    for ln in lines:
        log.write(ln)
    text = (tmp_path / "service_host.log").read_text(encoding="utf-8")
    assert text.count("\n") == len(lines)
    for s in (SHELL_TOKEN, FAKE_ANTHROPIC, FAKE_RIOT, FILE_TOKEN):
        assert s not in text, s
    assert "[redacted]" in text


# ------------------------------------------------------------ 2. key files


@pytest.fixture
def distribution(monkeypatch):
    monkeypatch.setenv("RC_DISTRIBUTION", "1")


@pytest.fixture
def personal(monkeypatch):
    monkeypatch.delenv("RC_DISTRIBUTION", raising=False)


def _anthropic_file(tmp_path):
    (tmp_path / anthropic_key.KEY_FILENAME).write_text(FAKE_ANTHROPIC, encoding="utf-8")
    return tmp_path


def test_anthropic_personal_build_still_reads_the_key_file(tmp_path, monkeypatch, personal):
    monkeypatch.delenv(anthropic_key.ENV_VAR, raising=False)
    assert anthropic_key.read_anthropic_key(_anthropic_file(tmp_path)) == FAKE_ANTHROPIC


def test_anthropic_distribution_refuses_the_key_file(tmp_path, monkeypatch, distribution):
    monkeypatch.delenv(anthropic_key.ENV_VAR, raising=False)
    assert anthropic_key.read_anthropic_key(_anthropic_file(tmp_path)) == ""


def test_anthropic_distribution_refuses_an_env_key_too(tmp_path, monkeypatch, distribution):
    # Frozen main.py:46-55 copies API-Key-Claude.txt into ANTHROPIC_API_KEY,
    # so refusing only the file would read it back one hop later.
    monkeypatch.setenv(anthropic_key.ENV_VAR, FAKE_ANTHROPIC)
    assert anthropic_key.read_anthropic_key(tmp_path) == ""


def test_anthropic_distribution_refusal_never_reads_the_file(tmp_path, monkeypatch, distribution):
    monkeypatch.delenv(anthropic_key.ENV_VAR, raising=False)
    _anthropic_file(tmp_path)
    opened = []
    real_open = Path.open

    def spy(self, *a, **kw):
        opened.append(self.name)
        return real_open(self, *a, **kw)

    monkeypatch.setattr(Path, "open", spy)
    anthropic_key.read_anthropic_key(tmp_path)
    assert anthropic_key.KEY_FILENAME not in opened


def test_anthropic_distribution_warns_without_the_value(tmp_path, monkeypatch, distribution, caplog):
    monkeypatch.setenv(anthropic_key.ENV_VAR, FAKE_ANTHROPIC)
    monkeypatch.setattr(anthropic_key, "_last_warning", None)
    with caplog.at_level(logging.WARNING, logger=anthropic_key.__name__):
        anthropic_key.read_anthropic_key(tmp_path)
    assert "distribution build" in caplog.text
    assert FAKE_ANTHROPIC not in caplog.text


def test_anthropic_by_path_fallback_reads_the_same_signals(monkeypatch, tmp_path):
    # Under the launchers' by-path `python -I` check core.distribution is not
    # importable; the fallback must read core.distribution's own marker / flag.
    from core import distribution
    assert anthropic_key._DIST_MARKER == distribution.MARKER_NAME
    assert anthropic_key._DIST_ENV == distribution.ENV_FLAG
    monkeypatch.setattr(anthropic_key, "_is_distribution", None)
    monkeypatch.setenv("RC_DISTRIBUTION", "yes")
    assert anthropic_key._distribution() is True
    monkeypatch.delenv("RC_DISTRIBUTION")
    monkeypatch.setattr(anthropic_key, "REPO_ROOT", tmp_path)
    assert anthropic_key._distribution() is False
    (tmp_path / distribution.MARKER_NAME).write_text("", encoding="utf-8")
    assert anthropic_key._distribution() is True


@pytest.fixture
def riot_files(tmp_path, monkeypatch):
    main = tmp_path / "API-Key-Riot.txt"
    tft = tmp_path / "API-Key-Riot-TFT.txt"
    main.write_text(FAKE_RIOT, encoding="utf-8")
    tft.write_text(FAKE_RIOT, encoding="utf-8")
    monkeypatch.setattr(riot_api, "_API_KEY_FILE", main)
    monkeypatch.setattr(riot_api, "_TFT_API_KEY_FILE", tft)
    riot_api.reload_api_key()
    yield
    riot_api.reload_api_key()


def test_riot_personal_build_still_reads_both_key_files(riot_files, personal):
    assert riot_api._get_api_key() == FAKE_RIOT
    assert riot_api._get_tft_api_key() == FAKE_RIOT


def test_riot_distribution_refuses_the_main_key_file(riot_files, distribution, caplog):
    with caplog.at_level(logging.WARNING, logger="rc.riot_api"):
        assert riot_api._get_api_key() is None
        assert riot_api._get_api_key() is None
    assert caplog.text.count("distribution build") == 1, "warned once"
    assert FAKE_RIOT not in caplog.text
    assert riot_api._key_fingerprint() == "nokey"


def test_riot_distribution_refuses_the_tft_key_file(riot_files, distribution):
    assert riot_api._get_tft_api_key() is None


@pytest.mark.parametrize(("dist", "want"), [(False, FAKE_ANTHROPIC), (True, "")])
def test_tft_worker_drops_the_frozen_readers_key_in_distribution(monkeypatch, tmp_path, dist, want):
    # Frozen app/_game_lifecycle.py _try_read_api_key reads API-Key-Claude.txt
    # itself and hands the value to TftWorker; the worker is the seam.
    import queue as _queue

    from core.tft_worker import TftWorker
    if dist:
        monkeypatch.setenv("RC_DISTRIBUTION", "1")
    else:
        monkeypatch.delenv("RC_DISTRIBUTION", raising=False)
    w = TftWorker(_queue.Queue(), data_dir=tmp_path, api_key=FAKE_ANTHROPIC)
    assert w._api_key == want


# ------------------------------------------------------------ 3. log redaction


def _emit_all(logger):
    logger.warning("shell token %s", SHELL_TOKEN)
    logger.warning("anthropic %s", FAKE_ANTHROPIC)
    logger.warning("riot key %s", FAKE_RIOT)
    logger.warning("headers {'X-RC-Token': '%s'}", FILE_TOKEN)
    logger.warning("Authorization: Bearer %s", FILE_TOKEN)
    logger.warning("got bearer %s", FILE_TOKEN)
    logger.warning("RC_SHELL_TOKEN=%s", FILE_TOKEN)


SECRETS = (SHELL_TOKEN, FAKE_ANTHROPIC, FAKE_RIOT, FILE_TOKEN)


@pytest.fixture
def root_handler():
    """The root logger holds ONLY a private handler for the test (another
    root handler's filter would mutate the shared record first and hide what
    this one does); the original handlers, level and registry come back."""
    root = logging.getLogger()
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setLevel(logging.DEBUG)
    saved_handlers, saved_level = list(root.handlers), root.level
    saved_values = list(log_scrub._secret_values)
    log_scrub._secret_values.clear()
    root.handlers = [handler]
    root.setLevel(logging.DEBUG)
    try:
        yield stream, handler
    finally:
        root.handlers = saved_handlers
        root.setLevel(saved_level)
        log_scrub._secret_values[:] = saved_values


def test_positive_control_an_unredacted_root_handler_leaks(root_handler):
    stream, _ = root_handler
    _emit_all(logging.getLogger("c43.not.a.scrubbed.package"))
    text = stream.getvalue()
    assert all(s in text for s in SECRETS), "the detector must see a raw leak, or the next test proves nothing"


def test_install_root_redaction_covers_every_logger(root_handler, monkeypatch):
    stream, handler = root_handler
    monkeypatch.setenv(sh.HANDOFF_ENV, SHELL_TOKEN)
    log_scrub.install_root_redaction()
    log_scrub.install_root_redaction()  # idempotent
    assert handler.filters.count(log_scrub.redact_record) == 1
    _emit_all(logging.getLogger("c43.not.a.scrubbed.package"))
    text = stream.getvalue()
    assert text.count("\n") == 7, "no record dropped"
    for s in SECRETS:
        assert s not in text, s
    assert "[redacted]" in text


def test_redact_secrets_new_shapes():
    assert log_scrub.redact_secrets(f"RC_SHELL_TOKEN={FILE_TOKEN}") == "RC_SHELL_TOKEN=[redacted]"
    assert log_scrub.redact_secrets(f"got bearer {FILE_TOKEN}") == "got bearer [redacted]"
    assert log_scrub.redact_secrets("bearer short") == "bearer short", "a short word is not a credential"
    once = log_scrub.redact_secrets(f"Authorization: Bearer {FILE_TOKEN}")
    assert once == "Authorization: Bearer [redacted]"
    assert log_scrub.redact_secrets(once) == once


def test_registered_values_are_redacted_and_short_ones_refused():
    saved = list(log_scrub._secret_values)
    log_scrub._secret_values.clear()
    try:
        log_scrub.register_secret_values(SHELL_TOKEN, "short", None, "")
        assert log_scrub.redact_secrets(f"x{SHELL_TOKEN}y") == "x[redacted]y"
        assert log_scrub.redact_secrets("short") == "short"
        log_scrub._secret_values.clear()
        assert log_scrub.redact_secrets(SHELL_TOKEN) == SHELL_TOKEN
    finally:
        log_scrub._secret_values[:] = saved


def test_redact_record_redacts_a_traceback_message(root_handler):
    stream, handler = root_handler
    handler.addFilter(log_scrub.redact_record)
    try:
        raise ValueError(f"bad key {FAKE_ANTHROPIC}")
    except ValueError:
        logging.getLogger("c43.tb").exception("failed %s", FAKE_RIOT)
    text = stream.getvalue()
    assert "Traceback" in text and "ValueError" in text, "the traceback is kept"
    assert FAKE_RIOT not in text and FAKE_ANTHROPIC not in text


@pytest.mark.parametrize("mod", ["dashboard", "coach_integration"])
def test_the_main_process_seams_install_root_redaction(mod):
    src = (ROOT / mod / "__init__.py").read_text(encoding="utf-8")
    alias = re.search(r"install_root_redaction as (\w+)", src)
    assert alias, "the seam imports install_root_redaction"
    assert re.search(rf"^{alias[1]}\(\)", src, re.M), "and calls it at module level"
