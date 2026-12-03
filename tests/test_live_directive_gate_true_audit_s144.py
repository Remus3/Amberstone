"""True-audit (s144 cycle 455) of web/js/lib/live_directive_gate.js.

The module is the B4 (RM-189) client-side directive gate: defence in depth
behind the server blanking in dashboard/_state_builder.py. The base contract
is pinned by tests/test_b4_client_directive_gate.py; this file pins what the
audit found missing.

S144-T-1668 - Reconnect is a live game. Every other in-game predicate in the
  tree counts the LCU gameflow phase "Reconnect" (the game is still running,
  the client is reconnecting to it) as in-game: web/js/lib/overlay_phase.js
  _GAME, tft/tft_standalone.py IN_GAME_PHASES, core/hot_reload.py
  IN_GAME_PHASES, dashboard/_state_builder.py _IN_GAME_PHASES. The client gate
  accepted only "InProgress", so a TFT (no :2999 feed) match in Reconnect
  opened the gate and a cached state.latest directive could repaint mid-match.
  GameStart (the loading screen) stays NOT live - pinned by the base file.

S144-T-1669 - withoutLiveDirectives returns a faithful copy. It copied with
  Object.assign, which [[Set]]s keys; the coach payload arrives through
  JSON.parse, where a "__proto__" key is an ordinary OWN property, and
  Object.assign turned it into the copy's PROTOTYPE - the own key vanished and
  every field of that object became readable off the copy through inheritance.

S144-T-1670 - the exported mode / field lists are frozen. They are shared by
  every importer in the ES module graph (overlay_phase.js imports
  FEED_MODE_KEYS); a consumer that pushed to or spliced LIVE_SUPPRESSED_FIELDS
  or GAME_MODE_KEYS would silently re-shape the compliance gate for all of
  them.

Skips cleanly when node is unavailable (the module ships as static JS).
"""
from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
GATE_JS = REPO_ROOT / "web" / "js" / "lib" / "live_directive_gate.js"
NODE = shutil.which("node")


def _run_node(program: str) -> str:
    proc = subprocess.run([NODE, "-e", program], check=False, capture_output=True,
                          text=True, timeout=60)
    if proc.returncode != 0:
        raise AssertionError(
            f"node exited {proc.returncode}\nSTDOUT:{proc.stdout}"
            f"\nSTDERR:{proc.stderr}")
    return proc.stdout.strip()


def _require() -> str:
    return f"const g = require({json.dumps(GATE_JS.as_posix())});\n"


@unittest.skipIf(NODE is None, "node not available")
class ReconnectIsLiveTests(unittest.TestCase):
    """S144-T-1668."""

    def _live(self, state) -> bool:
        return json.loads(_run_node(
            _require()
            + f"console.log(JSON.stringify(g.isLiveGame({json.dumps(state)})));"))

    def _allowed(self, state) -> bool:
        return json.loads(_run_node(
            _require()
            + "console.log(JSON.stringify("
            + f"g.directivesAllowed({json.dumps(state)})));"))

    def test_tft_reconnect_is_live(self):
        state = {"mode_key": "tft", "liveclient": {},
                 "lcu": {"phase": "Reconnect"}}
        self.assertTrue(self._live(state))
        self.assertFalse(self._allowed(state))

    def test_unresolved_mode_reconnect_is_live(self):
        """The same no-feed arm: mode_key fell to "client", or the dashboard
        cache carries no mode_key at all."""
        for state in ({"mode_key": "client", "liveclient": {},
                       "lcu": {"phase": "Reconnect"}},
                      {"liveclient": {}, "lcu": {"phase": "Reconnect"}}):
            with self.subTest(state=state):
                self.assertTrue(self._live(state))

    def test_feed_mode_reconnect_keeps_the_liveclient_contract(self):
        """The :2999 modes still decide on liveclient: an empty one is not
        live whatever the LCU phase, a non-empty one is."""
        for mk in ("sr", "aram", "arena", "brawl"):
            with self.subTest(mode_key=mk):
                self.assertFalse(self._live({
                    "mode_key": mk, "liveclient": {},
                    "lcu": {"phase": "Reconnect"}}))
                self.assertTrue(self._live({
                    "mode_key": mk, "liveclient": {"a": 1},
                    "lcu": {"phase": "Reconnect"}}))

    def test_loading_and_post_game_phases_stay_not_live(self):
        """Control: the widened set is exactly the two in-match phases."""
        for phase in ("GameStart", "WaitingForStats", "PreEndOfGame",
                      "EndOfGame", "ChampSelect", "reconnect", "RECONNECT",
                      " Reconnect"):
            with self.subTest(phase=phase):
                self.assertFalse(self._live({
                    "mode_key": "tft", "liveclient": {},
                    "lcu": {"phase": phase}}))


