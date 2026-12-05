"""s144 true-audit, second pass (S144-T-2628): core/anthropic_key.py.

The first pass (tests/test_anthropic_key_true_audit_s144.py, RM-1043) pinned
decoding, header safety, the template, the bounded read and the warn-once
streak. Findings pinned here, each RED against the module that pass left:

G1  A key file that is PRESENT but not a regular file (a folder named
    API-Key-Claude.txt) read as ABSENT: ``Path.is_file()`` answered False,
    so the lookup returned "" with no warning - the quiet no-coaching state -
    although the module contract warns once for a key that is present but
    refused.
G2  A key holding a second ``sk-ant-`` prefix (the install.bat template with
    the real key pasted after it on the same line, or two keys pasted
    together) passed ``usable_key``, so it reached the SDK and failed every
    request instead of degrading with a warning. A value that starts with the
    template placeholder is refused for the same reason.
G3  A value that opens with a quote (cmd ``set ANTHROPIC_API_KEY="..."``
    keeps the quotes; a key pasted with quotes into the file) was refused as
    "missing the sk-ant- prefix", which points the operator at the wrong
    problem. It is still refused - the launchers keep or clear the RAW env
    value, so unwrapping here would make the module and the launcher
    disagree - but the reason now names the quote. Only an OPENING quote is
    a finding: a trailing one is printable ASCII and the first pass pins
    such a key usable.

The fixtures below are synthetic; none is a real key.
"""
from __future__ import annotations

import logging
import os

import pytest

from core import anthropic_key

ENV_VAR = anthropic_key.ENV_VAR
KEY_FILE = anthropic_key.KEY_FILENAME
FILE_KEY = "sk-ant-TESTONLYs144pass2file"  # rc-credential-scan: allow-fixture
ENV_KEY = "sk-ant-TESTONLYs144pass2env"  # rc-credential-scan: allow-fixture
TEMPLATE = anthropic_key.TEMPLATE_PLACEHOLDER
LOGGER = "core.anthropic_key"


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(anthropic_key, "_KEY_ROOT", tmp_path)
    monkeypatch.delenv(ENV_VAR, raising=False)
    monkeypatch.setattr(anthropic_key, "_last_warning", None, raising=False)
    return tmp_path


def _write(root, raw: bytes) -> None:
    (root / KEY_FILE).write_bytes(raw)


def _warnings(caplog):
    return [r.getMessage() for r in caplog.records
            if r.name == LOGGER and r.levelno == logging.WARNING]


# ---------------------------------------------------------------------------
# G1 - a present key path that is not a regular file is warned, not "absent"
# ---------------------------------------------------------------------------

