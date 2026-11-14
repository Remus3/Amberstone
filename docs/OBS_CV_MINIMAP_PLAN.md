# OBS + Deterministic-CV + Minimap-Identity Plan

Operator-directed 2026-07-05 (R81 cycle, expansion 3). A phased roadmap to (1) hook
OBS up properly, (2) drive DETERMINISTIC coaching calls + utilizations from CV (the
Haiku/Sonnet-to-ZERO north star), and (3) upgrade the minimap from presence to
champion identity. ASCII-only, name-scrubbed (competitor techniques referenced
generically). Nothing here ships blind headless - every coach-serving flip is
live-gated (a wrong deterministic read is worse than an LLM call; do-not-flip-blind).

## Status (re-read against the tree 2026-11-14, S144-P-946)

The page is a dated plan (2026-07-05, two rows corrected 2026-07-28), not a description of the tree. Since it was
written much of it was built behind default-OFF flags, so its "current state" and "real gaps" read backwards in places.
Read against the tree:

- **O1 is BUILT.** `core/obs_publisher.py` has `request_response` (awaits the `op=7` reply by request id) and
  `grab_source_screenshot` (`GetSourceScreenshot`); section 1's "does NOT read frames" and O1's "add `_request`" are
  history.
- **O2 is BUILT as a default-OFF lane.** `core/obs_frame_source.py` `get_obs_frame` serves a frame the publisher keeps
  warm; `vision_server/_frame.py` `_maybe_obs_frame` and `core/minimap_blob_detect.py` consume it when the `obs`
  block's `frame_source` is true (template: `config/coach_settings.example.json`, `false`). The GDI BitBlt grab stays
  the fallback. The row's ADR-011 correction still binds: the example config's `frame_source_name` default is the NAME
  "Game Capture", not a source type, and RC does not check the source's type, so the operator's source must be a
  Window or Display Capture one. Whether it is occlusion-proof under the live window mode is still unmeasured.
- **O3 is PARTLY built, and not in the shape the row names.** `core/obs_recorder.py` (RM-637, ADR-016, default OFF)
  owns `StartRecord` / `StopRecord` and never sends a `Set*` request, so `SetCurrentProgramScene` is NOT built.
  `SaveReplayBuffer` is only a descriptor (`core/highlight_reel.py`) and a no-op hook (`core/moment_marks.py`).
- **Minimap identity (section 4) is BUILT, default-safe.** `core/minimap_identity.py` `identify_dots` is called from
  `core/minimap_blob_detect.py` and tags dots additively, roster-scoped (at most 16 champions). `opencv-python` is no
  longer a "new dependency": it is pinned in `requirements.in` and imported lazily.
