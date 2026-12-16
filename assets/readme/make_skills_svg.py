"""Writes skills.svg: the five skills as a list of glass panels on the banner's sea, a banner tug at each name,
beside one stage where their scenes take turns (compact: 900x640, readable on a phone).

    python3 make_skills_svg.py [<banner.svg> [<out_dir> [freeze_seconds]]]

Needs what family.py needs (Pillow, fontTools, uharfbuzz, brotli, the Bricolage Grotesque font).
Set FONT_DIR to the folder with the font files (default: ./node_modules/@fontsource-variable/bricolage-grotesque/files; npm i --ignore-scripts @fontsource-variable/bricolage-grotesque).
With freeze_seconds every animation is paused at that second of the loop, for single frames.
Without motion (prefers-reduced-motion) the stage holds the first scene, finished, and the list stays as it is.
"""
import os, sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from family import *

HERE = pathlib.Path(__file__).parent
BANNER = sys.argv[1] if len(sys.argv) > 1 else str(HERE / "hero.svg")
OUT = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else HERE
FREEZE = float(sys.argv[3]) if len(sys.argv) > 3 else None
FONT_DIR = os.environ.get("FONT_DIR", "node_modules/@fontsource-variable/bricolage-grotesque/files")

A = load_assets(BANNER)
def _lower(uri, q):   # the sea sits under glass here: a lighter encoding of the same tile keeps the file small
    im = Image.open(io.BytesIO(base64.b64decode(uri.split(",")[1]))); o = io.BytesIO(); im.save(o, "WEBP", quality=q, method=6)
    return "data:image/webp;base64," + base64.b64encode(o.getvalue()).decode()
A["sea"] = _lower(A["sea"], 58)
F_TITLE, F_NAME, F_BODY = face(FONT_DIR, 720, 96), face(FONT_DIR, 700, 24), face(FONT_DIR, 500, 24)
F_LAB = face(FONT_DIR, 600, 24)
W = 900
INK = "#ffffff"
DIM = "#9fd4ff"           # quiet lines, light enough on the glass
GLASSFILL = f'fill="{NAVY}" fill-opacity=".8" stroke="{FOAM}" stroke-opacity=".3" stroke-width="1.5"'

# ---- animation: every drawing is finished in the plain svg; a class replays it on the loop
CSS = []
_seen = {}
LOOP = 22                          # seconds the scenes' loop takes on screen; the times below are in the old 42 s units and are squeezed to it
L = 42                              # the scenes' loop: one at a time needs more time than the sea's 28 s
T = [0.8, 9.2, 17.6, 26.0, 34.4]   # when each scene starts on the stage; it is wiped 0.9 s before its turn comes round again
EASE = "cubic-bezier(.45,0,.25,1)"

def anim(sc, t_in, frm, shown, dur=0.6, exit=None, kind="pop"):
    """-> class. Finished at rest; at the loop: wiped before T[sc], plays at t_in, holds (or exits), wiped again."""
    r = T[sc] - 0.9; wipe = 0.45
    if sc == 0: r = L - 1.0
    pts = []
    if kind == "draw":
        enter = [(t_in - 0.01, frm), (t_in, frm.replace("opacity:0", "opacity:1")), (t_in + dur, shown)]
    else:
        enter = [(t_in, frm), (t_in + dur, shown)]
    held = shown
    mid = []
    if exit:
        mid = [(exit[0], shown), (exit[0] + exit[2], exit[1])]; held = exit[1]
    pts = enter + mid + [(r, held), (r + wipe, frm)]
    pts.sort(key=lambda p: p[0])
    if r > t_in: start = frm      # sc 0: the wipe comes late in the loop
    else: start = held
    pts = [(0, start)] + pts + [(L, pts[-1][1])]
    key = tuple(pts)
    if key in _seen: return _seen[key]
    n = f"a{len(_seen)+1}"; _seen[key] = f"k {n}"
    body = "".join(f"{t/L*100:.3f}%{{{c}}}" for t, c in pts)
    CSS.append(f"@keyframes {n}{{{body}}}.{n}{{animation-name:{n}}}")
    return _seen[key]

