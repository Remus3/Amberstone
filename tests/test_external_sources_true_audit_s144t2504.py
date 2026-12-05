"""True-audit of core/external_sources.py (S144-T-2504..2510).

The module resolves third-party fetch targets from the environment, then
the gitignored config/external_sources.json, then an inert placeholder.
These tests pin the documented resolution order (characterization) and the
hardening of the file reader and the value filter:

- S144-T-2504: a UTF-8 BOM (a PowerShell 5.1 save) made the whole file
  unreadable, so every key silently read as unconfigured.
- S144-T-2505: a config nested past the recursion limit raised
  RecursionError out of value() / values() into the caller.
- S144-T-2506: an unreadable, non-object or oversized config was swallowed
  with no log line at all; it now warns ONCE per file state, naming only
  the file name and the exception type, never the file's content.
- S144-T-2507: a config larger than MAX_CONFIG_BYTES was read whole on
  every lookup; it now reads as unconfigured.
- S144-T-2508: a value carrying a control character, DEL, a C1 control or
  a lone surrogate (unsendable as a URL or an HTTP header) was handed to
  the caller; it now reads as absent at that source.
- S144-T-2509: is_configured() compared against the placeholder string
  exactly, so a trailing slash, upper case or any other .invalid host read
  as configured; any host under the reserved .invalid TLD (RFC 6761), and
  a value urlsplit refuses, is now not configured.
- S144-T-2510: a key that is not a lower-case ASCII identifier silently
  read nothing (or raised AttributeError for a non-str); it is now a
  TypeError / ValueError at the call.
"""
from __future__ import annotations

import logging

import pytest

from core import external_sources as es

KEYS = (
    "aram_tier_table",
    "site_d_base_url",
    "site_b_base_url",
    "tft_meta_origin",
    "tft_meta_referer",
    "tft_meta_graphql",
    "tft_meta_data_urls",
    "test_key",
    "test_list",
)
LOGGER = "core.external_sources"

U_UML = chr(0xFC)  # u with diaeresis
E_ACUTE = chr(0xE9)
SHARP_S = chr(0xDF)


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    for key in KEYS:
        monkeypatch.delenv("RC_EXTERNAL_" + key.upper(), raising=False)
    path = tmp_path / "external_sources.json"
    monkeypatch.setattr(es, "_CONFIG", path)
    warned = getattr(es, "_WARNED", None)
    if warned is not None:
        warned.clear()
    return path


def _write(path, text: str, *, bom: bool = False) -> None:
    data = text.encode("utf-8")
    if bom:
        data = b"\xef\xbb\xbf" + data
    path.write_bytes(data)


# ---------------------------------------------------------------- characterization


def test_missing_file_reads_unconfigured(cfg, caplog):
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        assert es.value("test_key") == ""
        assert es.values("test_list") == []
        assert es.value("site_d_base_url") == es.UNCONFIGURED_BASE_URL
        assert es.is_configured("site_d_base_url") is False
    assert caplog.records == []


def test_env_wins_over_file(cfg, monkeypatch):
    _write(cfg, '{"test_key": "https://file.example"}')
    monkeypatch.setenv("RC_EXTERNAL_TEST_KEY", "  https://env.example  ")
    assert es.value("test_key") == "https://env.example"


def test_blank_env_falls_through_to_file(cfg, monkeypatch):
    _write(cfg, '{"test_key": " https://file.example "}')
    monkeypatch.setenv("RC_EXTERNAL_TEST_KEY", "   ")
    assert es.value("test_key") == "https://file.example"


def test_non_string_file_value_falls_back(cfg):
    _write(cfg, '{"test_key": 5, "site_b_base_url": ["x"]}')
    assert es.value("test_key") == ""
    assert es.value("site_b_base_url") == es.UNCONFIGURED_BASE_URL


def test_values_env_is_comma_split(cfg, monkeypatch):
    _write(cfg, '{"test_list": ["https://file.example"]}')
    monkeypatch.setenv("RC_EXTERNAL_TEST_LIST", " https://a.example , ,https://b.example,")
    assert es.values("test_list") == ["https://a.example", "https://b.example"]


