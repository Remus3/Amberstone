"""Lane-8 hardening of ``agents/daemon_slayer/_scaling_hsp.py`` (S144-T-987..992).

Every test here drives the module against a SYNTHETIC data root (tmp_path) so
the defect shapes can be built on purpose; the shipped-snapshot behaviour stays
pinned by ``test_scaling_hsp_r197.py``. None of these fixes moves a number for a
well-formed DDragon snapshot: they change what happens on a malformed row, a
malformed argument, or a caller that mutates the returned table.

  * S144-T-987 - the cached regen table was handed out as the live cache dict,
    so one caller mutating it changed every later DS answer in the process.
  * S144-T-988 - one entry whose ``description`` was not a string raised inside
    the parse loop and blanked the WHOLE table (Dawncore's own regen lost too).
  * S144-T-989 - an unhashable ``patch`` raised out of
    ``load_base_mana_regen_pct_table`` although it is documented to return {}
    on any failure; a TRUTHY non-str patch is not a patch either (a falsy one
    still reads ``current.txt``, as before).
  * S144-T-990 - a digit run longer than a float can hold parsed as inf and the
    floor() OverflowError zeroed every build that carried that item.
  * S144-T-991 - a real load failure (corrupt items.json) was swallowed with no
    log line at all; it now logs ONE warning per patch, class name only.
  * S144-T-992 - a bare ``"6621"`` was read character by character (and a bare
    int raised into the catch-all), unlike the ``_hsp_amp`` seam (S144-D-137):
    a bare str / int id (never bool) is now ONE item.
"""
from __future__ import annotations

import json
import logging

import pytest

from agents.daemon_slayer import _scaling_hsp as mod

_PATCH = "99.1.1"
_DAWNCORE_DESC = (
    "<mainText><stats><attention>45</attention> Ability Power<br>"
    "<attention>16%</attention> Heal and Shield Power<br>"
    "<attention>100%</attention> Base Mana Regen</stats><br><br>"
    "<passive>First Light</passive><br>Gain <healing>2% Heal and Shield "
    "Power</healing> per 100% Base Mana Regen.</mainText>"
)
_REGEN_DESC = (
    "<mainText><stats><attention>50%</attention> Base Mana Regen</stats>"
    "</mainText>"
)


def _write_root(tmp_path, data, *, raw=None):
    root = tmp_path / "fake-ds-root-qz7"
    (root / _PATCH).mkdir(parents=True)
    (root / "current.txt").write_bytes((_PATCH + "\n").encode("ascii"))
    target = root / _PATCH / "items.json"
    if raw is not None:
        target.write_bytes(raw)
    else:
        target.write_bytes(json.dumps({"data": data}).encode("ascii"))
    return root


@pytest.fixture
def fake_root(tmp_path, monkeypatch):
    def _install(data, *, raw=None):
        root = _write_root(tmp_path, data, raw=raw)
        monkeypatch.setattr(mod, "_DEFAULT_DATA_ROOT", root)
        monkeypatch.setattr(mod, "_regen_table_cache", {})
        monkeypatch.setattr(mod, "_warned_load_failures", set(), raising=False)
        return root

    return _install


# --- S144-T-987: the cached table is read-only to callers -----------------


def test_s144t987_returned_table_cannot_be_mutated(fake_root):
    fake_root({"6621": {"description": _DAWNCORE_DESC}})
    table = mod.load_base_mana_regen_pct_table()
    assert table["6621"] == 100.0
    with pytest.raises(TypeError):
        table["6621"] = 900.0  # type: ignore[index]
    with pytest.raises((TypeError, AttributeError)):
        table.pop("6621")  # type: ignore[attr-defined]


def test_s144t987_a_caller_cannot_poison_later_answers(fake_root):
    fake_root({"6621": {"description": _DAWNCORE_DESC}})
    table = mod.load_base_mana_regen_pct_table()
    try:
        table["6621"] = 900.0  # type: ignore[index]
    except TypeError:
        pass
    assert mod.sum_scaling_hsp_pct(["6621"]) == pytest.approx(0.02, abs=1e-12)
    assert mod.load_base_mana_regen_pct_table()["6621"] == 100.0


def test_s144t987_table_is_still_one_cached_object_and_mapping_like(fake_root):
    fake_root({"6621": {"description": _DAWNCORE_DESC}})
    first = mod.load_base_mana_regen_pct_table()
    assert first is mod.load_base_mana_regen_pct_table()
    assert first.get("6621", 0.0) == 100.0
    assert "6621" in first
    assert dict(first) == {"6621": 100.0}


# --- S144-T-988: one malformed row never blanks the table -----------------


@pytest.mark.parametrize("bad", [12345, ["x"], {"a": 1}, 1.5, True])
def test_s144t988_non_str_description_skips_only_that_row(fake_root, bad):
    fake_root(
        {
            "1001": {"description": bad},
            "6621": {"description": _DAWNCORE_DESC},
            "3070": {"description": _REGEN_DESC},
        }
    )
    table = mod.load_base_mana_regen_pct_table()
    assert dict(table) == {"6621": 100.0, "3070": 50.0}
    assert mod.sum_scaling_hsp_pct(["6621"]) == pytest.approx(0.02, abs=1e-12)


def test_s144t988_missing_or_null_description_still_skips(fake_root):
    fake_root(
        {
            "1001": {"description": None},
            "1002": {},
            "1003": "not-a-dict",
            "6621": {"description": _DAWNCORE_DESC},
        }
    )
    assert dict(mod.load_base_mana_regen_pct_table()) == {"6621": 100.0}


# --- S144-T-989: a malformed patch argument is {} / 0.0, never a raise -----


