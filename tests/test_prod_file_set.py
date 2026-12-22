"""Guards for tests/_prod_census.py, the file set the production censuses share."""
from __future__ import annotations

import pytest

from tests import _prod_census as pc
from tests._repo_walk import tracked_relpaths


@pytest.mark.parametrize(("rel", "want"), [
    ("web_dashboard.py", True),
    ("core/build_order.py", True),
    ("ops/loop/slots.py", True),
    ("tools/tests_report.py", True),
    ("agents/agent3_testing/runner.py", True),
    ("tests/_repo_walk.py", False),
    ("tools/tests/test_x.py", False),
    ("agents/daemon_slayer/tests/test_dps.py", False),
    ("ops/fleet_kit/fleet_claims.py", False),
    ("agents/agent3_testing/suite/test_x.py", False),
])
def test_is_prod(rel, want):
    assert pc.is_prod(rel) is want


def test_held_is_the_production_part_of_the_index():
    held = pc.held()
    assert {"web_dashboard.py", "core/build_order.py", "tools/census_pins_for.py"} <= held
    assert held <= tracked_relpaths()
    assert all(rel.endswith(".py") and pc.is_prod(rel) for rel in held)
    assert pc.held() is not held


def test_held_refuses_an_almost_empty_walk(monkeypatch):
    monkeypatch.setattr(pc, "repo_files", lambda *_a: [])
    with pytest.raises(AssertionError, match="almost nothing"):
        pc.held()