def test_values_file_keeps_only_nonblank_strings(cfg):
    _write(cfg, '{"test_list": [" https://a.example ", 3, null, "", "  ", ["x"], "https://b.example"]}')
    assert es.values("test_list") == ["https://a.example", "https://b.example"]


def test_values_non_list_is_empty(cfg):
    _write(cfg, '{"test_list": "https://a.example"}')
    assert es.values("test_list") == []


def test_lookup_rereads_file_at_call_time(cfg):
    _write(cfg, '{"test_key": "https://one.example"}')
    assert es.value("test_key") == "https://one.example"
    _write(cfg, '{"test_key": "https://two.example/longer"}')
    assert es.value("test_key") == "https://two.example/longer"


def test_is_configured_true_for_a_real_target(cfg):
    _write(cfg, '{"site_d_base_url": "https://stats.example"}')
    assert es.is_configured("site_d_base_url") is True


# ---------------------------------------------------------------- S144-T-2504 BOM


def test_bom_prefixed_config_is_read(cfg):
    _write(cfg, '{"test_key": "https://bom.example", "test_list": ["https://l.example"]}', bom=True)
    assert es.value("test_key") == "https://bom.example"
    assert es.values("test_list") == ["https://l.example"]


# ---------------------------------------------------------------- S144-T-2505 recursion


def test_deeply_nested_config_reads_unconfigured_not_raising(cfg, caplog):
    depth = 200_000
    _write(cfg, '{"test_key": ' + "[" * depth + "]" * depth + "}")
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        assert es.value("test_key") == ""
        assert es.values("test_list") == []
        assert es.value("site_b_base_url") == es.UNCONFIGURED_BASE_URL
    assert len(caplog.records) == 1
    assert "RecursionError" in caplog.records[0].getMessage()


# ---------------------------------------------------------------- S144-T-2506 warn once


def test_bad_json_warns_once_without_echoing_content(cfg, caplog):
    _write(cfg, '{"test_key": "https://SECRETMARKER.example", oops}')
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        for _ in range(3):
            assert es.value("test_key") == ""
    assert len(caplog.records) == 1
    msg = caplog.records[0].getMessage()
    assert "external_sources.json" in msg
    assert "JSONDecodeError" in msg
    assert "SECRETMARKER" not in caplog.text
    assert str(cfg.parent) not in caplog.text


def test_changed_bad_file_warns_again(cfg, caplog):
    _write(cfg, "{bad")
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        es.value("test_key")
        es.value("test_key")
        _write(cfg, "{still bad, and longer}")
        es.value("test_key")
        es.value("test_key")
    assert len(caplog.records) == 2


def test_non_object_top_level_warns(cfg, caplog):
    _write(cfg, '["https://a.example"]')
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        assert es.value("test_key") == ""
        assert es.values("test_list") == []
    assert len(caplog.records) == 1
    assert "not a JSON object" in caplog.records[0].getMessage()


def test_non_utf8_config_warns(cfg, caplog):
    cfg.write_bytes(b'{"test_key": "https://a.example\xff"}')
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        assert es.value("test_key") == ""
    assert len(caplog.records) == 1
    assert "UnicodeDecodeError" in caplog.records[0].getMessage()


def test_directory_in_place_of_config_warns_not_raises(cfg, caplog):
    cfg.mkdir()
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        assert es.value("test_key") == ""
    assert len(caplog.records) == 1


def test_warned_set_is_bounded(cfg):
    for i in range(es.MAX_WARNED_STATES * 3):
        _write(cfg, "{" + "x" * i)
        es.value("test_key")
    assert len(es._WARNED) <= es.MAX_WARNED_STATES


# ---------------------------------------------------------------- S144-T-2507 size


def test_oversized_config_reads_unconfigured(cfg, caplog):
    pad = " " * (es.MAX_CONFIG_BYTES + 1)
    _write(cfg, '{"test_key": "https://big.example"}' + pad)
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        assert es.value("test_key") == ""
    assert len(caplog.records) == 1
    assert "larger than" in caplog.records[0].getMessage()


