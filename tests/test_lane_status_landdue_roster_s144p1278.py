"""S144-P-1278: the LAND DUE roster is the rotating lane roster.

ops/loop/lane_status_landdue.py keeps its own stdlib-only copy of the lane names
(``LANES``) so it never imports ops/loop/lanes.py, which execs the vendored kit's
fleet_lanes.py at import. The copy feeds the CLI (``python -m
ops.loop.lane_status_landdue``, the read-only "how far ahead is each lane" probe)
and ``stamp()``'s default. Nothing tied it to the roster: a lane added to
ops/loop/lanes.py ``LANES`` would be missing from every CLI LAND DUE report, with
no error, while it piled up unlanded commits - the exact count the report exists
to surface (MAIN ORDER 2026-11-14 0930 section 3).

The one deliberate difference is ``upgrade``: the directed headless-upgrade loop
is in the lane roster but has no ``lane/upgrade`` branch and is not in the s144
rotation, so it has nothing to land and no count.

Measured 2026-12-17 at lane/repo 997dd9c5be: the two sets agree (7 names), so this
pins the present state; it changes no behaviour.
"""
from __future__ import annotations

from ops.loop import lane_status_landdue as LD
from ops.loop import lanes

# In the lane roster, never in a LAND DUE report (see the module docstring).
_NOT_LANDED = frozenset({"upgrade"})


def test_landdue_roster_is_the_rotating_lane_roster():
    roster = set(lanes.LANES) - _NOT_LANDED
    # Empty-enumeration anchor: an emptied roster must not pass as "equal".
    assert len(roster) >= 7, sorted(roster)
    assert set(LD.LANES) == roster, {
        "missing from LAND DUE": sorted(roster - set(LD.LANES)),
        "not a lane": sorted(set(LD.LANES) - roster),
    }


def test_landdue_roster_has_no_duplicate_and_no_excluded_lane():
    assert len(LD.LANES) == len(set(LD.LANES)), LD.LANES
    assert set(lanes.LANES) >= _NOT_LANDED, "the exclusion names a lane that is gone"
    assert not (_NOT_LANDED & set(LD.LANES)), LD.LANES


def test_the_cli_counts_every_roster_lane(tmp_path, monkeypatch, capsys):
    seen = []

    def fake_counts(root, lane_names, **_kw):
        seen.extend(lane_names)
        return dict.fromkeys(lane_names, 0)

    monkeypatch.setattr(LD, "ahead_counts", fake_counts)
    assert LD.main(["--root", str(tmp_path)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert set(seen) == set(lanes.LANES) - _NOT_LANDED
    assert out == [f"{lane} 0 ahead of main" for lane in LD.LANES]
