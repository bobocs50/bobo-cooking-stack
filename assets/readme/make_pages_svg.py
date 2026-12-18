"""Writes the pictures of the skills' own pages, in the banner's family (its sea, tugboat, type):

    ../readme/page-<skill>.svg  900x230 top of each page: the skill's name, its promise, its emblem and a tug
    ../trust-pyramid.svg, ../grilling-tree.svg, ../whiteboard-flow.svg, ../firstboat-flow.svg
                             the one drawing of each page, 900 wide, 12 s loop, drawn by about 6 s

    python3 make_pages_svg.py [<banner.svg> [<out_dir> [freeze_seconds]]]

Needs what family.py needs (Pillow, fontTools, uharfbuzz, brotli, the Bricolage Grotesque font: set FONT_DIR to its files folder).
No script, no outside file; with prefers-reduced-motion every drawing stands finished.
"""
import os, sys, pathlib, re, html
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import family
from family import *

HERE = pathlib.Path(__file__).parent
BANNER = sys.argv[1] if len(sys.argv) > 1 else str(HERE / "hero.svg")
OUT = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else HERE.parent      # the drawings go here, the page tops into <out_dir>/readme/
FREEZE = float(sys.argv[3]) if len(sys.argv) > 3 else None
FONT_DIR = os.environ.get("FONT_DIR", "node_modules/@fontsource-variable/bricolage-grotesque/files")

A = load_assets(BANNER)
def _lower(uri, q):
    im = Image.open(io.BytesIO(base64.b64decode(uri.split(",")[1]))); o = io.BytesIO(); im.save(o, "WEBP", quality=q, method=6)
    return "data:image/webp;base64," + base64.b64encode(o.getvalue()).decode()
A["sea"] = _lower(A["sea"], 50)
A["foam"] = _lower(A["foam"], 40)
F_BIG, F_NAME, F_BODY = face(FONT_DIR, 720, 96), face(FONT_DIR, 700, 24), face(FONT_DIR, 500, 24)
INK, DIM = "#ffffff", "#9fd4ff"
GLASSFILL = f'fill="{NAVY}" fill-opacity=".8" stroke="{FOAM}" stroke-opacity=".3" stroke-width="1.5"'
W = 900
LP = 12.0     # loop of the drawings, seconds

def w(s, size, x, y, fc, fill=INK, **kw):
    out = words(s, size, x, y, fc, fill, **kw)[0]
    return re.sub(r"-?\d+\.\d+", lambda m: f"{float(m.group()):.1f}".rstrip("0").rstrip("."), out)
def width(s, size, fc): return text(s, size, 0, 0, fc)[1]
def wrap(s, size, maxw, fc):
    lines, cur = [], ""
    for wd in s.split():
        t = (cur + " " + wd).strip()
        if width(t, size, fc) <= maxw or not cur: cur = t
        else: lines.append(cur); cur = wd
    return lines + [cur]

