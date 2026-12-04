"""Phase 1 (item 1 rune-follows-build): the rune-page model + exact-match dedup.

coaches/rune_pages.py resolves a build's (keystone, primary, secondary[, minors])
to the 9-element perk_ids via lcu_rune_writer.build_perk_ids and mints a stable
pageId = the dedup key: two builds that resolve identically collapse to one page;
a keystone/tree difference mints a distinct page. enumerate_pages(champ, mode)
walks list_variants + build_paths + each variant's auto (recommended) page,
dedups, and maps each buildId -> its recommendedPageId. NON-frozen: it only
IMPORTS build_perk_ids (NOT frozen - corrected lane 8 cycle 39). See docs/specs/2026-07-11-overlay-item1-...IMPL.md.
"""
from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from coaches import rune_pages

# Valid keystone/tree names build_perk_ids accepts (lcu/lcu_rune_writer.py build_perk_ids).
_LT = ("Lethal Tempo", "Precision", "Domination")
_PTA = ("Press the Attack", "Precision", "Domination")
_ELEC = ("Electrocute", "Domination", "Precision")


class PageId(unittest.TestCase):
    def test_stable(self):
        ids = [1, 2, 3, 4, 5, 6, 7, 8, 9]
        self.assertEqual(rune_pages.page_id(ids), rune_pages.page_id(list(ids)))

    def test_distinct(self):
        a = rune_pages.page_id([1, 2, 3, 4, 5, 6, 7, 8, 9])
        b = rune_pages.page_id([1, 2, 3, 4, 5, 6, 7, 8, 10])
        self.assertNotEqual(a, b)


class ResolvePage(unittest.TestCase):
    def test_valid_returns_page(self):
        pg = rune_pages.resolve_page(*_LT)
        self.assertIsNotNone(pg)
        self.assertEqual(pg["keystone"], "Lethal Tempo")
        self.assertEqual(len(pg["perk_ids"]), 9)
        self.assertTrue(pg["pageId"])

    def test_same_inputs_dedup_to_same_page(self):
        self.assertEqual(rune_pages.resolve_page(*_LT)["pageId"],
                         rune_pages.resolve_page(*_LT)["pageId"])

    def test_distinct_keystone_distinct_page(self):
        self.assertNotEqual(rune_pages.resolve_page(*_LT)["pageId"],
                            rune_pages.resolve_page(*_PTA)["pageId"])

    def test_unknown_keystone_is_none(self):
        self.assertIsNone(
            rune_pages.resolve_page("Not A Keystone", "Precision", "Domination"))


class EnumeratePages(unittest.TestCase):
    def _variants(self):
        # Realistic list_variants rows (coaches/loadout_resolver.py list_variants shape).
        return [
            {"key": "crit", "keystone": "Lethal Tempo", "primary": "Precision",
             "secondary": "Domination", "auto_keystone": "Lethal Tempo",
             "auto_primary": "Precision", "auto_secondary": "Domination",
             "build_paths": []},
            {"key": "onhit", "keystone": "Press the Attack", "primary": "Precision",
             "secondary": "Domination", "auto_keystone": "Press the Attack",
             "auto_primary": "Precision", "auto_secondary": "Domination",
             "build_paths": [
                 {"key": "burst", "keystone": "Electrocute",
                  "primary": "Domination", "secondary": "Precision"}]},
        ]

    def test_dedups_pages_and_maps_builds(self):
        with mock.patch.object(rune_pages, "list_variants",
                               return_value=self._variants()), \
             mock.patch.object(rune_pages, "_user_builds_for", return_value=[]):
            out = rune_pages.enumerate_pages("Jinx", "SR")
        ids = {p["pageId"] for p in out["pages"]}
        self.assertEqual(len(ids), 3)  # Lethal Tempo / Press the Attack / Electrocute
        builds = {b["buildId"]: b["recommendedPageId"] for b in out["builds"]}
        self.assertIn("crit", builds)
        self.assertIn("onhit", builds)
        self.assertIn("onhit:burst", builds)
        for pid in builds.values():
            self.assertIn(pid, ids)

    def test_identical_variants_collapse_to_one_page(self):
        row = {"keystone": "Lethal Tempo", "primary": "Precision",
               "secondary": "Domination", "auto_keystone": "Lethal Tempo",
               "auto_primary": "Precision", "auto_secondary": "Domination",
               "build_paths": []}
        dup = [{**row, "key": "a"}, {**row, "key": "b"}]
        with mock.patch.object(rune_pages, "list_variants", return_value=dup), \
             mock.patch.object(rune_pages, "_user_builds_for", return_value=[]):
            out = rune_pages.enumerate_pages("Jinx", "SR")
        self.assertEqual(len(out["pages"]), 1)  # both variants -> one deduped page
        self.assertEqual(out["builds"][0]["recommendedPageId"],
                         out["builds"][1]["recommendedPageId"])