def pop(sc, t, dy=10, dur=0.6, **kw):
    return anim(sc, t, f"opacity:0;transform:translateY({dy}px)", "opacity:1;transform:translateY(0)", dur, **kw)
def zoom(sc, t, dur=0.5):
    return anim(sc, t, "opacity:0;transform:scale(.6)", "opacity:1;transform:scale(1)", dur)
def draw(sc, t, dur=0.7):
    return anim(sc, t, "stroke-dashoffset:1;opacity:0", "stroke-dashoffset:0;opacity:1", dur, kind="draw")

def travel(sc, t, dx, dy, dur=1.2):
    """A small paper that goes dx,dy and is gone; invisible when nothing moves."""
    r = T[sc] - 0.9 if sc else L - 1.0
    pts = [(0, "opacity:0;transform:translate(0,0)"), (t, "opacity:0;transform:translate(0,0)"), (t + 0.25, "opacity:1;transform:translate(0,0)"),
           (t + dur - 0.25, f"opacity:1;transform:translate({dx:g}px,{dy:g}px)"), (t + dur, f"opacity:0;transform:translate({dx:g}px,{dy:g}px)"), (L, "opacity:0;transform:translate(0,0)")]
    key = tuple(pts)
    if key in _seen: return _seen[key]
    n = f"a{len(_seen)+1}"; _seen[key] = f"k {n}"
    CSS.append(f"@keyframes {n}{{{''.join(f'{t/L*100:.3f}%{{{c}}}' for t, c in pts)}}}.{n}{{animation-name:{n}}}")
    return _seen[key]

# ---- small drawing helpers
import re
def w(s, size, x, y, fc, fill=INK, **kw):
    out = words(s, size, x, y, fc, fill, **kw)[0]   # one decimal is enough at these sizes, and keeps the file small
    return re.sub(r"-?\d+\.\d+", lambda m: f"{float(m.group()):.1f}".rstrip("0").rstrip("."), out)
def width(s, size, fc, track=0): return text(s, size, 0, 0, fc, track)[1]

def wrap(s, size, maxw, fc):
    lines, cur = [], ""
    for wd in s.split():
        t = (cur + " " + wd).strip()
        if width(t, size, fc) <= maxw or not cur: cur = t
        else: lines.append(cur); cur = wd
    return lines + [cur]

def check(x, y, r, cls="", fill=SUN):
    return (f'<g class="{cls} bx"><circle cx="{x}" cy="{y}" r="{r}" fill="{fill}"/>'
            f'<path d="M{x-r*.45:.1f} {y+r*.02:.1f}l{r*.3:.1f} {r*.32:.1f} {r*.6:.1f}-{r*.66:.1f}" fill="none" stroke="{NAVY}" stroke-width="{max(2.4, r*.24):.1f}" stroke-linecap="round" stroke-linejoin="round"/></g>')

def paper(x, y, fill, cls):
    return (f'<g class="{cls}" style="opacity:0"><rect x="{x-11}" y="{y-14}" width="22" height="28" rx="4" fill="{fill}"/>'
            f'<path d="M{x-6} {y-6}h12M{x-6} {y}h12M{x-6} {y+6}h7" stroke="{NAVY}" stroke-width="2.4" stroke-linecap="round"/></g>')

def drawn(d, col, sw=3.2, cls="", extra=""):
    return f'<path class="{cls}" d="{d}" fill="none" stroke="{col}" stroke-width="{sw}" stroke-linecap="round" stroke-linejoin="round" pathLength="1" stroke-dasharray="1" {extra}/>'