def test_config_at_size_cap_is_read(cfg):
    body = '{"test_key": "https://cap.example"}'
    _write(cfg, body + " " * (es.MAX_CONFIG_BYTES - len(body)))
    assert cfg.stat().st_size == es.MAX_CONFIG_BYTES
    assert es.value("test_key") == "https://cap.example"


# ---------------------------------------------------------------- S144-T-2508 unsendable

BS = "\\"  # one backslash, so the JSON text below carries a JSON escape


@pytest.mark.parametrize(
    "bad",
    [
        "https://a.example" + BS + "r" + BS + "nX-Injected: 1",
        "https://a.example/" + BS + "u0000",
        "https://a.example/" + BS + "u007f",
        "https://a.example/" + BS + "u0085x",
        "https://a.example/" + BS + "ud800",
        "https://a.example/" + BS + "u001b[31m",
    ],
)
def test_unsendable_file_value_is_absent(cfg, bad):
    _write(cfg, '{"test_key": "' + bad + '", "site_d_base_url": "' + bad + '"}')
    assert es.value("test_key") == ""
    assert es.value("site_d_base_url") == es.UNCONFIGURED_BASE_URL
    assert es.is_configured("site_d_base_url") is False


def test_unsendable_env_value_falls_through_to_file(cfg, monkeypatch):
    _write(cfg, '{"test_key": "https://file.example"}')
    monkeypatch.setenv("RC_EXTERNAL_TEST_KEY", "https://env.example/" + chr(1) + "x")
    assert es.value("test_key") == "https://file.example"


def test_unsendable_list_entries_dropped(cfg, monkeypatch):
    _write(
        cfg,
        '{"test_list": ["https://a.example", "https://b.example/' + BS + 'u0007", '
        '"https://c.example' + BS + 'ud800"]}',
    )
    assert es.values("test_list") == ["https://a.example"]
    monkeypatch.setenv("RC_EXTERNAL_TEST_LIST", "https://x.example/" + chr(2) + ",https://y.example")
    assert es.values("test_list") == ["https://y.example"]


def test_non_ascii_printable_value_is_kept(cfg):
    want = "https://b" + U_UML + "cher.example/caf" + E_ACUTE
    _write(cfg, '{"test_key": "https://b' + BS + 'u00fccher.example/caf' + BS + 'u00e9"}')
    assert es.value("test_key") == want


# ---------------------------------------------------------------- S144-T-2509 .invalid


@pytest.mark.parametrize(
    "url",
    [
        "https://unconfigured.invalid/",
        "HTTPS://UNCONFIGURED.INVALID",
        "https://unconfigured.invalid.",
        "https://other.invalid:8443/x",
        "http://invalid",
        "https://[",
    ],
)
def test_reserved_invalid_host_is_not_configured(cfg, url):
    _write(cfg, '{"site_b_base_url": "' + url + '"}')
    assert es.value("site_b_base_url") == url
    assert es.is_configured("site_b_base_url") is False


@pytest.mark.parametrize("url", ["https://invalidator.example", "https://a.invalid.example", "relative-target"])
def test_lookalike_hosts_still_configured(cfg, url):
    _write(cfg, '{"site_b_base_url": "' + url + '"}')
    assert es.is_configured("site_b_base_url") is True


# ---------------------------------------------------------------- S144-T-2510 key shape


@pytest.mark.parametrize(
    "key",
    ["", "a b", "Test_Key", "1abc", "k" * 65, "stra" + SHARP_S + "e", "a-b", "a" + chr(10) + "b"],
)
@pytest.mark.parametrize("fn", [es.value, es.values, es.is_configured])
def test_malformed_key_is_a_value_error(cfg, fn, key):
    with pytest.raises(ValueError, match="key"):
        fn(key)


@pytest.mark.parametrize("key", [None, 5, b"test_key", ["test_key"]])
@pytest.mark.parametrize("fn", [es.value, es.values, es.is_configured])
def test_non_str_key_is_a_type_error(cfg, fn, key):
    with pytest.raises(TypeError, match="key"):
        fn(key)


def test_every_in_tree_key_is_well_formed(cfg):
    for key in KEYS:
        es.value(key)
        es.values(key)
