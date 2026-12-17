# UI capture recipes

Per-page operator recipes for Live UI captures (Legion monitor).
All routes assume the dashboard is open in Chrome on Legion at
`https://127.0.0.1:8888/` (the dashboard is loopback-only).

For mock-data captures (when operator is between games): append
`?ui_mock=1` to the URL, then add `&mode=<mode>` where the
page splits per-mode (the modes each page serves are listed under it). Hard-reload (Ctrl+Shift+R) to bypass the service
worker cache. Capture via Legion Windows-MCP `Screenshot` (the off-box MCP
`capture_monitor` path is retired post-1PC; pick the dashboard monitor by
resolution, max_width 1280, jpeg q75).

## Page #3 - Replay

Live: select a real match from `rewind_history.db` (populated as of
item 187 with 2904+ matches). The 10-row participant table renders
correctly per the item 185 flex-allocation re-tune
(`.replay-grid-wrap min-height: 360px` + `.replay-events-list max-height: 320px`).

Mock: `https://127.0.0.1:8888/?ui_mock=1#replay`
Fixture: `web/data/ui_mock/replay.json` (4 matches: Normal Draft 10p +
Arena overflow + ARAM empty + 2p ranked-solo).

Capture step: navigate, hard-reload, then capture monitor 1.

## Pages #11/12/13 - Active Match (SR/ARAM/Arena)

Live: requires the operator in an active game with LCU
phase=InProgress. The view auto-promotes via `_viewAutoDerive`
(`_viewAutoDerive` in `web/js/main.js`) once liveclient + LCU phase resolve. Capture
during the in-game window.

Mock per mode (item 188):
- SR:    `https://127.0.0.1:8888/?ui_mock=1&mode=sr#active-match`
- ARAM:  `https://127.0.0.1:8888/?ui_mock=1&mode=aram#active-match`
- Arena: `https://127.0.0.1:8888/?ui_mock=1&mode=arena#active-match`
- Arena, served shape: `https://127.0.0.1:8888/?ui_mock=1&mode=arena_live#active-match`
- Brawl: `https://127.0.0.1:8888/?ui_mock=1&mode=brawl#active-match`
- TFT, no live data: `https://127.0.0.1:8888/?ui_mock=1&mode=tft#active-match`
- TFT, live data:    `https://127.0.0.1:8888/?ui_mock=1&mode=tft_live#active-match`
- TFT, round feed:   `https://127.0.0.1:8888/?ui_mock=1&mode=tft_round#active-match`
  (add `&overlay=1` for the in-game TFT widgets, lobby included)
- ARAM Mayhem: `https://127.0.0.1:8888/?ui_mock=1&mode=mayhem#active-match`
- SR, complete build: `https://127.0.0.1:8888/?ui_mock=1&mode=complete#active-match`

The `?mode=` values are the keys of `AM_MOCK_FIXTURES` in
`web/js/panels/active_match.js` (the one map); the Mayhem and complete-build
modes were added for `tools/pseudo_screen_overlay.py`. The complete-build
fixture has an empty `coach.item_build` too: it reproduces the finished-build
empty state (DAEMON SLAYER / META BUILD headers with nothing under them).

Fixtures:
- `web/data/ui_mock/active_match_sr.json` (5v5 standard, coach
  payload + 10-player liveclient + summoner_cooldowns)
- `web/data/ui_mock/active_match_aram.json` (5v5 shared vision,
  ARAM coach payload, dot overlay suppressed via
  `_AM_SHARED_VISION` set)
- `web/data/ui_mock/active_match_arena.json` (6x2 = 12 players per
  item 180 Arena team distil, now `arena_teams` in
  `lcu/champ_select_shape.py`; NOT 6x3 - that was a stale c3a1e23
  premise corrected at item 183)
- `web/data/ui_mock/active_match_arena_live.json` (S144-U-668: the
  SERVED Arena shape - the recorded live Arena coach row verbatim, with
  no immediate / next, every B4 imperative null and the clock as
  game_time_s only, plus the liveclient_summary() output of an envelope
  that reproduces that row through the Arena parser; 18 rows, Vayne dead
  at 18:27. `?mode=arena` keeps the directive audit fixture). Pins:
  `tests/snapshot_panels/test_ui_mock_arena_live_twin_s144u668.py`
- `web/data/ui_mock/active_match_aram_mayhem.json` (ARAM Mayhem, queue
  2400 / gameMode KIWI, which RC maps to MODE_ARAM; `?mode=mayhem`)
- `web/data/ui_mock/active_match_complete.json` (SR shape, full 6-item
  inventory on the active player and an empty
  `coach.daemon_slayer_picks`; `?mode=complete`)
- `web/data/ui_mock/active_match_brawl.json` (RM-969: the SERVED
  brawl shape - the coaches/brawl_coach.py artifact keys plus the
  liveclient_summary() fields the state builder merges, game_time
  included - with a recorded URF match's 11:00 values; no
  capability_gap block, so the GAP chip stays hidden). Rendered pins:
  `tests/snapshot_panels/test_ui_mock_active_match_brawl.py`
