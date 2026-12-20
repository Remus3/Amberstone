# Amberstone - public ow-electron app program

Status: ACTIVE program, s182 (2026-12-06). This doc captures the whole program
durably so it survives a /clear - the session scratchpad is ephemeral, this file
is tracked. It is the canonical spec for the public Amberstone app; ADR-020
records the injection ruling and ADR-019 the desktop harness.

Scope note: nothing in this doc is a secret. The Riot domain-verification tokens
are public by design and may appear here. The Cloudflare API token value does NOT
appear here (it lives only at a path outside the repo; see External state).

## 1. The pivot decision

The original idea was a PRIVATE / bridge app: a thin local companion that fed
RC's own dashboard. That was BLOCKED by Overwolf - a private, telemetry-style
bridge is not something Overwolf will approve or distribute.

The program was reframed to a PUBLIC, front-facing ow-electron desktop app:

- A real, full desktop window that a user installs from the Overwolf App Store.
- Monetized ONLY by Overwolf Ads shown in the DESKTOP WINDOW ONLY (no in-game
  ad surface, no third-party ad network, no other monetization).
- Backed by Riot PRODUCTION API keys (not a personal/dev key) for the public app.

This is the only shape Overwolf will approve, and it is the shape Riot's
production-app review expects.

## 2. Compliance envelope (MUST / MUST-NOT)

MUST:

- Be a full desktop-window app (not a bare bridge, not an invisible helper).
- Show Overwolf Ads in the desktop window only; no other monetization and no
  third-party ad/monetization network.
- Host an EULA, a privacy policy, and an IAB-compliant CMP (consent management
  for ads) - all reachable from the app and the site (amberstone.lol/terms,
  /privacy).
- Carry the Riot mandatory disclaimer verbatim (see section 5).
- Show the user ONLY their OWN data in post-game review.
- Register every Riot-data product in the Riot Developer Portal and have it,
  and every later change, audited there; one production key per product, never
  a personal key in a distributed build (Riot general policy; the personal-key
  half is UNVERIFIED).
- Carry no Riot logo (Overwolf Riot compliance page).
- On any League ranked solo/duo champ-select surface, show non-party players
  only as "Ally #" (Overwolf Riot compliance page).
- Hold Riot AND Overwolf approval before the app is hosted publicly (Overwolf
  Riot page, stated under Valorant; LoL/TFT applicability UNVERIFIED).
- Sign distributed builds with the publisher's own code-signing certificate
  from a trusted CA (ow-electron FAQ; that signing gates package loading is
  UNVERIFIED).

MUST-NOT:

- No bridge/telemetry/private-companion behavior.
- No augment data and no win-rates ANYWHERE in the product (not in-game, not
  post-game, not on the site). This is a hard line.
- No live-board advice during a TFT game (per B4 / RM-892): the in-game surface
  is a static, pre-picked Comp Book, never real-time "do this now" coaching off
  the live board.
- No live in-game League coaching of any kind (2a RULING C, RM-2160). The
  public app's League half is pre-game static data plus the user's own
  post-game review; RC's directive League coach (SR / ARAM / Arena / Brawl)
  is the personal tool and is NOT part of the public app.
- No third-party monetization layered on top of Overwolf Ads.
- No self-authored injector or custom DLL into any Riot game process (ADR-020).
- No power-spike alerts and no notification that dictates action from game
  state (Overwolf Riot page, LoL).
- No enemy ability or summoner-spell cooldown tracking, and no ultimate timer
  for any player, ally included (Overwolf Riot page, LoL; RC removed its ledger
  2026-08-11, `docs/OVERLAY_COMPLIANCE_PLAN.md` B1/B2).
- No TFT Legend win rates, augment win rates or augment average placements
  (Overwolf Riot page, TFT; already inside the stricter no-augment / no-win-rate
  line above).
- No tracking of TFT opponents' champions or plays during gameplay, loading
  screen included (Riot TFT docs) - this covers GEP opponent-roster fields.
