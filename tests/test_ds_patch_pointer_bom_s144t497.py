"""RM-2017 (S144-T-497): a DS patch pointer is read BOM-tolerant and a token
that is a path segment is refused, in every module the row names.

``data/daemon_slayer/current.txt`` names the active DS patch directory.
``core/archetype_picks.py`` and ``core/build_planner/kit_synergy.py`` each read
it in their own ``_resolve_ds_patch`` as plain utf-8 with no token check:

- a PowerShell 5.1 ``-Encoding UTF8`` write leaves a BOM, which a plain
  utf-8 read keeps inside the token, so the patch directory reads as missing
  (no axis correction, no item vectors) until RC restarts or the file is
  rewritten;
- a token carrying a path separator, a drive colon or ``..`` is joined onto
  the DS data dir, so the read follows it out of that dir.

The fix is the family's existing shape (core/build_planner/champ_kit_data.py,
core/aram_item_interaction.py): ``utf-8-sig``, then refuse a token holding any
of ``_PATCH_FORBIDDEN``. ``core/aram_item_interaction.py`` (the third module
the row names) already had it on arrival; it is pinned here so the row's
census stays closed.

Synthetic patches and champions only (RM-906).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import core.aram_item_interaction as aii
import core.archetype_picks as ap
import core.build_planner.kit_synergy as ks

_PATCH = "90.4.1"
_BOM = b"\xef\xbb\xbf"
_CHAMP = "Vorpelqq"
_ITEM = "9911"
_REFUSED = ("../evil", "evil/x", "evil\\x", "C:evil", "..")

# (module, its patch resolver); each reads ``<module>._DS_DIR``.
_SITES = (
    (ap, "_resolve_ds_patch"),
    (ks, "_resolve_ds_patch"),
    (aii, "_resolve_patch"),
)
_IDS = ("archetype_picks", "kit_synergy", "aram_item_interaction")


@pytest.fixture(autouse=True)
def _isolate():
    ap._invalidate_axis_cache()
    ks._invalidate_item_cache()
    yield
    ap._invalidate_axis_cache()
    ks._invalidate_item_cache()


def _pointer(ds: Path, raw: bytes) -> None:
    ds.mkdir(parents=True, exist_ok=True)
    (ds / "current.txt").write_bytes(raw)


def _champions(where: Path) -> None:
    where.mkdir(parents=True, exist_ok=True)
    data = {
        _CHAMP: {
            "id": _CHAMP,
            "name": _CHAMP,
            "lolmath": {"damage_distribution": {"magical": 0.9,
                                                "physical": 0.1}},
        },
    }
    (where / "champions.json").write_text(json.dumps({"data": data}),
                                          encoding="utf-8")


def _items(where: Path) -> None:
    where.mkdir(parents=True, exist_ok=True)
    data = {_ITEM: {"name": "Synthetic Orb", "tags": ["SpellDamage"],
                    "stats": {"FlatMagicDamageMod": 50.0}}}
    (where / "items.json").write_text(json.dumps({"data": data}),
                                      encoding="utf-8")


# --------------------------------------------------------------------------- #
# The resolver, per module the row names.
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(("mod", "fn"), _SITES, ids=_IDS)
def test_a_bom_pointer_names_the_patch(tmp_path, monkeypatch, mod, fn):
    ds = tmp_path / "daemon_slayer"
    _pointer(ds, _BOM + _PATCH.encode("ascii") + b"\r\n")
    monkeypatch.setattr(mod, "_DS_DIR", ds)
    assert getattr(mod, fn)() == _PATCH


@pytest.mark.parametrize("token", _REFUSED)
@pytest.mark.parametrize(("mod", "fn"), _SITES, ids=_IDS)
def test_a_path_segment_token_is_refused(tmp_path, monkeypatch, mod, fn,
                                         token):
    ds = tmp_path / "daemon_slayer"
    _pointer(ds, token.encode("ascii"))
    monkeypatch.setattr(mod, "_DS_DIR", ds)
    assert getattr(mod, fn)() is None


@pytest.mark.parametrize(("mod", "fn"), _SITES, ids=_IDS)
def test_a_plain_pointer_still_names_the_patch(tmp_path, monkeypatch, mod,
                                               fn):
    ds = tmp_path / "daemon_slayer"
    _pointer(ds, b"  " + _PATCH.encode("ascii") + b"\n")
    monkeypatch.setattr(mod, "_DS_DIR", ds)
    assert getattr(mod, fn)() == _PATCH


@pytest.mark.parametrize(("mod", "fn"), _SITES, ids=_IDS)
@pytest.mark.parametrize("raw", [b"", b"  \n", b"\xff\xfe\xfa"])
def test_a_blank_or_undecodable_pointer_is_none(tmp_path, monkeypatch, mod,
                                                fn, raw):
    ds = tmp_path / "daemon_slayer"
    _pointer(ds, raw)
    monkeypatch.setattr(mod, "_DS_DIR", ds)
    assert getattr(mod, fn)() is None


@pytest.mark.parametrize(("mod", "fn"), _SITES, ids=_IDS)
def test_a_missing_pointer_is_none(tmp_path, monkeypatch, mod, fn):
    monkeypatch.setattr(mod, "_DS_DIR", tmp_path / "absent")
    assert getattr(mod, fn)() is None


# --------------------------------------------------------------------------- #
# The consumers: what the operator sees through each loader.
# --------------------------------------------------------------------------- #
def test_axis_correction_survives_a_bom_pointer(tmp_path, monkeypatch):
    ds = tmp_path / "daemon_slayer"
    _champions(ds / _PATCH)
    _pointer(ds, _BOM + _PATCH.encode("ascii"))
    monkeypatch.setattr(ap, "_DS_DIR", ds)
    assert ap.kit_damage_axis(_CHAMP) == "ap"


def test_axis_loader_never_reads_outside_the_ds_dir(tmp_path, monkeypatch):
    ds = tmp_path / "daemon_slayer"
    _champions(tmp_path / "evil")
    _pointer(ds, b"../evil")
    monkeypatch.setattr(ap, "_DS_DIR", ds)
    assert ap.kit_damage_axis(_CHAMP) is None
    assert ap._load_damage_axes() == {}


def test_item_catalog_survives_a_bom_pointer(tmp_path, monkeypatch):
    ds = tmp_path / "daemon_slayer"
    _items(ds / _PATCH)
    _pointer(ds, _BOM + _PATCH.encode("ascii"))
    monkeypatch.setattr(ks, "_DS_DIR", ds)
    assert ks._resolve_item(_ITEM)["name"] == "Synthetic Orb"


def test_item_loader_never_reads_outside_the_ds_dir(tmp_path, monkeypatch):
    ds = tmp_path / "daemon_slayer"
    _items(tmp_path / "evil")
    _pointer(ds, b"../evil")
    monkeypatch.setattr(ks, "_DS_DIR", ds)
    assert ks._resolve_item(_ITEM) == {}
    assert ks._load_items() == {}


# --------------------------------------------------------------------------- #
# The family's refusal set, one value everywhere.
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("mod", [ap, ks, aii], ids=_IDS)
def test_every_named_module_refuses_the_family_set(mod):
    assert mod._PATCH_FORBIDDEN == ("/", "\\", ":", "..")
