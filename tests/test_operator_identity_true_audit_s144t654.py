"""Second true-audit pass on core/operator_identity.py (s144 cycle 654).

First pass: tests/test_operator_identity_true_audit_s144t159.py. These pin the
second pass: a bounded config read, format / line-separator characters refused
in a Riot ID, bounded identifier lengths, NFC-normalised names (so a decomposed
spelling matches the composed one Riot returns and dedupes with it) and a
bounded account count.
"""
from __future__ import annotations

import io
import json
import logging

import pytest

from core import operator_identity as oi

_ENV = ("RC_OPERATOR_GAME_NAME", "RC_OPERATOR_ACCOUNTS", "RC_RIOT_PLATFORM")


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    path = tmp_path / "operator_identity.json"
    monkeypatch.setattr(oi, "_CONFIG", path)
    for name in _ENV:
        monkeypatch.delenv(name, raising=False)
    oi._WARNED.clear()

    def write(blob, *, raw: bytes | None = None):
        if raw is None:
            raw = json.dumps(blob).encode("utf-8")
        path.write_bytes(raw)
        return path

    return write


# --- bounded config read ---------------------------------------------------


def test_oversized_config_reads_as_unconfigured_with_one_warning(cfg, caplog):
    body = json.dumps({"game_name": "Big", "accounts": ["Big#TAG"]}).encode()
    cfg(None, raw=body + b" " * (oi._MAX_CONFIG_BYTES + 1))
    with caplog.at_level(logging.WARNING, logger=oi.__name__):
        assert oi.game_name() == oi.PLACEHOLDER_GAME_NAME
        assert oi.accounts() == []
    warns = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warns) == 1
    assert "Big" not in warns[0].getMessage()


def test_config_read_never_asks_for_more_than_the_cap(cfg, monkeypatch):
    sizes: list = []

    class _Stream(io.BytesIO):
        def read(self, size=-1):
            sizes.append(size)
            return super().read(size)

    class _FakeConfig:
        name = "operator_identity.json"

        def open(self, mode="r"):
            assert mode == "rb"
            return _Stream(b"{}" + b" " * (4 * oi._MAX_CONFIG_BYTES))

    monkeypatch.setattr(oi, "_CONFIG", _FakeConfig())
    assert oi.game_name() == oi.PLACEHOLDER_GAME_NAME
    assert sizes
    assert all(0 <= s <= oi._MAX_CONFIG_BYTES + 1 for s in sizes)


def test_config_at_the_size_cap_is_still_read(cfg):
    body = json.dumps({"game_name": "Fits"}).encode()
    cfg(None, raw=body + b" " * (oi._MAX_CONFIG_BYTES - len(body)))
    assert oi.game_name() == "Fits"


# --- format and line-separator characters ----------------------------------


@pytest.mark.parametrize("ch", ["\u202e", "\u200b", "\u2066", "\ufeff", "\u2028", "\u2029"])
def test_format_or_separator_char_in_riot_id_is_rejected(cfg, ch):
    cfg({"accounts": [f"Ev{ch}il#NA1", f"Good#T{ch}G", "Kept#NA1"]})
    assert oi.accounts() == [("Kept", "NA1")]


@pytest.mark.parametrize("ch", ["\u202e", "\u200b", "\u2028"])
def test_format_or_separator_char_in_game_name_reads_as_unconfigured(cfg, ch):
    cfg({"game_name": f"Ab{ch}cd"})
    assert oi.game_name() == oi.PLACEHOLDER_GAME_NAME


def test_format_char_in_env_game_name_falls_through_to_config(cfg, monkeypatch):
    cfg({"game_name": "FromConfig"})
    monkeypatch.setenv("RC_OPERATOR_GAME_NAME", "Ab\u202ecd")
    assert oi.game_name() == "FromConfig"


# --- bounded lengths -------------------------------------------------------


def test_overlong_game_name_reads_as_unconfigured(cfg):
    cfg({"game_name": "N" * (oi._MAX_NAME_CHARS + 1)})
    assert oi.game_name() == oi.PLACEHOLDER_GAME_NAME


