"""S144-R-32 (d1) - /api/dictionary/champion-tags parses its source file once
per change of that file, not once per request.

dashboard/routes_dictionary.py ``_serve_champion_tags`` used to re-read and
re-parse ``data/meta/ddragon_champions.json`` and rebuild the whole tag map on
every request, and its ``Cache-Control`` is ``max-age=300`` (not the 86400 the
2026-06-12 P2 finding relied on), so the browser revalidates every five
minutes and every revalidation paid the full parse. The derived body is now
memoised on the file's identity ``(path, st_mtime_ns, st_size)``:

- two requests against an unchanged file call ``_read_json`` once and send
  byte-identical bodies;
- a rewrite (new size), a touch (new mtime, same size), a same-mtime rewrite
  of a different size, or a different path re-parses;
- a failed read is never memoised, and a file that goes missing or breaks
  after a good memo answers 404 / 500, never the stale body.
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dashboard import routes_dictionary as rd


class _Handler:
    def __init__(self) -> None:
        self.status = 0
        self.body = b""
        self.cache_control: str | None = None

    def _send(self, status, body, content_type, cache_control=None):
        self.status = status
        self.body = body
        self.cache_control = cache_control


def _champ(name: str, cid: str, attack: int = 7, magic: int = 2) -> dict:
    return {
        "id": cid,
        "name": name,
        "tags": ["Fighter"],
        "info": {"attack": attack, "magic": magic, "defense": 5},
    }


def _doc(*rows: dict) -> bytes:
    return json.dumps({"data": {r["id"]: r for r in rows}}).encode("utf-8")


class ChampionTagsMemoTests(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        self.path = self.root / "ddragon_champions.json"
        self.path.write_bytes(_doc(_champ("Alpha", "Alpha")))
        memo = mock.patch.object(rd, "_CHAMPION_TAGS_MEMO", None, create=True)
        memo.start()
        self.addCleanup(memo.stop)
        self.addCleanup(self._td.cleanup)

    def _serve(self, path: Path | None = None):
        """Serve once, counting _read_json calls (the real reader still runs)."""
        h = _Handler()
        with mock.patch.object(rd, "_CHAMPS_PATH", path or self.path), \
                mock.patch.object(rd, "_read_json", wraps=rd._read_json) as reader:
            rd._serve_champion_tags(h)
        return h, reader.call_count

    def test_unchanged_file_parses_once(self):
        h1, n1 = self._serve()
        h2, n2 = self._serve()
        self.assertEqual((h1.status, h2.status), (200, 200))
        self.assertEqual(n1, 1)
        self.assertEqual(n2, 0, "an unchanged file must not be re-read")
        self.assertEqual(h1.body, h2.body)
        self.assertEqual(h2.cache_control, rd._CHAMPION_TAGS_CACHE_CONTROL)
        self.assertIn("Alpha", json.loads(h2.body))

    def test_rewritten_file_reparses(self):
        self._serve()
        self.path.write_bytes(_doc(_champ("Alpha", "Alpha"), _champ("Bravo", "Bravo")))
        h, n = self._serve()
        self.assertEqual(n, 1)
        self.assertIn("Bravo", json.loads(h.body))

    def test_touched_file_same_size_reparses(self):
        self._serve()
        st = self.path.stat()
        # Same size, different content (magic 2 -> 9 flips AD -> AP), and a
        # strictly later mtime.
        self.path.write_bytes(_doc(_champ("Alpha", "Alpha", magic=9)))
        self.assertEqual(self.path.stat().st_size, st.st_size)
        os.utime(self.path, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
        h, n = self._serve()
        self.assertEqual(n, 1)
        self.assertEqual(json.loads(h.body)["Alpha"]["tags"][0], "AP")

    def test_same_mtime_different_size_reparses(self):
        self._serve()
        st = self.path.stat()
        self.path.write_bytes(_doc(_champ("Alpha", "Alpha"), _champ("Bravo", "Bravo")))
        os.utime(self.path, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertEqual(self.path.stat().st_mtime_ns, st.st_mtime_ns)
        h, n = self._serve()
        self.assertEqual(n, 1)
        self.assertIn("Bravo", json.loads(h.body))

    def test_other_path_with_same_identity_reparses(self):
        self._serve()
        other = self.root / "other" / "ddragon_champions.json"
        other.parent.mkdir()
        other.write_bytes(_doc(_champ("Gamma", "Gamma")))
        self.assertEqual(other.stat().st_size, self.path.stat().st_size)
        st = self.path.stat()
        os.utime(other, ns=(st.st_atime_ns, st.st_mtime_ns))
        h, n = self._serve(other)
        self.assertEqual(n, 1)
        self.assertIn("Gamma", json.loads(h.body))
        self.assertNotIn("Alpha", json.loads(h.body))

    def test_failed_read_is_not_memoised(self):
        self.path.write_bytes(b"{not json")
        h1, _ = self._serve()
        self.assertEqual(h1.status, 500)
        self.assertIsNone(h1.cache_control)
        self.path.write_bytes(_doc(_champ("Alpha", "Alpha")))
        h2, n2 = self._serve()
        self.assertEqual((h2.status, n2), (200, 1))

    def test_broken_or_missing_file_after_memo_is_not_served_stale(self):
        self._serve()
        self.path.write_bytes(b"{not json at all, longer than before}")
        h, n = self._serve()
        self.assertEqual((h.status, n), (500, 1))
        self.path.unlink()
        h, n = self._serve()
        self.assertEqual((h.status, n), (404, 0))


if __name__ == "__main__":
    unittest.main()
