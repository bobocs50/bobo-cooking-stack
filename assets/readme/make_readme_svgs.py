"""Writes the animated README images skills.svg and install.svg (the banner hero.svg comes from hero/).

    python make_readme_svgs.py <out_dir> [freeze_seconds]

Standard library only. With freeze_seconds every animation is paused at that
second of the loop, which is how single frames are rendered for checking.
"""
import html
import sys
from pathlib import Path

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent
FREEZE = float(sys.argv[2]) if len(sys.argv) > 2 else None

MONO = "ui-monospace,SFMono-Regular,'Cascadia Mono',Consolas,'Liberation Mono',Menlo,monospace"
SANS = "-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif"
CW = 9.0  # width of one monospace character at 15px, forced with textLength

# Entering and leaving: fast start, soft landing. Moving on screen: slow, fast, slow.
EASE_OUT = "cubic-bezier(.23,1,.32,1)"
EASE_IO = "cubic-bezier(.77,0,.175,1)"
BOX = ".bx{transform-box:fill-box;transform-origin:center}"

P = dict(bg="#101623", panel="#182030", bar="#1f2937", line="#2a3446", dim="#566178",
         ink="#f3f4f6", ink2="#cbd5e1", accent="#FB923C", muted="#9ca3af")

# name, base colour, tint on dark, claim (the repo's words)
SKILLS = [
    ("glendonize", "#2563EB", "#60A5FA", "The only harness you need."),
    ("grilling", "#EA580C", "#FB923C", "Nothing gets built by guess."),
    ("whiteboard", "#0D9488", "#2DD4BF", "You draw the structure, Claude reads it back."),
    ("firstclaude", "#7C3AED", "#A78BFA", "One session, a whole crew."),
    ("firstboat", "#0369A1", "#38BDF8", "The crew on rented machines."),
]

# Line icons in a 96 box, after the repo's own icons in assets/.
ICONS = {
    "glendonize": '<path d="M48 20l24 9v17c0 15-10 26-24 31-14-5-24-16-24-31V29z"/><path d="M37 48l8 8 15-16"/>',
    "grilling": '<path d="M50 18c2 12 18 18 18 36 0 12-9 22-20 22S28 66 28 55c0-9 5-14 9-18 0 7 3 11 7 12-3-12 3-24 6-31z"/>',
    "whiteboard": '<rect x="16" y="20" width="64" height="44" rx="6"/><rect x="26" y="30" width="15" height="11" rx="2"/>'
    '<rect x="55" y="43" width="15" height="11" rx="2"/><path d="M41 35c8 0 8 13 14 13M36 64l-6 13M60 64l6 13"/>',
    "firstclaude": '<rect x="24" y="14" width="48" height="31" rx="5"/><path d="M33 23l7 6-7 6M46 35h14M48 45v9M20 62v-8h56v8"/>'
    '<rect x="10" y="62" width="20" height="16" rx="3"/><rect x="38" y="62" width="20" height="16" rx="3"/>'
    '<rect x="66" y="62" width="20" height="16" rx="3"/>',
    "firstboat": '<path d="M46 24V13h13l-4 4 4 4H46M46 52v9M24 25q22-5 44 0 8 14 0 29-22-5-44 0 7-15 0-29z"/>'
    '<path d="M40 32l9 7-9 7M14 61h53q9 0 15-6-1 23-18 25H32Q17 79 14 61z"/>',
}