class Pic:
    """One picture: collects keyframes. Everything is finished in the plain svg; a class plays it in on the loop."""
    def __init__(self, h, still=False, hold=None):
        self.still = still; self.hold = hold; self.h = h; self.css = []; self.seen = {}; self.body = []; self.defs = ""
    def anim(self, t_in, t_out=None, dy=10, dur=0.5):
        """class: hidden, pops in at t_in, holds, (leaves at t_out), hidden again for the wrap."""
        if self.still: return ""
        key = (round(t_in, 2), t_out, dy, dur)
        if key in self.seen: return self.seen[key]
        n = f"a{len(self.seen)+1}"; self.seen[key] = f"k {n}"
        hid = f"opacity:0;transform:translateY({dy}px)"; shw = "opacity:1;transform:translateY(0)"
        end = 11.0
        pts = [(0, hid), (t_in, hid), (t_in + dur, shw)]
        if t_out: pts += [(t_out, shw), (t_out + 0.5, hid)]
        else: pts += [(end, shw), (end + 0.5, hid)]
        pts.append((LP, hid))
        pts.sort(key=lambda p: p[0])
        self.css.append(f"@keyframes {n}{{" + "".join(f"{t/LP*100:.3f}%{{{c}}}" for t, c in pts) + f"}}.{n}{{animation-name:{n}}}")
        return self.seen[key]
    def add(self, s): self.body.append(s)
    def svg(self, title, alt, extra_defs="", sea_veil=True):
        defs_sea, sea_g = sea(A, W, self.h, r=18)
        defs_sea = defs_sea.replace('.62', '.3').replace('stop-opacity=".22"', 'stop-opacity=".08"')
        frz = "" if FREEZE is None else f"*{{animation-play-state:paused!important;animation-delay:-{FREEZE}s!important}}"
        style = (sea_css() + bob_css() + f".k{{animation-duration:{LP}s;animation-timing-function:cubic-bezier(.45,0,.25,1);animation-iteration-count:infinite}}.bx{{transform-box:fill-box;transform-origin:center}}"
                 + "".join(self.css) + frz + "@media (prefers-reduced-motion:reduce){" + (".bob,.sw,.fo{animation:none!important}"
                    # a picture whose parts leave again stands at one moment (hold, seconds), not with every part on top of each other
                    + (f".k{{animation-delay:-{self.hold}s!important;animation-play-state:paused!important}}" if self.hold else ".k{animation:none!important}")) + "}")
        if self.still:   # the drawing stands still, only the sea moves (as in the others)
            style = sea_css() + bob_css() + "@media (prefers-reduced-motion:reduce){.bob,.sw,.fo{animation:none!important}}"
            self.body = [x.replace(' class=""', '') for x in self.body]
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {self.h}" width="{W}" height="{self.h}" role="img" aria-label="{html.escape(alt)}">'
                f'<title>{html.escape(alt)}</title>{('<style>' + style + '</style>') if style else ''}<defs>{defs_sea}<image id="tugi" width="110" height="82.5" href="{A["tug"]}"/>{extra_defs}</defs>'
                + sea_g + "".join(self.body) + "</svg>")

def card(p, x, y, ww, hh, cls, rx=18, hot=False):
    st = f'fill="{NAVY}" fill-opacity=".82" stroke="{SUN if hot else FOAM}" stroke-opacity="{1 if hot else .35}" stroke-width="{3 if hot else 1.8}"'
    return f'<rect class="{cls}" x="{x}" y="{y}" width="{ww}" height="{hh}" rx="{rx}" {st}/>'

def arrow(x1, y1, x2, y2, cls, col=SUN):
    import math
    a = math.atan2(y2 - y1, x2 - x1); hx, hy = 10, 7
    p1 = (x2 - hx * math.cos(a) + hy * math.sin(a), y2 - hx * math.sin(a) - hy * math.cos(a))
    p2 = (x2 - hx * math.cos(a) - hy * math.sin(a), y2 - hx * math.sin(a) + hy * math.cos(a))
    return (f'<g class="{cls}"><path d="M{x1:.1f} {y1:.1f}L{x2:.1f} {y2:.1f}" stroke="{col}" stroke-width="3.4" stroke-linecap="round" fill="none"/>'
            f'<path d="M{p1[0]:.1f} {p1[1]:.1f}L{x2:.1f} {y2:.1f}L{p2[0]:.1f} {p2[1]:.1f}" stroke="{col}" stroke-width="3.4" stroke-linecap="round" stroke-linejoin="round" fill="none"/></g>')

def chip(x, y, label, fc, cls, fill=SUN, ink=NAVY, size=22):
    ww = width(label, size, fc) + 24
    return (f'<g class="{cls}"><rect x="{x}" y="{y}" width="{ww:.0f}" height="34" rx="17" fill="{fill}"/>' + w(label, size, x + 12, y + 24.5, fc, ink) + "</g>"), ww