class UserBuildFold(unittest.TestCase):
    """Phase 4: operator user-curated builds (coaches/sr_user_builds) fold into
    the same rune-page model, keyed "userbuild_<id>" and exact-match deduped by
    resolved perk_ids. Mirrors routes_loadout._serve_loadout_list_post's
    userbuild_ namespacing. list_for is patched in every test so the model stays
    hermetic (the real store is gitignored data/daemon_slayer/user_builds.json)."""

    _CRIT = {"key": "crit", "keystone": "Lethal Tempo", "primary": "Precision",
             "secondary": "Domination", "auto_keystone": "Lethal Tempo",
             "auto_primary": "Precision", "auto_secondary": "Domination",
             "build_paths": []}

    def _ub(self, uid, keystone, primary, secondary,
            minor_primary=None, minor_secondary=None):
        # s144 true-audit cycle 103 (F6): a record carries a label and items,
        # because a build format_for_display rejects is not offered by
        # /api/loadout/list and is now left out of the model too.
        return {"id": uid, "label": "test build", "items": ["Infinity Edge"],
                "runes": {
            "keystone": keystone, "primary": primary, "secondary": secondary,
            "minor_primary": minor_primary or [],
            "minor_secondary": minor_secondary or []}}

    def test_user_build_appears_as_selectable_page(self):
        ubs = [self._ub("abc123", "Electrocute", "Domination", "Precision")]
        with mock.patch.object(rune_pages, "list_variants",
                               return_value=[self._CRIT]), \
             mock.patch.object(rune_pages, "_user_builds_for", return_value=ubs):
            out = rune_pages.enumerate_pages("Jinx", "SR")
        builds = {b["buildId"]: b["recommendedPageId"] for b in out["builds"]}
        self.assertIn("userbuild_abc123", builds)
        ids = {p["pageId"] for p in out["pages"]}
        self.assertIn(builds["userbuild_abc123"], ids)
        # Lethal Tempo variant page + distinct Electrocute user page.
        self.assertEqual(len(ids), 2)

    def test_user_build_dedups_against_identical_variant(self):
        # A user build resolving identically to a generic variant collapses onto
        # that variant's page (exact-match dedup by perk_ids), minting no new page.
        ubs = [self._ub("dup1", "Lethal Tempo", "Precision", "Domination")]
        with mock.patch.object(rune_pages, "list_variants",
                               return_value=[self._CRIT]), \
             mock.patch.object(rune_pages, "_user_builds_for", return_value=ubs):
            out = rune_pages.enumerate_pages("Jinx", "SR")
        ids = {p["pageId"] for p in out["pages"]}
        self.assertEqual(len(ids), 1)
        builds = {b["buildId"]: b["recommendedPageId"] for b in out["builds"]}
        self.assertEqual(builds["userbuild_dup1"], builds["crit"])

    def test_user_build_unknown_keystone_maps_to_none(self):
        ubs = [self._ub("bad1", "Not A Keystone", "Precision", "Domination")]
        with mock.patch.object(rune_pages, "list_variants", return_value=[]), \
             mock.patch.object(rune_pages, "_user_builds_for", return_value=ubs):
            out = rune_pages.enumerate_pages("Jinx", "SR")
        builds = {b["buildId"]: b["recommendedPageId"] for b in out["builds"]}
        self.assertIsNone(builds["userbuild_bad1"])

    def test_user_build_subrune_delta_mints_distinct_page(self):
        # Two user builds identical except for minor primary runes resolve to
        # different perk_ids -> two distinct pages (1-subrune delta = new page).
        # s144 true-audit cycle 103 (F2): real rune names, one per Precision
        # row. The old fake ids (101-106 via a patched _perk_by_name) form no
        # legal page, and an illegal page no longer enters the model.
        ubs = [
            self._ub("u1", "Lethal Tempo", "Precision", "Domination",
                     minor_primary=["Absorb Life", "Legend: Haste", "Cut Down"]),
            self._ub("u2", "Lethal Tempo", "Precision", "Domination",
                     minor_primary=["Presence of Mind", "Legend: Bloodline",
                                    "Last Stand"]),
        ]
        with mock.patch.object(rune_pages, "list_variants", return_value=[]), \
             mock.patch.object(rune_pages, "_user_builds_for", return_value=ubs):
            out = rune_pages.enumerate_pages("Jinx", "SR")
        builds = {b["buildId"]: b["recommendedPageId"] for b in out["builds"]}
        self.assertNotEqual(builds["userbuild_u1"], builds["userbuild_u2"])
        self.assertEqual(len({p["pageId"] for p in out["pages"]}), 2)

    def test_user_build_fold_failure_isolated(self):
        # Operator-additive invariant: a broken user-build store never blocks the
        # generic build model - the base variants still enumerate.
        def _boom(champ):
            raise RuntimeError("store broken")
        with mock.patch.object(rune_pages, "list_variants",
                               return_value=[self._CRIT]), \
             mock.patch.object(rune_pages, "_user_builds_for", side_effect=_boom):
            out = rune_pages.enumerate_pages("Jinx", "SR")
        buildids = {b["buildId"] for b in out["builds"]}
        self.assertIn("crit", buildids)
        self.assertFalse(any(b.startswith("userbuild_") for b in buildids))