class Sheet:
    """Collects the CSS of one image. All times are seconds on one shared loop."""

    def __init__(self, loop):
        self.loop = loop
        self.css = []
        self.n = 0
        self.seen = {}

    def name(self, prefix="a"):
        self.n += 1
        return f"{prefix}{self.n}"

    def anim(self, points, box=False, prefix="a"):
        """points: [(seconds, css, easing to the next point or None)] -> class name.

        The first point also holds from 0, the last one holds to the end of the loop.
        """
        pts = sorted(points, key=lambda p: p[0])
        assert pts[-1][0] <= self.loop, points
        key = (tuple(tuple(p) for p in pts), box)
        if key in self.seen:  # the same movement at the same time: one set of keyframes
            return self.seen[key]
        idn = self.name(prefix)
        if pts[0][0] > 0:
            pts.insert(0, (0, pts[0][1], None))
        if pts[-1][0] < self.loop:
            pts.append((self.loop, pts[-1][1], None))
        body = ""
        for p in pts:
            t, css = p[0], p[1]
            ease = p[2] if len(p) > 2 else None
            if ease and ease != EASE_OUT:  # EASE_OUT is the default of every animation here
                css += f";animation-timing-function:{ease}"
            body += f"{t / self.loop * 100:.2f}".rstrip("0").rstrip(".") + f"%{{{css}}}"
        self.css.append(f".{idn}{{animation:{idn} {self.loop}s {EASE_OUT} infinite}}@keyframes {idn}{{{body}}}")
        self.seen[key] = f"{idn} bx" if box else idn
        return self.seen[key]

    def enter(self, t_in, t_out, dy=8, dur=0.45, leave=0.22, scale=None):
        """Comes in from dy pixels below (or from a scale), leaves faster than it came."""
        if scale is None:
            hid, shown = f"opacity:0;transform:translateY({dy}px)", "opacity:1;transform:translateY(0)"
            gone = "opacity:0;transform:translateY(0)"
        else:
            hid, shown = f"opacity:0;transform:scale({scale})", "opacity:1;transform:scale(1)"
            gone = "opacity:0;transform:scale(1)"
        return self.anim(
            [(t_in, hid, EASE_OUT), (t_in + dur, shown, None), (t_out, shown, EASE_OUT), (t_out + leave, gone, None)],
            box=scale is not None,
        )

    def draw(self, t_in, t_out, dur=0.5, leave=0.22):
        """For a path with pathLength=1 and stroke-dasharray=1: draws itself, then fades.

        Hidden until t_in, so a round line cap leaves no dot at the start of the path.
        """
        return self.anim(
            [
                (t_in - 0.01, "stroke-dashoffset:1;opacity:0", None),
                (t_in, "stroke-dashoffset:1;opacity:1", EASE_OUT),
                (t_in + dur, "stroke-dashoffset:0;opacity:1", None),
                (t_out, "stroke-dashoffset:0;opacity:1", EASE_OUT),
                (t_out + leave, "stroke-dashoffset:0;opacity:0", None),
                (t_out + leave + 0.01, "stroke-dashoffset:1;opacity:0", None),
            ]
        )

    def visible(self, t_in, t_out, dur=0.25, leave=0.2):
        return self.anim([(t_in, "opacity:0", EASE_OUT), (t_in + dur, "opacity:1", None), (t_out, "opacity:1", EASE_OUT), (t_out + leave, "opacity:0", None)])

    def hidden(self, t_out, t_back, dur=0.2):
        """The opposite: there at the start of the loop, gone from t_out, back at t_back."""
        return self.anim([(t_out, "opacity:1", EASE_OUT), (t_out + dur, "opacity:0", None), (t_back, "opacity:0", EASE_OUT), (t_back + dur, "opacity:1", None)])

    def travel(self, t0, dx, dy, dur=0.6):
        """A thing that is only seen on its way from A to B (give it opacity="0")."""
        a, b = "transform:translate(0,0)", f"transform:translate({dx:g}px,{dy:g}px)"
        return self.anim(
            [
                (t0 - 0.12, f"opacity:0;{a}", None),
                (t0, f"opacity:1;{a}", EASE_IO),
                (t0 + dur, f"opacity:1;{b}", None),
                (t0 + dur + 0.15, f"opacity:0;{b}", None),
            ]
        )


def esc_len(text):
    return len(html.unescape(text))


def mono(x, y, text, fill, size=15, weight=400, cls="", anchor="start", track=1.0, extra=""):
    w = esc_len(text) * CW * size / 15 * track
    if anchor == "middle":
        x -= w / 2
    elif anchor == "end":
        x -= w
    c = f"m {cls}".strip()
    fw = f' font-weight="{weight}"' if weight != 400 else ""
    return f'<text class="{c}" x="{x:g}" y="{y:g}" font-size="{size}"{fw} fill="{fill}" textLength="{w:g}" {extra}>{text}</text>'.replace(" >", ">")


def sans(x, y, text, fill, size=16, weight=400, cls="", extra=""):
    c = f"s {cls}".strip()
    fw = f' font-weight="{weight}"' if weight != 400 else ""
    return f'<text class="{c}" x="{x:g}" y="{y:g}" font-size="{size}"{fw} fill="{fill}" {extra}>{text}</text>'.replace(" >", ">")


CHECK = (  # drawn once at r=9 in the colour of its <use>
    '<g id="ck"><circle r="9" fill="currentColor" fill-opacity=".16" stroke="currentColor" stroke-width="1.5"/>'
    '<path d="M-3.8 .2l2.7 2.9 5-5.9" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></g>'
)


def check(cx, cy, col, r=9, cls="", back=None):
    b = f'<circle cx="{cx:g}" cy="{cy:g}" r="{r + 1}" fill="{back}"/>' if back else ""
    k = "" if r == 9 else f" scale({r / 9:.3g})"
    return f'<g class="{cls}">{b}<use href="#ck" transform="translate({cx:g} {cy:g}){k}" color="{col}"/></g>'


def icon(name, cx, cy, size, col, sw=1.8):
    k = size / 96
    return (
        f'<g transform="translate({cx - size / 2:g} {cy - size / 2:g}) scale({k:g})" fill="none" stroke="{col}" '
        f'stroke-width="{sw / k:.3g}" stroke-linecap="round" stroke-linejoin="round">{ICONS[name]}</g>'
    )