def badge(x, y, n, cls):
    return (f'<g class="{cls}"><circle cx="{x}" cy="{y}" r="17" fill="{SUN}"/>' + w(str(n), 22, x, y + 8, F_NAME, NAVY, anchor=.5) + "</g>")

def check(x, y, r, cls=""):
    return (f'<g class="{cls} bx"><circle cx="{x}" cy="{y}" r="{r}" fill="{SUN}"/>'
            f'<path d="M{x-r*.45:.1f} {y+r*.02:.1f}l{r*.3:.1f} {r*.32:.1f} {r*.6:.1f}-{r*.66:.1f}" fill="none" stroke="{NAVY}" stroke-width="{max(2.4, r*.24):.1f}" stroke-linecap="round" stroke-linejoin="round"/></g>')

def steps_row(p, items, y, hh, first_t=0.6, step=0.8, who_col=True, x0=24, gap=18, wob=False, weights=None):
    """Cards in a row: number badge, a bold title, wrapped words, a who-chip. -> list of (x, y, ww) for arrows"""
    n = len(items); weights = weights or [1] * n; unit = (W - 2 * x0 - gap * (n - 1)) / sum(weights)
    outs = []; x = x0
    for k, (title, desc, who) in enumerate(items):
        ww = unit * weights[k]; t = first_t + k * step
        c = p.anim(t, dy=12)
        g = [card(p, f"{x:.0f}", y, f"{ww:.0f}", hh, "")]
        g.append(badge(x + 26, y + 30, k + 1, ""))
        ty = y + 40 + 28
        for j, ln in enumerate(wrap(title, 26, ww - 24, F_NAME)):
            g.append(w(ln, 26, x + 14, ty + j * 30, F_NAME, INK)); ty += 0
        ty = y + 72 + 30 * len(wrap(title, 26, ww - 24, F_NAME)) + 6
        for j, ln in enumerate(wrap(desc, 22, ww - 20, F_BODY)):
            g.append(w(ln, 22, x + 14, ty + j * 28, F_BODY, FOAM))
        if who:
            ch, cw = chip(x + 14, y + hh - 48, who, F_NAME, "", SUN if who == "you" else FOAM)
            g.append(ch)
        p.add(f'<g class="{c}">' + "".join(g) + "</g>")
        outs.append((x, ww, t)); x += ww + gap
    for k in range(n - 1):
        x, ww_, t = outs[k]
        p.add(arrow(x + ww_ + 4, y + hh / 2, x + ww_ + gap - 4, y + hh / 2, p.anim(t + 0.45, dy=0)))
    return outs

SKILLS = {
    "glendonize": "The only harness you need.",
    "grilling": "Nothing gets built by guess.",
    "whiteboard": "Draw it instead of typing it.",
    "firstboat": "A crew on rented machines.",
}
ALT_HEAD = {n: f"{n}. {t}" for n, t in SKILLS.items()}   # the name and the promise, as the picture says them

# ---------------------------------------------------------------- 1. the top of each page
def inline_icon(name):
    s = (HERE.parent / f"{name}.svg").read_text()
    inner = s[s.index(">", s.index("<svg")) + 1: s.rindex("</svg>")]
    ids = re.findall(r'id="([^"]+)"', inner)
    for i in ids:
        inner = inner.replace(f'id="{i}"', f'id="{name}-{i}"').replace(f"url(#{i})", f"url(#{name}-{i})").replace(f'href="#{i}"', f'href="#{name}-{i}"')
    return inner

def header(name):
    p = Pic(230)
    p.add(f'<rect x="14" y="14" width="{W-28}" height="202" rx="22" {GLASSFILL}/>')
    p.add(w(name, 92, 44, 118, F_BIG, INK, track=-.5))
    lines = wrap(SKILLS[name], 30, 520, F_BODY)
    for j, ln in enumerate(lines):
        p.add(w(ln, 30, 46, 168 + j * 36, F_BODY, FOAM))
    p.add(f'<g transform="translate({W-44-150} 40) scale({150/96:.4f})">{inline_icon(name)}</g>')
    p.add(f'<g transform="translate({W-44-150-170} 78) scale(1.0)"><use href="#tugi" class="bob"/></g>')
    return p.svg(name, ALT_HEAD[name])

