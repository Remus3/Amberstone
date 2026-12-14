"""S144-P-1156 - every data/champion_profiles/*.json row has the shape its readers assume.

champion_profiles.py loads the 168 files into ``CHAMPIONS`` and checks nothing.
Its readers all fall back silently: composition_advisor.py reads
``data.get("dmg", "ad")`` / ``data.get("role", "fighter")`` (``"marksman"``
in its item-advice path) and compares the
values to fixed literals (``"tank"``, ``"marksman"``, ``"ap"``, ...), and
coach_integration/_coach.py builds its SR fallback profile from ``role``,
``dmg`` and ``mechanic``. So a file with ``"role": "Mage"``, ``"dmg": "AP"`` or
a dropped key loads without error and is quietly coached as the default. The
only check was incidental: the module-level role / damage sets index
``d["role"]`` and ``d["dmg"]``, which catches a MISSING key but not a wrong
value, and nothing reads those sets.

This pin holds, per file: exactly the six keys; ``role`` in the six roles and
``dmg`` in ad / ap / hybrid (each value used by at least one row, so a
retired vocabulary word cannot linger here); ``mana`` / ``sustain`` real
booleans; ``mechanic`` / ``aram`` non-empty strings; and ASCII-only LF bytes.
The ``mechanic`` / ``aram`` text is prompt substrate, the same class
item 428 converted in coach_integration/_profiles.py (U+2192 -> "->"); 19
raw U+2192 arrows in 16 of these files are converted the same way here. No
reader splits these fields on the arrow (the one U+2192 splitter,
coaches/aram_coach.py, parses Haiku's ``item_build``, not this data).
"""
from __future__ import annotations

import json

import pytest

from champion_profiles import CHAMPIONS
from tests._repo_walk import REPO_ROOT

_DIR = REPO_ROOT / "data" / "champion_profiles"
_FILES = sorted(_DIR.glob("*.json"))
_KEYS = {"aram", "dmg", "mana", "mechanic", "role", "sustain"}
_ROLES = {"assassin", "fighter", "mage", "marksman", "support", "tank"}
_DMG = {"ad", "ap", "hybrid"}


def _rows() -> dict[str, dict]:
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in _FILES}


def test_the_profile_set_is_not_empty_and_matches_the_loader():
    assert len(_FILES) >= 160, len(_FILES)
    assert set(CHAMPIONS) == {p.stem for p in _FILES}


@pytest.mark.parametrize("path", _FILES, ids=lambda p: p.stem)
def test_row_shape(path):
    row = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(row, dict)
    assert set(row) == _KEYS, sorted(set(row) ^ _KEYS)
    assert row["role"] in _ROLES, row["role"]
    assert row["dmg"] in _DMG, row["dmg"]
    for key in ("mana", "sustain"):
        assert type(row[key]) is bool, (key, row[key])
    for key in ("mechanic", "aram"):
        assert isinstance(row[key], str) and row[key].strip(), key
        assert row[key] == row[key].strip(), key


def test_every_role_and_damage_value_is_used():
    rows = _rows().values()
    assert {r["role"] for r in rows} == _ROLES
    assert {r["dmg"] for r in rows} == _DMG


def test_profile_bytes_are_ascii_and_lf():
    bad = []
    for path in _FILES:
        raw = path.read_bytes()
        if not raw.isascii():
            bad.append((path.name, sorted({c for c in raw.decode("utf-8") if ord(c) > 0x7F})))
        if b"\r" in raw:
            bad.append((path.name, "CR"))
    assert not bad, bad


@pytest.mark.parametrize(
    ("field", "value"),
    [("role", "Mage"), ("role", "marksmen"), ("dmg", "AP"), ("mana", 1), ("mechanic", " ")],
)
def test_the_shape_check_rejects_a_wrong_value(tmp_path, field, value):
    row = json.loads(_FILES[0].read_text(encoding="utf-8"))
    row[field] = value
    path = tmp_path / _FILES[0].name
    path.write_text(json.dumps(row), encoding="utf-8")
    with pytest.raises(AssertionError):
        test_row_shape(path)