@pytest.mark.parametrize("bad_patch", [["16.22.1"], {"p": 1}, {"16.22.1"}])
def test_s144t989_unhashable_patch_returns_empty(fake_root, bad_patch):
    fake_root({"6621": {"description": _DAWNCORE_DESC}})
    assert dict(mod.load_base_mana_regen_pct_table(bad_patch)) == {}
    assert mod.sum_scaling_hsp_pct(["6621"], bad_patch) == 0.0


@pytest.mark.parametrize("bad_patch", [99, 99.1, b"99.1.1", True])
def test_s144t989_non_str_patch_returns_empty(fake_root, bad_patch):
    fake_root({"6621": {"description": _DAWNCORE_DESC}})
    assert dict(mod.load_base_mana_regen_pct_table(bad_patch)) == {}


def test_s144t989_explicit_str_patch_still_resolves(fake_root):
    fake_root({"6621": {"description": _DAWNCORE_DESC}})
    assert dict(mod.load_base_mana_regen_pct_table(_PATCH)) == {"6621": 100.0}


@pytest.mark.parametrize("falsy", [None, "", 0, False])
def test_s144t989_falsy_patch_still_reads_current_txt(fake_root, falsy):
    # Unchanged from before the hardening: only TRUTHY non-str patches changed.
    fake_root({"6621": {"description": _DAWNCORE_DESC}})
    assert dict(mod.load_base_mana_regen_pct_table(falsy)) == {"6621": 100.0}


# --- S144-T-990: a non-finite printed value is dropped, not propagated -----


def test_s144t990_overflowing_regen_is_dropped(fake_root):
    huge = "9" * 400
    fake_root(
        {
            "1001": {
                "description": (
                    "<stats><attention>" + huge + "%</attention> "
                    "Base Mana Regen</stats>"
                )
            },
            "6621": {"description": _DAWNCORE_DESC},
        }
    )
    table = mod.load_base_mana_regen_pct_table()
    assert "1001" not in table
    assert table["6621"] == 100.0
    assert mod.sum_scaling_hsp_pct(["6621", "1001"]) == pytest.approx(
        0.02, abs=1e-12
    )


# --- S144-T-991: a real load failure is logged once, class name only -------


def test_s144t991_corrupt_items_json_logs_one_warning(fake_root, caplog):
    secret_ish = "SENTINEL-CONTENT-0xBEEF"
    fake_root(None, raw=("{not json " + secret_ish).encode("ascii"))
    caplog.set_level(logging.WARNING, logger=mod.__name__)
    assert dict(mod.load_base_mana_regen_pct_table()) == {}
    assert mod.sum_scaling_hsp_pct(["6621"]) == 0.0
    assert dict(mod.load_base_mana_regen_pct_table()) == {}
    records = [r for r in caplog.records if r.name == mod.__name__]
    assert len(records) == 1
    msg = records[0].getMessage()
    assert "JSONDecodeError" in msg
    assert _PATCH in msg
    assert secret_ish not in msg
    assert records[0].exc_info is None


def test_s144t991_undecodable_file_bytes_never_reach_the_log(fake_root, caplog):
    # A UnicodeDecodeError's repr() carries the WHOLE undecoded file, so only
    # the class name may be logged.
    sentinel = "SENTINEL-BYTES-0xF00D"
    fake_root(None, raw=b'{"data": "' + sentinel.encode("ascii") + b'\xff"}')
    caplog.set_level(logging.WARNING, logger=mod.__name__)
    assert dict(mod.load_base_mana_regen_pct_table()) == {}
    msgs = [r.getMessage() for r in caplog.records if r.name == mod.__name__]
    assert len(msgs) == 1 and "UnicodeDecodeError" in msgs[0]
    assert sentinel not in msgs[0]


def test_s144t991_a_failure_is_not_cached_so_a_repair_recovers(fake_root):
    root = fake_root(None, raw=b"{broken")
    assert dict(mod.load_base_mana_regen_pct_table()) == {}
    (root / _PATCH / "items.json").write_bytes(
        json.dumps({"data": {"6621": {"description": _DAWNCORE_DESC}}}).encode(
            "ascii"
        )
    )
    assert dict(mod.load_base_mana_regen_pct_table()) == {"6621": 100.0}


def test_s144t991_absent_snapshot_logs_too(fake_root, caplog):
    root = fake_root({"6621": {"description": _DAWNCORE_DESC}})
    caplog.set_level(logging.WARNING, logger=mod.__name__)
    assert dict(mod.load_base_mana_regen_pct_table("0.0.0-absent")) == {}
    msgs = [r.getMessage() for r in caplog.records if r.name == mod.__name__]
    assert len(msgs) == 1 and "FileNotFoundError" in msgs[0]
    # Class name only: the OSError text would carry the on-disk path.
    assert "items.json" not in msgs[0]
    assert root.name not in msgs[0]


# --- S144-T-992: a bare id is one item, as at the _hsp_amp seam ------------


@pytest.mark.parametrize("bare", ["6621", 6621])
def test_s144t992_bare_id_is_one_item(fake_root, bare):
    fake_root({"6621": {"description": _DAWNCORE_DESC}})
    assert mod.sum_scaling_hsp_pct(bare) == pytest.approx(0.02, abs=1e-12)


@pytest.mark.parametrize("bare", [True, False, "", 0])
def test_s144t992_bool_and_empty_bare_values_are_zero(fake_root, bare):
    fake_root({"6621": {"description": _DAWNCORE_DESC}})
    assert mod.sum_scaling_hsp_pct(bare) == 0.0


def test_s144t992_multi_char_unknown_str_is_not_split(fake_root):
    # "16621" read char by char would contain "6", "2", "1": none armed, but a
    # bare id must be looked up whole.
    fake_root({"6621": {"description": _DAWNCORE_DESC}})
    assert mod.sum_scaling_hsp_pct("16621") == 0.0