- **The generic icon matcher exists but is not wired.** `core/vision_template_match.py` (rows #8 and #10's substrate)
  is reached only by offline atlas and validator code, never by the live loop.
- **Row #7's "ONLY cast signal" is out of date.** `core/self_cast_log.py` (RM-606) infers the player's own casts from
  `:2999` resource deltas with no CV; the row's enemy / sweep reading is untouched.
- **Row #3 is wired shadow-first.** `coaches/aram_coach.py` lists `ally_1_hp` .. `ally_4_hp` in both
  `_ARAM_TIERED_FIELDS` and `_ARAM_SHADOW_FIELDS`. Rows #4 (no consumer), #8 and #9 (no region, no module), and the
  `summ1_cd` / `recall_bar` / `self_ult` regions are not built: `data/vision_regions.json` carries none of them.
- **Row #2 contradiction.** Row #2 is STRUCK, but the "Top 3 to ship first" and the phased roadmap still name
  "#2 numerics" as the cheapest slice, and section 6 still wires "the numerics". The strike wins: nothing here asks for numerics OCR.
- **Cites fixed this pass:** `dashboard/server.py` and `dashboard/_state_builder.py` line ranges, the ADR-011 line
  range and three `history_notes.md` line numbers (the file grew; one of them landed on a blank line) are now named by
  symbol or quoted text, and `screen_agent.py` is `tools/screen_agent.py`.

Pinned by `tests/test_obs_cv_minimap_plan_doc_claims_s144p946.py`.

---

## 1. Current state (verified, cited) - two assumptions corrected

- **OBS is ALREADY integrated (text-push only).** `core/obs_publisher.py` is a complete
  OBS-WebSocket v5 client: Hello/Identify/Identified handshake with SHA256 auth, backoff
  reconnect, recv-queue drain (keepalive-flap fix), AppLoop-or-thread run path. Wired at
  `dashboard/server.py` (the `get_publisher().start_background()` call in its startup block), config-gated by
  `config/coach_settings.json` -> `obs.enabled` (default false, port 4455). `websockets`
  is already in `requirements.txt` - NO new dependency for any OBS work. Its ONLY current
  capability is pushing a one-line RC-state string to a Text (GDI+) source (`_render_state`).
  As written 2026-07-05 it did NOT read frames, control scenes, or manage recording (SUPERSEDED: frame
  grab and recording are built, see Status). So OBS work = EXTEND this foundation, not build from scratch.
- **Deterministic-CV primitives are ALREADY built, mostly UNWIRED.** `core/vision_tesseract.py`
  already implements `_bar_fill_pct` (green/blue/red column fill %), `_ally_ults_strip` (4-slot
  ult-ready bools), `_ult_pct` (circular cooldown-sweep 0-100), `_ocr_cooldown` (spell/summ CD
  seconds), `ally_levels`. `data/vision_regions.json` already carries calibrated regions
  (`ally_1..4_hp/mana`, `ally_ults`, `ally_levels`, `score_blue/red`). (`death_timer` +
  `enemy_deaths` OCR were PRUNED 2026-07-05 - the same respawn data is live from the API's
  `allPlayers[].respawnTimer`.) The GAP: coaches' `TIERED_FIELDS` do not request the
  deterministic ones - ARAM (`coaches/aram_coach.py`) escalates HUD-adjacent fields to Sonnet.
  The tiered router (`core/vision_routing.py`) runs Tesseract first and escalates only on a
  miss, so wiring a field to a working OCR parser drops its Sonnet calls to zero automatically.
- **Template assets already on disk.** `data/icons/champions/*.png` = 173 champion icons at
  128x128 RGB; `data/icons/spells/*.png` = summoner-spell icons. Zero network for the
  minimap-identity + summoner-spell template sets.
- **Minimap = presence only.** `core/minimap_geometry.py` (calibrated CAL_SCALE 1.62 -> 312px
  square at design px), `core/minimap_blob_detect.py` (saturation-gated team-color blob
  centroids, pure-numpy by deliberate design, NO opencv), native ~416px grab
  (`RC_ZOI_NATIVE_GRAB` default ON), `core/zoi_influence.py` (dots -> bubbles/map-control).
  Wired in `dashboard/_state_builder.py` (the `minimap_dots` block; sr/aram gated, TTL-cached, fail-soft).
- **Runtime baseline:** DWM/GDI BitBlt + PIL ImageGrab capture (Vanguard-safe, no DXGI /
  injection). **STALE, corrected 2026-07-28: opencv IS installed** - `cv2` 5.0.0 and `scipy`
  both import in the Python314 runtime; what is genuinely ABSENT is `onnxruntime` and `torch`,
  so any neural detector is a 300MB+ new dependency on a box already running League +
  Vanguard + OBS. pytesseract + Tesseract.exe are both present and live.
- **Real gaps:** (a) OBS is text-push only (no frame source, no scene/replay control); (b)
  deterministic CV parsers exist but are not wired into coach field lists (Sonnet still fires);
  (c) minimap is presence-not-identity; (d) no objective/recall icon CV.

## 2. OBS hookup plan (extend the existing publisher; no new dep)

Keep the raw `websockets` client already in `obs_publisher.py` - do NOT add `obs-websocket-py`
(RC already speaks OBS-WS v5 correctly incl the auth handshake + the non-obvious drain fix).
The current `_set_text` is fire-and-forget; frame-grab needs a request/response helper that
awaits the `op=7` response. This socket talks to OBS on `127.0.0.1:4455`, never the game -
Vanguard-irrelevant throughout.

- **O1 - POC: request/response + `GetSourceScreenshot` (1 session).** Add `_request(ws, type,
  data)` awaiting the matching `requestId` in `op=7`. Call `GetSourceScreenshot` (imageFormat
  jpg, width 1280) on the League Game-Capture source -> base64 JPEG. Prove a frame round-trips.
- **O2 - frame-source swap into `:8889` (1-2 sessions).** **CORRECTED 2026-07-28 - this row
  named a BANNED mechanism and contradicted RC's own ADR.** OBS **Game** Capture is the source
  that injects `graphics-hook64.dll` into the game, which is exactly the technique Vanguard
  bars - and `docs/adr/ADR-011-one-pc-consolidation.md` (decision 4) already decided this
  ("OBS records locally on Legion via Display Capture (WGC), not Game Capture (hook injection
  trips Vanguard)"). The occlusion-proof property is real but it belongs to **Window / Display
  Capture (the WGC-backed sources)**, not Game Capture. The conclusion this row wanted stands;
  the named mechanism does not. Preferred path is now to take **Windows.Graphics.Capture
  directly** (e.g. `windows-capture`, MIT) and skip OBS for frames entirely - going through
  OBS buys nothing once the source has to be the WGC one anyway. **Blocking prerequisite,
  measured 2026-07-28:** `game.cfg` reads `WindowMode=2` at 2560x1440, and RC's own history
  records that value as three different things in `docs/history_notes.md` (Windowed, in
  the "Re-verify the Window-Mode dropdown **in-client**" entry; borderless, in the "Verified
  `WindowMode=2` (borderless)" entry; EXCLUSIVE fullscreen, in the "SIDE-NOTE (operator report
  this session)" entry). The EXCLUSIVE incident - an always-on-top overlay occluded in-game - is
  the strongest evidence it means exclusive fullscreen, under which Microsoft does not
  guarantee WGC; a later entry there ("OVERLAY FIX") says the separate "overlay stays on the
  dashboard" symptom was a view-router stall, not occlusion. Confirm the in-client Window Mode
  dropdown before building on this row. Original text follows: OBS Game Capture is
  OCCLUSION-PROOF (captures the game surface even when the RC overlay sits on top) - RC gets
  the per-window Windows.Graphics.Capture technique for free via OBS instead of vendoring a
  GPL capture tool.
  Add an alternate frame provider in `vision_server/_frame.py` / `_relay.py` that pulls
  `GetSourceScreenshot` when `obs.frame_source=true`, so `modes/shared_vision._capture_screen`
  (`:8889/latest-frame`) transparently gets OBS frames. Reuses the token-gated `:8889` cache,
  one config flag, no extra process. Today's GDI grab (`vision_server/_frame.py`, `tools/screen_agent.py`) is full-desktop BitBlt
  (grabs whatever is on screen incl the overlay); the OBS path is source-scoped + occlusion-proof.
  Keep the GDI grab as fallback.
- **O3 - scene/source + replay control (1 session, optional).** Wrap `SetCurrentProgramScene`,
  `StartRecord`/`StopRecord`, `SaveReplayBuffer`. Concrete uses: auto-save an OBS replay-buffer
  clip on a detected death/teamfight (feed from `core/decision_detector.py`); auto-switch scene
  on champ-select -> in-game (from `core/game_snapshot` transitions); post-game `StopRecord`
  returns the file path for the Post-Game-Review reframe. Fire-and-forget, fail-soft, config-gated.

## 3. Deterministic-CV-for-calls plan (Haiku/Sonnet-to-ZERO)

"Replaces Sonnet" = removing a field from a coach's `TIERED_FIELDS` Sonnet escalation because a
working OCR/CV parser already validates it. Region = `data/vision_regions.json` key (existing
unless NEW). Ranked by value x determinism x low-risk.

| # | Call / utilization | CV technique | Region | RC integration point | Replaces Sonnet |
|---|---|---|---|---|---|
| 1 | Self HP / mana | OCR + `_bar_fill_pct` (built) | hp, mana (exist) | base coach state + low-HP fight guard | Partial |
| 2 | ~~Timer / gold / level / CS / KDA~~ **STRUCK 2026-07-28** | OCR (built) | exist | **Do NOT extend.** `:2999` serves game time, gold, level, CS and KDA exactly and free at any poll rate - OCRing them from pixels is strictly worse on accuracy, latency and cost. Same mistake row 6 already fixed for death timers on 2026-07-05. CV's job is ONLY the `:2999` gap | No |
| 3 | Ally HP bars (party frames) | `_bar_fill_pct` green (built) | ally_1..4_hp (exist) | ZOI ally-strength + peel/dive cues (unconsumed today) | Yes |
| 4 | Summoner-spell up/down | `_ocr_cooldown` + text-signal gate (built) | NEW summ1_cd, summ2_cd | its former consumer `core/summoner_cooldowns.py` was deleted by the Riot-compliance removal (commit 538c61e4b), so this row has NO consumer; enemy summoner cooldowns are a banned surface (docs/OVERLAY_COMPLIANCE_PLAN.md B2) | Yes (no current source; :2999 has no CDs) |
| 5 | Ult ready (self + ally) | `_ult_pct` / `_ally_ults_strip` (built) | ally_ults (exists) + NEW self_ult | spike / all-in cue | Yes |
| 6 | Death timer / enemy deaths | API `respawnTimer` (OCR PRUNED 2026-07-05) | - | `allPlayers[].respawnTimer` + `isDead` -> `vision_state.json` (live; consumed by active_match.js + SR prompt) | N/A - API covers it |
| 7 | Ability cooldown-sweep = CAST / utilization proxy | `_ult_pct` sweep transition full->0 frame-to-frame | NEW q/w/e_cd | new stateful tracker; :2999 has no cast data so this is the ONLY cast signal | Net-new |
| 8 | Objective icon + timer (drake/baron/elder) | template-match icons OR OCR the on-screen timer | NEW region | complements `core/event_callouts.py` static schedule with live-spawned truth | Partial |
| 9 | Recall channel | `_bar_fill_pct` on the cast-bar OR template-match the glyph | NEW recall_bar | tempo cue ("enemy recalling") | Net-new |
| 10 | Item completion (shop/inventory) | template-match vs `data/icons/items` | NEW inventory region | build-order tracker (hardest; per-item templates) | Partial |

Wiring pattern (cheap, repeatable): for #1-6 the parser + region already exist - the change is
per-coach (add the field to `TIERED_FIELDS` + a validator, verify its bbox). The router
auto-serves OCR and escalates only misses. #7-10 need new small modules (a stateful sweep
tracker for casts; template-match for objective/recall/item). Per-champ templates are needed
only for minimap identity (section 4) and item-completion (#10); everything else is generic
bar-fill/OCR, resolution-scaled + champ-agnostic. Top 3 to ship first: #2 (numerics, pure
wiring - STRUCK, see Status), #3 (ally HP, built + unconsumed), #4 (summoner CDs, highest tactical value, no current
source).

