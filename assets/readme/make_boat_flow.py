"""Writes ../firstboat-flow.svg, the moving picture on firstboat's own page.

    python make_boat_flow.py [out_file] [freeze_seconds]

Standard library only. Drawn on a grid of 6 px squares; everything that moves
does so in whole squares. With freeze_seconds the loop is paused at that second.
"""
import html
import math
import random
import sys
from pathlib import Path

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent.parent / "firstboat-flow.svg"
FREEZE = float(sys.argv[2]) if len(sys.argv) > 2 else None

MONO = "ui-monospace,SFMono-Regular,'Cascadia Mono',Consolas,'Liberation Mono',Menlo,monospace"
Q = 6  # one square
COLS, ROWS, HORIZON = 150, 56, 23
BAR = 42  # the status bar under the picture
W, H = COLS * Q, ROWS * Q + BAR
LOOP = 16

NIGHT, DEEP, BLUE = "#082F49", "#0C4A6E", "#0369A1"
SKY = ["#0369A1", "#0F78B0", "#2A8BC0", "#4A9ECD", "#70B4DA", "#9CCCE7", "#C5E2F2"]
SEA = ["#8CC3E0", "#5FA9D0", "#3B92C2", "#1F7FB3", "#0F70A6", "#0A6699"]
FOAM, WHITE, SHADE = "#D8ECF7", "#FFFFFF", "#B5D6E9"

BAYER = [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]


