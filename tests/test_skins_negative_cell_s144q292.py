"""S144-Q-292: core/skins.py read the -1 "no local cell" sentinel as a cell.

`selected_skin_from_lcu` resolved the local cell through `_cell_id`, which
accepted ANY int. The LCU sends `localPlayerCellId: -1` before cells are
assigned and in spectator-shaped sessions, and a myTeam row can carry
`cellId: -1` at the same time, so `-1 == -1` returned a stranger's skin as
the operator's. Same root as S144-Q-290 (lcu/local_cell.py) and S144-T-1714
(web/js/lib/local_cell.js): a cell index is a non-negative int.

The S144-T-646 contract stays as pinned in
tests/test_skins_hardening_s144t640.py: a string, bool or float cell is
still "no cell" here (this module keeps int-only cells; only negatives are
newly refused).

`selected_skin_from_lcu` has ZERO in-repo production callers (measured
2026-11-14: only tests name it), so these are consumer-contract tests, not
caller tests; inventing a call path would prove nothing. Synthetic ids only.
"""
from __future__ import annotations

import pytest

from core import skins


@pytest.mark.parametrize("payload,cell", [
    # the -1 sentinel next to a cellId -1 row
    ({"localPlayerCellId": -1,
      "myTeam": [{"cellId": -1, "selectedSkinId": 77}]}, None),
    # an explicit -1 override next to a cellId -1 row
    ({"localPlayerCellId": 2,
      "myTeam": [{"cellId": -1, "selectedSkinId": 77}]}, -1),
    # any other negative is not a cell either
    ({"localPlayerCellId": -5,
      "myTeam": [{"cellId": -5, "selectedSkinId": 77}]}, None),
])
def test_negative_cell_never_matches_a_negative_row(payload, cell):
    assert skins.selected_skin_from_lcu(payload, cell_id=cell) is None


def test_negative_row_is_skipped_for_a_real_local_cell():
    sess = {"localPlayerCellId": 2, "myTeam": [
        {"cellId": -1, "selectedSkinId": 77},
        {"cellId": 2, "selectedSkinId": 1001}]}
    assert skins.selected_skin_from_lcu(sess) == 1001


def test_explicit_override_beats_a_sentinel_session_cell():
    sess = {"localPlayerCellId": -1, "myTeam": [
        {"cellId": -1, "selectedSkinId": 77},
        {"cellId": 3, "selectedSkinId": 3003}]}
    assert skins.selected_skin_from_lcu(sess, cell_id=3) == 3003


def test_cell_zero_positive_control():
    # Guards the fix against over-reach: 0 is a real cell, not "no cell".
    sess = {"localPlayerCellId": 0, "myTeam": [
        {"cellId": -1, "selectedSkinId": 77},
        {"cellId": 0, "selectedSkinId": 1001}]}
    assert skins.selected_skin_from_lcu(sess) == 1001


@pytest.mark.parametrize("raw,expected", [
    (-1, None), (-5, None), (0, 0), (4, 4),
    (True, None), (False, None), ("1", None), (1.0, None), (None, None),
])
def test_cell_id_is_a_non_negative_int(raw, expected):
    assert skins._cell_id(raw) == expected