def terminal(x, y, w, h, title, P):
    return (
        # the shadow is a rect of its own: a filter shifts the fill by a shade, and the typing cover must match it
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{P["panel"]}" filter="url(#sh)"/>'
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{P["panel"]}" stroke="{P["line"]}"/>'
        f'<rect x="{x + 1}" y="{y + 1}" width="{w - 2}" height="33" rx="11" fill="{P["bar"]}"/>'
        f'<rect x="{x + 1}" y="{y + 20}" width="{w - 2}" height="14" fill="{P["bar"]}"/>'
        f'<circle cx="{x + 19}" cy="{y + 17}" r="4.5" fill="{P["dim"]}"/>'
        f'<circle cx="{x + 35}" cy="{y + 17}" r="4.5" fill="{P["dim"]}"/>'
        f'<circle cx="{x + 51}" cy="{y + 17}" r="4.5" fill="{P["dim"]}"/>'
        + mono(x + w - 16, y + 21, title, P["muted"], size=12, anchor="end")
        + f'<line x1="{x + 1}" y1="{y + 34}" x2="{x + w - 1}" y2="{y + 34}" stroke="{P["line"]}"/>'
    )


def mini_term(x, y, w, h, P, col):
    """A small terminal: title bar with three dots, a prompt and a line."""
    return (
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="{P["bg"]}" stroke="{P["dim"]}" stroke-width="1.5"/>'
        f'<path d="M{x + 1} {y + 12.5}h{w - 2}" stroke="{P["line"]}"/>'
        + "".join(f'<circle cx="{x + 8 + i * 6}" cy="{y + 6.5}" r="1.6" fill="{P["dim"]}"/>' for i in range(3))
        + f'<path d="M{x + 9} {y + 20}l4 3.5-4 3.5" fill="none" stroke="{col}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>'
        f'<path d="M{x + 19} {y + 27}h{min(w - 48, 30)}" stroke="{P["dim"]}" stroke-width="1.6" stroke-linecap="round"/>'
    )


def paper_def(P):
    """A small sheet of paper, drawn once around 0,0 in the colour of its <use>."""
    return (
        f'<g id="pp"><path d="M-5 -7h7l3 3v11h-10z" fill="{P["panel"]}" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/>'
        '<path d="M-2 0h4M-2 3h4" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/></g>'
    )


def paper(cx, cy, col, cls):
    """The thing that travels between terminals; only seen on its way."""
    return f'<g class="{cls}" opacity="0"><use href="#pp" x="{cx:g}" y="{cy:g}" color="{col}"/></g>'


def typed(S, x, y, text, t0, t_out, P, clip_id, cur_in, cur_out, per_char=0.055, fill=None):
    """A line that types itself from t0 and is wiped at t_out. Returns (svg, end time).

    The block cursor shows only from cur_in to cur_out; the finished picture has none.
    """
    n = esc_len(text)
    w = n * CW
    t1 = t0 + n * per_char
    cover = S.anim(
        [(0, "transform:translateX(0)", None), (t0, "transform:translateX(0)", f"steps({n},end)"), (t1, f"transform:translateX({w:g}px)", None)]
    )
    S.css.append(f".{cover}{{transform:translateX({w:g}px)}}")
    line = S.anim([(0, "opacity:1", None), (t_out, "opacity:1", EASE_OUT), (t_out + 0.2, "opacity:0", None)])
    cur = S.visible(cur_in, cur_out, dur=0.15, leave=0.15)
    body = (
        f'<g class="{line}">'
        + mono(x, y, text, fill or P["ink"])
        + f'<g clip-path="url(#{clip_id})"><g class="{cover}">'
        f'<rect x="{x}" y="{y - 17}" width="{w + 60:g}" height="24" fill="{P["panel"]}"/>'
        f'<g class="{cur}" opacity="0"><rect class="blink" x="{x + 2}" y="{y - 14}" width="8" height="18" rx="1" fill="{P["accent"]}"/></g>'
        "</g></g></g>"
    )
    return body, t1


def doc(label, S, body, P, w=1200, h=420, glow=None):
    freeze = ""
    if FREEZE is not None:
        freeze = f"*{{animation-play-state:paused!important;animation-delay:-{FREEZE}s!important}}"
    base = (
        f".m{{font-family:{MONO}}}.s{{font-family:{SANS}}}text{{font-variant-ligatures:none}}{BOX}"
        ".blink{animation:blink 1.06s steps(1,end) infinite}@keyframes blink{0%{opacity:1}50%{opacity:0}100%{opacity:1}}"
        "@media (prefers-reduced-motion:reduce){*{animation:none!important}}"
    )
    label = html.escape(label, quote=True)
    gx, gy, gcol = glow or (w * 0.72, h * 0.5, P["accent"])
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
        f'role="img" aria-label="{label}"><title>{label}</title>'
        f"<defs><style>{base}{''.join(S.css)}{freeze}</style>{CHECK}"
        '<pattern id="dots" width="24" height="24" patternUnits="userSpaceOnUse">'
        f'<circle cx="2" cy="2" r="1" fill="{P["line"]}" opacity=".5"/></pattern>'
        f'<radialGradient id="glow" cx="{gx:g}" cy="{gy:g}" r="{h * 0.9:g}" gradientUnits="userSpaceOnUse">'
        f'<stop offset="0" stop-color="{gcol}" stop-opacity=".16"/><stop offset=".55" stop-color="{gcol}" stop-opacity=".04"/>'
        f'<stop offset="1" stop-color="{gcol}" stop-opacity="0"/></radialGradient>'
        f'<linearGradient id="ink" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffffff"/><stop offset="1" stop-color="{P["ink2"]}"/></linearGradient>'
        '<filter id="sh" x="-10%" y="-15%" width="120%" height="150%"><feDropShadow dx="0" dy="14" stdDeviation="16" flood-color="#000" flood-opacity=".42"/></filter>'
        f'<clipPath id="card"><rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="16"/></clipPath></defs>'
        f'<rect x=".5" y=".5" width="{w - 1}" height="{h - 1}" rx="16" fill="{P["bg"]}" stroke="{P["line"]}"/>'
        f'<g clip-path="url(#card)"><rect width="{w}" height="{h}" fill="url(#dots)"/><rect width="{w}" height="{h}" fill="url(#glow)"/></g>'
        f"{body}</svg>"
    )