class PushPageId(unittest.TestCase):
    """Phase 6 (item 1 rune-follows-build): each builds[] entry ALSO carries
    pushPageId = the page resolve(buildId) ACTUALLY produces (the OWN / path /
    user runes), which for a bare variant can DIFFER from recommendedPageId (the
    AUTO keystone the frozen writer applies). The manual push seam reverse-maps
    the selected pageId to the build whose pushPageId matches, so pushPageId must
    be the resolver's own page - NOT the auto page. recommendedPageId is
    unchanged (the star still follows it)."""

    def _by_id(self, out):
        return {b["buildId"]: b for b in out["builds"]}

    def test_bare_variant_pushpage_is_own_not_auto(self):
        # auto (Lethal Tempo) DIFFERS from own (Press the Attack): the star
        # follows the AUTO page (recommendedPageId) but the manual push must
        # target the OWN page (pushPageId) - the resolver never reads auto_*.
        variants = [
            {"key": "cait", "keystone": "Press the Attack", "primary": "Precision",
             "secondary": "Domination", "auto_keystone": "Lethal Tempo",
             "auto_primary": "Precision", "auto_secondary": "Domination",
             "build_paths": []},
        ]
        with mock.patch.object(rune_pages, "list_variants", return_value=variants), \
             mock.patch.object(rune_pages, "_user_builds_for", return_value=[]):
            out = rune_pages.enumerate_pages("Caitlyn", "SR")
        b = self._by_id(out)["cait"]
        auto = rune_pages.resolve_page(*_LT)["pageId"]
        own = rune_pages.resolve_page(*_PTA)["pageId"]
        self.assertEqual(b["recommendedPageId"], auto)
        self.assertEqual(b["pushPageId"], own)
        self.assertNotEqual(b["recommendedPageId"], b["pushPageId"])

    def test_bare_variant_pushpage_equals_recommended_when_auto_equals_own(self):
        variants = [
            {"key": "crit", "keystone": "Lethal Tempo", "primary": "Precision",
             "secondary": "Domination", "auto_keystone": "Lethal Tempo",
             "auto_primary": "Precision", "auto_secondary": "Domination",
             "build_paths": []},
        ]
        with mock.patch.object(rune_pages, "list_variants", return_value=variants), \
             mock.patch.object(rune_pages, "_user_builds_for", return_value=[]):
            out = rune_pages.enumerate_pages("Jinx", "SR")
        b = self._by_id(out)["crit"]
        self.assertIsNotNone(b["pushPageId"])  # cycle 103: None == None
        self.assertEqual(b["pushPageId"], b["recommendedPageId"])

    def test_build_path_pushpage_equals_recommended(self):
        variants = [
            {"key": "onhit", "keystone": "Press the Attack", "primary": "Precision",
             "secondary": "Domination", "auto_keystone": "Press the Attack",
             "auto_primary": "Precision", "auto_secondary": "Domination",
             "build_paths": [
                 {"key": "burst", "keystone": "Electrocute",
                  "primary": "Domination", "secondary": "Precision"}]},
        ]
        with mock.patch.object(rune_pages, "list_variants", return_value=variants), \
             mock.patch.object(rune_pages, "_user_builds_for", return_value=[]):
            out = rune_pages.enumerate_pages("Jinx", "SR")
        b = self._by_id(out)["onhit:burst"]
        self.assertEqual(b["pushPageId"], b["recommendedPageId"])
        self.assertEqual(b["pushPageId"], rune_pages.resolve_page(*_ELEC)["pageId"])

    def test_userbuild_pushpage_equals_recommended(self):
        ubs = [{"id": "abc123", "label": "test build", "items": ["Infinity Edge"],
                "runes": {
            "keystone": "Electrocute", "primary": "Domination",
            "secondary": "Precision", "minor_primary": [], "minor_secondary": []}}]
        with mock.patch.object(rune_pages, "list_variants", return_value=[]), \
             mock.patch.object(rune_pages, "_user_builds_for", return_value=ubs):
            out = rune_pages.enumerate_pages("Jinx", "SR")
        b = self._by_id(out)["userbuild_abc123"]
        self.assertIsNotNone(b["pushPageId"])  # cycle 103: None == None
        self.assertEqual(b["pushPageId"], b["recommendedPageId"])

    def test_userbuild_subrune_delta_pushpage_equals_own_recommended(self):
        # With a minor-rune delta the user page still resolves to its OWN
        # recommendedPageId (the resolver honors minor_primary/secondary).
        # Cycle 103: real rune names and a full record (see _ub above).
        ubs = [{"id": "u1", "label": "test build", "items": ["Infinity Edge"],
                "runes": {
            "keystone": "Lethal Tempo", "primary": "Precision",
            "secondary": "Domination",
            "minor_primary": ["Absorb Life", "Legend: Haste", "Cut Down"],
            "minor_secondary": []}}]
        with mock.patch.object(rune_pages, "list_variants", return_value=[]), \
             mock.patch.object(rune_pages, "_user_builds_for", return_value=ubs):
            out = rune_pages.enumerate_pages("Jinx", "SR")
        b = self._by_id(out)["userbuild_u1"]
        # Cycle 103: validation can now drop a page, and None == None.
        self.assertIsNotNone(b["pushPageId"])
        self.assertEqual(b["pushPageId"], b["recommendedPageId"])

    def test_pushpage_when_set_is_always_a_known_page(self):
        variants = [
            {"key": "cait", "keystone": "Press the Attack", "primary": "Precision",
             "secondary": "Domination", "auto_keystone": "Lethal Tempo",
             "auto_primary": "Precision", "auto_secondary": "Domination",
             "build_paths": [
                 {"key": "burst", "keystone": "Electrocute",
                  "primary": "Domination", "secondary": "Precision"}]},
        ]
        with mock.patch.object(rune_pages, "list_variants", return_value=variants), \
             mock.patch.object(rune_pages, "_user_builds_for", return_value=[]):
            out = rune_pages.enumerate_pages("Caitlyn", "SR")
        ids = {p["pageId"] for p in out["pages"]}
        for b in out["builds"]:
            if b.get("pushPageId"):
                self.assertIn(b["pushPageId"], ids)


class Ascii(unittest.TestCase):
    def test_ascii(self):
        for p in (Path(rune_pages.__file__), Path(__file__)):
            raw = p.read_bytes()
            self.assertFalse([b for b in raw if b > 0x7F], f"non-ASCII in {p.name}")


if __name__ == "__main__":
    unittest.main()
