# Five tugs and an egg

Five tugboats tow a fried egg the size of an island across a bright sea; each tug is one skill.
The sea swells (three moments of one ocean, cross-faded, plus a cross swell), foam and smoke stream past, the egg heaves, the tugs bob and the yolk trembles. Loop: 14 s.

## Build

Needs Python with numpy, scipy, Pillow, Playwright (Chromium), fontTools, brotli and uharfbuzz.
`<work>` is any folder outside the repo; run `npm i --ignore-scripts @fontsource-variable/bricolage-grotesque` in it first.

1. `python egg.py <work>` grows the egg's height and colour maps.
2. `python shots.py <work> 0.7` path traces the egg, the tugs and their shadows (`trace.html`, own GLSL, no library).
3. `python build.py <work>` makes the sea and the foam, sets the type and writes `banner.svg`.
4. `python make_still.py` writes `still.webp`.

The motion is CSS inside the SVG. Every duration divides 14 s, and the sea layers repeat after a whole tile.
With reduced motion set, the picture stands still.

## Fonts and pictures

Bricolage Grotesque, SIL Open Font License 1.1, from `@fontsource-variable/bricolage-grotesque`; the words are outlines, no font file is embedded.
Every picture is computed by the scripts here; nothing comes from elsewhere.

5. `python shrink.py banner.svg ../hero.svg` re-encodes the big foam pictures and writes the banner that the README shows (`assets/readme/hero.svg`).

`OFL.txt` is the licence of the font. The old `make_readme_svgs.py` is gone; `skills.svg` and `install.svg` come from `make_skills_svg.py` and `make_install_svg.py`, both reading the sea, tug and type from `hero.svg` through `family.py`.