def write(name, svg):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.svg").write_text(svg, encoding="utf-8", newline="\n")
    print(name, len(svg.encode("utf-8")))


# ---------------------------------------------------------------- hero


def steam(S, phase, period=3.5):
    """Constant rise: fades in low, fades out high. The phase is baked into the keyframes."""

    def state(u):
        o = u / 0.35 * 0.85 if u < 0.35 else (1 - u) / 0.65 * 0.85
        return f"opacity:{o:.2f};transform:translateY({7 - 16 * u:.1f}px)"

    idn = S.name("st")
    body = ""
    for t in sorted({0.0, 1.0, (0.35 - phase) % 1, (1 - phase) % 1}):
        u = (t + phase) % 1
        if u < 1e-6 or u > 1 - 1e-6:  # the wisp starts over here; it is invisible at both ends
            if t > 0:
                body += f"{(t if t == 1 else t - 0.0002) * 100:.2f}%{{{state(1)}}}"
            if t < 1:
                body += f"{t * 100:.2f}%{{{state(0)}}}"
        else:
            body += f"{t * 100:.2f}%{{{state(u)}}}"
    S.css.append(f".{idn}{{animation:{idn} {period}s linear infinite}}@keyframes {idn}{{{body}}}")
    return idn


def hero():
    W, H = 1200, 420
    S = Sheet(16)
    T0, STEP = 1.6, 2.1  # first turn, length of one turn
    TEND = T0 + len(SKILLS) * STEP  # 12.1: the last plate is back down
    END = 15.3  # everything leaves
    cx, ph = 892, 44
    widths = [272, 300, 328, 356, 384]  # bottom plate first, like the logo: wider towards the top
    b = []

    # left: label, title, tagline, and the claim of the plate whose turn it is
    b.append(mono(64, 118, "FIVE CLAUDE CODE SKILLS", P["accent"], size=12, weight=600, track=1.25))
    b.append(sans(62, 178, "bobo-cooking-stack", "url(#ink)", size=54, weight=700, extra='letter-spacing="-1.2"'))
    b.append(sans(64, 222, "The only way to use agents.", P["ink2"], size=24))
    b.append(f'<path d="M64 254h40" stroke="{P["line"]}" stroke-width="2" stroke-linecap="round"/>')

    plates = []
    for i, (name, base, tint, claim) in enumerate(SKILLS):
        a = T0 + i * STEP
        last = i == len(SKILLS) - 1
        # claim: comes from 6 px below, leaves fast; only the last one is there without animation
        c = S.enter(a + 0.15, END if last else a + STEP - 0.25, dy=6)
        b.append(
            f'<g class="{c}"{"" if last else " opacity=\"0\""}>'
            f'<circle cx="69" cy="285" r="4" fill="{tint}"/>'
            + mono(82, 290, name, tint, size=14, weight=600)
            + sans(64, 322, html.escape(claim), P["ink"], size=21, weight=600)
            + "</g>"
        )

        w = widths[i]
        x, y = cx - w / 2, 322 - i * 53
        t_in = 0.3 + i * 0.08
        drop = S.anim(
            [
                (t_in, "opacity:0;transform:translateY(-20px)", EASE_OUT),
                (t_in + 0.5, "opacity:1;transform:translateY(0)", None),
                (END, "opacity:1;transform:translateY(0)", EASE_OUT),
                (END + 0.2, "opacity:0;transform:translateY(0)", None),
            ]
        )
        lift = S.anim(
            [
                (a, "transform:translateY(0)", EASE_IO),
                (a + 0.3, "transform:translateY(-6px)", None),
                (a + STEP - 0.3, "transform:translateY(-6px)", EASE_IO),
                (a + STEP, "transform:translateY(0)", None),
            ]
        )
        # the plates whose turn it is not are dimmed, so the lifted one reads as the bright one
        pts = []
        if i > 0:
            pts += [(T0, "opacity:0", EASE_OUT), (T0 + 0.3, "opacity:.42", None), (a, "opacity:.42", EASE_OUT), (a + 0.3, "opacity:0", None)]
        if not last:
            pts += [(a + STEP - 0.3, "opacity:0", EASE_OUT), (a + STEP, "opacity:.42", None), (TEND - 0.3, "opacity:.42", EASE_OUT), (TEND, "opacity:0", None)]
        dim = S.anim(pts)
        pill = f'x="{x:g}" y="{y}" width="{w}" height="{ph}" rx="{ph / 2:g}"'
        plates.append(
            f'<g class="{drop}"><g class="{lift}">'
            f'<rect {pill} fill="{base}"/>'
            f'<rect x="{x + 1:g}" y="{y + 1}" width="{w - 2}" height="{ph - 2}" rx="{ph / 2 - 1:g}" fill="none" stroke="{tint}" stroke-opacity=".7" stroke-width="1.5"/>'
            + icon(name, x + 32, y + ph / 2, 26, "#ffffff", sw=1.9)
            + mono(cx, y + 28, "/" + name, "#ffffff", size=17, weight=600, anchor="middle")
            + f'<rect class="{dim}" {pill} fill="{P["bg"]}" opacity="0"/>'
            "</g></g>"
        )

    # steam above the top plate, as in the logo; it rises at a constant pace
    vis = S.anim([(0.9, "opacity:0", EASE_OUT), (1.5, "opacity:1", None), (END, "opacity:1", EASE_OUT), (END + 0.2, "opacity:0", None)])
    wisps = ""
    for k, (dx, top) in enumerate([(-44, 44), (0, 34), (44, 44)]):
        wisps += (
            f'<path class="{steam(S, k * 0.37)}" d="M{cx + dx} {top}c-9 13 9 18 0 31" fill="none" stroke="#FDBA74" '
            f'stroke-width="4" stroke-linecap="round" opacity=".8"/>'
        )
    b.append(f'<g class="{vis}">{wisps}</g>')
    b.extend(plates)

    label = (
        "bobo-cooking-stack. The only way to use agents. A stack of five plates, one per skill: "
        "/glendonize, /grilling, /whiteboard, /firstclaude, /firstboat."
    )
    write("hero", doc(label, S, "".join(b), P, W, H, glow=(cx, 230, P["accent"])))