# ---------------------------------------------------------------- 2. the drawings
def pyramid():
    p = Pic(410, still=True)
    layers = [("Codebase", "one entry function per step, clear module boundaries", "#2f8fe0"),
              ("Static analysis", "a drill for every function, lint, types, boundary checks, CI", "#3aa0c8"),
              ("Verification", "push-pipeline verifier, revert-and-rerun, Playwright, TLA+", "#e8b02c"),
              ("Prose", "AGENTS.md, every decision logged, notes", "#ef8a3a"),
              ("Human", "judges proof you can see", "#e2573c")]
    y0, rh, gap = 58, 56, 4
    p.add(w("cheapest and most automatic at the top", 22, 30, 46, F_BODY, FOAM))
    for k, (nm, ds, col) in enumerate(layers):
        y = y0 + k * (rh + gap); t = 0.5 + k * 0.7
        c = p.anim(t, dy=10)
        # pyramid slice: narrow at the top, wide at the bottom
        wt, wb = 20 + k * 36, 20 + (k + 1) * 36
        xl_t, xl_b = 30 + (200 - wt) / 2, 30 + (200 - wb) / 2
        g = [f'<path d="M{xl_t:.0f} {y}H{xl_t+wt:.0f}L{xl_b+wb:.0f} {y+rh}H{xl_b:.0f}Z" fill="{col}" stroke="{FOAM}" stroke-opacity=".7" stroke-width="2" stroke-linejoin="round"/>',
             f'<rect x="250" y="{y}" width="620" height="{rh}" rx="14" {GLASSFILL}/>',
             w(nm, 26, 266, y + 36, F_NAME, INK)]
        for j, ln in enumerate(wrap(ds, 22, 396, F_BODY)):
            g.append(w(ln, 22, 466, y + 24 + j * 26 + (0 if len(wrap(ds, 22, 396, F_BODY)) > 1 else 10), F_BODY, FOAM))
        p.add(f'<g class="{c}">' + "".join(g) + "</g>")
    p.add(f'<g class="{p.anim(4.6)}">' + w("most expensive at the bottom: human time", 22, 30, 380, F_BODY, FOAM) + "</g>")
    return p.svg("trust-pyramid", "The trust pyramid with five layers, cheapest and most automatic at the top, human time at the bottom: codebase (one entry function per step, clear module boundaries), static analysis (a drill for every function, lint, types, boundary checks, CI), verification (push-pipeline verifier, revert-and-rerun, Playwright, TLA+), prose (AGENTS.md, every decision logged, notes) and human (judges proof you can see).")

def grilling():
    p = Pic(404)
    items = [("Outcome", "done when, example", "you"), ("Your idea", "one line, or none", "you"), ("Research", "facts + proposal", "Claude"),
             ("Grilling", "every decision, recommended", "Claude"), ("Good looks like", "references, confirm", "you")]
    p.add(f'<g class="{p.anim(0.2)}">' + w("one grilling session", 22, 30, 32, F_NAME, SUN, track=1.2) + "</g>")
    p.add(f'<path class="{p.anim(0.2, dy=0)}" d="M30 44H870" stroke="{SUN}" stroke-opacity=".55" stroke-width="3" stroke-linecap="round"/>')
    steps_row(p, items, 60, 244, first_t=0.7, step=0.8, weights=[1, 1, 1, 1.3, 1])
    p.add(f'<g class="{p.anim(5.2)}"><rect x="30" y="322" width="840" height="60" rx="16" {GLASSFILL}/>' + check(66, 352, 16) +
          w("then you explain the two biggest decisions in your own words", 24, 96, 360, F_BODY, INK) + "</g>")
    return p.svg("grilling-tree", "One grilling session in five steps: 1 outcome (you: done when, example), 2 your idea (you: one line, or none), 3 research (Claude: facts and proposal), 4 grilling (Claude: every decision, recommended), 5 good looks like (you: references, confirm). Then you explain the two biggest decisions in your own words.")