- The capability-gap chip reads the fixture the page renders (one
  `?mode=` map, `AM_MOCK_FIXTURES` in `web/js/panels/active_match.js`);
  only `active_match_sr.json` carries a `capability_gap` block.
- `web/data/ui_mock/active_match_tft.json` (session 134: the TFT
  payload RC really served in a recorded live TFT game - every TFT
  field empty, liveclient `{}` because the standalone TFT client has
  nothing on :2999; renders the no-feed fallback's Unavailable state)
- `web/data/ui_mock/active_match_tft_live.json` (same game shape with
  the TFT coach file's stage / level / health / gold set to the HUD
  read at 4-2: STAGE 4-2, LEVEL 8, HP 100, GOLD 57). Rendered pins:
  `tests/snapshot_panels/test_tft_ui_mock_active_match.py`
- `web/data/ui_mock/active_match_tft_round.json` (RM-944: a verbatim
  recorded /api/state row of the standalone-client shape - stage 3-5,
  7-unit board, 8-player anonymous lobby, round file as of 17:27 - minus
  the match id; the only TFT fixture whose BOARD / LOBBY panes and
  overlay lobby carry data). Overlay pins:
  `tests/snapshot_panels/test_tft_overlay_active_match.py`

Capture step: navigate to URL, hard-reload, wait 2s for the mock
fetch + DS rerank + spike_curve + ward_heat + draft_elo modules to
hydrate, then capture monitor 1.

Render verification: dispatcher wired at `web/js/main.js`
`_amMockLoad` (around the `_csMockLoad` helper); the `applyState`
call-site short-circuits to mock when `body.dataset.uiMock === "1"`
+ `?mode=<X>` is present; the `applyView("active-match")` kick
fires the dispatcher on first navigation too.

## Pages #14/15/16 - Post Game Review (SR/ARAM/Arena)

Live: navigate to `#last-match` after completing a game. SR baseline
captured at item 182; ARAM + Arena captured via item 183 mock fixtures.

Mock per mode (`_lmMockUrl` in `web/js/panels/last_match.js`; with no
`mode` the page falls through to the live `/api/last-match` feed):
- SR:    `https://127.0.0.1:8888/?ui_mock=1&mode=sr#last-match`
- ARAM:  `https://127.0.0.1:8888/?ui_mock=1&mode=aram#last-match`
- Arena: `https://127.0.0.1:8888/?ui_mock=1&mode=arena#last-match`
- TFT:   `https://127.0.0.1:8888/?ui_mock=1&mode=tft#last-match`
- TFT, merged record: `https://127.0.0.1:8888/?ui_mock=1&mode=tft_merged#last-match`
- Brawl: `https://127.0.0.1:8888/?ui_mock=1&mode=brawl#last-match`
- ARAM Mayhem: `https://127.0.0.1:8888/?ui_mock=1&mode=mayhem#last-match`

Fixtures:
- `web/data/ui_mock/last_match_sr.json` (10p Ranked Solo mapId 11
  queue 420 CLASSIC)
- `web/data/ui_mock/last_match_aram.json` (10p ARAM mapId 12 queue 450,
  `data-aug="0"` empty augment grid)
- `web/data/ui_mock/last_match_arena.json` (12p Arena 6x2 mapId 30
  queue 1750 CHERRY, `data-aug="1"` 9-col augment grid)
- `web/data/ui_mock/last_match_tft.json` (kind "tft" card, RM-952)
- `web/data/ui_mock/last_match_tft_merged.json` (the same game merged with
  its match-history record: trait tiers, level, gold, rounds; S144-U-384,
  pinned by `tests/snapshot_panels/test_tft_last_match_merged_view.py`)
- `web/data/ui_mock/last_match_brawl.json` (10p URF mapId 11 queue 900,
  match mode "BRAWL"; pinned by
  `tests/snapshot_panels/test_brawl_last_match_view.py`)
- `web/data/ui_mock/last_match_mayhem.json` (10p ARAM Mayhem mapId 12
  queue 2400 KIWI, stored as mode "ARAM"; four augments on every roster
  row and no rune page, so the loadout card and the ARAM roster take
  their augment branch; S144-U-920, pinned by
  `tests/snapshot_panels/test_ui_mock_mayhem_last_match_s144u920.py`)

## Notes

- ADR-008 asset-hash auto-serves CSS/JS/JSON edits; never restart RC
  for asset-only changes.
- The `?ui_mock=1` flag also clears `rc-view-manual` localStorage
  sticky so the audit-capture hash route survives the PWA reload race
  (item 163 + 184 carries).
- For Active Match captures, the spike_curve + ward_heat + draft_elo
  panels still call live endpoints; mock fixture only overrides the
  coach payload + liveclient + summoner_cooldowns ctx.