def test_game_name_at_the_length_cap_is_kept(cfg):
    cfg({"game_name": "N" * oi._MAX_NAME_CHARS})
    assert oi.game_name() == "N" * oi._MAX_NAME_CHARS


def test_overlong_riot_id_parts_are_rejected(cfg):
    long_name = "N" * (oi._MAX_NAME_CHARS + 1)
    long_tag = "T" * (oi._MAX_TAG_CHARS + 1)
    cfg({"accounts": [f"{long_name}#NA1", f"Name#{long_tag}", "Kept#NA1"]})
    assert oi.accounts() == [("Kept", "NA1")]


def test_riot_id_parts_at_the_length_caps_are_kept(cfg):
    name = "N" * oi._MAX_NAME_CHARS
    tag = "T" * oi._MAX_TAG_CHARS
    cfg({"accounts": [f"{name}#{tag}"]})
    assert oi.accounts() == [(name, tag)]


def test_overlong_platform_is_refused(cfg, monkeypatch):
    assert oi.normalize_platform("A" * (oi._MAX_PLATFORM_CHARS + 1)) == ""
    assert oi.normalize_platform("A" * oi._MAX_PLATFORM_CHARS) == "A" * oi._MAX_PLATFORM_CHARS
    monkeypatch.setenv("RC_RIOT_PLATFORM", "EUW1" * 100)
    cfg({"platform": "kr"})
    assert oi.platform() == "KR"


# --- Unicode normalisation -------------------------------------------------


def test_decomposed_game_name_is_returned_composed(cfg):
    cfg({"game_name": "Jose\u0301"})
    assert oi.game_name() == "Jos\u00e9"


def test_decomposed_env_game_name_is_returned_composed(cfg, monkeypatch):
    monkeypatch.setenv("RC_OPERATOR_GAME_NAME", "Jose\u0301#NA1")
    assert oi.game_name() == "Jos\u00e9"


def test_composed_and_decomposed_spellings_of_one_account_dedupe(cfg):
    cfg({"accounts": ["Jos\u00e9#NA1", "JOSE\u0301#na1", "Jose\u0301#EUW"]})
    assert oi.accounts() == [("Jos\u00e9", "NA1"), ("Jos\u00e9", "EUW")]


def test_length_cap_counts_composed_characters(cfg):
    # 32 decomposed letters are 64 code points but 32 characters once composed.
    name = "e\u0301" * oi._MAX_NAME_CHARS
    cfg({"game_name": name, "accounts": [f"{name}#NA1"]})
    assert oi.game_name() == "\u00e9" * oi._MAX_NAME_CHARS
    assert oi.accounts() == [("\u00e9" * oi._MAX_NAME_CHARS, "NA1")]


# --- bounded account count -------------------------------------------------


def test_account_list_is_capped_and_warns_once(cfg, caplog):
    cfg({"accounts": [f"P{i}#T{i}" for i in range(oi._MAX_ACCOUNTS + 50)]})
    with caplog.at_level(logging.WARNING, logger=oi.__name__):
        first = oi.accounts()
        second = oi.accounts()
    assert first == second
    assert len(first) == oi._MAX_ACCOUNTS
    assert first[0] == ("P0", "T0")
    assert first[-1] == (f"P{oi._MAX_ACCOUNTS - 1}", f"T{oi._MAX_ACCOUNTS - 1}")
    warns = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warns) == 1


def test_env_account_list_is_capped(cfg, monkeypatch):
    ids = ",".join(f"P{i}#T{i}" for i in range(oi._MAX_ACCOUNTS + 5))
    monkeypatch.setenv("RC_OPERATOR_ACCOUNTS", ids)
    assert len(oi.accounts()) == oi._MAX_ACCOUNTS


def test_duplicates_and_junk_do_not_count_toward_the_cap(cfg):
    junk = ["bad"] * 500 + ["Dup#NA1"] * 500
    real = [f"P{i}#T{i}" for i in range(oi._MAX_ACCOUNTS - 1)]
    cfg({"accounts": junk + real})
    out = oi.accounts()
    assert len(out) == oi._MAX_ACCOUNTS
    assert out[0] == ("Dup", "NA1")