def terminal(x, y, ww, hh, cls=""):
    """A terminal window: frame, the > prompt and a cursor, in the colours of the family."""
    s = min(ww, hh * 1.4)
    return (f'<g class="{cls}"><rect x="{x}" y="{y}" width="{ww}" height="{hh}" rx="{hh*.14:.1f}" fill="{NAVY}" fill-opacity=".9" stroke="{FOAM}" stroke-width="3"/>'
            f'<path d="M{x+ww*.2:.1f} {y+hh*.3:.1f}l{ww*.14:.1f} {hh*.2:.1f} -{ww*.14:.1f} {hh*.2:.1f}M{x+ww*.46:.1f} {y+hh*.72:.1f}h{ww*.28:.1f}" fill="none" stroke="{SUN}" stroke-width="{max(3, hh*.07):.1f}" stroke-linecap="round" stroke-linejoin="round"/></g>')

def wobbly(x, y, bw, bh):
    return (f"M{x+5} {y+4}Q{x+bw/2} {y-2} {x+bw-4} {y+5}Q{x+bw+2} {y+bh/2} {x+bw-5} {y+bh-3}"
            f"Q{x+bw/2} {y+bh+3} {x+4} {y+bh-4}Q{x-3} {y+bh/2} {x+6} {y+3}")

# ---- the picture: a list of the five on the left, one stage on the right where their scenes take turns
LX, LW, RH, RG, Y0 = 30, 270, 72, 8, 112          # list panels
SX, SW = LX + LW + 16, 900 - 30 - (LX + LW + 16)      # the stage
SH = 5 * RH + 4 * RG
SCALE = 1.12                                          # scenes are drawn in a 470 x 242 box, a little larger here
SKILLS = [
    ("glendonize", "You check proof, not code."),
    ("grilling", "Nothing gets built by guess."),
    ("whiteboard", "You draw, Claude reads it back."),
    ("firstclaude", "One session, a whole crew."),
    ("firstboat", "The same crew on rented machines. Their work comes back, the boats go."),
]
H = Y0 + SH + 24
body = []
body.append(w("WHAT EACH SKILL DOES", 44, 40, 62, F_TITLE, INK, track=1.2))
body.append(w("Five Claude Code skills for building real software with AI agents.", 26, 40, 96, F_BODY, FOAM))
body.append(f'<rect x="{SX}" y="{Y0}" width="{SW}" height="{SH}" rx="22" {GLASSFILL}/>')