@unittest.skipIf(NODE is None, "node not available")
class FaithfulCopyTests(unittest.TestCase):
    """S144-T-1669. The coach payload is built with JSON.parse, exactly as the
    dashboard receives it, so "__proto__" is an own data property."""

    def _probe(self, raw: str) -> dict:
        return json.loads(_run_node(
            _require()
            + f"const c = JSON.parse({json.dumps(raw)});\n"
            "const r = g.withoutLiveDirectives(c);\n"
            "console.log(JSON.stringify({\n"
            "  protoIsObject: Object.getPrototypeOf(r) === Object.prototype,\n"
            "  keys: Object.keys(r),\n"
            "  watch: r.watch === undefined ? null : r.watch,\n"
            "  action: r.action,\n"
            "  ownProto: Object.prototype.hasOwnProperty.call(r, '__proto__'),\n"
            "  srcKeys: Object.keys(c),\n"
            "}));"))

    def test_proto_key_stays_an_own_key_and_never_reprototypes(self):
        r = self._probe('{"__proto__": {"watch": "Go dive the backline"},'
                        ' "action": "Take drake now", "gold": 57}')
        self.assertTrue(r["protoIsObject"], "copy was re-prototyped")
        self.assertIsNone(r["watch"], "field leaked through inheritance")
        self.assertTrue(r["ownProto"], "own __proto__ key was dropped")
        self.assertEqual(sorted(r["keys"]), sorted(r["srcKeys"]))
        self.assertEqual(r["action"], "")

    def test_plain_payload_copy_is_unchanged(self):
        """Control: the ordinary shape is copied key for key."""
        r = self._probe('{"action": "Take drake now", "gold": 57,'
                        ' "objective": "Dragon 5:00"}')
        self.assertTrue(r["protoIsObject"])
        self.assertFalse(r["ownProto"])
        self.assertEqual(r["keys"], ["action", "gold", "objective"])
        self.assertEqual(r["action"], "")


@unittest.skipIf(NODE is None, "node not available")
class FrozenExportTests(unittest.TestCase):
    """S144-T-1670."""

    NAMES = ("GAME_MODE_KEYS", "FEED_MODE_KEYS", "LIVE_SUPPRESSED_FIELDS")

    def test_exported_lists_are_frozen_arrays(self):
        out = json.loads(_run_node(
            _require()
            + "console.log(JSON.stringify(Object.fromEntries("
            + json.dumps(list(self.NAMES))
            + ".map(n => [n, [Array.isArray(g[n]), Object.isFrozen(g[n])]]))));"))
        for name in self.NAMES:
            with self.subTest(name=name):
                self.assertEqual(out[name], [True, True])

    def test_a_consumer_push_cannot_widen_or_narrow_the_gate(self):
        """A push / splice by any importer throws and leaves the gate as it
        was: tft stays live through LCU, choices stays blanked."""
        out = json.loads(_run_node(
            _require()
            + "let threw = 0;\n"
            "try { g.FEED_MODE_KEYS.push('tft'); } catch (e) { threw++; }\n"
            "try { g.LIVE_SUPPRESSED_FIELDS.splice(0); } catch (e) { threw++; }\n"
            "const live = g.isLiveGame({mode_key: 'tft', liveclient: {},\n"
            "  lcu: {phase: 'InProgress'}});\n"
            "const r = g.withoutLiveDirectives({action: 'x', choices: [1]});\n"
            "console.log(JSON.stringify({threw, live, r}));"))
        self.assertEqual(out["threw"], 2)
        self.assertTrue(out["live"])
        self.assertEqual(out["r"], {"action": "", "choices": []})


if __name__ == "__main__":
    unittest.main()
