# Amberstone brand assets

Provenance: RC-original, authored s185 (2026-12-08). Pure vector geometry drawn
for this repo: no fonts, no text, no raster sources, nothing traced from anyone
else's art, and no Riot, League of Legends or TFT marks. Licensed with the repo
(Apache-2.0).

The icon is a faceted amber stone seen from above: a pointy-top hexagon with a
hexagonal table, six crown facets lit from the upper left, and one glint on the
table, on a dark rounded-square field.

## Files and which size each feeds

- `amberstone-icon.svg` - master, `viewBox="0 0 1024 1024"`. Feeds every raster
  of 32 px and up.
- `amberstone-icon-small.svg` - hand-tuned variant, `viewBox="0 0 64 64"`, on a
  4-unit grid (pixel-aligned at 16 px), the stone enlarged inside the field, no
  rim and no glint. Feeds 16, 20 and 24 px, and is the favicon.
- `png/amberstone-<n>.png` - n = 16, 32, 48, 64, 128, 256, 512, 1024
  (16 from the small variant, the rest from the master).
- `rc-shell/assets/icon.ico` - 16, 20, 24, 32, 40, 48, 64, 128, 256
  (16 to 24 from the small variant; the 256 frame is PNG-compressed).
- `site/favicon.svg` and `rc-gep/renderer/favicon.svg` - byte copies of
  `amberstone-icon-small.svg` (shown at 16 to 30 CSS px).

Every output is generated: edit the SVGs here, then run
`python tools/build_icons.py` (it documents the rasteriser, its version and its
tools-venv location in its header). Never hand-edit a generated file.

## Palette

- `#16130e` field (dark)
- `#3a2c18` field rim (master only)
- `#ffd27a` upper-left facet
- `#ffc14d` upper-right facet
- `#f0a830` left facet
- `#e89a26` right facet
- `#d98b1f` lower-left facet
- `#b8691a` lower-right facet (shadow)
- `#f5b23a` table
- `#ffe3a3` glint (master only)