def wb():
    p = Pic(404)
    items = [("Mermaid", "Claude writes it", ""), ("Board", "opens hand-drawn", ""), ("You draw", "move, rename, write", "you"),
             ("Send", "PNG + scene saved", "you"), ("Claude reads", "updates the Mermaid", "Claude")]
    outs = steps_row(p, items, 30, 244, first_t=0.6, step=0.8)
    # the loop: from the last card back to the first, the .mmd stays the record
    x_last, w_last, _ = outs[-1]; x_first, w_first, _ = outs[0]
    yb = 300
    d = f"M{x_last+w_last/2:.0f} 276V{yb}H{x_first+w_first/2:.0f}V280"
    p.add(f'<g class="{p.anim(4.7)}"><path d="{d}" fill="none" stroke="{SUN}" stroke-width="3.4" stroke-linecap="round" stroke-linejoin="round" stroke-dasharray="2 9"/>'
          f'<path d="M{x_first+w_first/2-8:.0f} 290L{x_first+w_first/2:.0f} 278L{x_first+w_first/2+8:.0f} 290" fill="none" stroke="{SUN}" stroke-width="3.4" stroke-linecap="round" stroke-linejoin="round"/></g>')
    p.add(f'<g class="{p.anim(5.0)}">' + w("the .mmd file stays the record, the board is where you think", 22, 450, 338, F_BODY, INK, anchor=.5) + "</g>")
    p.add(f'<g class="{p.anim(5.4)}">' + w("runs locally on 127.0.0.1, nothing installed", 22, 450, 376, F_BODY, FOAM, anchor=.5) + "</g>")
    return p.svg("whiteboard-flow", "Five steps: Claude writes a Mermaid file, the board opens hand-drawn, you move, rename and write, Send saves a PNG and the scene, Claude reads it and updates the Mermaid, which stays the record. It runs locally on 127.0.0.1, nothing installed.")