for i, (name, cap) in enumerate(SKILLS):
    px, py = LX, Y0 + i * (RH + RG)
    t0 = T[i]
    on = anim(i, t0 - 0.3, "opacity:0", "opacity:1", 0.5, exit=(T[i + 1] - 1.4 if i < 4 else L - 1.6, "opacity:0", 0.4))
    hide = "" if i == 0 else " rmh"      # without motion only the first scene is on the stage
    body.append(f'<rect x="{px}" y="{py}" width="{LW}" height="{RH}" rx="20" {GLASSFILL}/>')
    body.append(f'<g class="{on}{" rms" if i == 0 else hide}" style="opacity:0"><rect x="{px}" y="{py}" width="{LW}" height="{RH}" rx="20" fill="{SUN}" fill-opacity=".12" stroke="{SUN}" stroke-width="3"/>'
                f'<path d="M{px+LW+3} {py+RH/2-9}l9 9-9 9" fill="{SUN}"/></g>')
    body.append(f'<g transform="translate({px+8} {py+9}) scale(.66)"><use href="#tugi" class="bob" style="animation-delay:-{i*.7:.1f}s"/></g>')
    body.append(w(name, 30, px + 92, py + RH / 2 + 10, F_NAME, INK))
    stage = []
    for j, ln in enumerate(wrap(cap, 28, SW - 46, F_BODY)):
        stage.append(w(ln, 28, SX + 28, Y0 + 46 + j * 36, F_BODY, FOAM))
    scene = []; sx, sy = 0, 0
    sc = scene.append
    if i == 0:   # notes, checks, harness; the code cites D-014; the shield
        groups = [("notes", ["AGENTS.md", "decision log"]), ("checks", ["drills", "boundary checks"]), ("harness", ["push pipeline", "guards"])]
        for g, (title, items) in enumerate(groups):
            gy = sy + 17 + g * 88; ts = t0 + 0.2 + g * 0.9
            sc(f'<g class="{pop(0, ts, 8)}">' + w(title.upper(), 21, sx, gy, F_NAME, SUN, track=2.2) +
               f'<path d="M{sx+2} {gy+13}v{46}" stroke="{ROPE}" stroke-width="3" stroke-linecap="round" opacity=".6"/></g>')
            for k, it in enumerate(items):
                sc(f'<g class="{pop(0, ts + 0.15 + k * 0.2, 8)}">' + w(it, 24, sx + 16, gy + 27 + k * 25, F_BODY, INK) + "</g>")
        fx, fy = sx + 330, sy + 10
        sc(f'<path d="M{fx} {fy}h54l18 18v68h-72z" fill="{NAVY}" fill-opacity=".9" stroke="{FOAM}" stroke-width="3" stroke-linejoin="round"/>'
           f'<path d="M{fx+10} {fy+22}h26M{fx+10} {fy+76}h40" stroke="{DIM}" stroke-width="3" stroke-linecap="round"/>' + w("D-014", 20, fx + 10, fy + 55, F_NAME, SUN))
        sc(drawn(f"M{fx-6} {fy+48}c-26 0 -30 22 -52 36m10 -2l-11 3 4-11", ROPE, 3.5, draw(0, t0 + 1.9, 0.7)))
        shx, shy = sx + 360, sy + 168
        shield = "M0-38l36 13v26c0 22-15 38-36 46-21-8-36-24-36-46v-26z"
        sc(f'<g transform="translate({shx} {shy})"><path d="{shield}" fill="{NAVY}" fill-opacity=".9" stroke="{DIM}" stroke-width="3.5" stroke-linejoin="round" transform="scale(.62)"/></g>')
        sc(f'<g transform="translate({shx} {shy})"><g class="{zoom(0, t0 + 3.0)} bx"><path d="{shield}" fill="{SUN}" fill-opacity=".18" stroke="{SUN}" stroke-width="3.5" stroke-linejoin="round" transform="scale(.62)"/>'
           f'<path d="M-13 3l9 10 17-21" fill="none" stroke="{SUN}" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"/></g></g>')
    elif i == 1:   # decision tree
        cx = sx + 240; ry, y1, y2 = sy + 38, sy + 120, sy + 200
        nodes = [(cx - 80, y1, cx, ry), (cx - 150, y2, cx - 80, y1), (cx - 10, y2, cx - 80, y1), (cx + 90, y1, cx, ry), (cx + 90, y2, cx + 90, y1)]
        for nx, ny, fx, fy in nodes:
            m = (fy + ny) / 2
            sc(f'<path d="M{fx} {fy+(15 if fy==ry else 18)}C{fx} {m:g} {nx} {m:g} {nx} {ny-18}" fill="none" stroke="{DIM}" stroke-width="3"/>')
        sc(f'<rect x="{cx-72}" y="{ry-20}" width="144" height="40" rx="20" fill="{SUN}" fill-opacity=".2" stroke="{SUN}" stroke-width="3"/>' + w("outcome", 25, cx, ry + 9, F_LAB, INK, anchor=.5))
        for k, (nx, ny, _, _) in enumerate(nodes):
            t = t0 + 0.4 + k * 0.7
            sc(f'<circle cx="{nx}" cy="{ny}" r="19" fill="{NAVY}" fill-opacity=".9" stroke="{DIM}" stroke-width="3" stroke-dasharray="5 6"/>')
            sc(f'<g class="{anim(1, t, "opacity:1", "opacity:0", 0.4)}">' + w("?", 26, nx, ny + 9, F_NAME, FOAM, anchor=.5) + "</g>")
            sc(check(nx, ny, 19, zoom(1, t + 0.1)))
    elif i == 2:   # whiteboard
        sc(f'<rect x="{sx}" y="{sy+2}" width="470" height="{238}" rx="16" fill="{FOAM}" fill-opacity=".07" stroke="{FOAM}" stroke-opacity=".3" stroke-width="2"/>')
        bw, bh = 150, 60
        boxes = [(sx + 28, sy + 30, "form"), (sx + 292, sy + 30, "validate"), (sx + 165, sy + 146, "charge")]
        arrows = [f"M{sx+186} {sy+60}q42 -8 84 1m-14 -12l15 12 -16 11", f"M{sx+372} {sy+96}c4 28 -40 40 -70 50m4 -17l-6 18 18 2"]
        t = t0 + 0.3
        for k, (x, y, lab) in enumerate(boxes):
            sc(drawn(wobbly(x, y, bw, bh), SUN, 4, draw(2, t, 0.8)))
            sc(f'<g class="{pop(2, t + 0.6, 6)}">' + w(lab, 29, x + bw / 2, y + 41, F_LAB, INK, anchor=.5) + "</g>")
            t += 1.0
            if k < 2:
                sc(drawn(arrows[k], ROPE, 4, draw(2, t, 0.6))); t += 0.6
    elif i == 3:   # one terminal hands tasks to three and gets reports back
        cx = sx + 240; ty, cy = sy + 8, sy + 136
        crew = [cx - 150, cx, cx + 150]
        for x in crew:
            sc(f'<path d="M{cx} {ty+78}L{x} {cy}" stroke="{ROPE}" stroke-width="3" stroke-dasharray="3 9" stroke-linecap="round" opacity=".8"/>')
        sc(terminal(cx - 74, ty, 148, 78))
        for x in crew: sc(terminal(x - 52, cy, 104, 66))
        for k, x in enumerate(crew):
            dx, dy = x - cx, cy - 8 - (ty + 86)
            sc(paper(cx, ty + 92, SUN, travel(3, t0 + 0.4 + k * 0.25, dx, dy, 1.3)))
            sc(check(x + 40, cy + 66, 15, zoom(3, t0 + 2.2 + k * 0.25)))
            sc(paper(x, cy - 12, INK, travel(3, t0 + 3.0 + k * 0.25, -dx, -dy, 1.3)))
        sc(check(cx + 64, ty + 66, 17, zoom(3, t0 + 4.6)))
    else:   # the laptop sends tasks to boats, the work comes back, the boats go
        lx, ly = sx + 6, sy + 56
        GONE = t0 + 5.6
        boats = [(sx + 270, sy + k * 78) for k in range(3)]
        for bx, by in boats:
            sc(f'<path d="M{lx+130} {ly+50}L{bx+4} {by+34}" stroke="{ROPE}" stroke-width="3" stroke-dasharray="3 9" stroke-linecap="round" opacity=".8"/>')
        sc(f'<rect x="{lx}" y="{ly}" width="132" height="86" rx="10" fill="{NAVY}" fill-opacity=".9" stroke="{FOAM}" stroke-width="3"/>'
           f'<path d="M{lx+26} {ly+26}l18 16 -18 16M{lx+56} {ly+62}h34" fill="none" stroke="{SUN}" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>'
           f'<path d="M{lx-12} {ly+94}h156l-10 14h-136z" fill="{NAVY}" fill-opacity=".9" stroke="{FOAM}" stroke-width="3" stroke-linejoin="round"/>'
           + w("your laptop", 25, lx + 66, ly + 144, F_BODY, FOAM, anchor=.5))
        for k, (bx, by) in enumerate(boats):
            t = t0 + 0.3 + k * 0.3
            there = anim(4, t, "opacity:0;transform:translateX(40px)", "opacity:1;transform:translateX(0)", 1.0,
                         exit=(GONE + k * 0.3, "opacity:0;transform:translateX(30px)", 1.4))
            sc(f'<g class="{there}"><g transform="translate({bx} {by}) scale(.95)"><use href="#tugi" class="bob" style="animation-delay:-{k*1.1:.1f}s"/></g>'
               + w(f"boat-{k+1}", 25, bx + 112, by + 46, F_LAB, INK)
               + check(bx + 92, by + 8, 14, zoom(4, t0 + 3.9 + k * 0.3)) + "</g>")
            dx, dy = bx - 8 - (lx + 148), by + 38 - (ly + 50)
            sc(paper(lx + 148, ly + 50, SUN, travel(4, t0 + 1.6 + k * 0.3, dx, dy, 1.4)))
            sc(paper(bx - 8, by + 38, INK, travel(4, t0 + 4.4 + k * 0.3, -dx, -dy, 1.4)))
    TOP, BOT = 94, 10                      # the caption's room above the scene, the air below it
    SHT = 264 if i == 0 else 242           # glendonize's drawing is taller than the rest
    SC = min(SCALE, (SH - TOP - BOT) / SHT)
    ox, oy = SX + (SW - 470 * SC) / 2, Y0 + TOP + (SH - TOP - BOT - SHT * SC) / 2
    if i in (0, 2):   # drawn from the left edge: fill the width of the caption's margins (28 each side), so its left edge lines up with the caption
        SC = min((SW - 56) / (402 if i == 0 else 470), (SH - TOP - BOT) / SHT)
        ox, oy = SX + 28, Y0 + TOP + (SH - TOP - BOT - SHT * SC) / 2
    stage.append(f'<g transform="translate({ox:.1f} {oy:.1f}) scale({SC:.4f})">' + "".join(scene) + "</g>")
    body.append(f'<g class="{on}{hide}">' + "".join(stage) + "</g>")