# ---------------------------------------------------------------- skills


def wobbly_box(x, y, w, h):
    """A rectangle as one hand-drawn stroke: bowed sides, corners that do not quite meet."""
    return (
        f"M{x + 2} {y + 1}Q{x + w / 2:g} {y - 1.5} {x + w - 1} {y + 1.5}Q{x + w + 1.5} {y + h / 2:g} {x + w - 0.5} {y + h - 1}"
        f"Q{x + w / 2:g} {y + h + 1.5} {x + 1} {y + h - 0.5}Q{x - 1.5} {y + h / 2:g} {x + 2.5} {y - 1.5}"
    )


def skills():
    W, H = 896, 776
    S = Sheet(18)
    SLOT = 2.5
    T = [0.4 + i * SLOT for i in range(5)] + [14.8]  # 0.4, 2.9, 5.4, 7.9, 10.4; the last scene is longer, it ends at 14.8
    END = 17.5
    pw, ph = 256, 304
    # three panels, then two: the fifth scene needs the room of two panels for its boats
    panels = [(48, 112, pw), (320, 112, pw), (592, 112, pw), (48, 432, pw), (320, 432, 2 * pw + 16)]
    b = []
    b.append(mono(48, 50, "WHAT EACH SKILL DOES", P["accent"], size=12, weight=600, track=1.25))
    b.append(sans(48, 84, "Five Claude Code skills for building real software with AI agents.", P["ink"], size=22, weight=600))

    captions = ["You check proof, not code.", "Nothing gets built by guess.", "You draw, Claude reads it back.", "One session, a whole crew.", "The same crew on rented machines. Their work comes back, the boats go."]
    for i, (name, base, tint, _) in enumerate(SKILLS):
        px, py, pw = panels[i]
        on = S.visible(T[i], T[i + 1] - 0.2)
        b.append(
            f'<rect x="{px}" y="{py}" width="{pw}" height="{ph}" rx="12" fill="{P["panel"]}" stroke="{P["line"]}"/>'
            # the mark of the scene that is playing
            f'<g class="{on}" opacity="0"><rect x="{px}" y="{py}" width="{pw}" height="{ph}" rx="12" fill="{tint}" fill-opacity=".05" stroke="{tint}" stroke-width="1.5"/>'
            f'<circle cx="{px + pw - 24}" cy="{py + 28}" r="4" fill="{tint}"/></g>'
            + icon(name, px + 30, py + 28, 24, tint)
            + mono(px + 52, py + 33, name, tint, size=15, weight=600)
            + f'<path d="M{px + 20} {py + 52}h{pw - 40}" stroke="{P["line"]}"/>'
            + sans(px + 20, py + 280, captions[i], P["muted"], size=13.5)
        )

    # 1 glendonize: what it gives a repo, group after group (notes, checks, harness), the
    # code citing a numbered decision, and last the shield
    (px, py, _), t0, tint = panels[0], T[0], SKILLS[0][2]
    groups = [("notes", ["AGENTS.md", "decision log"]), ("checks", ["drills", "boundary checks"]), ("harness", ["push pipeline", "guards"])]
    starts = [t0 + 0.15, t0 + 1.0, t0 + 1.45]  # the citation is drawn between the first and the second group
    for g, (title, items) in enumerate(groups):
        gy = py + 76 + g * 62
        b.append(
            mono(px + 20, gy, title.upper(), tint, size=11, weight=600, track=1.2)
            + f'<path d="M{px + 21} {gy + 9}v32" stroke="{P["dim"]}" stroke-width="1.5" stroke-linecap="round"/>'
        )
        for k, item in enumerate(items):
            b.append(mono(px + 32, gy + 20 + k * 20, item, P["ink"], size=13, cls=S.enter(starts[g] + k * 0.07, END, dur=0.4)))
    # a source file whose comment cites the decision log
    fx, fy = px + 178, py + 66
    b.append(
        f'<path d="M{fx} {fy}h46l12 12v42h-58z" fill="{P["bg"]}" stroke="{P["dim"]}" stroke-width="1.5" stroke-linejoin="round"/>'
        f'<path d="M{fx + 9} {fy + 15}h24M{fx + 9} {fy + 43}h34" stroke="{P["dim"]}" stroke-width="1.6" stroke-linecap="round"/>'
        + mono(fx + 9, fy + 33, "D-014", tint, size=12, weight=600)
        + f'<path class="{S.draw(t0 + 0.55, END, dur=0.35)}" d="M{fx - 5} {fy + 30}c-16 0 -20 9 -38 19m7.5 -8l-8 8l11 1.5" fill="none" stroke="{tint}" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" pathLength="1" stroke-dasharray="1"/>'
    )
    sx, sy = px + 204, py + 206
    b.append(f'<defs><path id="sh1" d="M48 20l24 9v17c0 15-10 26-24 31-14-5-24-16-24-31V29z" stroke-width="2.4" stroke-linejoin="round"/></defs>')
    place = f'<g transform="translate({sx - 36} {sy - 36}) scale(.75)">'
    b.append(f'{place}<use href="#sh1" fill="{P["panel"]}" stroke="{P["dim"]}"/></g>')
    b.append(
        f'<g class="{S.enter(t0 + 1.95, END, scale=0.9, dur=0.4)}">{place}'
        f'<use href="#sh1" fill="{P["panel"]}" stroke="{P["panel"]}"/><use href="#sh1" fill="{tint}" fill-opacity=".16" stroke="{tint}"/>'
        f'<path d="M37 48l8 8 15-16" fill="none" stroke="{tint}" stroke-width="3.6" stroke-linecap="round" stroke-linejoin="round"/></g></g>'
    )

    # 2 grilling: a decision tree, the open nodes are settled one by one
    (px, py, _), t0, tint = panels[1], T[1], SKILLS[1][2]
    cx = px + 128
    ry, y1, y2 = py + 84, py + 146, py + 212
    nodes = [(cx - 54, y1, cx, ry + 13), (cx - 90, y2, cx - 54, y1 + 13), (cx - 18, y2, cx - 54, y1 + 13), (cx + 54, y1, cx, ry + 13), (cx + 54, y2, cx + 54, y1 + 13)]
    for nx, ny, fx, fy in nodes:
        m = (fy + ny - 13) / 2
        b.append(f'<path d="M{fx} {fy}C{fx} {m:g} {nx} {m:g} {nx} {ny - 13}" fill="none" stroke="{P["dim"]}" stroke-width="1.5"/>')
    b.append(
        f'<rect x="{cx - 46}" y="{ry - 13}" width="92" height="26" rx="13" fill="{tint}" fill-opacity=".16" stroke="{tint}" stroke-width="1.5"/>'
        + mono(cx, ry + 4.5, "outcome", P["ink"], size=13, anchor="middle")
    )
    for k, (nx, ny, _, _) in enumerate(nodes):
        t = t0 + 0.3 + k * 0.4
        b.append(
            f'<circle cx="{nx}" cy="{ny}" r="13" fill="{P["panel"]}" stroke="{P["dim"]}" stroke-width="1.5" stroke-dasharray="3 3.5"/>'
            + mono(nx, ny + 4.5, "?", P["muted"], size=13, anchor="middle", cls=S.hidden(t, END + 0.15), extra='opacity="0"')
            + check(nx, ny, tint, r=13, back=P["panel"], cls=S.enter(t, END, scale=0.9, dur=0.35))
        )

    # 3 whiteboard: boxes and arrows drawn by hand, one stroke after the other
    (px, py, _), t0, tint = panels[2], T[2], SKILLS[2][2]
    b.append(f'<rect x="{px + 20}" y="{py + 66}" width="216" height="182" rx="8" fill="{P["bg"]}" stroke="{P["line"]}"/>')
    bw, bh = 80, 36
    boxes = [(px + 32, py + 82, "form"), (px + 144, py + 82, "validate"), (px + 88, py + 190, "charge")]
    arrows = [
        f"M{px + 115} {py + 100}q13 -3 25 0.5m-7 -5.5l7.5 5.5l-8 5",
        f"M{px + 186} {py + 122}c2 30 -14 44 -34 64m9.5 -2.5l-10 3l1.5 -10",
    ]
    stroke = f'fill="none" stroke="{tint}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" pathLength="1" stroke-dasharray="1"'
    t = t0 + 0.2
    for k, (x, y, text) in enumerate(boxes):
        b.append(f'<path class="{S.draw(t, END, dur=0.45)}" d="{wobbly_box(x, y, bw, bh)}" {stroke}/>')
        b.append(mono(x + bw / 2, y + 22, text, P["ink"], size=12, anchor="middle", cls=S.visible(t + 0.25, END)))
        t += 0.45
        if k < 2:
            b.append(f'<path class="{S.draw(t, END, dur=0.3)}" d="{arrows[k]}" {stroke}/>')
            t += 0.3

    # 4 firstclaude: one terminal hands tasks to three, they report back
    (px, py, _), t0, tint = panels[3], T[3], SKILLS[3][2]
    cx = px + 128
    ty, cy = py + 68, py + 190
    crew = [px + 52, px + 128, px + 204]
    for x in crew:
        b.append(f'<path d="M{cx} {ty + 58}L{x} {cy}" stroke="{P["dim"]}" stroke-width="1.5" stroke-dasharray="2 4" stroke-linecap="round"/>')
    b.append(mini_term(cx - 56, ty, 112, 58, P, tint))
    b.append(f'<defs>{paper_def(P)}<g id="mt">{mini_term(-32, 0, 64, 50, P, tint)}</g></defs>')
    for x in crew:
        b.append(f'<use href="#mt" x="{x}" y="{cy}"/>')
    for k, x in enumerate(crew):
        dx, dy = x - cx, cy - 16 - (ty + 72)
        b.append(paper(cx, ty + 72, tint, S.travel(t0 + 0.25 + k * 0.08, dx, dy)))
        b.append(check(x + 16, cy + 36, tint, r=7, back=P["bg"], cls=S.enter(t0 + 1.05 + k * 0.08, END, scale=0.9, dur=0.35)))
        b.append(paper(x, cy - 16, P["ink"], S.travel(t0 + 1.5 + k * 0.08, -dx, -dy)))
    b.append(check(cx + 38, ty + 40, tint, r=9, back=P["bg"], cls=S.enter(t0 + 2.2, END, scale=0.9, dur=0.35)))

    # 5 firstboat: one laptop sends tasks to several boats, the work comes back, the boats are gone
    (px, py, _), t0, tint = panels[4], T[4], SKILLS[4][2]
    lx, ly = px + 24, py + 112
    GONE = t0 + 3.6
    boats = [(px + 294, py + 60), (px + 440, py + 112), (px + 294, py + 164)]  # middle and top of each boat
    for x, y in boats:
        b.append(f'<path d="M{lx + 132} {ly + 42}L{x - 46} {y + 46}" stroke="{P["dim"]}" stroke-width="1.5" stroke-dasharray="2 4" stroke-linecap="round"/>')
    b.append(
        mini_term(lx, ly, 124, 76, P, tint)
        + f'<path d="M{lx - 8} {ly + 82}h140l-7 8h-126z" fill="{P["bg"]}" stroke="{P["dim"]}" stroke-width="1.5" stroke-linejoin="round"/>'
        + mono(lx + 62, ly + 112, "your laptop", P["muted"], size=12, anchor="middle")
    )
    b.append(f'<defs><g id="bt" transform="scale(.95)" fill="{P["bg"]}" stroke="{tint}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">{ICONS["firstboat"]}</g></defs>')
    for k, (x, y) in enumerate(boats):
        t = t0 + 0.15 + k * 0.1
        there = S.anim(
            [
                (t, "opacity:0;transform:translateX(18px)", EASE_OUT),
                (t + 0.5, "opacity:1;transform:translateX(0)", None),
                (GONE + k * 0.1, "opacity:1;transform:translateX(0)", EASE_IO),
                (GONE + k * 0.1 + 0.5, "opacity:0;transform:translateX(18px)", None),
            ]
        )
        b.append(
            f'<path d="M{x - 42} {y + 79}q7 -5 14 0t14 0t14 0t14 0t14 0t14 0" fill="none" stroke="{P["dim"]}" stroke-width="1.5" stroke-linecap="round"/>'
            f'<g class="{there}"><use href="#bt" x="{x - 46}" y="{y - 8}"/>'
            + mono(x, y + 64, f"boat-{k + 1}", P["ink"], size=11.5, anchor="middle")
            + check(x + 30, y + 10, tint, r=8, back=P["panel"], cls=S.enter(t0 + 1.75 + k * 0.1, END, scale=0.9, dur=0.35))
            + "</g>"
        )
        ax, ay = lx + 146, ly + 42
        dx, dy = x - 58 - ax, y + 46 - ay
        b.append(paper(ax, ay, tint, S.travel(t0 + 0.9 + k * 0.1, dx, dy)))
        b.append(paper(x - 58, y + 46, P["ink"], S.travel(t0 + 2.35 + k * 0.1, -dx, -dy)))
    b.append(check(lx + 104, ly + 56, tint, r=9, back=P["bg"], cls=S.enter(t0 + 3.2, END, scale=0.9, dur=0.35)))

    label = (
        "Five scenes: glendonize gives a repo notes, checks and a harness, the code cites a numbered decision, and it ends in a shield; "
        "grilling settles the open nodes of a decision tree; whiteboard draws boxes and arrows by hand; "
        "firstclaude hands tasks from one terminal to three and gets their reports back; "
        "firstboat sends tasks from one laptop to three boats, the work comes back and the boats are gone."
    )
    write("skills", doc(label, S, "".join(b), P, W, H, glow=(448, 400, P["accent"])))