- No in-game recommendation that adjusts in real time to the player's actions
  (Riot TFT docs: "Issues arise when the recommendations adjust in real time
  based on the player's actions in game").
- No information that is not present in the game client and gives a
  competitive edge, no game-session-specific information previously unknown to
  the player, and no de-anonymizing of hidden players (Riot LoL docs).
- No app that dictates player decisions (Riot LoL unapproved use case); a
  product may highlight important decisions but may not remove them.

### 2a. Compliance gap audit (s184 C3, measured 2026-12-08)

Read from the tree at HEAD `84cee4429d`; every line is a filing, no code was
changed. Rows (provisional ids, ROADMAP): RM-2160 League live coaching in the
public spec, RM-2161 rc-gep roster, RM-2162 "Your lobbies" lines, RM-2163 /
RM-2164 RC dashboard if distributed, RM-2165 disclaimer outside the public app;
the packaging and game-id gaps ride RM-2159 and RM-2166.

- GAP (CLOSED by RM-2160, s184 C10: sections 2 and 3 and the RM-2152 row now
  say no live League coaching) spec vs policy: section 3 had kept vision for
  "League Summoner's Rift / ARAM / Arena live coaching" in the public end
  state. Live coaching that tells
  the player what to do conflicts with the LoL "Apps that dictate player
  decisions" line and the Overwolf "notifications that dictate action" line.
  The public app's League surface must be pre-game / post-game only, or
  descriptive and non-directive, before any LoL submission.
- GAP (CLOSED by RM-2161, commit 5a576e7a8a: roster dropped, scrub is an
  INFO_MAP allowlist) rc-gep roster: `rc-gep/src/features.js:38` subscribed the GEP "roster"
  feature and `:89-91` maps `roster.player_status` (each opponent's name,
  health, level, rank). Forwarding opponent rank during a game conflicts with
  the TFT "may not track your opponent's champions/plays" line and the LoL
  "not present in the game client" line. Drop the feature or scrub it to the
  fields the client itself shows (scrub choke point `rc-gep/src/scrub.js`).
- GAP (B1 CLOSED by RM-2162, commit 35cb592c23: the public build drops the
  lobby origin; B2 restore stays operator-gated Q3) rc-gep "Your lobbies" Comp
  Book lines: `rc-gep/renderer/model.js:33`
  and `tft/engine/compbook.py:64` (origin "lobby", label CLUSTER) build
  Comp Book lines from lobby opponents' boards. That sits against the own-data
  MUST above and the site claim `site/faq.html:73` ("never looks up other
  players"). A static pre-game book is a Riot-allowed use, so this is a ruling,
  not a code defect: either drop the origin from the public build or reword the
  MUST and the FAQ (ties to hand-off Q3).
- GAP rc-gep packaging: `rc-gep/package.json:4` says "never packaged or
  distributed" (hand-off Q6); `rc-gep/package.json:22` pins
  `@overwolf/ow-electron` ^44.11.3 while the dev-mode guide names 39.8.10 plus
  ow-electron-builder 26.9.0 (which one current dev mode needs is UNVERIFIED);
  `overwolf.packages` lists "gep" only (`package.json:8-12`).
- GAP rc-gep game ids: `rc-gep/src/features.js:20` hard-codes TFT ids 21570 /
  28164 / 28162, none confirmed from a fetched Overwolf page (only LoL 5426 is).
- PASS disclaimer: verbatim in every site page footer (`site/index.html:207`,
  and the same `p.disclaimer` line in 404, download, faq, features, privacy,
  support, terms) and in the app window (`rc-gep/renderer/app.js:46`, rendered
  at `:311` About and `:365` on the rail of every page).
- PASS site claims: `site/features.html:157-162` and `site/index.html:157-159`
  list the TFT and LoL bans; no win-rate, scouting or timer feature is
  advertised. Privacy and terms: DONE 2026-12-08, the DRAFT banners were
  removed (`site/privacy.html:36`, `site/terms.html:36`, operator-approved).
- RC DASHBOARD (personal tool, NOT the public app; it binds only if RC itself
  is ever distributed under RM-189 / `docs/PACKAGING_PLAN.md`):
  `tft/tft_scouting.py:1-9` builds an in-game opponent digest (rank, average
  placement, top-4 rate, threat line) served by `dashboard/routes_tft.py:652`
  (no web consumer found) - conflicts with the TFT opponent-tracking line;
  `web/js/panels/right_now.js:230` and `web/js/panels/spike_markers.js:1`
  render power-spike status (OVERLAY_COMPLIANCE_PLAN B3/B4 says out-of-game
  only; not re-measured here); `web/js/main.js:1373` renders an own-ult
  cooldown pill from `r_cooldown_s` (no producer found, dead consumer) against
  the ultimate-timer ban; neither `web/` nor `rc-shell/src/` renders the Riot
  disclaimer (only `README.md` carries it) (CLOSED by RM-2165, s185).
- PASS champ select: `lcu/champ_select_shape.py:260` `_obfuscated_name` gives
  every non-local slot a positional "Ally <n>" name and
  `web/js/panels/team_context.js:17-36` gates ranked queues 420 / 440.
- UNEVIDENCED (RM-2164, s184 C14): the builder reported the 5-phase UI-audit
  ritual verdicts (STRUCTURE / TYPOGRAPHY / HIT-TARGETS / ASCII / HIERARCHY, all
  pass) for the distribution-gated page, but no separate artifact or independent
  run records them; treat them as reported, not evidenced.

#### Rulings 2026-12-08 (adjudicator)

FLEET-COMMON item 1 adjudication of the s184 C3 NEEDS-RULING items, after an
independent verifier confirmed every cite above. Weighting: both Riot
production apps (918925, 918930) are Pending Review and Riot audits every
later change, so a rejection costs far more than a dropped feature; where a
feature is cheap to drop and arguable under policy, the public build drops it.
Policy quotes are the section 4a lines; Overwolf lines are 4a's paraphrase of
a partly rendered page, not verbatim. Ground truth re-read at HEAD `b2bbb214a3`.

- RULING A (rc-gep roster; RM-2161). DECISION: drop the GEP "roster" feature
  from `rc-gep/src/features.js:38` and its INFO_MAP entry `:91` outright; do
  not scrub it down. Make scrub an allowlist: an info update leaves the
  companion only if its feature.key is an INFO_MAP key, so an opponent field
  folded into another feature cannot leak; FEATURES keeps only features that
  feed an INFO_MAP key or a named consumed event. ALTERNATIVES: (1) scrub
  player_status down to name / health / level, which the client itself shows -
  rejected; (2) keep and forward everything - rejected. WHY: nothing consumes
  it (the only hits are `features.js:90-91` and the pin
  `rc-gep/test/features.test.mjs:28`; `tft/local_player.py` player_status is an
  unrelated Live Client helper), so dropping it costs nothing. Live opponent
  health / level is the raw feed of a tracker, and TFT says "Apps and overlays
  during the game may not include any real-time data that would improve a
  player's performance immediately" and "may not track your opponent's
  champions/plays". A required-features list that names the opponent roster
  is the first thing a reviewer reads. Client visibility is not a defence for
  a feed with no use. Reverses if: a shipped public feature needs an opponent
  field AND Riot approves that feature in writing (then subscribe only that
  key, through the allowlist).
- RULING B (the "Your lobbies" Comp Book origin; RM-2162). TRACE: the origin
  is NOT live. `dashboard/routes_tft.py:1079` builds it with
  `_lobby_pseudo_records` (`:1039`) over `_set_rm616_records`, the LCU
  end-of-game records of the user's OWN FINISHED games. Each NON-local
  player's final board and placement goes in with no identity (`:1050` skips
  the local player and any row without a placement or board). They are
  clustered under the MIN_GAMES = 3 floor (`tft/engine/comps.py:87`;
  `tft/engine/compbook.py:18-19`), and there is no lookup of anyone. So it is
  post-game, anonymous, aggregate data, not opponent tracking, and it is
  inside the TFT allowed set (post-game analysis, static pre-game
  recommendations). The tension is with this app's OWN text: the window
  preview ships 2 "lobby" comps in `rc-gep/renderer/data/mock_data.js`, and
  `site/faq.html:73` says it "does not show opponent boards". DECISION, split:
  (B1, adjudicated) the FIRST submission ships without the lobby origin. Its
  rows are dropped by the public-build shaper
  `tools/build_amberstone_app_mock.py`, and the "Your lobbies" filter and
  label leave `rc-gep/renderer/model.js:33,40`. The RC personal dashboard is
  unchanged. (B2, OPERATOR-GATED, hand-off Q3) whether to restore it later is
  product taste: a trust-and-copy call about showing other players' boards
  (anonymous, aggregate) in an app whose pitch is "your own data". No policy
  line decides it, so it cannot be adjudicated. RECOMMENDATION for Q3: restore
  only after Riot approval, as a change declared in the portal, with the
  section 2 own-data MUST reworded to "post-game review shows only your own
  data; the Comp Book may cluster anonymous final boards from your own
  finished games" and FAQ:73 reworded to match. ALTERNATIVES: keep it now and
  reword the copy mid-review - rejected (it changes the product under review
  for a marginal comp source); delete the origin from the engine - rejected
  (the personal tool uses it, and it is compliant). Reverses if: Q3 is answered
  yes after approval (B2 ships), or Riot names post-game anonymous lobby
  aggregates as disallowed (then the RC dashboard follows too).
- RULING C (live in-game League coaching in the public plan; RM-2160).
  READ: the coach is directive by construction. In
  `coach_integration/_sr_prompt.py`, `:190` asks for an "ALL-CAPS macro
  priority" (e.g. "FIGHT NOW / ... / TAKE BARON") and `:196` asks for Choices,
  "micro-decisions the player faces RIGHT NOW", picked by hotkey. ARAM `:243-245`
  asks for Action ("ALL IN NOW / FALL BACK"), Immediate ("fight action right
  now") and Next ("15-30s plan"); arena `coaches/arena_coach.py:861` and brawl
  `coaches/brawl_coach.py:529` emit the same upper-cased Action. Its inputs
  include enemy respawn timers (`:123`, `:453`) and vision-tracked enemy
  locations (`:399`). DECISION: the public app ships NO live in-game League
  surface at first submission. Its League half is pre-game static data only
  (LoL allows "Game overlays that provide static data that is available prior
  to the game") plus the user's own post-game review. Vision for League stays
  only for post-game review. ALTERNATIVES: (1) keep the directive coach -
  rejected, it is the enumerated unapproved use "Apps that dictate player
  decisions", and Overwolf bars notifications that dictate action from game
  state; (2) rewrite it as non-directive highlights ("may highlight decisions
  that are important") - rejected for the first submission. That would be a
  new, unbuilt product; the highlight-vs-dictate line is reviewer judgement;
  and game-state highlights sit next to the power-spike and
  game-session-information lines. It may be filed as a post-approval portal
  change. Consequence: hand-off Q8 ("advertise League live coaching?") is
  answered no by compliance, not taste - there is no such public feature to
  advertise. Reverses if: Riot approves a described live League feature in
  writing, or the LoL policy text drops the "dictate player decisions" line.
- RULING D (RM-2163 scope). DECISION: widen the row and build the guard NOW
  instead of "if ever distributed". `tools/build_portable.py` already stages
  `tft/tft_scouting.py` and `dashboard/routes_scouting.py` into
  `dist/portable_staging/`, so the gate has a concrete seam:
  `exclusion_reason` (`:251`) or a distribution mode of the same builder. In
  scope: the TFT opponent digest (`tft/tft_scouting.py`, served by
  `build_scouting` `dashboard/routes_tft.py:652`) AND the League per-player
  rank fan-out `POST /api/scouting` (`dashboard/routes_scouting.py`,
  `core/opening_tendency.py`). Neither has a `web/`, `rc-shell/src/` or
  `rc-gep/` caller. ALTERNATIVES: delete the modules now - rejected (it is the
  operator's personal tool, and RC is not the submitted product); keep "if
  ever" with no guard - rejected (the packaging seam exists today and a guard
  costs a test). WHY: TFT "may not track your opponent's champions/plays"; LoL
  "Products may not provide any game-session-specific information that would
  be previously unknown to the player". Own-box builds stay unchanged
  (`docs/PACKAGING_PLAN.md` section 6 gates distribution on the operator).
  Note for Q11: while rc-gep lives in this repo, linking the repo from
  amberstone.lol shows reviewers these modules; recommend no repo link until
  approval. Reverses if: Riot approves an opponent-scouting product in
  writing, or RC distribution is ruled out for good (then the guard may
  retire).
- RULING E (RM-2164 scope). DECISION: (1) delete the own-ult pill now,
  unconditionally (`web/js/main.js:1370`, the `ult-pill` markup and its CSS).
  It has no producer: no non-test, non-archive source writes `r_cooldown_s` or
  `r_ready`. It is also the "ultimate timers strictly forbidden" class, so
  dead code there is pure risk. (2) Distribution-gate the in-game power-spike
  surfaces: `powerspike_status` (`web/js/panels/right_now.js:230`, produced at
  `core/match_metrics.py:389`), `web/js/panels/spike_markers.js`, and,
  newly in scope, the level-pill "spike" highlight at 6 / 11 / 16
  (`web/js/main.js:1361`). A distributable build shows them out of game only,
  or not at all, guarded like RULING D; the personal tool is unchanged.
  ALTERNATIVES: delete every spike surface now - rejected (personal tool,
  and not the submitted product); leave the dead pill - rejected (a zero-value
  liability in a public repo). WHY: Overwolf LoL bars power-spike alerts and
  says ultimate timers are strictly forbidden. Reverses if: a producer of
  `r_cooldown_s` / `r_ready` is found at HEAD (then re-rule; the ban still
  binds a distributed build), or Overwolf drops the power-spike line.

### 2b. s184 C3 row bodies (RM-2159..RM-2169, provisional ids; ROADMAP indexes them)

- RM-2159 (OPERATOR-GATED: the Overwolf CLI API key, the npm install location
  Q7, the Q6 ruling that rc-gep may be packaged) wire ow-electron dev mode in
  rc-gep: pin the ow-electron + ow-electron-builder versions the dev-mode guide
  names (39.8.10 / 26.9.0 at research time; `rc-gep/package.json:22` has
  ^44.11.3 - re-check which current dev mode needs), set `overwolf.packages`
  per need (gep, plus overlay only if an ow overlay is used), add a credential
  reader that loads OW_CLI_EMAIL / OW_CLI_API_KEY from a gitignored per-host
  file or the user env and fails closed with a named error when absent.
  Acceptance: a test proves the reader never logs the values; `git
  check-ignore` passes on the file; `npm start` loads GEP in dev mode on Legion
  (read back from the GEP ready event).
- RM-2160 (AUTONOMOUS, doc; scope = 2a RULING C) section 3, section 2 and
  RM-2152 drop League LIVE in-game coaching from the public app entirely (no
  non-directive rewrite at first submission). Acceptance: section 3 and the
  RM-2152 row say the public League half is pre-game static data plus own
  post-game review, with vision kept for post-game review only; no public
  spec, site or rc-gep text promises live League coaching; hand-off Q8 is
  recorded as answered no (compliance).
- RM-2161 (AUTONOMOUS, ready to build; scope = 2a RULING A) drop the GEP
  "roster" feature (`rc-gep/src/features.js:38`) and its INFO_MAP entry
  (`:91`); turn `rc-gep/src/scrub.js` into an info-key allowlist bound to
  INFO_MAP; trim FEATURES to features that feed an INFO_MAP key or a named
  consumed event. Acceptance: features.js throws at load if FEATURES names
  "roster", mirroring the augments guard; the pin in
  `rc-gep/test/features.test.mjs:28` is updated; node tests prove that a
  `roster.player_status` update and an unknown feature.key update both
  forward nothing, and that every INFO_MAP key still forwards; the 2a GAP line
  is marked closed with the commit.
- RM-2162 SPLIT (scope = 2a RULING B). RM-2162 B1 (AUTONOMOUS, ready to build):
  the public build ships without the "lobby" origin. Acceptance: the shaper
  `tools/build_amberstone_app_mock.py` drops origin "lobby" rows (a test pins
  it); the regenerated `rc-gep/renderer/data/mock_data.js` holds no "lobby"
  origin (`--check` passes); the "Your lobbies" filter and label leave
  `rc-gep/renderer/model.js` and a node test pins their absence; the RC
  dashboard Comp Book is unchanged. RM-2162 B2 (OPERATOR-GATED, Q3): whether to
  restore the origin after Riot approval. If yes, it ships as a portal-declared
  change, with the own-data MUST and `site/faq.html:73` reworded per RULING B.
- RM-2163 (AUTONOMOUS, ready to build; scope = 2a RULING D) a distribution
  guard NOW, not "if ever". Acceptance: `tools/build_portable.py` gets a
  distribution mode (or an `exclusion_reason` policy reason) that refuses a
  distributable bundle carrying `tft/tft_scouting.py`,
  `dashboard/routes_scouting.py` or `core/opening_tendency.py`, or that
  registers `/api/tft/scouting` or `/api/scouting`; the import closure still
  builds without them; own-box builds are unchanged; a test proves the refusal
  and the unchanged own-box plan.
- RM-2164 (AUTONOMOUS, ready to build; scope = 2a RULING E). Acceptance: the
  own-ult pill is deleted (`web/js/main.js:1370` block, its markup and CSS),
  with a guard that no `web/` source reads `r_cooldown_s` or `r_ready`; the
  distribution mode of RM-2163 refuses, or hides out of game, the power-spike
  surfaces (`web/js/panels/right_now.js:230` `powerspike_status`,
  `web/js/panels/spike_markers.js`, the level-pill spike at
  `web/js/main.js:1361`); the personal dashboard is otherwise unchanged; the
  UI-audit ritual runs on the touched page.
- RM-2165 (AUTONOMOUS) BUILT s185: the verbatim section 5 text now renders in
  the RC dashboard Settings ABOUT card (`web/index.html` `#riot-disclaimer`;
  not the footer, a single nowrap --hit-min row that four lines of legal text
  would grow on every view), on the rc-shell starting page
  (`rc-shell/src/starting.html` `#riot-disclaimer`) and in the shell's "About
  Amberstone" menu dialog (`rc-shell/src/legal.js`), beside the 8 site pages
  and the rc-gep window. `tests/test_riot_disclaimer_surfaces_rm2165.py` pins
  every surface to section 5 and section 5 to Riot's published template
  (developer.riotgames.com/policies/general). Open: `README.md` carries a
  paraphrase, not the section 5 text, and is not pinned.
- RM-2166 (DONE s185, measured 2026-12-08): 28164 = TFT and 28162 = TFT PBE
  (dev.overwolf.com/ow-electron/live-game-data-gep/supported-games/
  teamfight-tactics: "TFT and TFT PBE have their own Game IDs (28164 and
  28162), separate from LOL"; game-events-status.overwolf.com/
  gamestatus_prod.json agrees); LoL 5426 and launcher 10902 confirmed there.
  21570 is only "Teamfight Tactics Set 17" (state 0) in that feed, on no docs
  page: removed from `rc-gep/src/features.js`. ow-electron GEP: the Electron
  docs sidebar lists League of Legends, Arena, Launcher and TFT; the feed has
  disabled_electron=false for 5426, 10902, 28164, 28162 (min electron GEP
  315.0.1 / 318.4.1 for PBE). UNVERIFIED: the meaning of the feed "state"
  field (the status-health page body did not render).
- RM-2167 (OPERATOR-GATED, purchase) a code-signing certificate from a trusted
  CA for the ow-electron build. Acceptance: the cert lives outside the repo and
  a signed dev build verifies with signtool.
- RM-2168 (AUTONOMOUS, s184 C14 follow-up to RM-2164; filed from the independent
  verifier) server-side blanking of the power-spike keys in a distribution
  build. The RM-2164 gate (`web/js/lib/distribution.js`) is client-only, so the
  API and SSE payloads still ship `powerspike_status`, `power_spike_map`,
  `spike_crossed` and the level-pill spike data to any client of a distributed
  bundle. Acceptance: when the DISTRIBUTION_BUILD marker that
  `tools/build_portable.py` `_write_distribution_marker` writes is present
  (`core/distribution.py` reads it), the state / coaching payload builder drops
  or nulls those four keys on every transport (HTTP `/api/state`, SSE, WS)
  before serialisation; a test with the marker present asserts none of the four
  keys carries a value anywhere in the payload (recursive walk, not a top-level
  check); a positive control without the marker asserts the personal tool still
  ships all four; the client gate stays as defence in depth; no frozen file is
  touched.
- RM-2169 (AUTONOMOUS, s184 C14 follow-up to RM-2160) a paraphrase-robust
  RM-2160 guard. `tests/test_amberstone_no_live_league_coaching_rm2160.py`
  matches live / real-time / in-game only within 30 characters of "coach"
  (`_LIVE_COACH`), so "Real-time advice ... In-game tips tell you what to do"
  passes. Acceptance: the guard scans `site/` and the spec for a phrase list
  (advice, tips, guidance, recommendations, suggestions, "tells you what to
  do", "what to do next", alerts, callouts) in a League-context window (League,
  Summoner's Rift, ARAM, Arena, champion, match, game) that also holds a live
  qualifier (live, real-time, in-game, during the game, mid-game); each hit must
  also sit in a negation or limit window as the current guard requires; a
  positive control feeds the paraphrase above and asserts it is flagged, and a
  negative control feeds a post-game-review sentence and asserts it passes; the
  existing 30-character `coach` check stays.

### 2c. CMP, privacy policy and ow-electron version (s185, researched 2026-12-08)

Sources are official Overwolf pages fetched 2026-12-08 unless tagged
"operator evidence" (console screenshots, not public docs). Not fetched:
the console notification pages (login), the "CMP integration guide" and
"submission checklist" as separately titled pages (public equivalents below),
npmjs.com HTML (HTTP 403; the registry JSON was read instead).

Requirements (public docs):

- CMP reference, `app.overwolf` namespace: `isCMPRequired()`,
  `shouldShowCMPFirstLayer()`, `openCMPFirstLayerWindow()`,
  `openAdPrivacySettingsWindow()`, `rejectAllConsent()`; `openCMPWindow()` is
  deprecated. "The built-in first layer requires `@overwolf/ow-electron`
  44.11.3 or later." Run the check "on every launch" and init ad units only
  after it resolves; the Manage button is visible to every user, not gated on
  `isCMPRequired()`; wrap the calls in try/catch; test with `--force-cmp`. No
  effective or deadline date on the page.
  https://dev.overwolf.com/ow-electron/reference/ads/consent-management-platform
- Release checklist: installer must ask users to accept a Terms of Use and a
  Privacy Policy, at public URLs that need no login; the Privacy Policy "MUST
  also include" the statement "[App Name] uses services provided by Overwolf
  Ltd. ("Overwolf"). Any information Overwolf processes in connection with
  those services is governed by Overwolf's privacy policy." (every ow-electron
  app, any installer); CMP item = first-layer check on every launch plus a
  Privacy section with a Manage button; apps without Overwolf monetization are
  not approved; the API whitelist comes from the app-idea process.
  https://dev.overwolf.com/ow-electron/getting-started/release-your-app
- Overwolf privacy-policy link: the checklist links
  https://www.overwolf.com/legal/privacy/ ; the CMP page footer links
  https://legal.overwolf.com/docs/overwolf/website/privacy-policy . Use the
  checklist URL (the one the rule names); re-check which Overwolf prefers.
- Region screens (EU full CMP window, US settings, rest default) date from the
  May 12 2025 newsletter, not Dec 2026.
  https://blog.overwolf.com/developers-april-newsletter-documentation-overhaul
- Dec 2026 item: operator evidence only. Console notification "CMP and Privacy
  Policy updates for Overwolf Electron apps" (Dec 8 2026, 3:18 AM), quoted:
  "Two updates for every Electron app: an easier way to show the CMP first
  layer, and a required privacy policy disclosure." ... "Starting with
  @overwolf/ow-electron 44.11.3, dedicated APIs can check whether the screen is
  needed and show it for you. Run the built-in check on every launch, even if
  you use the Overwolf Installer." ... "Every Overwolf Electron app must
  include the disclosure below in its Privacy Policy. During installation, ask
  users to accept YOUR Terms of Use and Privacy Policy." ... "Please send your
  DevRel contact public links to your app's Privacy Policy and Terms of Use.
  Include those links when you submit your app." The public pages above already
  carry the same rules; no deadline is stated in either.

Gap verdicts on main at this commit:

- (a) First layer before the first ad, checked every launch: NOT MET. No call to
  any `app.overwolf` CMP API in `rc-gep/src/main.js`; the app loads no ad SDK
  (`rc-gep/renderer/app.js:6-7`). Not yet binding while no ad loads, binding
  before the first ad.
  BUILT s185 C12: `rc-gep/src/consent.js` launch check every launch (gate `ensureConsentBeforeAds()`), wired in `rc-gep/src/main.js` bootstrap.
- (b) Manage button in privacy settings: NOT MET. `rc-gep/renderer/app.js:306`
  is a "Privacy and ad choices" button whose handler only toggles a note
  (`rc-gep/renderer/app.js:455-459`); it does not call
  `openAdPrivacySettingsWindow()`.
  BUILT s185 C12: About "Privacy" has a "Manage ad privacy" button for every user, via `src/preload.cjs` IPC to `openAdPrivacySettingsWindow()`.
- (c) Overwolf disclosure inside our privacy policy: NOT MET verbatim.
  `site/privacy.html:87` says Overwolf's handling "is governed by Overwolf's own
  privacy policy" without the required statement or the Overwolf Ltd. wording;
  `grep "Overwolf Ltd" site/` is empty. DRAFT marking: DONE 2026-12-08 (s185).
  A separate agent owns the site edit.
- (d) Installer asks users to accept Terms and Privacy Policy: NOT MET. No
  public installer exists (`rc-gep/package.json:4` "never packaged"); terms
  and privacy pages exist (`site/terms.html`, `site/privacy.html`) and the app
  About card links both (`rc-gep/renderer/app.js:303-304`).
- (e) Public Privacy Policy and Terms links sent to DevRel and in the
  submission: NOT MET, an operator act. Pages exist, no longer DRAFT (2026-12-08).
- Met already: IAB CMP wording in the policy (`site/privacy.html:93`); ads in
  the desktop window only (`rc-gep/src/window.js:4`).

Q7 (ow-electron version; recommendation only, operator-gated, no install):

- npm registry (@overwolf/ow-electron): dist-tags latest 44.11.3 (published
  2026-12-03), beta 44.11.3-beta.4, 44-x-y 44.10.1, 42-x-y 42.11.15, 39-x-y
  39.8.13 (2026-08-06); 39.8.10 was published 2026-07-13.
  https://registry.npmjs.org/@overwolf/ow-electron
- The dev-mode guide still lists "Minimum version | ow-electron-builder@26.9.0
  and ow-electron@39.8.10", a floor, not a pin.
  https://dev.overwolf.com/ow-electron/guides/dev-tools/dev-mode/
- `rc-gep/package.json:22` pins ^44.11.3, exactly the CMP first-layer minimum,
  and 44.11.3 satisfies the 39.8.10 floor. Recommend keeping ^44.11.3 (or
  later) over 39.8.10 for any ad-bearing build; the release checklist also says
  "Install the latest OW Electron Version". The dev-mode guide naming 39.8.10 is
  not a conflict. Q7 still rules the install location.
- Operator evidence (console onboarding page, screenshot 2026-12-08): card 1
  "Idea Submission & Account whitelist" Approved (account created Dec 6 2026);
  card 2 "Submit your app for review" Locked, "Locked until your account is
  whitelisted. The SDK and developer tools are not downloadable before then.";
  card 3 "Build and earn" Locked. Apparent ambiguity (card 1 Approved, card 2
  Locked) is RESOLVED by further operator evidence (All apps page, 2026-12-08):
  banner "Proposal approved & account whitelisted / You're all set to build!
  Your app proposal has been greenlit and developer permissions are enabled.",
  Amberstone row Status Approved, last updated December 6, 2026. The Locked
  badge is the next stage, not a block, so the SDK should now be available.
  Public docs alone do not settle it: the develop-your-idea page says "After
  your app idea has been approved and your account is whitelisted, you gain
  access to Overwolf's development tools" and the registry serves the package
  publicly (read 2026-12-08).
  https://dev.overwolf.com/ow-electron/getting-started/develop-your-idea
- Operator evidence, console notification "Releases roundup - ow-electron"
  (Dec 6 2026), quoted: "ow-electron version 44.11.3 is now available in the
  latest channel." "overlay version 2.6.14 is now available to all your users."
  "ow-electron-builder version 26.18.1 is now available in latest channel"
  "recorder version 0.32.70 is now available to all your users." So 44.11.3 is
  both latest and the CMP-API minimum; ^44.11.3 is the right pin.
  `rc-gep/package.json` pins no ow-electron-builder (devDependencies carry only
  `@overwolf/ow-electron-packages-types`, line 25); the dev-mode floor 26.9.0
  and latest 26.18.1 matter only when the Q6 packaging ruling adds it. Do not
  confuse it with `rc-shell/package.json:22` plain electron-builder ^26.18.0.
- Operator evidence, console Riot policy notice (Dec 3 2026), quoted: "Riot
  Games does not allow tools or features that let players accept queues and
  operate champ select on mobile. These features are not accepted or approved."
  "If your app supports this feature, please reach out to your DevRel and have
  it removed immediately." Compliance rule: no mobile queue-accept or
  champ-select-operation feature in the public app. Verdict on RC / Amberstone
  is left to the separate audit agent; not assessed here.

Proposed rows (merger files): CMP wiring in rc-gep (a, b: first-layer check on
every launch before any ad, `openAdPrivacySettingsWindow()` behind the Manage
button, try/catch, `--force-cmp` test); privacy disclosure (c, site owner);
installer terms and privacy acceptance step (d); DevRel links submission (e,
operator).

### 2d. s200 C10 operator-grant items (2026-12-19; RM-2154 Q1/Q5/Q6/Q7, s185 Q10/Q11)

- AD SLOT SIZE (RM-2154 Q1 and Q5), PROVISIONAL: the desktop-window Overwolf
  Ads slot is 400 x 600 (one of the sizes ow-electron allows; it fills the rail
  gap). Adopted as a provisional default under the 2026-12-19 operator grant;
  the operator confirms or changes it at the RM-2154 Q/A. Carriers:
  `rc-gep/renderer/model.js` `AD_SLOT`, `rc-gep/renderer/app.css` `.ad-slot`,
  `tests/test_amberstone_app_look_rm2154.py`, `rc-gep/test/renderer_model.test.mjs`.
  Reverses if: the operator names another allowed size, or Overwolf's ad review
  rejects 400 x 600 in the desktop window.
- PLATFORM (s185 Q10): the app and the site say Windows only; the site makes no
  macOS claim (`site/faq.html` "Which operating systems does it support?").
- OPEN SOURCE (s185 Q11): the site says the source is open source under the
  Apache License 2.0 (`site/faq.html`, `site/terms.html` license section), and
  that Riot data, art and trademarks and other third-party material are not
  covered. NOTICE gap, listed not resolved (nothing deleted): the tracked
  third-party-origin payloads NOTICE does not name are `data/icons/**` (468
  PNGs: champion, item, ARAM item, rune, spell and map icons, Riot art),
  `web/icons/positions/*` and `web/icons/lobby/*`, `assets/wards/*`,
  `tests/fixtures/vision_template/*` and `tests/fixtures/tft_cv_ocr/*` (game
  frame crops), and the app captures in `site/assets/screenshots/*` (provenance
  of any Riot art in them not measured). NOTICE names the Riot, CDragon and
  Meraki data sources generally and the TFT icon cache, but not these paths.
  Provenance of each was not measured here; the operator decides to add
  NOTICE lines or relocate them. Covered: fonts in `atlas.html` (OFL-1.1,
  `LICENSES/`), the lolmath and fixture captures, `data/` JSON sources.
- rc-gep README (RM-2154 Q6): `rc-gep/README.md` now matches this spec: the
  public desktop app, shipped as a separate artifact through Overwolf's
  installer (ADR-021 D1), registering TFT 28164 / 28162, League 5426 and the
  launcher 10902 (`end_game` only), Windows only.
- ow-electron install (RM-2154 Q7): `@overwolf/ow-electron` 44.11.3 (npm, MIT
  licence file; its runtime binary and the Overwolf GEP packages stay
  Overwolf-proprietary and are never vendored) is installed in
  `<sidecar>\RC\Tools\ow-electron-cli\`, outside the repo; `ow-electron
  --version` printed `v44.11.3`. No login, account or API key was used; a real
  window launch still needs the operator's Overwolf credentials.

## 3. Live-data mechanism (GEP) and the vision cutover

Live TFT state comes from the Overwolf Game Events Provider (GEP), delivered
in-process via ow-electron. GEP injection is Overwolf's signed `gep-loader.dll`
into the game process; this is the Riot-approved integration path and is
permitted (ADR-020). A self-authored injector is forbidden.

- GEP in-process events supply TFT traits on the UE5 standalone TFT client.
- Augments are deliberately NOT consumed or shown (compliance, section 2).
- GEP CUTOVER PLAN: replace vision with GEP wherever GEP can supply the data
  (TFT traits today). Vision is KEPT only for post-game review (PGR), which
  GEP cannot cover. It is NOT used for any live League surface.

So the end state is: GEP for live TFT data (feeding the static Comp Book
panel only, never live advice), vision for PGR only. The public League half is
pre-game static data plus the user's own post-game review. There is NO live
in-game League coaching in the public app (s184, section 2a RULING C, RM-2160):
live coaching that dictates action is the enumerated unapproved use "Apps that
dictate player decisions", and Overwolf bars notifications that dictate action
from game state. A non-directive rewrite is not part of the first submission;
it may be filed as a post-approval portal change. Hand-off Q8 ("advertise League
live coaching?") is recorded as ANSWERED NO (compliance, not taste).

League post-game recorder (s185 C33): `rc-gep/src/lol_recorder.js`, wired by
`wireLolGep` in `rc-gep/src/main.js`, enables only in-game League 5426 (never
the launcher id, never a champ-select / lobby / queue feature) with
`LOL_FEATURES` = `live_client_data` + `matchState` (`rc-gep/src/features.js`).
During a game the main process only buffers, in memory, the user's own
active-player names and runes, the own `all_players` row (other rows dropped
at ingest), the own events (other names stripped) and own-row snapshots; the
window's `amberstone:league-last-review` IPC answers `record: null` while a
game is active. On GameEnd (or the matchEnd event) the record is written to
`<userData>/league-reviews/` (last 20 kept) and only then is the window told.
A game closed without an end signal is dropped. Gold, damage and the "At a
glance" facts come from the launcher `end_game` feature (the s185 C36 decision
below); if it never arrives they stay omitted. Unproven until a real League
game runs under ow-electron.

GEP handler arguments (s185 C36): the ow-electron API reference documents
every GEP handler as `(event, gameId, data)` - "on(eventName:
"new-info-update", listener: (event: Event, gameId: number, data: InfoUpdate)
=> void): this;" (https://dev.overwolf.com/ow-electron/reference/Overwolf-electron-APIs/gep/interfaces/OverwolfGameEventPackage/),
the same for `new-game-event` with `GameEvent`, and `game-detected` as
`(event: GepGameLaunchEvent, gameId: number, name: string, ...args)`, where
`GepGameLaunchEvent` has only `enable()`. Before C36 the TFT `wireGep` read only
its first argument, so under that signature no TFT game was enabled and no TFT
update was forwarded: real TFT data would never have reached RC. TFT and League
now read every handler through one normaliser,
`rc-gep/src/gep_args.js` `normalizeGepArgs` (documented form plus the older
single-payload form), and the TFT path forwards TFT ids only.

League launcher `end_game` (s185 C36 decision). DECISION (main session, s185,
recorded here): register the League LAUNCHER game id 10902 with EXACTLY one
feature, `end_game`, and nothing else.
- WHY: `end_game.lol_end_game_stats` is the only GEP source of gold, gold per
  minute, damage dealt and taken and the "At a glance" facts, and it exists only
  on the launcher id. It is post-game data about the user's own finished match,
  so it sits inside rulings A-E (own data, post-game, no live League surface).
- STAYS BARRED: the forbidden set is champ select, lobby, queue control and
  live in-game display. `champ_select`, `lobby_info`, `game_flow`, `lcu_info`,
  `summoner_info`, `game_info`, `clash`, `chat` and every other launcher
  feature stay unregistered; of `end_game` only the `lol_end_game_stats` key is
  read (`league_points`, a rank value, and the TFT / Arena end-game keys are
  dropped at ingest).
- ALTERNATIVES REJECTED: (1) leave the fields empty - a weaker product with no
  compliance gain, since the data is the user's own finished match; (2) the
  Riot Match-V5 API - it needs a key, and keys never ship (ADR-021 D4).
- IMPLEMENTATION: `rc-gep/src/features.js` `LOL_LAUNCHER_GAME_ID`,
  `LOL_LAUNCHER_FEATURES = ["end_game"]` and `assertLolRegistrationSafe`, run at
  module load and again inside `wireLolGep` before every `setRequiredFeatures`:
  10902 may register only `["end_game"]`; any other 10902 feature, an empty
  list, or `end_game` on any other id throws; 5426 keeps the
  `LOL_FORBIDDEN_FEATURES` list. The launcher being detected never opens or
  closes a recorded game. `rc-gep/src/lol_recorder.js` `scrubEndGame` keeps
  only the user's own player row (found by the recorded own names or the
  payload's own `summonerName`, else the player team's own `championId`), the
  own team's win flags, the game length and match id, and an allowlist of the
  stats `renderer/lol_model.js` reads; other players' rows and `eloChange` are
  dropped at ingest. The merge is by match id (trailing digits agree) or, when
  either id is missing, by end time (record saved at most 15 minutes earlier).
  Mid-game for the same match it is held and written with the record; after the
  save it updates the same stored file and re-sends the data-free "review
  ready" signal (refused while a game is active). If it never arrives the
  fields stay omitted, never blank or NaN.
- Reverses if: Riot or Overwolf names launcher end-of-game data as a
  disallowed use, or the in-game id gains a GEP source for these fields (then
  drop the launcher registration). Unproven until a real League game ends
  under ow-electron with the launcher running.

## 4. External state as of 2026-12-06 (updated 2026-12-08)

- Domain amberstone.lol registered; DNS + hosting on Cloudflare; Cloudflare Pages
  project name `amberstone`; site is LIVE with TLS.
- Cloudflare deploy token: stored at a path OUTSIDE the repo under the RC sidecar
  Tools directory (`cloudflare_api_token.txt`). The token VALUE is never
  committed, logged, or recorded in any tracked file - including this one.
- Riot LoL PRODUCTION app: id 918925, Game Focus = League of Legends, Product URL
  https://amberstone.lol. Domain-verified; status PENDING REVIEW.
- Riot TFT PRODUCTION app: id 918930, Game Focus = Teamfight Tactics, Product URL
  https://amberstone.lol. Domain-verified; status PENDING REVIEW.
- Riot domain verification is EXACT-match and ONE-TIME per app. To (re)verify an
  app, set site/riot.txt to ONLY that app's verification code and redeploy; do
  NOT list multiple codes (a two-line file with both tokens FAILS). LoL app
  a8af66f7-5d4c-4387-a849-1d9c687267cb verified 2026-12-06; TFT app
  9720cfb6-d6ad-449b-b843-365974e799e6 verified 2026-12-06. Tracked site/riot.txt
  currently holds the TFT token (last verified; harmless, verification is
  one-time).
- Overwolf: app idea submitted and the $20 submission fee paid (2026-12-06).
  UPDATE 2026-12-08 (operator-reported): Overwolf Developer Relations emailed
  that the ow-electron app idea is APPROVED. The mail points to Getting Started,
  the Game Compliance section (Riot titles need additional compliance), the Live
  Game Data docs, and says to enable Dev Mode to test gaming packages locally.
  Dev mode is therefore now reachable (it needs the Developer Console login and
  a console API key; see 4a). Whether Overwolf still wants the Riot-approval
  screenshot before release is not restated in the approval mail (UNVERIFIED).
- Riot production apps 918925 / 918930 on 2026-12-08: Pending Review as of the
  s183 hand-off, not re-probed in the portal. A mail search of the connected
  inbox since 2026-11-20 found no Riot Developer Portal status mail (one
  Overwolf developers welcome mail only).
- Overwolf dev-mode credentials: OW_CLI_EMAIL and OW_CLI_API_KEY live in a
  gitignored per-host file or in the user environment of the launching
  process - NEVER in a tracked file, a note, a log or a commit message, like
  the Cloudflare token above.

### 4a. Overwolf + Riot compliance (researched 2026-12-08)

UNVERIFIED marks a claim not confirmed from a fetched page. Re-fetch before
relying on any line; availability and policy text rot.

Dev mode:

- Needs ow-electron@39.8.10 and ow-electron-builder@26.9.0 on Windows; env vars
  OW_CLI_EMAIL (Developer Console login) and OW_CLI_API_KEY (console Profile >
  API Keys) on the launching process, then npm start. Reachable only after idea
  approval; local dev needs no QA. OW_DEV_KEY is deprecated.
  https://dev.overwolf.com/ow-electron/guides/dev-tools/dev-mode/
- Without those credentials GEP, Overlay and Recorder do not load
  (UNVERIFIED). VS Code F5 needs the credentials in the launch.json env block.
- package.json carries "overwolf": {"packages": ["gep","overlay"]}; the app id
  derives from name + productName + author; run the console as admin on
  Windows. https://dev.overwolf.com/ow-electron/getting-started/onboarding-resources/first-app
- --owepm-package-channel=gep:dev selects pre-release GEP.
  https://dev.overwolf.com/ow-electron/guides/dev-tools/package-channels
- LoL game id 5426 (Arena shares it); TFT id UNVERIFIED; Electron GEP support
  rolls out per game.
  https://dev.overwolf.com/ow-native/guides/general-tech/using-game-events-in-your-app
  and https://dev.overwolf.com/ow-electron/reference/game-events

Overwolf Riot compliance
(https://dev.overwolf.com/ow-native/guides/game-compliance/riot-games; the page
partly rendered as "Loading...", so this list may be incomplete):

- Any Riot integration needs Riot approval.
- Required visible disclaimer: "<app> isn't endorsed by Riot Games and doesn't
  reflect the views or opinions of Riot Games..." plus the trademark sentence
  (section 5); no Riot logo.
- LoL: no power-spike alerts or notifications that dictate action from game
  state; no enemy ability or summoner cooldown tracking; ultimate timers
  strictly forbidden.
- TFT: no Legend win rates, augment win rates or augment average placements.
- Ranked solo/duo champ select must obfuscate non-party names as "Ally #".
- Public apps need Riot and Overwolf approval before hosting (stated under
  Valorant; LoL/TFT applicability UNVERIFIED).

Riot policy (https://developer.riotgames.com/policies/general, updated May 29,
2025; https://developer.riotgames.com/docs/lol;
https://developer.riotgames.com/docs/tft; the game-specific index says last
updated August 21, 2026):

- All products must be registered in, and audited by, the Developer Portal, and
  changes are audited too. One production key per product; a personal key
  cannot run a public app (UNVERIFIED).
- LoL: "Products must not use or incorporate information not present in the
  game client that would give players a competitive edge"; "Apps that dictate
  player decisions" is an unapproved use case; "Products may not provide any
  game-session-specific information that would be previously unknown to the
  player"; no de-anonymizing hidden players. Allowed: "Game overlays that
  provide static data that is available prior to the game"; "Products should
  not remove game decisions, but may highlight decisions that are important".
- TFT: "Apps and overlays during the game may not include any real-time data
  that would improve a player's performance immediately"; "may not track your
  opponent's champions/plays" during gameplay including the loading screen;
  "Issues arise when the recommendations adjust in real time based on the
  player's actions in game". Allowed: pre-game best practices, post-game
  analysis, static pre-game recommendations, augment metadata available before
  the game.

Release path
(https://dev.overwolf.com/ow-electron/getting-started/onboarding-resources/ow-electron-faq):

- Overwolf review is mainly QA, with a pre-submission checklist and FTUE
  guidelines.
- The publisher supplies its own code-signing certificate from a trusted CA;
  app signing makes gaming packages load in distributed builds (UNVERIFIED).
- An old forum thread says Overwolf submission may precede Riot sign-off
  (UNVERIFIED).
- rc-gep companion: BUILT (dev-mode). It is currently a bare bridge-style
  companion and MUST be reframed into a full desktop-window app per the section 2
  compliance envelope before it can ship publicly.
- Set 19 TFT trait gap: the 30/50 trait breakpoints are taken from patch notes;
  20 class traits still await CommunityDragon Set 19 data or a working TFT data
  key pull (RM-2144..RM-2147).

### 4b. Packaging the Overwolf installer (REL-6, ADR-021 D1, s185 C41)

`rc-gep/package.json` carries the whole ow-electron-builder config in its `build`
field; `rc-gep/test/packaging.test.mjs` pins it against the code.

- Identity: `productName` and `build.productName` "Amberstone",
  `author.name` "Amberstone", `build.appId` `com.amberstone.app` (distinct from
  rc-shell's `com.amberstone.shell`, so the two installers never share an
  install or uninstall key). Overwolf derives the app UID from
  productName/name + author.name, so changing either changes the UID.
- Version: the REL-1 carrier `version` (core/version.py); no `buildVersion` or
  `extraMetadata`. `python tools/stamp_version.py --check` passes.
- Icon: `win.icon` = `../rc-shell/assets/icon.ico`, the s185 RC-original
  Amberstone icon (ADR-021 D6); one file for both artifacts.
- Contents: `asar: true`; `files` ships package.json, `src/**` (incl. the
  consent preload `src/preload.cjs`) and `renderer/**` (incl. the generated
  preview data `renderer/data/mock_data.js`, which `renderer/app.js` imports);
  it excludes `test/`, `*.test.*`, READMEs, source maps, the spool, `*.jsonl`
  and credential files. `@overwolf/ow-electron` and
  `@overwolf/ow-electron-builder` are devDependencies, so the asar carries no
  node_modules. Target NSIS x64, assisted (`oneClick: false`), per-user.
- Game ids: Overwolf documents no package.json or builder field for game ids
  (the builder's `overwolf` schema allows only disableAdOptimization,
  enableOWCertSigning, enablePackageBundling, overridePackagesUrl,
  requireSigning); the runtime registers them through
  `gep.setRequiredFeatures`. The top-level `amberstone.gepGames` block is RC's
  own declaration for the store submission, pinned equal to `src/features.js`:
  TFT 28164 + 28162, League 5426, League launcher 10902 with `end_game` only.
- Runtime import fix: `src/main.js` now imports the built-in `electron`
  module. The `@overwolf/ow-electron` npm package exports only the binary
  path, and the asar does not carry it.
- Build: `npm run pack:dir` (unpacked) or `npm run build:ow-electron`
  (installer), both with `--publish=never`. Nothing is ever uploaded from RC.
- Signing gate (the operator's ask): ow-electron-builder 26.18.2 defaults
  `overwolf.requireSigning` to true and aborts without `OW_CLI_EMAIL`,
  `OW_CLI_API_KEY` and `OW_BUILD_KEY` (Console > Profile > API Keys and
  Release management > App Keys). The committed config keeps that default.
  Without Overwolf signing the gaming packages (GEP) do not load at runtime;
  the first QA submission may go in unsigned, and every later release must
  be signed and code-signed with the publisher's own certificate (RM-2167).
- Measured 2026-12-09 in a staging copy under `<sidecar>\RC\Tools\`
  (ow-electron 44.11.3, ow-electron-builder 26.18.2): `--win --dir` with no
  credentials aborted on the signing gate; with the CLI-only override
  `-c.overwolf.requireSigning=false` both `--dir` and the NSIS build finished,
  giving `Amberstone.exe` (ProductName Amberstone, FileVersion 1.0.0-beta.1)
  and an installer of about 117 MB. The asar held only package.json, src/ and
  renderer/. Not yet proven: the packaged app was not launched, and GEP
  loading needs the signed build.
- Runtime writes (s185 C42): every file the app writes lives under
  `app.getPath("userData")`, never in the read-only asar. `src/data_dir.js`
  `assertDataDir` is the one guard (it refuses the source tree, the
  install / resources dir and the executable's dir); `src/main.js`
  `resolveDataDir` passes the dir to the `Forwarder` (spool at
  `<userData>/spool/events.jsonl`; the old bundle-relative `defaultSpoolPath`
  is gone) and to the League store (`<userData>/league-reviews/`). The
  plain-node `npm run replay` uses Electron's default userData path for
  Amberstone (or `RC_GEP_USER_DATA`). Nothing is migrated: no packaged build
  ever shipped. `rc-gep/test/data_dir.test.mjs` pins it, including a static
  sweep that fails on any shipped writer that derives a path from its own
  location.
- Installer license page (s185 C42, section 2c (d)): `build.nsis.license` =
  `legal/installer-license.txt`, a plain-text file that
  `tools/build_installer_license.py --target rc-gep` (s185 C44: the one
  generator for both installers) derives from `site/terms.html` then
  `site/privacy.html` (the text of each page's main element; the page chrome
  and the in-page contents list are dropped, an absolute link gets its URL in
  parentheses). Plain text, not HTML: the builder shows a .txt license in the
  stock MUI license page, while an .html license takes one file, needs the
  EmbedHTML plugin and would carry the site's navigation, stylesheet and
  relative links. `tests/test_gep_installer_license_c42.py` fails when the
  file drifts from the generator or when its words differ from the pages'
  words (an independent regex extraction). Measured 2026-12-09 in the
  staging copy: the rebuilt unsigned NSIS installer's decompressed header
  holds the whole license text, and the generated script carries
  `MUI_PAGE_LICENSE` on that file. Not yet proven: the page was not seen on
  screen (the installer was not run).
- Sources (read 2026-12-09):
  https://dev.overwolf.com/ow-electron/guides/dev-tools/app-signing/ ,
  https://dev.overwolf.com/ow-electron/getting-started/onboarding-resources/first-app ,
  the official sample's package.json (MIT; key names only, nothing copied)
  https://github.com/overwolf/ow-electron-packages-sample , and the
  installed builder's own schema (`@overwolf/app-builder-lib` scheme.json).

## 5. Riot mandatory disclaimer (verbatim)

Amberstone isn't endorsed by Riot Games and doesn't reflect the views or opinions
of Riot Games or anyone officially involved in producing or managing Riot Games
properties. Riot Games, and all associated properties are trademarks or
registered trademarks of Riot Games, Inc.

## 6. Next steps

NEXT SESSION PRIMARY FOCUS (operator-gated Q/A, not autonomous build-and-ship;
the operator wants to review look-and-feel in chat). Verbatim intent: next
session the operator wants to Q/A (1) the app's actual look and (2) the website
fully fleshed out with a UI/UX audit, non-trash screenshots, and a review of
similar large sites' feature presentation.

- [ ] RM-2154 ow-electron desktop APP LOOK Q/A: build the Amberstone app shell
      out from the rc-gep bridge into a real front-facing desktop window (Comp
      Book browser + post-game review in-window; Overwolf Ads in the desktop
      window only), then Q/A the actual appearance with the operator. Prototype
      the UI with mock data (live GEP waits on Overwolf approval); B4/RM-892 bars
      live-board advice.
- [ ] RM-2155 amberstone.lol WEBSITE full flesh-out + UI/UX: expand beyond the
      landing/features/privacy/terms scaffold, run the 5-phase UI-audit ritual
      (STRUCTURE/TYPOGRAPHY/HIT-TARGETS/ASCII/HIERARCHY), produce QUALITY
      (non-placeholder) screenshots, and FIRST skim how comparable large sites
      present features for layout reference: Mobalytics, op.gg, Blitz.gg,
      MetaTFT, Tactics.tools, and Overwolf app store pages. Operator Q/As it.

External / program steps:

- [ ] Wait on Riot approval emails for both production apps (918925 LoL, 918930
      TFT); expected ~3 weeks from 2026-12-06.
- [x] Overwolf app idea APPROVED 2026-12-08 (operator-reported mail).
- [ ] On Riot approval, capture the Riot-approval screenshot and send it to
      Overwolf if Overwolf still asks for it before release (RM-2150).
- [ ] Wire dev mode (RM-2159): the operator generates the Overwolf CLI API key
      in the Developer Console and rules the npm install location (Q7); the
      credentials stay in a gitignored per-host file or the user environment.
- [ ] Close the section 2a compliance gaps (RM-2160..RM-2165) and verify the
      TFT GEP game id and Electron GEP support (RM-2166) before any submission.
- [ ] Buy a code-signing certificate from a trusted CA (RM-2167, operator).
- [ ] Reframe rc-gep from a bridge into a full desktop-window ow-electron app
      (full window + Overwolf Ads in-window + IAB CMP) per section 2.
- [ ] Wire the GEP->vision cutover: GEP for live TFT traits, vision retained for
      post-game review only (no live League surface; RULING C, RM-2160).
- [ ] Close the Set 19 trait gap (RM-2144..RM-2147): pull the 20 class traits
      from CommunityDragon Set 19 or a working TFT key once available.
- [ ] Site polish: confirm the 404 page deploys, keep README.md and wrangler.toml
      out of the public asset set via .assetsignore.
- [x] 2026-12-08 operator approved final Terms of Use and Privacy Policy text (s185).
- [ ] Verify EULA + privacy + IAB CMP are hosted and reachable before the public
      launch.

## 7. Site presentation reference (RM-2155, s183, measured 2026-12-07)

A one-pass skim of how comparable sites PRESENT a companion app, read with a
headless browser (headings, CTA positions, footer links, disclaimer position).
Patterns only: no text, image, logo, font, CSS or code was copied; the site is
re-implemented from observation (RC is public Apache-2.0).

- Mobalytics home: centred one-line hero with a big user-count claim, a short
  subhead, ONE primary "download for Windows" button; the same download button
  repeats three times down a ~10k px page (hero, middle, end). Game-picker tile
  grid right under the hero; embedded product videos. Riot disclaimer sits in
  the last ~3 percent of the page, body text above the footer links.
- op.gg desktop: two-column hero (headline + subhead + two download buttons
  left, a FRAMED app-window screenshot right, a second smaller window
  overlapping it), a trust strip directly under the CTAs (policy-compliance
  badge, design award, store rank, community size). Then "core features" by
  game, then a "take a closer look" run of alternating image/text feature rows,
  each with an H3 that states a user benefit. Sticky header. Riot disclaimer in
  the footer.
- Blitz home: headline-only hero, "Download" in the header AND hero, ad-free /
  premium upsell in the header; footer carries About, Support, Privacy, Terms
  and social links. No Riot disclaimer found on the landing view.
- MetaTFT /app: a banner card (copy left, mascot art right) with one download
  link; header carries a persistent "Download App" button. Disclaimer in body
  text near the bottom.
- Tactics.tools: no marketing hero at all - the product's own data IS the
  presentation (comp cards with unit portraits and tag chips). Footer is
  minimal: disclaimer paragraph directly above Privacy, Terms and a consent
  control.
- Overwolf App Store listing (Mobalytics): icon + name + developer, one-line
  pitch, rating, download count, platform + file size, and a "Free - Contains
  Ads - Subscription" monetisation line right under the download button; a
  horizontal screenshot carousel; then About, Reviews, a developer support
  block, and an "About Overwolf" block. The developer site has to back every
  one of those fields (privacy link, support contact, what "contains ads"
  means).

Adopted for amberstone.lol: two-column hero with a framed app-window visual
and an honest trust strip (no invented user counts); a persistent header
download button plus the CTA repeated at hero, mid-page and an end band;
alternating benefit-titled feature rows with framed visuals; a Download page
that mirrors the Overwolf listing fields (free / contains ads, platform,
requirements); FAQ and Support pages; footer with the Riot disclaimer directly
above the legal links. Not adopted: user-count or ranking claims (none exist),
videos, game-picker tiles (two games only), social links (none exist), any
stat or rate number (compliance section 2).

See also: ADR-020 (injection ruling), ADR-019 (desktop E2E harness), ROADMAP.md
(program rows), docs/TFT_PROGRAM.md (TFT engine spec).
