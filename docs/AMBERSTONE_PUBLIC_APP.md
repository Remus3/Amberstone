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

MUST-NOT:

- No bridge/telemetry/private-companion behavior.
- No augment data and no win-rates ANYWHERE in the product (not in-game, not
  post-game, not on the site). This is a hard line.
- No live-board advice during a TFT game (per B4 / RM-892): the in-game surface
  is a static, pre-picked Comp Book, never real-time "do this now" coaching off
  the live board.
- No third-party monetization layered on top of Overwolf Ads.
- No self-authored injector or custom DLL into any Riot game process (ADR-020).

## 3. Live-data mechanism (GEP) and the vision cutover

Live TFT state comes from the Overwolf Game Events Provider (GEP), delivered
in-process via ow-electron. GEP injection is Overwolf's signed `gep-loader.dll`
into the game process; this is the Riot-approved integration path and is
permitted (ADR-020). A self-authored injector is forbidden.

- GEP in-process events supply TFT traits on the UE5 standalone TFT client.
- Augments are deliberately NOT consumed or shown (compliance, section 2).
- GEP CUTOVER PLAN: replace vision with GEP wherever GEP can supply the data
  (TFT traits today). Vision is KEPT for what GEP cannot cover: post-game review
  (PGR) and League Summoner's Rift / ARAM / Arena live coaching.

So the end state is: GEP for live TFT, vision for PGR and the League modes.

## 4. External state as of 2026-12-06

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
- Overwolf: app idea submitted and the $20 submission fee paid; Overwolf is
  AWAITING the Riot-approval screenshot before it proceeds / issues the Overwolf
  API key.
- rc-gep companion: BUILT (dev-mode). It is currently a bare bridge-style
  companion and MUST be reframed into a full desktop-window app per the section 2
  compliance envelope before it can ship publicly.
- Set 19 TFT trait gap: the 30/50 trait breakpoints are taken from patch notes;
  20 class traits still await CommunityDragon Set 19 data or a working TFT data
  key pull (RM-2144..RM-2147).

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
- [ ] On Riot approval, capture the Riot-approval screenshot and send it to
      Overwolf to unlock the Overwolf API key.
- [ ] Reframe rc-gep from a bridge into a full desktop-window ow-electron app
      (full window + Overwolf Ads in-window + IAB CMP) per section 2.
- [ ] Wire the GEP->vision cutover: GEP for live TFT traits, vision retained for
      PGR and League SR/ARAM/Arena.
- [ ] Close the Set 19 trait gap (RM-2144..RM-2147): pull the 20 class traits
      from CommunityDragon Set 19 or a working TFT key once available.
- [ ] Site polish: confirm the 404 page deploys, keep README.md and wrangler.toml
      out of the public asset set via .assetsignore.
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
