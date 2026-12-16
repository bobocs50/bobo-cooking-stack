"""install.svg: the README's install picture, in the banner's family (its sea, its tugboats, its type).
usage: python3 make_install_svg.py [banner.svg] [out_dir] [freeze_seconds]
Needs what family.py needs. Words are outlines; motion is CSS only; with reduced motion the picture shows its end state.
"""
import os, sys, pathlib
here = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(here))
from family import *

FONTS = os.environ.get("FONT_DIR", "node_modules/@fontsource-variable/bricolage-grotesque/files")
banner = sys.argv[1] if len(sys.argv) > 1 else str(here / "hero.svg")
out = pathlib.Path(sys.argv[2] if len(sys.argv) > 2 else here)
freeze = float(sys.argv[3]) if len(sys.argv) > 3 else None

W, H = 900, 520
A = load_assets(banner)
T = LOOP
P = lambda t: f"{t / T * 100:.3f}%"
title_f, label_f, body_f, cmd_f = face(FONTS, 720, 96), face(FONTS, 700, 24), face(FONTS, 500, 24), face(FONTS, 560, 24)
SKILLS = ["glendonize", "grilling", "whiteboard", "firstclaude", "firstboat"]
CMDS = ["/plugin marketplace add bobocs50/bobo-cooking-stack", "/plugin install bobo-cooking-stack@bobo-cooking-stack"]
SIZE = 25
tx, ty, tw, th = 40, 172, 820, 182
x0 = 104
lines = [(ty + 98, 1.2, 4.6), (ty + 148, 5.6, 9.4)]   # baseline, type start, type end
ARR = 10.6                                              # first tug sets off
END = 25.0                                              # all fade out here

defs, sea_g = sea(A, W, H)
css = []   # animated rules, under no-preference
css.append(sea_css() + bob_css())
fade = f"@keyframes out{{0%,{P(END)}{{opacity:1}}{P(END+1.4)},{P(T-0.3)}{{opacity:0}}100%{{opacity:1}}}}"
css.append(fade)
body = []

# heading
d = []
w, _ = words("INSTALL", 19, 56, 64, label_f, FOAM, track=3.2, extra='opacity=".85"'); d.append(w)
w, _ = words("As a Claude Code plugin", 54, 54, 122, title_f, "#fff", track=-0.8); d.append(w)
w, _ = words("Each skill's own page has the details.", 25, 56, 158, body_f, "#fff"); d.append(w)
body.append('<g filter="url(#sh)">' + "".join(d) + "</g>")
defs += '<filter id="sh" x="-5%" y="-20%" width="110%" height="150%"><feDropShadow dx="0" dy="2" stdDeviation="3" flood-color="#021040" flood-opacity=".55"/></filter>'

# terminal
t = [f'<rect x="{tx}" y="{ty}" width="{tw}" height="{th}" rx="16" fill="{NAVY}" fill-opacity=".8" stroke="{FOAM}" stroke-opacity=".3" stroke-width="1.5"/>',
     f'<path d="M{tx} {ty+44}H{tx+tw}" stroke="{FOAM}" stroke-opacity=".18" stroke-width="1.5"/>']
for i in range(3):
    t.append(f'<circle cx="{tx+26+i*20}" cy="{ty+22}" r="6" fill="{FOAM}" fill-opacity=".35"/>')
w, _ = words("claude", 21, tx + tw / 2, ty + 29, label_f, FOAM, anchor=.5, extra='opacity=".8"'); t.append(w)
body.append("".join(t))

