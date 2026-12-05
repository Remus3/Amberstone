"""s144 true-audit of core/ports.py (S144-T-2456..2461).

The registry's thesis is that a port collision is SILENT in both directions,
so the one answer it must never give is a confident wrong one. Measured at
HEAD before this pass:

- S144-T-2456: DS_MATCH_DB_MCP (8861) was the only bound port with no
  definition-site pin, so `tools/ds_matchdb_mcp_server.py` `PORT` could move
  and the registry would go stale with every test green. The pin reads the
  assignment by AST: importing that server resolves the vision token at import
  time and raises when none is configured.
- S144-T-2457: `next_free("rc", taken={8892})` returned 8888, the live
  dashboard port - a passed `taken` REPLACED RC's own allocations instead of
  adding to them.
- S144-T-2458: `next_free("rm", taken={"8770"})` and `taken="8770"` returned
  8770 - a str allocation (or a str iterated as characters) was silently
  ignored, so a port the caller had marked taken came back as free.
- S144-T-2459: `block_for("8870")` returned None ("unassigned") for Daemon
  Slayer's port, `block_for(8870.0)` returned "ds" and `block_for(True)` read
  as port 1. A non-int port is now a TypeError rather than a false clear.
- S144-T-2460: `BLOCKS` was a plain dict, so one importer's
  `BLOCKS["rc"] = ...` changed every other importer's answer process-wide.
- S144-T-2461: stale prose - the Daemon Slayer section comment still said
  "currently inside the RC block" (RM-129 moved it out 2026-08-01) and the
  header still spoke of "the other two" projects.
"""
from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path

from core import ports

_REPO_ROOT = Path(__file__).resolve().parent.parent
_PORTS_SRC = (_REPO_ROOT / "core" / "ports.py").read_text(encoding="utf-8")


def _module_int_constant(rel: str, name: str) -> int:
    """The int a module assigns to `name` at top level, read without importing."""
    tree = ast.parse((_REPO_ROOT / rel).read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == name for t in node.targets
        ):
            value = node.value
            if isinstance(value, ast.Constant) and type(value.value) is int:
                return value.value
            raise AssertionError(f"{rel} {name} is not an int literal")
    raise AssertionError(f"{rel} no longer assigns {name} at top level")


class MatchDbMcpPinTests(unittest.TestCase):
    """S144-T-2456."""

    def test_registry_matches_the_mcp_server_definition_site(self):
        live = _module_int_constant("tools/ds_matchdb_mcp_server.py", "PORT")
        self.assertEqual(ports.DS_MATCH_DB_MCP, live)

    def test_docstring_cites_the_definition_site_by_symbol(self):
        body = ast.parse(_PORTS_SRC).body
        for i, node in enumerate(body):
            if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "DS_MATCH_DB_MCP"
                for t in node.targets
            ):
                nxt = body[i + 1]
                self.assertIsInstance(nxt, ast.Expr)
                text = nxt.value.value
                self.assertIn(
                    "Defined as `PORT` in `tools/ds_matchdb_mcp_server.py`", text
                )
                break
        else:
            self.fail("DS_MATCH_DB_MCP not assigned in core/ports.py")


class NextFreeTakenUnionTests(unittest.TestCase):
    """S144-T-2457: RC's own allocations are always excluded."""

    def test_rc_extra_taken_never_returns_a_bound_rc_port(self):
        got = ports.next_free("rc", taken={8892})
        self.assertNotIn(got, ports.ALL)
        self.assertEqual(got, 8893)

    def test_rc_empty_taken_never_returns_the_dashboard(self):
        self.assertEqual(ports.next_free("rc", taken=set()), ports.next_free("rc"))
        self.assertNotEqual(ports.next_free("rc", taken=()), ports.DASHBOARD)

    def test_ds_extra_taken_never_returns_the_engine(self):
        got = ports.next_free("ds", taken=[8862])
        self.assertNotIn(got, ports.ALL)
        self.assertEqual(got, 8863)

    def test_sibling_taken_is_used_as_given(self):
        self.assertEqual(ports.next_free("rm", taken={8777}), 8770)
        self.assertEqual(ports.next_free("ew", taken=iter([8940, 8941])), 8942)

    def test_rc_block_full_after_union_raises(self):
        with self.assertRaises(ValueError):
            ports.next_free("rc", taken=set(ports.RC_BLOCK))


