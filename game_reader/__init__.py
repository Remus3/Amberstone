# arch: GameReader facade - composes poller + normalizer mixins | section=vision | frozen=no
"""game_reader - Reads League of Legends game state from Riot's local APIs.

Live Client Data API (in-game): https://{RC_GAME_HOST}:2999/liveclientdata/
  - No auth required, runs automatically during any game.
  - Provides: champion stats, items, levels, CS, all players, events, game time.

LCU API (client/champ select): https://{RC_GAME_HOST}:{port}/
  - Auth from the League client lockfile first, then (Windows 10 only) the
    LeagueClientUx command line read through wmic.
  - Provides: champ select picks/bans, summoner data.

Phase 2.2 split (was 1474-line monolith):
  poller.py             - Live Client / LCU / vision-relay IO
  snapshot_normalizer.py - raw JSON -> coaching state dict + derived fields
  mode_router.py        - TFT detection + mode-keyed helpers

Public surface preserved:
  GameReader              - instantiated by app/__init__.py (frozen) and
                            core/sr_aram_worker.py (one per poll generation,
                            RM-237); tests build their own. Not thread-safe:
                            one instance per polling thread.
  GameReader.to_rift_snapshot / to_aram_snapshot
                          - static factories, used by tests and by
                            tools/run_phase2_perf.py (which never builds a
                            GameReader)
  RELAY_MAX_AGE_S         - referenced in coaches/_base_coach.py docstring

No third-party dependencies (urllib + ssl from the stdlib, plus RC's own
core.* modules). Importing the package resolves the vision-relay token at
import time through core.vision_token, which raises RuntimeError (not
ImportError) when no token is configured - a misconfigured deploy fails loud.
"""

import ssl

from .poller import (
    LCU_RELAY_MAX_AGE,
    LCU_RELAY_URL,
    LIVE_API,
    RELAY_MAX_AGE_S,
    RELAY_TOKEN,
    RELAY_URL,
    _PollerMixin,
)
from .snapshot_normalizer import (
    BARON_RESPAWN,
    DRAGON_RESPAWN,
    FIRST_ATAKHAN,
    FIRST_BARON,
    FIRST_DRAGON,
    FIRST_RIFT_HERALD,
    _NormalizerMixin,
    _normalize_name,
)


class GameReader(_PollerMixin, _NormalizerMixin):
    """Reads cached liveclient + frames; produces coaching snapshots.

    Method resolution order: poller methods (relay/HTTP/LCU/champ_select)
    sit before normalizer methods so `read_game` can invoke
    `self._process_game` via MRO into `_NormalizerMixin`. Cross-mixin
    calls (e.g. `_read_my_runes` -> `self._get`) resolve symmetrically.
    """

    def __init__(self):
        self._ssl = ssl.create_default_context()
        self._ssl.check_hostname = False
        self._ssl.verify_mode = ssl.CERT_NONE

        self.is_in_game = False
        self.raw = None

        # Enemy position tracking: {champ_name: {zone, time, x, z, dead}}
        self._enemy_last_seen: dict = {}
        # Enemy death time for respawn calculation: {champ_name: game_time_at_death}
        self._enemy_death_time: dict = {}

        # LCU connection
        self._lcu_port = None
        self._lcu_auth = None

        # S144-T-1767: every other attribute the mixins write is created
        # here too, so their docstrings ("state is initialized by
        # GameReader.__init__") hold and a plain read on a fresh reader can
        # never raise AttributeError. Each value is exactly the fallback the
        # mixins already read through getattr, so nothing changes behaviour;
        # tests/test_game_reader_init_true_audit_s144.py pins both facts.
        # Poller: sustained-failure warn counter; the relay's authoritative
        # "no game" (404) answer from the last _try_relay.
        self._read_error_count = 0
        self._relay_says_no_game = False
        # Normalizer, re-set by every _process_game tick: SR map geometry
        # (True keeps the zone labels until a tick says otherwise), the
        # tick's subresource deadline (None = unarmed, an inf budget), and
        # the per-game event counters.
        self._sr_geometry = True
        self._sub_deadline = None
        self._order_towers_down = 0
        self._chaos_towers_down = 0
        self._inhib_kill_count = 0
        self._first_blood = False


__all__ = [
    "BARON_RESPAWN",
    "DRAGON_RESPAWN",
    "FIRST_ATAKHAN",
    "FIRST_BARON",
    "FIRST_DRAGON",
    "FIRST_RIFT_HERALD",
    "LCU_RELAY_MAX_AGE",
    "LCU_RELAY_URL",
    "LIVE_API",
    "RELAY_MAX_AGE_S",
    "RELAY_TOKEN",
    "RELAY_URL",
    "GameReader",
    "_normalize_name",
]