inner = []
for k, (cmd, (y, t0, t1)) in enumerate(zip(CMDS, lines)):
    w_cmd, wd = words(cmd, SIZE, x0, y, cmd_f, FOAM)
    n = len(cmd)
    pr, _ = words(">", SIZE, tx + 36, y, label_f, SUN)
    css.append(f"@keyframes pr{k}{{0%,{P(t0-.3)}{{opacity:0}}{P(t0-.2)},100%{{opacity:1}}}}")
    css.append(f"@keyframes ty{k}{{0%,{P(t0)}{{width:0}}{P(t1)},100%{{width:{wd+4:.0f}px}}}}")
    css.append(f"@keyframes cu{k}{{0%,{P(t0)}{{transform:translateX(0)}}{P(t1)},100%{{transform:translateX({wd:.0f}px)}}}}")
    vis_end = f"{P(t1+.5)}{{opacity:1}}{P(t1+.51)}" if k == 0 else f"100%"
    css.append(f"@keyframes cv{k}{{0%,{P(t0-.4)}{{opacity:0}}{P(t0-.3)},{vis_end}{{opacity:{1 if k==1 else 0}}}" + (f"100%{{opacity:0}}}}" if k == 0 else "}"))
    css.append(f".pr{k}{{animation:pr{k} {T}s linear infinite}}.ty{k}{{animation:ty{k} {T}s steps({n},end) infinite}}"
               f".cu{k}{{animation:cu{k} {T}s steps({n},end) infinite}}.cv{k}{{animation:cv{k} {T}s linear infinite}}")
    inner.append(f'<g class="pr{k}">{pr}</g>')
    inner.append(f'<clipPath id="c{k}"><rect class="ty{k}" x="{x0-2}" y="{y-30}" width="{wd+4:.0f}" height="42"/></clipPath><g clip-path="url(#c{k})">{w_cmd}</g>')
    # cursor: end state shows a resting cursor after line 2
    cx_end = wd if k == 1 else 0
    inner.append(f'<g class="cv{k}" opacity="{1 if k else 0}"><g class="cu{k}" transform="translate({cx_end:.0f} 0)"><rect class="bl" x="{x0+2}" y="{y-22}" width="11" height="27" rx="2" fill="{SUN}"/></g></g>')
css.append("@keyframes bl{0%,49%{opacity:1}50%,100%{opacity:.25}}.bl{animation:bl 1.4s steps(1) infinite}")
body.append(f'<g>{"".join(inner)}</g>')

# the five tugs arrive
CK = f'<path d="M-4.2 .2L-1.2 3.2L4.6 -3.2" fill="none" stroke="{NAVY}" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>'
tugs = []; labels = []
tw_ = 124; cell = tw / 5
for k, name in enumerate(SKILLS):
    cx = tx + cell * (k + .5)
    s0 = ARR + k * 0.5; s1 = s0 + 2.8
    css.append(f"@keyframes ar{k}{{0%,{P(s0)}{{transform:translateX(760px);opacity:0}}{P(s0+.01)}{{opacity:1}}{P(s1)},100%{{transform:none;opacity:1}}}}"
               f"@keyframes lb{k}{{0%,{P(s1-.4)}{{opacity:0}}{P(s1+.5)},100%{{opacity:1}}}}"
               f".ar{k}{{animation:ar{k} {T}s cubic-bezier(.2,.7,.3,1) infinite}}.lb{k}{{animation:lb{k} {T}s linear infinite}}")
    tugs.append(f'<g class="ar{k}">' + tug(A, cx - tw_ / 2, 366, tw_, delay=k * 1.3) + "</g>")
    _, wd = text(name, 22, 0, 0, label_f)
    lw = wd + 28; lx = cx - lw / 2
    wpath, _ = words(name, 22, lx + 28, 494, label_f, "#fff")
    labels.append(f'<g class="lb{k}" filter="url(#sh)"><circle cx="{lx+9}" cy="486" r="9" fill="{SUN}"/><g transform="translate({lx+9} 486) scale(.82)">{CK}</g>{wpath}</g>')
body.append('<g class="out">' + "".join(tugs) + "".join(labels) + "</g>")
css.append(f".out{{animation:out {T}s linear infinite}}")
body[2] = f'<g class="out">{body[2]}</g>'

label = ("A terminal types /plugin marketplace add bobocs50/bobo-cooking-stack, then /plugin install "
         "bobo-cooking-stack@bobo-cooking-stack. Five chips with a check appear: glendonize, grilling, whiteboard, firstclaude, firstboat.")
fz = f"*{{animation-delay:-{freeze:g}s!important;animation-play-state:paused!important}}" if freeze is not None else ""
style = "@media (prefers-reduced-motion:no-preference){" + "".join(css) + "}" + fz
svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-label="{label}">'
       f'<title>Install: as a Claude Code plugin</title><desc>{label}</desc><style>{style}</style><defs>{defs}</defs>'
       f'{sea_g}' + "".join(body) + "</svg>")
(out / "install.svg").write_text(svg)
print(len(svg))