## 4. Minimap identity plan (presence -> champion identity)

- **Technique:** OpenCV `cv2.matchTemplate` with `TM_CCOEFF_NORMED`. For each blob centroid from
  `minimap_blob_detect.detect_team_dots`, crop a window in the native ~416px grab and match
  against the champion templates, argmax above a confidence floor (~0.6). Restrict the candidate
  set to the ~10 champions actually in the game (from `:2999` team lists) -> ~10 templates per
  frame, fast + far fewer false matches.
- **Template set:** `data/icons/champions/*.png` (already on disk). Precompute once per game:
  downscale each in-game champ's icon to the calibrated minimap champ-icon px (~18-24px at the
  416px crop), apply the circular mask League uses, cache the scaled templates.
- **Calibration:** reuse `core/minimap_geometry.py` rect + the `_scaled_size_bounds` logic in
  `minimap_blob_detect.py` (design px <-> crop px).
- **Feeds:** attach `champion` + `team` to each dot -> `core/zoi_influence.compute_zoi` gets true
  per-champion identity -> enables the "predicted roam route from last_seen_zone" macro lift
  (track per-champ last_seen_zone + timestamp; gank/roam prediction when a laner disappears).
  New `/api/state` zoi fields; overlay renders champ portraits.
- **Caveats:** occlusion in fights (matcher picks the top icon; acceptable for macro), ping /
  summoner-icon overlays distort the portrait, recall/dead champs vanish (last-seen decay).
  Good for isolated icons + roam/gank macro; not frame-perfect tracking.
