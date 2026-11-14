# Skins and chromas (s156 S4)

Status: data layer + read-only route shipped; no dashboard surface reads the route yet. Open follow-ups, all in ROADMAP: RM-2058 (skins UI), RM-2059 (`docs/API.md` row for the route), RM-2060 (nothing calls `refresh_cdragon_cache`, so the chroma cache only fills by hand), RM-2061 (the LCU selected-skin shapes are unprobed live). Nothing outside `core/skins.py` and the route calls the reader functions.

## What a coaching dashboard gains

- Champ-select: show the selected skin name (and chroma, when the LCU reports one) next to the pick.
- Home hero: use the splash of the skin the player actually selected instead of the default splash.
- Pool panel: skin count per champion ("Ahri, 104 skins") as a cheap familiarity / ownership hint.

None of this changes coaching numbers; it is presentation only.

## Sources and refresh

- DDragon `champion_detail/<Champ>.json` `skins[]` (`id`, `num`, `name`, `chromas` flag). Local, gitignored mirror under `data/meta_build/ddragon/<patch>/`, refreshed by `tools/ddragon_mirror_refresh.py` with each patch. `core/skins.skins_for(champion)`.
- CommunityDragon `skins.json` (chroma lists). Optional, fetched on demand by `core.skins.refresh_cdragon_cache()` (no caller yet, RM-2060) into gitignored `data/cache/cdragon_skins.json`; only `id -> {name, chromas[{id, name}]}` is kept, art paths are dropped. Atomic write through `core.polled_json`, 15 s timeout, https only (a redirect that leaves https is refused), body capped at 64 MiB, returns False on any failure and leaves the existing cache untouched (a document with no usable row never replaces it with `{}`). `core/skins.chromas_for(skin_id)`.
- LCU champ-select session (`myTeam[].selectedSkinId`) or skin-carousel list. `core/skins.selected_skin_from_lcu(payload)`.

Missing data degrades to empty lists / None; nothing raises on data problems (pinned by `tests/test_skins_s156.py` and `tests/test_skins_hardening_s144t640.py`). A champion slug is 1-40 ASCII letters / digits; a skin or chroma id is a positive int or an ASCII-digit string; a selected skin is read only for the local cell id, never another player's row.

## Route

`GET /api/skins?champion=<Slug>[&skin=<id>]` (`dashboard/routes_skins.py`): always 200, `{champion, count, skins[], chromas[]}`. `count` excludes the default skin (num 0). Names and numeric ids only. `champion` echoes the slug only when it is a valid slug (else ""), and `chromas` is filled only when `skin` is the plain decimal id of a skin in that champion's `skins[]`.

## Licence note

Skin names, ids and chroma lists are Riot data used under Riot's developer terms (see `NOTICE`). Splash and chroma art is fetched at runtime from Riot / CommunityDragon CDNs for display and is NEVER committed: the repo is public Apache-2.0 and Riot art is not ours to relicense. Tests use small synthetic fixtures only.