class NextFreeTakenValidationTests(unittest.TestCase):
    """S144-T-2458: a junk allocation is refused, never silently ignored."""

    def test_str_member_is_refused(self):
        with self.assertRaises(TypeError):
            ports.next_free("rm", taken={"8770"})

    def test_bare_str_is_refused_not_iterated_as_characters(self):
        with self.assertRaises(TypeError):
            ports.next_free("rm", taken="8770")

    def test_bytes_is_refused(self):
        with self.assertRaises(TypeError):
            ports.next_free("rm", taken=b"8770")

    def test_empty_str_and_bytearray_are_refused_not_read_as_nothing_taken(self):
        for junk in ("", b"", bytearray(b"8770"), bytearray()):
            with self.subTest(junk=repr(junk)), self.assertRaises(TypeError):
                ports.next_free("rm", taken=junk)

    def test_float_and_bool_members_are_refused(self):
        for junk in ({8770.0}, {True}, {None}):
            with self.subTest(junk=repr(junk)), self.assertRaises(TypeError):
                ports.next_free("rm", taken=junk)

    def test_bare_int_is_refused_with_a_clear_type_error(self):
        with self.assertRaisesRegex(TypeError, "taken"):
            ports.next_free("rm", taken=8770)

    def test_junk_member_is_refused_for_rc_too(self):
        with self.assertRaises(TypeError):
            ports.next_free("rc", taken=["8892"])

    def test_int_subclass_with_index_is_accepted(self):
        class Port(int):
            pass

        self.assertEqual(ports.next_free("rm", taken={Port(8770)}), 8771)


class BlockForTypeTests(unittest.TestCase):
    """S144-T-2459: a non-int port is a TypeError, never a false clear."""

    def test_str_port_is_refused(self):
        with self.assertRaises(TypeError):
            ports.block_for("8870")

    def test_float_port_is_refused(self):
        for junk in (8870.0, 8870.5, float("nan")):
            with self.subTest(junk=repr(junk)), self.assertRaises(TypeError):
                ports.block_for(junk)

    def test_bool_and_none_are_refused(self):
        for junk in (True, False, None):
            with self.subTest(junk=repr(junk)), self.assertRaises(TypeError):
                ports.block_for(junk)

    def test_int_answers_are_unchanged(self):
        self.assertEqual(ports.block_for(8870), "ds")
        self.assertEqual(ports.block_for(8888), "rc")
        self.assertIsNone(ports.block_for(2999))
        self.assertIsNone(ports.block_for(-1))
        self.assertIsNone(ports.block_for(10**30))


class BlocksReadOnlyTests(unittest.TestCase):
    """S144-T-2460: one importer cannot rewrite every other importer's registry."""

    def test_blocks_refuses_item_assignment(self):
        with self.assertRaises(TypeError):
            ports.BLOCKS["rc"] = range(1, 2)
        self.assertEqual(ports.block_for(8888), "rc")

    def test_blocks_refuses_deletion_and_insertion(self):
        with self.assertRaises(TypeError):
            del ports.BLOCKS["rc"]
        with self.assertRaises(TypeError):
            ports.BLOCKS["new"] = range(1, 2)
        self.assertFalse(hasattr(ports.BLOCKS, "pop"))

    def test_blocks_still_reads_like_a_mapping(self):
        self.assertEqual(sorted(ports.BLOCKS), sorted(dict(ports.BLOCKS)))
        self.assertEqual(ports.BLOCKS["ds"], ports.DS_BLOCK)
        self.assertEqual(len(ports.BLOCKS), 8)


class StaleProseTests(unittest.TestCase):
    """S144-T-2461."""

    def test_ds_section_comment_no_longer_places_ds_in_the_rc_block(self):
        self.assertNotIn("currently inside the RC block", _PORTS_SRC)
        self.assertRegex(_PORTS_SRC, r"(?m)^# --- Daemon Slayer \(block 8860-8879\)")

    def test_no_other_two_projects(self):
        self.assertIsNone(re.search(r"the other two\b", _PORTS_SRC))


if __name__ == "__main__":
    unittest.main()