- **New dep:** `opencv-python` (~40MB wheel, pure userland, Vanguard-irrelevant - operates on
  captured pixels). The only genuinely new heavy dependency in the whole plan.

## 5. Dependency + Vanguard-safety + effort/risk

| Capability | New dep | Vanguard | Effort | Risk |
|---|---|---|---|---|
| O1 OBS req/resp + screenshot | none (websockets present) | N/A (talks to OBS) | 1 sess | Low |
| O2 OBS frame -> :8889 | none | **BANNED as written** - Game Capture injects a graphics hook (ADR-011 decision 4). Use WGC Window/Display Capture, or `windows-capture` (MIT) direct | 1-2 sess | Low-Med |
| O3 OBS scene/replay ctrl | none | N/A | 1 sess | Low |
| CV wiring #1-6 (built parsers) | none (pytesseract present) | Safe (captured pixels) | 1-2 sess | Low |
| CV new modules #7-10 | none (numpy/PIL) or opencv for template ones | Safe | 2-3 sess | Med (calibration) |
| Minimap identity | opencv-python | Safe (pixels only) | 2-3 sess | Med (occlusion accuracy) |

Phased roadmap: O1 (POC) -> CV#2 numerics wiring (cheapest win) -> CV#3/#4 (ally HP + summoner
CDs) -> O2 (occlusion-proof frames) -> minimap identity (opencv) -> CV#7-10 + O3.

## 6. The NOW-next cheap slice (start here; still live-gated)

The single genuinely safe, zero-new-dep, self-contained starting slice = **wire the already-built,
already-calibrated OCR fields (`ally_1..4_hp` via `_bar_fill_pct` + the numerics) into the
ARAM/Arena coach `TIERED_FIELDS` + validators.** Parsers + regions already exist and are tested;
it strictly reduces Sonnet escalations (direct Haiku-to-ZERO credit), fail-soft, no capture/dep
change. BUT it changes what the LIVE coach serves, so ship it SHADOW-FIRST (compute + shadow-log
the OCR value alongside the current Sonnet read, do NOT flip the served field) and require a
real-game eyeball of OCR-vs-Sonnet agreement before the flip - the same do-not-flip-blind /
HZ-shadow discipline used across RC's deterministic-coach lanes. That validation is live-gated
(add the flip row to `docs/LIVE_GAME_GATED_SYNC.md`).

Everything else (OBS frame-source, scene/replay control, the new cast/recall/objective/item CV
modules, minimap identity + opencv) is multi-session, new-dep, or needs live calibration ->
BACKLOG/FUTURE, operator-picked, nothing built blind.