defs_sea, sea_g = sea(A, W, H, r=22)
defs_sea = defs_sea.replace('.62', '.3').replace('stop-opacity=".22"', 'stop-opacity=".08"')   # the veil of the banner, lighter: panels give the shade here
ALT = ("Five skills in a list, glendonize, grilling, whiteboard, firstclaude and firstboat, beside one stage where their scenes take turns: "
       "glendonize (You check proof, not code) gives a repo notes, checks and a harness, the code cites a numbered decision, and it ends in a shield; "
       "grilling (Nothing gets built by guess) settles the open nodes of a decision tree; whiteboard (You draw, Claude reads it back) draws boxes and arrows by hand; "
       "firstclaude (One session, a whole crew) hands tasks from one terminal to three and gets their reports back; "
       "firstboat (The same crew on rented machines. Their work comes back, the boats go) sends tasks from one laptop to three boats, the work comes back and the boats are gone.")
frz = "" if FREEZE is None else f"*{{animation-play-state:paused!important;animation-delay:-{FREEZE}s!important}}"
style = (sea_css() + bob_css() + ".k{animation-duration:" + str(LOOP) + "s;animation-timing-function:" + EASE + ";animation-iteration-count:infinite}.bx{transform-box:fill-box;transform-origin:center}"
         + "".join(CSS) + frz + "@media (prefers-reduced-motion:reduce){.k,.bob,.sw,.fo{animation:none!important}.rmh{display:none}.rms{opacity:1!important}}")
svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-label="{html.escape(ALT)}">'
       f'<title>{html.escape(ALT)}</title><style>{style}</style><defs>{defs_sea}<image id="tugi" width="110" height="82.5" href="{A["tug"]}"/></defs>'
       + sea_g + "".join(body) + "</svg>")
OUT.mkdir(parents=True, exist_ok=True)
(OUT / "skills.svg").write_text(svg)
print(len(svg), "bytes", W, H)