def pixels(cells):
    """{(col, row): colour} -> one path per colour, neighbours in a row joined."""
    rows = {}
    for (c, r), col in cells.items():
        rows.setdefault((col, r), []).append(c)
    paths = {}
    for (col, r), cs in sorted(rows.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        cs.sort()
        start = prev = cs[0]
        for c in cs[1:] + [None]:
            if c is not None and c == prev + 1:
                prev = c
                continue
            n = prev - start + 1
            paths.setdefault(col, []).append(f"M{start} {r}h{n}v1h-{n}z")
            start = prev = c
    return "".join(f'<path fill="{col}" d="{"".join(d)}"/>' for col, d in paths.items())


def ramp(colours, u, c, r):
    """A colour between two of the ramp, mixed by an ordered dither in wide dashes."""
    v = max(0.0, min(0.999, u)) * (len(colours) - 1)
    i = int(v)
    return colours[i + (v - i > (BAYER[r % 4][(c // 3) % 4] + 0.5) / 16)]


def finer(colours, n=3):
    """The same ramp with n steps between two colours, so the dither stays quiet."""
    rgb = [[int(c[i : i + 2], 16) for i in (1, 3, 5)] for c in colours]
    out = []
    for a, b in zip(rgb, rgb[1:]):
        for k in range(n):
            out.append("#" + "".join(f"{round(x + (y - x) * k / n):02X}" for x, y in zip(a, b)))
    return out + [colours[-1]]


AIR, WATER = finer(SKY), finer(SEA)
SUN = (116, 12)


def scenery():
    rnd = random.Random(7)
    cells = {}
    for r in range(ROWS):
        for c in range(COLS):
            if r < HORIZON:
                near = max(0.0, 1 - math.hypot((c - SUN[0]) / 2.3, r - SUN[1]) / 17)
                cells[c, r] = ramp(AIR, 0.62 * (r / HORIZON) ** 1.3 + 0.75 * near**1.5, c, r)
            else:
                path = max(0.0, 1 - abs(c - SUN[0]) / 20) * 0.35
                cells[c, r] = ramp(WATER, ((r - HORIZON) / (ROWS - HORIZON)) ** 0.6 * 1.05 - path, c, r)
    for _ in range(12):  # clouds: long flat dashes
        c, r, n = rnd.randrange(44, 136), rnd.randrange(3, 14), rnd.randrange(5, 16)
        for k in range(n):
            if c + k < COLS:
                cells[c + k, r] = SKY[5] if 2 < k < n - 3 else SKY[4]
    for dr in range(-3, 4):
        for dc in range(-3, 4):
            if dr * dr + dc * dc <= 10:
                cells[SUN[0] + dc, SUN[1] + dr] = WHITE
    for c in range(COLS):  # far hills
        h = 2.4 + 1.8 * math.sin(c / 13 + 1) + 1.1 * math.sin(c / 5.1)
        for k in range(max(0, round(h))):
            cells[c, HORIZON - 1 - k] = SKY[2]
            if k < h - 1:
                cells[c, HORIZON + k] = SEA[2]
    for x, h in [(1, 11), (5, 15), (9, 9), (13, 12), (17, 7), (21, 5), (134, 5), (138, 8), (142, 13), (147, 10)]:  # firs
        for k in range(h):
            half = min(3, k // 3 + (k % 3 == 2))
            for dc in range(-half, half + 1):
                if 0 <= x + dc < COLS:
                    cells[x + dc, HORIZON - h + k] = DEEP if dc <= 0 else BLUE
                    if k > h // 2 and (k + dc) % 3:
                        cells[x + dc, HORIZON + (h - 1 - k)] = SEA[4]
    return cells


def pier():
    cells = {}
    for c in range(0, 35):
        cells[c, 41] = SKY[4]
        cells[c, 42] = DEEP
        cells[c, 43] = NIGHT
    for x in (3, 13, 23, 32):
        for r in range(44, 50):
            cells[x, r] = cells[x + 1, r] = NIGHT if r < 48 else DEEP
    # the laptop
    for c in range(8, 29):
        for r in range(26, 39):
            edge = c in (8, 28) or r in (26, 38)
            cells[c, r] = FOAM if edge else NIGHT
    for c in range(5, 32):
        cells[c, 39] = WHITE
        cells[c, 40] = SHADE
    return cells


BOAT = [
    ".......MWWW......",
    ".......MWW.......",
    ".......M.........",
    ".WWWWWWWWWWWWWW..",
    "..WWWWWWWWWWWWWW.",
    "..WWWWWWWWWWWWWS.",
    "...WWWWWWWWWWWWS.",
    "...WWWWWWWWWWWWS.",
    "...WWWWWWWWWWWWS.",
    "..WWWWWWWWWWWWSS.",
    "..WWWWWWWWWWWWS..",
    ".SSSSSSSSSSSSSS..",
    ".......M........D",
    ".......M......DDD",
    "DDDDDDDDDDDDDDDD.",
    ".DDDDDDDDDDDDDD..",
    "..NNNNNNNNNNNN...",
]
MIRROR = ["..D.DDDDDDD.DD...", "....FF.SSSSS.FF..", "...SS..WWW..S....", ".....S..SS......."]
INK = dict(W=WHITE, S=SHADE, M=DEEP, D=DEEP, N=NIGHT, F=BLUE)


def sprite(rows):
    return {(c, r): INK[ch] for r, line in enumerate(rows) for c, ch in enumerate(line) if ch != "."}


CSS = []


def pct(t):
    return f"{t / LOOP * 100:.3f}".rstrip("0").rstrip(".") + "%"


def anim(name, points):
    """points: (second, css, number of steps to the next point or 0 for a hold)."""
    body = ""
    for t, css, steps in points:
        body += f"{pct(t)}{{{css};animation-timing-function:{f'steps({steps})' if steps else 'step-end'}}}"
    CSS.append(f".{name}{{animation:{name} {LOOP}s infinite}}@keyframes {name}{{{body}}}")
    return name


def shown(name, t_in, t_out):
    """There from t_in to t_out, without a fade: pixels are on or off."""
    if t_in == 0:
        return anim(name, [(0, "opacity:1", 0), (t_out, "opacity:0", 0), (LOOP, "opacity:0", 0)])
    if t_out == LOOP:
        return anim(name, [(0, "opacity:0", 0), (t_in, "opacity:1", 0), (LOOP, "opacity:1", 0)])
    return anim(name, [(0, "opacity:0", 0), (t_in, "opacity:1", 0), (t_out, "opacity:0", 0), (LOOP, "opacity:0", 0)])


def at_rest(name, t_out, t_back):
    """There at both ends of the loop, so the loop starts over without a jump."""
    return anim(name, [(0, "opacity:1", 0), (t_out, "opacity:0", 0), (t_back, "opacity:1", 0), (LOOP, "opacity:1", 0)])


def move(dx, dy):
    return f"transform:translate({dx}px,{dy}px)"


def text(x, y, s, fill, size=15, anchor="start", cls="", extra="", weight=400):
    w = len(s) * size * 0.6
    x -= {"start": 0, "middle": w / 2, "end": w}[anchor]
    c = f' class="{cls}"' if cls else ""
    return f'<text{c} x="{x:g}" y="{y:g}" font-size="{size}" font-weight="{weight}" fill="{fill}" textLength="{w:g}" {extra}>{html.escape(s)}</text>'


ORDER, START, SEND, WORK, BACK, CHECKED, GONE, REST = 0.6, 2.0, 4.6, 6.2, 8.6, 10.6, 12.4, 15.5


def main():
    b = [f'<g transform="scale({Q})" shape-rendering="crispEdges">{pixels(scenery())}']

    # the glitter on the water: four sets of dashes that take turns, about four changes a second
    rnd = random.Random(3)
    for k in range(4):
        dash = {}
        for _ in range(17):
            c, r, n = rnd.randrange(38, 146), rnd.randrange(HORIZON + 4, ROWS - 1), rnd.randrange(2, 7)
            for i in range(n):
                if c + i < COLS:
                    dash[c + i, r] = SEA[0] if r < 40 else SEA[2]
        for _ in range(9):
            r = rnd.randrange(HORIZON, ROWS)
            c = SUN[0] + rnd.randrange(-7, 5)
            for i in range(rnd.randrange(2, 5)):
                dash[c + i, r] = FOAM
        b.append(f'<g class="gl" style="animation-delay:{-k * 0.5:g}s"{"" if k < 2 else " opacity=\"0\""}>{pixels(dash)}</g>')
    CSS.append(".gl{animation:gl 2s step-end infinite}@keyframes gl{0%{opacity:1}50%{opacity:0}100%{opacity:1}}")
    b.append(pixels(pier()) + "</g>")

    # the order on the laptop
    b.append(text(60, 186, ">", SKY[5], 15, weight=700))
    b.append(text(74, 186, "max 3: ...", WHITE, 14, cls=shown("o1", ORDER, REST)))
    b.append(text(60, 212, "3 tasks back", SKY[5], 14, cls=shown("o2", CHECKED, REST)))

    # the boats: they sail in from the right, stay, and sail off again
    b.append(f'<defs><g id="b" transform="scale({Q})" shape-rendering="crispEdges">{pixels(sprite(BOAT))}</g>')
    b.append(f'<g id="m" transform="scale({Q})" shape-rendering="crispEdges" opacity=".75">{pixels(sprite(MIRROR))}</g>')
    b.append(f'<g id="p" transform="scale({Q})" shape-rendering="crispEdges">{pixels({(c, r): (DEEP if (c in (1, 2)) and r in (1, 3) else WHITE) for c in range(4) for r in range(5)})}</g></defs>')
    for k, (c, r) in enumerate([(58, 12), (84, 35), (122, 19)]):
        off = math.ceil((COLS - c + 2) / 2) * 2
        n, far = off // 2, off * Q
        a, z = START + 0.25 * k, GONE + 0.35 * (2 - k)  # the last in line leaves first, so none passes another
        sail = anim(f"s{k}", [(0, move(far, 0), 0), (a, move(far, 0), n), (a + 1.7, move(0, 0), 0), (z, move(0, 0), n), (z + 1.5, move(far, 0), 0), (LOOP, move(far, 0), 0)])
        CSS.append(f".bob{k}{{animation:bob 2.4s step-end -{k * 0.7:g}s infinite}}")
        x, y = c * Q, r * Q
        b.append(
            f'<g class="{sail}"><use href="#m" x="{x}" y="{y + 17 * Q}"/><g class="bob{k}"><use href="#b" x="{x}" y="{y}"/>'
            + text(x + 24, y + 38, f"boat-{k + 1}", BLUE, 15, weight=700)
            + text(x + 24, y + 58, "> ...", BLUE, 14, cls=shown(f"w{k}", WORK + 0.1 * k, BACK - 0.4 + 0.2 * k), extra='opacity="0"')
            + f'<path class="{shown(f"c{k}", BACK - 0.4 + 0.2 * k, LOOP)}" fill="{BLUE}" shape-rendering="crispEdges" d="M{x + 38} {y + 54}h4v4h4v-4h4v-4h4v-4h4v4h-4v4h-4v4h-4v4h-4v-4h-4z"/>'
            + "</g></g>"
        )
        # a task goes out, the work comes back
        px, py = 31 * Q, 33 * Q
        ex, ey = x - 4 * Q, y + 10 * Q
        dx, dy = ex - px, ey - py
        steps = round(abs(dx) / 12)
        ts, tb = SEND + 0.2 * k, BACK + 0.2 * k
        dur = 1.2
        go = anim(f"g{k}", [(0, "opacity:0;" + move(0, 0), 0), (ts, "opacity:1;" + move(0, 0), steps), (ts + dur, "opacity:1;" + move(dx, dy), 0), (ts + dur + 0.1, "opacity:0;" + move(dx, dy), 0), (LOOP, "opacity:0;" + move(0, 0), 0)])
        back = anim(f"r{k}", [(0, "opacity:0;" + move(0, 0), 0), (tb, "opacity:1;" + move(0, 0), steps), (tb + dur, "opacity:1;" + move(-dx, -dy), 0), (tb + dur + 0.1, "opacity:0;" + move(-dx, -dy), 0), (LOOP, "opacity:0;" + move(0, 0), 0)])
        b.append(f'<g class="{go}" opacity="0"><use href="#p" x="{px}" y="{py}"/></g><g class="{back}" opacity="0"><use href="#p" x="{ex}" y="{ey}"/></g>')
    CSS.append("@keyframes bob{0%{transform:translateY(0)}50%{transform:translateY(6px)}100%{transform:translateY(0)}}")

    # the status bar: what happens now, and how many boats run
    y0 = ROWS * Q
    b.append(f'<rect y="{y0}" width="{W}" height="{BAR}" fill="{DEEP}"/><rect x="24" y="{y0 + 17}" width="8" height="8" fill="{SKY[5]}"/>')
    says = [
        (REST, START, "You give one order and a maximum"),
        (START, SEND, "One boat starts per task"),
        (SEND, WORK, "Each boat gets its task"),
        (WORK, BACK, "Claude Code works on every boat"),
        (BACK, CHECKED, "The work comes back to your laptop"),
        (CHECKED, GONE, "Checked, merged when you say yes"),
        (GONE, GONE + 2.2, "Deleting the boats"),
        (GONE + 2.2, REST, "The boats are deleted"),
    ]
    for i, (t0, t1, s) in enumerate(says):
        b.append(text(44, y0 + 26, s, WHITE, 15, cls=shown(f"t{i}", t0, t1) if i else at_rest("t0", t1, t0), extra="" if i == 5 else 'opacity="0"'))
    counts = [(0, GONE + 2.2), (1, START + 0.6), (2, START + 0.9), (3, START + 1.2), (2, GONE + 1.5), (1, GONE + 1.85)]
    for i, (n, t0) in enumerate(counts):
        t1 = counts[i + 1][1] if i + 1 < len(counts) else GONE + 2.2
        s = f"{n} boat{'' if n == 1 else 's'} running"
        b.append(text(W - 24, y0 + 26, s, SKY[5], 15, "end", cls=shown(f"n{i}", t0, t1) if i else at_rest("n0", t1, t0), extra="" if n == 3 else 'opacity="0"'))

    label = "One order on your laptop starts three boats, boat-1 to boat-3. Each gets a task and runs Claude Code, the work comes back to the laptop, and the boats are deleted."
    freeze = f"*{{animation-play-state:paused!important;animation-delay:-{FREEZE}s!important}}" if FREEZE is not None else ""
    style = f"text{{font-family:{MONO};font-variant-ligatures:none}}" + "".join(CSS) + "@media (prefers-reduced-motion:reduce){*{animation:none!important}}" + freeze
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-label="{label}"><title>{label}</title>'
        f"<style>{style}</style>{''.join(b)}</svg>"
    )
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(svg.replace(" >", ">"), encoding="utf-8", newline="\n")
    print(OUT.name, len(svg.encode("utf-8")))


main()
