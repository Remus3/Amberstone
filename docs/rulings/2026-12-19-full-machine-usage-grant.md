# Operator grant: full machine usage (2026-12-19, RC session 200)

Status: standing until the operator halts or narrows it in chat. Adjudicated by a
distinct adjudicator agent (FLEET-COMMON item 1); the call is taken now.

## The operator's words (chat, 2026-12-19, verbatim)

"continue autonomously full machine usage allowed with tools etc"

Given mid-session, right after a status report that listed the carried
operator-gated items. It adds to the 2026-12-05 autonomy grant
(`docs/rulings/2026-12-05-operator-autonomy-grant.md`) and to the 2026-12-06
desktop harness order (ADR-019); it lifts no limit those records keep.

## Reading

"Full machine usage ... with tools" is read as: this Legion machine is the
operator's to use fully for RC work. Narrow reading: it widens WHERE and HOW MUCH
the agents may work on this machine. It does not widen WHO may be spoken to or
WHAT may be published, spent or deleted. Words that are not in it (push, Riot,
money, credentials, frozen files, other repos) are not granted by it.

## Scope rulings

- Installs and tool use anywhere on this machine: GRANTED. pip, npm, winget,
  Playwright and browser builds, WSL packages, build tools, venvs, caches. This
  answers the halt boundary's "installs anywhere else still halt" and supersedes
  the hand-off line "installs only under the sidecar Tools dir". The sidecar
  `RC\Tools` dir stays the PREFERRED home (tidy, one place to audit), not a
  requirement. Still binding: tracked dependency pins stay hashed and recorded
  (Dependabot re-apply recipe, no bot merge); the third-party licence gate before
  lifting anything INTO the repo; no new autostart or boot / logon task (operator
  2026-10-25: services start on app launch, never at boot). Reverses if: the
  operator narrows it in chat, or an install is measured to break the dev
  runtime, in which case that install is undone and the location rule returns.
- Full CPU, RAM and disk for local work: GRANTED, including during a live game
  (already true since 2026-12-05). The kit gates are NOT an operator limit but a
  correctness mechanism, so they stay: suite gate slots and `--exclusive`, the
  RAM line before a whole suite, the 25 GB disk floor, and "lanes plus a whole
  suite must not overlap" (a drained box makes timing tests flake; RM-754,
  RM-737). Reverses if: MAIN changes a gate, or a gate is measured to refuse work
  the machine could carry (file a kit defect to MAIN, never edit the kit).
- Launching and restarting RC's own app and services: GRANTED. First launch on
  the landed code, `restart_trigger.txt`, DS `:8860` bounce, vision, dashboard,
  the launcher host, the lane rotator, cert regen, the desktop harness on windows
  RC launched. Still binding: `taskkill /F /PID`, never Stop-Process; no reboot
  (the 2026-12-05 limit stands; "machine usage" does not say reboot); never kill
  a process RC did not start. Reverses if: the operator narrows it in chat.
- Pushes: UNCHANGED. The /done push tier (one push at /done plus at most one
  mid-session push per hour) and the halt "any push whose diff can leak" stand. A
  pre-push sweep or identity refusal still halts; no sweep bypass without a fresh
  operator word. Why: a push moves bytes off the machine and is the one act this
  grant's words do not reach. Reverses if: the operator says push, or lifts the
  leak halt, in chat.
- League / Riot / Vanguard processes: STILL HALTED. Reading the Live Client API
  and screen capture of a game the operator is already playing stay as today.
  Starting, stopping, patching, installing or injecting into League, the Riot
  Client or Vanguard is not granted; ADR-020 (Overwolf's signed loader only, no
  self-authored injector) stands. Why: "tools" is a tooling word, and a Riot
  process is an account-risk act, not machine usage. Reverses if: the operator
  names Riot / League / Vanguard in a grant.
- Cross-repo pinned artifacts: STILL HALTED. `SHARED_SHA256`, `CHANNEL_PIN`, any
  grammar-pinned artifact, any write into a sibling tree other than the
  pre-authorised channel reply. Why: a joint act needs the siblings, not only
  this machine. Reverses if: MAIN orders a joint re-pin or the operator names it.
- Deleting irreplaceable data: STILL GATED. Recycle Bin only, say the method
  first, check for a consumer. The KEEP set (backup refs, bundles, stashes,
  `refs/backup/s197/`, the RM-2117 hold, riot.txt) is untouched. Disposable
  scratch, caches and build output the tools themselves create may be removed.
  Reverses if: the operator names a specific store for removal.
- Spending money or quota: NOT GRANTED. No purchase (code-signing cert, paid
  APIs, hosting). Headless spend stays inside the kit run cap and the
  `daily_usd_ceiling`; this grant does not raise either. Why: the words say
  machine, not budget. Reverses if: the operator sets a spend or raises a cap.
- Anything outside this machine: NOT GRANTED. GitHub settings, a Cloudflare site
  deploy, Overwolf and Riot contact, email, any third-party account. Credentials,
  OAuth and physical acts wait (FLEET-COMMON item 1). Reverses if: the operator
  grants the specific act, or supplies the credential.
- Frozen files: NOT GRANTED (not a machine-usage matter). The frozen list needs
  its own explicit approval; the s135 lesson stands (a frozen grant is scoped).
  Reverses if: the operator approves named frozen edits in chat.

## Carried operator-gated items

Format: `- item: verdict - why`. UNBLOCKED lines end with the concrete next action.

