"""True-audit of `tools/desktop_e2e/rails.py` (s144 lane 8, cycle 706).

The ADR-019 rails are the only thing between the desktop harness and a Riot
process, a live game or a typed secret, so each must FAIL CLOSED. Measured on
the pre-audit module (Python 3.14):

* S144-T-2827 - rail (e) was bypassable by the credential scanner's own line
  pragma: `scan_text` exempts any line carrying `credential_patterns.PRAGMA`,
  so `looks_secret(<key> + " " + PRAGMA)` was False (the harness would type
  it) and `redact` left a cross-token secret (a Bearer header, a quoted
  password assignment) in the evidence log verbatim.
* S144-T-2828 - a mis-typed argument read as "no hit": `is_denied_process`
  on a bytes image name was False, `game_running` / `assert_no_game` on a
  single str iterated its characters and found no game, and `check_stop` on a
  single str path iterated characters (refusing on the "." that always exists)
  while a single Path raised a bare TypeError instead of a rail refusal.
* S144-T-2829 - the kill switch ignored a STOP that is present but that
  `Path.exists()` reports absent: a dangling symlink named desktop_e2e.STOP,
  and any path whose check itself raises (an unreadable parent, a NUL byte).
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from tools import credential_patterns as cp
from tools.desktop_e2e import rails

_KEY = "sk-ant-api03-" + "B" * 40  # rc-credential-scan: allow-fixture
_BEARER = "Bearer " + "c" * 32  # rc-credential-scan: allow-fixture
_PWD = "password = '" + "Zq7Xw2Lp9Rt4Vb8Nm3Kd" + "'"  # rc-credential-scan: allow-fixture


@pytest.mark.parametrize("secret", [_KEY, _BEARER, _PWD])
def test_fixture_secrets_are_scanner_hits(secret):
    assert cp.scan_text(secret)  # anchor: a non-hit fixture would prove nothing


# -- S144-T-2827: the scanner pragma must not exempt text from rail (e) ----------

def test_pragma_in_typed_text_does_not_hide_a_secret():
    assert rails.looks_secret(_KEY)
    assert rails.looks_secret(_KEY + " " + cp.PRAGMA)
    with pytest.raises(rails.SecretRefused):
        rails.assert_not_secret(cp.PRAGMA + " " + _KEY)


def test_nested_pragma_cannot_reassemble_after_neutralising():
    nested = cp.PRAGMA[:10] + cp.PRAGMA + cp.PRAGMA[10:]
    assert rails.looks_secret(_KEY + " " + nested)


@pytest.mark.parametrize("secret", [_BEARER, _PWD, _KEY])
def test_pragma_does_not_keep_a_secret_in_redacted_text(secret):
    out = rails.redact(secret + " " + cp.PRAGMA, env={})
    tail = secret[-12:]
    assert tail not in out


def test_redact_keeps_ordinary_text_and_the_pragma_words_verbatim():
    text = "plain words " + cp.PRAGMA + " end"
    assert rails.redact(text, env={}) == text
    assert not rails.looks_secret(text)


# -- S144-T-2828: a mis-typed argument never reads as "no hit" ---------------------

@pytest.mark.parametrize("name", [b"LeagueClient.exe", b"Riot Games\\vgc.exe",
                                  Path("League of Legends.exe")])
def test_bytes_and_pathlike_image_names_are_still_denied(name):
    assert rails.is_denied_process(name)
    with pytest.raises(rails.DeniedProcess):
        rails.assert_not_denied(name)


def test_a_single_str_running_name_is_one_name_not_characters():
    assert rails.game_running("League of Legends.exe") == "League of Legends.exe"
    with pytest.raises(rails.GameRunning):
        rails.assert_no_game("League of Legends.exe")
    with pytest.raises(rails.GameRunning):
        rails.assert_no_game(b"League of Legends.exe")
    assert rails.game_running("explorer.exe") is None


def test_ordinary_names_stay_allowed_in_every_type():
    for name in ("explorer.exe", b"notepad.exe", Path("python.exe"), None, ""):
        assert not rails.is_denied_process(name)


def test_check_stop_takes_a_single_str_or_path(tmp_path):
    stop = tmp_path / rails.STOP_NAME
    rails.check_stop(str(stop))  # absent: no refusal from stray characters
    rails.check_stop(stop)
    stop.write_text("x", encoding="ascii")
    with pytest.raises(rails.KillSwitchEngaged):
        rails.check_stop(str(stop))
    with pytest.raises(rails.KillSwitchEngaged):
        rails.check_stop(stop)


# -- S144-T-2829: a present-but-unreadable STOP fails closed -----------------------

def test_dangling_symlink_stop_engages_the_kill_switch(tmp_path):
    stop = tmp_path / rails.STOP_NAME
    try:
        stop.symlink_to(tmp_path / "missing-target")
    except OSError:
        pytest.skip("symlink creation not permitted on this host")
    assert not stop.exists()  # the trap: exists() follows the link
    with pytest.raises(rails.KillSwitchEngaged):
        rails.check_stop([stop])


def test_stop_check_that_raises_fails_closed(tmp_path, monkeypatch):
    stop = tmp_path / rails.STOP_NAME
    real = os.lstat

    def boom(p, *a, **k):
        if Path(p) == stop:
            raise PermissionError(13, "denied")
        return real(p, *a, **k)

    monkeypatch.setattr(rails.os, "lstat", boom)
    with pytest.raises(rails.KillSwitchEngaged):
        rails.check_stop([stop])


def test_stop_path_with_nul_fails_closed(tmp_path):
    with pytest.raises(rails.KillSwitchEngaged):
        rails.check_stop([str(tmp_path) + "\x00" + rails.STOP_NAME])


def test_absent_stop_files_do_not_refuse(tmp_path):
    rails.check_stop([tmp_path / rails.STOP_NAME, tmp_path / "x" / rails.STOP_NAME])