def test_a_folder_named_like_the_key_file_is_warned(root, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    (root / KEY_FILE).mkdir()
    assert anthropic_key.read_anthropic_key() == ""
    warns = _warnings(caplog)
    assert len(warns) == 1, warns
    assert KEY_FILE + " is not a regular file" in warns[0]


def test_a_folder_key_path_still_falls_back_from_a_usable_env(root, caplog,
                                                              monkeypatch):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    (root / KEY_FILE).mkdir()
    monkeypatch.setenv(ENV_VAR, ENV_KEY)
    assert anthropic_key.read_anthropic_key() == ENV_KEY
    assert _warnings(caplog) == []


@pytest.mark.parametrize("make", [
    pytest.param(lambda r: None, id="root-exists-file-missing"),
    pytest.param(lambda r: (r / "sub").mkdir(), id="sub-root-missing"),
])
def test_a_missing_key_file_is_still_the_quiet_state(root, caplog, make):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    make(root)
    assert anthropic_key.read_anthropic_key() == ""
    assert anthropic_key.read_anthropic_key(root / "nope" / "deeper") == ""
    assert _warnings(caplog) == []


def test_a_root_that_is_a_file_is_the_quiet_state(root, caplog):
    # A component of the path is a file (NotADirectoryError on POSIX, a
    # not-found error on Windows): nothing is present at the key path.
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    (root / "plain").write_bytes(b"x")
    assert anthropic_key.read_anthropic_key(root / "plain") == ""
    assert _warnings(caplog) == []


def test_a_posix_not_a_directory_stat_is_the_quiet_state(root, caplog,
                                                         monkeypatch):
    # Windows answers a file-as-directory path with a not-found error; POSIX
    # raises NotADirectoryError. Pin the POSIX shape on any host.
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    real_stat = os.stat

    def not_a_dir(path, *a, **kw):
        if str(path).endswith(KEY_FILE):
            raise NotADirectoryError(20, "Not a directory")
        return real_stat(path, *a, **kw)
    monkeypatch.setattr(anthropic_key.os, "stat", not_a_dir)
    assert anthropic_key.read_anthropic_key() == ""
    assert _warnings(caplog) == []


def test_a_file_deleted_between_stat_and_open_is_absent(root, caplog,
                                                        monkeypatch):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    _write(root, (FILE_KEY + "\r\n").encode("ascii"))

    def vanished(self, *a, **kw):
        raise FileNotFoundError(2, "gone")
    monkeypatch.setattr(anthropic_key.Path, "open", vanished)
    assert anthropic_key.read_anthropic_key() == ""
    assert _warnings(caplog) == []


def test_a_stat_failure_names_only_the_error_class(root, caplog, monkeypatch):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    _write(root, (FILE_KEY + "\r\n").encode("ascii"))
    secret_path = str(root / KEY_FILE)
    real_stat = os.stat

    def denied(path, *a, **kw):
        if str(path).endswith(KEY_FILE):
            raise PermissionError(13, "denied", secret_path)
        return real_stat(path, *a, **kw)
    monkeypatch.setattr(anthropic_key.os, "stat", denied)
    assert anthropic_key.read_anthropic_key() == ""
    warns = _warnings(caplog)
    assert warns == [KEY_FILE.join(("Anthropic API key not usable: ",
                                    " is unreadable (PermissionError)"))]
    assert secret_path not in warns[0]


def test_a_regular_key_file_is_still_read(root):
    _write(root, (FILE_KEY + "\r\n").encode("ascii"))
    assert anthropic_key.read_anthropic_key() == FILE_KEY
    assert anthropic_key.read_anthropic_key(str(root)) == FILE_KEY


# ---------------------------------------------------------------------------
# G2 - one key per value: no second prefix, no template head
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("key", [
    pytest.param(TEMPLATE + FILE_KEY, id="template-then-key"),
    pytest.param(FILE_KEY + ENV_KEY, id="two-keys-joined"),
    pytest.param(TEMPLATE + "abc123", id="template-with-suffix"),
    pytest.param("sk-ant-sk-ant-abc", id="doubled-prefix"),  # rc-credential-scan: allow-fixture
])
def test_usable_key_refuses_a_second_key_or_a_template_head(key):
    assert not anthropic_key.usable_key(key)


def test_a_template_plus_key_file_degrades_with_a_warning(root, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    _write(root, (TEMPLATE + FILE_KEY + "\r\n").encode("ascii"))
    assert anthropic_key.read_anthropic_key() == ""
    warns = _warnings(caplog)
    assert len(warns) == 1
    assert "template placeholder" in warns[0]
    assert FILE_KEY not in warns[0]


def test_two_joined_keys_name_the_second_prefix(root, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    _write(root, (FILE_KEY + ENV_KEY).encode("ascii"))
    assert anthropic_key.read_anthropic_key() == ""
    warns = _warnings(caplog)
    assert len(warns) == 1
    assert "more than one sk-ant- prefix" in warns[0]
    assert FILE_KEY not in warns[0] and ENV_KEY not in warns[0]


def test_a_doubled_env_value_falls_through_to_the_file(root, monkeypatch):
    monkeypatch.setenv(ENV_VAR, ENV_KEY + ENV_KEY)
    _write(root, (FILE_KEY + "\r\n").encode("ascii"))
    assert anthropic_key.read_anthropic_key() == FILE_KEY


@pytest.mark.parametrize("key", [
    pytest.param("sk-ant-api03-AbC_dEf-123", id="api03-shape"),  # rc-credential-scan: allow-fixture
    pytest.param("sk-ant-a", id="one-char-body"),
    pytest.param("sk-ant-YOUR-KEY-HER", id="template-prefix-only"),  # rc-credential-scan: allow-fixture
    pytest.param("sk-ant-xsk-ant", id="prefix-text-without-dash"),
])
def test_single_keys_stay_usable(key):
    assert anthropic_key.usable_key(key)


# ---------------------------------------------------------------------------
# G3 - a value opening with a quote names the quote
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("value", [
    pytest.param('"' + ENV_KEY + '"', id="double"),
    pytest.param("'" + ENV_KEY + "'", id="single"),
    pytest.param('"' + ENV_KEY, id="leading-only"),
])
def test_a_quoted_env_value_names_the_quote(root, caplog, monkeypatch, value):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    monkeypatch.setenv(ENV_VAR, value)
    assert anthropic_key.read_anthropic_key() == ""
    warns = _warnings(caplog)
    assert len(warns) == 1
    assert ENV_VAR + " starts with a quote character" in warns[0]
    assert ENV_KEY not in warns[0]


def test_a_quoted_key_file_names_the_quote_and_is_refused(root, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    _write(root, ('"' + FILE_KEY + '"\r\n').encode("ascii"))
    assert anthropic_key.read_anthropic_key() == ""
    warns = _warnings(caplog)
    assert len(warns) == 1
    assert KEY_FILE + " starts with a quote character" in warns[0]


def test_an_unquoted_junk_value_keeps_the_prefix_reason(root, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    _write(root, b"not-a-key\r\n")
    assert anthropic_key.read_anthropic_key() == ""
    assert "missing the sk-ant- prefix" in _warnings(caplog)[0]
