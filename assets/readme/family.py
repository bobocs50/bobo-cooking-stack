"""Shared look of the three README pictures: the banner's sea, its tugboats, its type (Bricolage Grotesque as outlines).

Needs Pillow, fontTools, uharfbuzz, brotli and the font: npm i --ignore-scripts @fontsource-variable/bricolage-grotesque
Everything here is taken from the banner's own svg (its sea tile, its foam, one tug), nothing comes from elsewhere.
"""
import re, io, base64, html, pathlib
from PIL import Image
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
import uharfbuzz as hb

LOOP = 28          # seconds; the banner's loop is 14, these are calmer. Every duration divides it.
TILE = 840         # width of the sea tile, it repeats after exactly this many px
NAVY = "#04185c"   # the banner's deep blue, for glass panels
GLASS = "#06235f"
FOAM = "#e9fbff"
SUN = "#ffc933"    # yolk
ROPE = "#f3dca8"

def load_assets(banner_svg):
    """-> dict of data: uris from the banner: sea (840x520 tile), foam (900x520 sparkle, tiles diagonally), tug (110x82.5, bow left)."""
    s = pathlib.Path(banner_svg).read_text()
    im = {m.group(1): m.group(2) for m in re.finditer(r'<image id="(\w+)"[^>]*?href="data:image/webp;base64,([A-Za-z0-9+/=]+)"', s)}
    tug = re.findall(r'<g class="t"[^>]*><image [^>]*?href="data:image/webp;base64,([A-Za-z0-9+/=]+)"', s)[0]
    def re_enc(b64, q):
        o = io.BytesIO(); Image.open(io.BytesIO(base64.b64decode(b64))).save(o, "WEBP", quality=q, method=6)
        return "data:image/webp;base64," + base64.b64encode(o.getvalue()).decode()
    return dict(sea=re_enc(im["sai"], 72), foam="data:image/webp;base64," + im["wi"], tug="data:image/webp;base64," + tug)

# ---- type: outlines, so no font is embedded and no font is needed
_fonts = {}
def face(font_dir, wght=500, opsz=24, wdth=100):
    k = (wght, opsz, wdth)
    if k not in _fonts:
        f = TTFont(pathlib.Path(font_dir) / "bricolage-grotesque-latin-standard-normal.woff2")
        f = instantiateVariableFont(f, {"wght": wght, "opsz": opsz, "wdth": wdth}); f.flavor = None
        b = io.BytesIO(); f.save(b); _fonts[k] = (f, hb.Font(hb.Face(b.getvalue())))
    return _fonts[k]

def text(s, size, x, y, fc, track=0.0, anchor=0.0):
    """Outline path d of s, baseline at y, left at x (anchor .5 centres, 1 right-aligns). Returns (d, width)."""
    f, hf = fc
    b = hb.Buffer(); b.add_str(s); b.guess_segment_properties(); hb.shape(hf, b)
    k = size / f["head"].unitsPerEm; gs = f.getGlyphSet(); order = f.getGlyphOrder()
    pen = SVGPathPen(gs, lambda v: f"{v:.2f}".rstrip("0").rstrip("."))
    wd = sum(p.x_advance * k + track for p in b.glyph_positions) - track
    cx = 0; x -= wd * anchor
    for i, p in zip(b.glyph_infos, b.glyph_positions):
        gs[order[i.codepoint]].draw(TransformPen(pen, (k, 0, 0, -k, x + cx + p.x_offset * k, y))); cx += p.x_advance * k + track
    return pen.getCommands(), wd

def words(s, size, x, y, fc, fill, track=0.0, anchor=0.0, extra=""):
    """A <path> of the words; returns (svg, width)."""
    d, w = text(s, size, x, y, fc, track, anchor)
    return f'<path fill="{fill}" d="{d}"{(" " + extra) if extra else ""}/>', w

# ---- the sea: one swell of the banner, drifting left, foam sparkle drifting down-left, the banner's blue veil on top
def sea_css():
    return (f"@keyframes sw{{to{{transform:translateX(-{TILE}px)}}}}.sw{{animation:sw {LOOP}s linear infinite}}"
            f"@keyframes fo{{to{{transform:translate(-900px,520px)}}}}.fo{{animation:fo {LOOP}s linear infinite}}")

def sea(A, W, H, r=14):
    """Defs + group that fill a W x H rounded picture with the banner's sea. Put the group first in the picture."""
    nx = -(-W // TILE) + 1; ny = -(-H // 520) + 1
    sea_uses = "".join(f'<use href="#seai" x="{TILE*i}" y="{520*j}"/>' for j in range(ny) for i in range(nx) if (i, j) != (0, 0))
    fo_uses = "".join(f'<use href="#foami" x="{900*i}" y="{520*j}"/>' for j in range(-1, ny + 1) for i in range(-1, -(-W // 900) + 2) if (i, j) != (0, 0))
    defs = (f'<clipPath id="clip"><rect width="{W}" height="{H}" rx="{r}"/></clipPath>'
            f'<image id="seai" width="{TILE}" height="520" preserveAspectRatio="none" href="{A["sea"]}"/>'
            f'<image id="foami" width="900" height="520" preserveAspectRatio="none" href="{A["foam"]}"/>'
            '<linearGradient id="veil" x2="0" y2="1"><stop offset="0" stop-color="#04185c" stop-opacity=".62"/>'
            '<stop offset=".5" stop-color="#05308f" stop-opacity=".22"/><stop offset="1" stop-color="#0a6fd0" stop-opacity="0"/></linearGradient>')
    g = (f'<g clip-path="url(#clip)"><g class="sw"><use href="#seai"/>{sea_uses}</g>'
         f'<g opacity=".55"><g class="fo"><use href="#foami"/>{fo_uses}</g></g>'
         f'<rect width="{W}" height="{H}" fill="url(#veil)"/></g>')
    return defs, g

def tug(A, x, y, w=110, flip=False, cls="", delay=0.0):
    """One of the banner's tugboats (bow to the left) with its bob; x,y = top-left of its picture, w = width."""
    h = w * 0.75
    return (f'<g class="bob" style="animation-delay:-{delay:.2f}s"><image x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" href="{A["tug"]}"/></g>')

def bob_css():
    return f"@keyframes bob{{0%,100%{{transform:translateY(-1.3px) rotate(-1.5deg)}}50%{{transform:translateY(1.3px) rotate(1.5deg)}}}}.bob{{animation:bob 3.5s ease-in-out infinite;transform-box:fill-box;transform-origin:50% 75%}}"

REDUCED = "@media (prefers-reduced-motion:reduce){*{animation-play-state:paused!important}}"