- (b) Overwolf signing env vars OW_CLI_EMAIL, OW_CLI_API_KEY, OW_BUILD_KEY: STILL-GATED - credentials only the operator holds.
- (c) Send the privacy and terms URLs to Overwolf DevRel: STILL-GATED - an outbound message to a third party.
- (d) Upload the social preview image in GitHub Settings: STILL-GATED - a GitHub account setting with no API, outside the machine.
- (e) Buy the code-signing certificate (RM-2167): STILL-GATED - money and an identity check.
- (f) Riot approvals 918925 / 918930, the screenshot to Overwolf, the Overwolf API key chain, TFT key 403: STILL-GATED - external parties decide; rc-gep wiring against mock data is not blocked and continues.
- (g) Q9 entity named in the footer copyright: STILL-GATED - a legal identity the agents cannot invent.
- (g) Q10 "Windows only, no macOS at launch": UNBLOCKED - adjudicated yes, claim only Windows (the claim that promises less is the safe one). Next: confirm site/ text says no macOS; Q/A stays open for the operator's confirm.
- (g) Q11 say the app is open source Apache-2.0: UNBLOCKED - adjudicated yes if LICENSE and NOTICE support it for what ships. Next: read LICENSE and NOTICE against the packaged payload, then edit the site/ text locally; no deploy.
- (g) Q12 show the in-game plan panel to Riot reviewers now or after approval: STILL-GATED - a communication to Riot; Ruling C (Q8 NO) shows the operator holds this line.
- (h) RM-2171 supervisor install-dir writes (frozen): STILL-GATED - frozen files need their own word.
- (i) RM-2170 WA9 part B coordinated frozen set: STILL-GATED - frozen, and it moves with RM-2171.
- (j) Save the say-it-once rubric as an agent: UNBLOCKED - adjudicated yes; a Tier-0 file with a pinned model and effort (AGENT PINS). Next: recover the rubric text from the s185 hand-off (`git show fecce9a291:RC-NEXT-SESSION.txt`) or its s185 note; if no text is recoverable, drop the item, never invent one.
- (k) Cert regen at the next app launch: UNBLOCKED - local app and trust-store work. Next: run `tools/regen_rc_cert.ps1` at the first launch (NEXT ACTION 1a); a trust-store dialog that needs a physical click is the one residual wait.
- (l) Main branch protection `enforce_admins` / the "Bypassed rule violations" print: UNBLOCKED - adjudicated: leave it as is, no change. Why: the required check runs after the push, so enforcing it on admins would refuse every push. Next: none; record in the hand-off. Reverses if: MAIN ships a pre-push identity check, or the operator asks to tighten.
- (m) DS halt, lift S144_DS_STOP so the ds lane runs again: UNBLOCKED - "continue autonomously" after the status that listed the question reads as yes; six lanes already run inside the same caps, and a stop file is reversible. Next: move `S144_DS_STOP` to the Recycle Bin, read the rotator driver for per-lane stop handling (restart only by the DRAIN relaunch line, never while a whole suite runs); watch the 120-run cap with a seventh lane. Reverses if: the operator says halt DS, or the run cap or the ceiling is hit.
- RM-2154 Q1 / Q5 ad size and rail gap: UNBLOCKED - adopt the builder's 400x600 (fills the rail gap; one UI constant), provisional. Next: set it, run the UI fixture audit, leave the Q/A open.
- RM-2154 Q2 restore average placement in the Comp Book: STILL-GATED - the row reserves look and feature Q/A for the operator in chat.
- RM-2154 Q3 Comp Book lines built from lobby opponents' boards: STILL-GATED - an own-data-only policy question with Riot rules behind it.
- RM-2154 Q4 closest-Comp-Book-line in the post-game review: STILL-GATED - feature scope reserved for the operator Q/A.
- RM-2154 Q6 rc-gep README says never packaged: UNBLOCKED - adjudicated: the public-app spec governs, the README is stale. Next: fix `rc-gep/README.md` to match `docs/AMBERSTONE_PUBLIC_APP.md` (Tier-0).
- RM-2154 Q7 npm install of ow-electron in rc-gep: UNBLOCKED - installs are granted anywhere. Next: install under the sidecar `RC\Tools` dir, launch rc-gep for a real window with no game; stop at any Overwolf login or API key (items b, f).
- RM-2155 amberstone.lol site deploy: STILL-GATED - a deploy to a third-party host; the live site is independent of the push.
- P10 untracked agent6 reports and proposals: UNBLOCKED - already acted: the four items were committed in `1dadb2fc26` (2026-12-14), so the hand-off line is stale. Next: drop P10 from the hand-off at /done; AGENT6 F1 (push-connect send timeout, proposal l02) is plain engineering, re-probe on the landed code.
- Other standing BLOCKED-OPERATOR rows (ASKS 24, ASKS 53, RM-603, RM-681 attended calls, RM-2110 bundles): STILL-GATED - not re-read in depth here; their gates (frozen files, API quota, irreplaceable bundles) are none of the things this grant names.

Tally: 24 lines; UNBLOCKED 10; STILL-GATED 14.

## Also unblocked by the scope (not an operator ask)

- RM-2225 dev Playwright 1.59.0 vs the CI pin 1.66.0: install the pinned Playwright and its Chromium build in the dev env (or a venv), re-run the width tests under it, then RM-2228. Next: do it now; keep the CI pin as the authority.

## Reverses if

The operator halts or narrows this grant in chat; or MAIN rules otherwise in a
note that matches its outbox copy by SHA-256 (FLEET-COMMON item 6).