# ---------------------------------------------------------------- install


def install():
    W, H = 1200, 304
    S = Sheet(13)
    END = 12.3
    tx, ty, tw, th = 472, 48, 664, 208
    b = []
    b.append(mono(64, 118, "INSTALL", P["accent"], size=12, weight=600, track=1.25))
    b.append(sans(64, 158, "As a Claude Code plugin", "url(#ink)", size=30, weight=700, extra='letter-spacing="-.4"'))
    b.append(sans(64, 190, "Each skill&apos;s own page has the details.", P["muted"], size=15))

    b.append(f'<clipPath id="tc"><rect x="{tx + 1}" y="{ty + 35}" width="{tw - 2}" height="{th - 36}"/></clipPath>')
    b.append(terminal(tx, ty, tw, th, "claude", P))
    x0 = tx + 44
    cmds = ["/plugin marketplace add bobocs50/bobo-cooking-stack", "/plugin install bobo-cooking-stack@bobo-cooking-stack"]
    t = 0.6
    for k, cmd in enumerate(cmds):
        y = ty + 70 + k * 36
        t1 = t + len(cmd) * 0.055
        line, _ = typed(S, x0, y, cmd, t, END, P, "tc", cur_in=t - 0.4, cur_out=t1 + 0.35)
        b.append(mono(tx + 22, y, "&gt;", P["accent"], weight=600, cls=S.visible(t - 0.4, END)))
        b.append(line)
        t = t1 + 0.75
    # what the plugin brings: the five skills
    cx = x0 - 22 + 0
    for k, (name, base, tint, _) in enumerate(SKILLS):
        w = len(name) * 7.8 + 40
        tc = t - 0.1 + k * 0.07
        b.append(
            f'<g class="{S.enter(tc, END, dy=8, dur=0.45)}">'
            f'<rect x="{cx:g}" y="{ty + 136}" width="{w:g}" height="32" rx="16" fill="{tint}" fill-opacity=".1" stroke="{tint}" stroke-opacity=".55"/>'
            + check(cx + 16, ty + 152, tint, r=8)
            + mono(cx + 30, ty + 156.5, name, P["ink"], size=13)
            + "</g>"
        )
        cx += w + 9

    label = (
        "A terminal types /plugin marketplace add bobocs50/bobo-cooking-stack, then /plugin install "
        "bobo-cooking-stack@bobo-cooking-stack; the five skills appear: glendonize, grilling, whiteboard, firstclaude, firstboat."
    )
    write("install", doc(label, S, "".join(b), P, W, H, glow=(tx + tw / 2, 150, P["accent"])))


# hero.svg is the tugboat banner now, built from hero/ (see hero/NOTES.md)
skills()
install()
