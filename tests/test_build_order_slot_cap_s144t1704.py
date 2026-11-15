"""S144-T-1704: /api/build-order plans at most a full 6-slot build.

The filed row: ``dashboard/routes_state.py`` ``_serve_build_order_post``
clamped ``slots`` with the literals ``_payload_int(payload, "slots", 6, 1, 6)``
while ``web/js/panels/build_order.js`` sends ``BO_SLOTS = 7`` ("lane quest
reward funds a 7th item"), so the 7th slot is never planned.

Decision (adjudicated, s144 queue cycle 395): keep the route at 6 and drop the
panel to 6. The 7th inventory slot is the Bot lane quest's BOOTS slot
(``core/build_order.py`` tier-3 boots comment, operator 2026-07-08), not a 7th
purchasable item; ``plan_build_order`` already injects boots inside the order,
and the DS ranker refuses a pick once ``current_item_ids`` reaches
``agents.daemon_slayer.rank.DEFAULT_SLOT_COUNT`` (6), so a 7-slot plan would be
both an engine change (Tier-2) and an impossible inventory for every non-Bot
role. Alternatives rejected: lift the route to 7 (above); document only (the
panel keeps sending a value the route silently clamps). Reverses if: the
operator orders a Bot-lane 7th boots-only slot (then a DS row passes
``slot_count`` through ``plan_build_order`` behind a role gate).

What the route half ships: the clamp and the default read the module's own
``_MAX_BUILD_SLOTS`` (the documented mirror of the engine's
``DEFAULT_SLOT_COUNT``) instead of two loose literals, so the route, the
build-complete guard in ``_serve_ds_preview_post`` and the engine cannot drift
apart, and the panel's 7 is pinned to reach the planner as 6. The panel
constant itself lives in a file another lane holds this session (merger
follow-up).

These tests call the route function directly with ``plan_build_order``
mocked, so they pin the ROUTE's contract, not the HTTP dispatcher's.
"""
from __future__ import annotations

import json
import unittest
from unittest import mock

from dashboard import routes_state
from dashboard.routes_state import _serve_build_order_post

# Explicit target stats keep the route off the live-enemy lookup.
_TARGET = {"target_armor": 50, "target_mr": 40, "target_max_hp": 2000,
           "target_bonus_hp": 0}


class _Handler:
    def __init__(self) -> None:
        self.status = 0
        self.body = b""
        self.headers: dict = {}

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.status = status
        self.body = body


class _FakePlan:
    def to_dict(self) -> dict:
        return {"order": []}


def _post(**fields) -> tuple[_Handler, mock.MagicMock]:
    body = {"champion": "Ahri", "mode": "SR", "archetype": "carry",
            **_TARGET, **fields}
    h = _Handler()
    with mock.patch("core.build_order.plan_build_order") as plan:
        plan.return_value = _FakePlan()
        _serve_build_order_post(h, json.loads(json.dumps(body)))
    return h, plan


class PanelSlotCountTests(unittest.TestCase):
    def test_panel_seven_reaches_the_planner_as_six(self):
        # build_order.js BO_SLOTS = 7 today: the route plans a full 6-slot
        # build, never a 7th purchasable item.
        h, plan = _post(slots=7)
        self.assertEqual(h.status, 200, h.body[:200])
        self.assertEqual(plan.call_count, 1)
        self.assertEqual(plan.call_args.kwargs["slots"], 6)

    def test_in_range_slots_pass_through(self):
        # Positive control: the clamp does not flatten legal values.
        for want in (1, 3, 6):
            with self.subTest(slots=want):
                h, plan = _post(slots=want)
                self.assertEqual(h.status, 200, h.body[:200])
                self.assertEqual(plan.call_args.kwargs["slots"], want)


class SingleSourceCapTests(unittest.TestCase):
    """The clamp and the default follow ``_MAX_BUILD_SLOTS``, not literals."""

    def test_clamp_ceiling_tracks_max_build_slots(self):
        with mock.patch.object(routes_state, "_MAX_BUILD_SLOTS", 5):
            h, plan = _post(slots=7)
        self.assertEqual(h.status, 200, h.body[:200])
        self.assertEqual(plan.call_args.kwargs["slots"], 5)

    # The default cases patch the cap ABOVE the old literal 6: under a lower
    # cap the clamp would mask a hardcoded default of 6 (mutation-measured).
    def test_absent_slots_default_tracks_max_build_slots(self):
        with mock.patch.object(routes_state, "_MAX_BUILD_SLOTS", 8):
            h, plan = _post()
        self.assertEqual(h.status, 200, h.body[:200])
        self.assertEqual(plan.call_args.kwargs["slots"], 8)

    def test_bad_slots_falls_to_max_build_slots(self):
        with mock.patch.object(routes_state, "_MAX_BUILD_SLOTS", 8):
            h, plan = _post(slots="abc")
        self.assertEqual(h.status, 200, h.body[:200])
        self.assertEqual(plan.call_args.kwargs["slots"], 8)

    def test_cap_mirrors_engine_planner_and_schema(self):
        # routes_state hardcodes the cap (split-brain guard: no in-process
        # engine import there); this test is where the mirror is checked.
        from agents.daemon_slayer import rank
        from core import build_order
        from dashboard.api_schema import BuildOrderRequest

        self.assertEqual(routes_state._MAX_BUILD_SLOTS, 6)
        self.assertEqual(rank.DEFAULT_SLOT_COUNT, routes_state._MAX_BUILD_SLOTS)
        self.assertEqual(build_order.DEFAULT_SLOTS, routes_state._MAX_BUILD_SLOTS)
        self.assertEqual(BuildOrderRequest.model_fields["slots"].default,
                         routes_state._MAX_BUILD_SLOTS)


if __name__ == "__main__":
    unittest.main()
