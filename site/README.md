# Amberstone public site

The public marketing and legal site for Amberstone, a free desktop companion
app for League of Legends and Teamfight Tactics. This is the site Riot Games
and Overwolf review for their respective approvals: it carries the product
description, a Terms of Service, and a Privacy Policy. It is NOT the RC
dashboard (that lives in `web/`). This directory is self-contained static
HTML and CSS with no build step.

## Files

- `index.html` - landing page: two-column hero with an app-window mockup, trust strip, alternating feature rows, how-it-works steps, fair-play limits, CTA band.
- `features.html` - full feature list, pinned-plan mockup, and the policy MUST-NOT / allowed lists (`#limits`).
- `download.html` - release status, at-a-glance spec (mirrors the Overwolf listing fields), install / update / uninstall.
- `faq.html` - FAQ (no-JS `<details>` accordion): general, fair play, data, ads, help.
- `support.html` - contact, bug-report checklist, privacy and security requests.
- `privacy.html` - privacy policy DRAFT (operator must review before go-live); includes a "This website" section.
- `terms.html` - Terms of Service / EULA DRAFT (operator must review before go-live).
- `404.html` - not-found page; uses root-absolute paths so it renders at any depth.
- `style.css` - shared stylesheet (no web fonts, no CDN, no JS anywhere on the site).

The product visuals are HTML/CSS mockups with sample data, labelled
"Illustrative mockup" in their captions; swap in real app captures once
RM-2154 produces them. The Riot disclaimer lives in every page footer,
directly above the copyright line.
- `favicon.svg` - favicon; a generated copy of `assets/brand/amberstone-icon-small.svg` (edit the source, then run `python tools/build_icons.py`).
- `riot.txt` - Riot domain-verification file (placeholder; see below).
- `wrangler.toml` - Cloudflare Pages project config (no secrets).
- `.assetsignore` - keeps README/config out of the deployed asset set.
- `.gitignore` - keeps the deploy token and local tooling out of git.

## Placeholders to substitute before go-live

Every occurrence is intentional and must be replaced by a later step.

1. `amberstone.lol` - the real custom domain (being purchased). Appears in:
   - `index.html` footer `mailto:` (support email host).
   - `features.html` footer `mailto:`.
   - `privacy.html` - "Who we are" paragraph, Contact section, and footer `mailto:`.
   - `terms.html` - "Acceptance" section, Contact section, and footer `mailto:`.
   - this README.
   Replace with the chosen domain (for example the support address
   `support@<domain>`). If launching on the free `amberstone.pages.dev`
   subdomain first, use a working support mailbox the operator controls.

2. `<RIOT_VERIFY_TOKEN>` - the Riot domain-ownership token. Appears in:
   - `riot.txt` (the only functional occurrence).
   The real value is issued by the Riot developer portal at submission time.
   Paste the exact string Riot provides into `riot.txt` (one line, no extra
   whitespace), redeploy, then confirm "verified" in the portal. NOTE: the
   repo root already has a `riot.txt` with a real-looking value - that file
   is outside this site and is not what Cloudflare Pages serves; the file
   Riot checks is the one deployed from here at `https://<domain>/riot.txt`.

## Deploy to Cloudflare Pages

Prereqs (operator, one time): a Cloudflare account, and a scoped API token
with "Account > Cloudflare Pages: Edit" (add "Zone > DNS: Edit" only if
binding a custom domain). wrangler is already present on Legion (4.171.0 via
`npx wrangler`).

The deploy token is NEVER committed. Supply it through the environment:

    # PowerShell
    $env:CLOUDFLARE_API_TOKEN = "<scoped-pages-token>"
    $env:CLOUDFLARE_ACCOUNT_ID = "<account-id>"   # not secret, but needed

Create the project once, then deploy:

    npx wrangler@4 pages project create amberstone
    npx wrangler@4 pages deploy site --project-name amberstone

(Or from inside `site/`: `npx wrangler@4 pages deploy . --project-name amberstone`.)

Read back the deployed `*.pages.dev` URL and confirm HTTPS 200 on `/`,
`/features.html`, `/download.html`, `/faq.html`, `/support.html`,
`/privacy.html`, `/terms.html`, and `/riot.txt`.

The FIRST public deploy is a gated act under the RC halt boundary (public
bytes leave the tree): it needs the operator's token and an explicit "go".
This build agent did NOT deploy. Subsequent redeploys can be treated like a
routine push.

## Custom domain (optional, after first deploy)

Bind `amberstone.lol` in the Cloudflare dashboard (Pages project >
Custom domains) or via the API if the token carries DNS:Edit. DNS is
automatic on a Cloudflare-managed zone. A bare `amberstone.pages.dev` is
likely sufficient for the Riot and Overwolf reviews; a custom domain is a
professionalism upgrade, not a hard launch requirement.

## Local validation

A stdlib-only checker lives in the session scratchpad (link resolution,
well-formedness, ASCII, disclaimer presence). To re-run against this dir:

    python -I <scratchpad>/s182_check_site.py site

No framework, no node_modules required to view the site - open any
`*.html` directly in a browser.