def fb():
    p = Pic(410, hold=6.0)   # with reduced motion: both boats, their checks, "merged when you say yes"
    # laptop on the left; one order, its tasks go to a terminal on the laptop and to two boats; a status bar under both
    p.add(f'<g class="{p.anim(0.3)}">' + card(p, 30, 30, 250, 250, "") +
          f'<rect x="76" y="70" width="158" height="104" rx="12" fill="{NAVY}" stroke="{FOAM}" stroke-width="3.4"/>'
          f'<path d="M96 100l22 18-22 18M134 138h44" fill="none" stroke="{SUN}" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>'
          f'<path d="M58 186H252L242 204H68Z" fill="{FOAM}"/>' + w("your laptop", 24, 155, 232, F_NAME, INK, anchor=.5) + "</g>")
    p.add(f'<g class="{p.anim(0.9)}">' + w("max 3", 22, 155, 266, F_BODY, SUN, anchor=.5) + "</g>")
    rows = [(330, 30), (330, 110), (330, 190)]
    GONE = 7.6
    for k, (bx, by) in enumerate(rows):
        t = 1.6 + k * 0.4
        out = None if k == 0 else GONE + k * 0.3      # the terminal stays on the laptop, the boats go
        inn = p.anim(t, out, dy=14)
        p.add(arrow(284, 155, bx - 4, by + 38, p.anim(t - 0.3, out, dy=0)))
        if k == 0:
            who = (f'<rect x="{bx+22}" y="{by+16}" width="66" height="44" rx="9" fill="none" stroke="{FOAM}" stroke-width="3"/>'
                   f'<path d="M{bx+34} {by+29}l10 9-10 9M{bx+52} {by+48}h20" fill="none" stroke="{SUN}" stroke-width="3.4" stroke-linecap="round" stroke-linejoin="round"/>'
                   + w("laptop terminal", 26, bx + 112, by + 33, F_NAME, INK) + w("task + Claude Code", 22, bx + 112, by + 62, F_BODY, FOAM))
        else:
            who = (f'<g transform="translate({bx+10} {by+4}) scale(.82)"><use href="#tugi" class="bob" style="animation-delay:-{k*1.1:.1f}s"/></g>'
                   + w(f"boat-{k}", 26, bx + 112, by + 33, F_NAME, INK) + w("task + Claude Code", 22, bx + 112, by + 62, F_BODY, FOAM))
        p.add(f'<g class="{inn}"><rect x="{bx}" y="{by}" width="540" height="76" rx="18" {GLASSFILL}/>' + who
              + check(bx + 500, by + 38, 17, p.anim(4.6 + k * 0.3, out, dy=0)) + "</g>")
        p.add(f'<g class="{p.anim(5.0 + k * 0.3, out, dy=0)}"><rect x="{bx+360}" y="{by+22}" width="26" height="32" rx="5" fill="{INK}"/><path d="M{bx+366} {by+32}h14M{bx+366} {by+38}h14M{bx+366} {by+44}h8" stroke="{NAVY}" stroke-width="2.6" stroke-linecap="round"/></g>')
    # the steps, told one after the other in one line, with the boat count
    caps = [(0.3, "You give one order and a maximum"), (1.6, "Each task goes to a boat or a terminal"), (3.2, "Each runs its task and its tests in Claude Code"),
            (4.6, "The work comes back; checked, merged when you say yes"), (GONE + 0.2, "The finished boats are deleted")]
    for k, (t, s) in enumerate(caps):
        t_out = caps[k + 1][0] if k < 4 else 11.0
        p.add(f'<g class="{p.anim(t, t_out - 0.1 if k < 4 else None, dy=6)}"><rect x="30" y="306" width="840" height="56" rx="16" {GLASSFILL}/>' + w(s, 26, 56, 342, F_NAME, INK) + "</g>")
    counts = [(0.3, "0 boats running"), (2.0, "1 boat running"), (2.4, "2 boats running"), (GONE + 0.6, "1 boat running"), (GONE + 0.9, "0 boats running")]
    for k, (t, s) in enumerate(counts):
        t_out = counts[k + 1][0] if k < len(counts) - 1 else 11.0
        p.add(f'<g class="{p.anim(t, t_out - 0.05 if k < len(counts) - 1 else None, dy=0, dur=0.15)}">' + w(s, 22, 850, 389, F_BODY, SUN, anchor=1) + "</g>")
    return p.svg("firstboat-flow", "One order on your laptop with a maximum of three. One task goes to a terminal on the laptop, two go to boats, boat-1 and boat-2, one boat per task. Each runs its task in Claude Code, the tests run there, the work comes back to the laptop, the version that passed is merged when you say yes, and the finished boats are deleted. A counter shows 0, 1, 2 boats running, then back to 0.")

if __name__ == "__main__":   # make_features_svg.py imports the helpers above without writing these
    OUT.mkdir(parents=True, exist_ok=True)
    for n in SKILLS:
        (OUT / "readme").mkdir(exist_ok=True); (OUT / "readme" / f"page-{n}.svg").write_text(header(n))
    for fn, f in (("trust-pyramid", pyramid), ("grilling-tree", grilling), ("whiteboard-flow", wb), ("firstboat-flow", fb)):
        (OUT / f"{fn}.svg").write_text(f())
    for fn in list(SKILLS) and [f"page-{n}" for n in SKILLS] + ["trust-pyramid", "grilling-tree", "whiteboard-flow", "firstboat-flow"]:
        print(fn, (OUT / ("readme/" if fn.startswith("page-") else "") / f"{fn}.svg").stat().st_size)
