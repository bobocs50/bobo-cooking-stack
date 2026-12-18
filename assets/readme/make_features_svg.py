"""Writes the feature pictures of the root README, in the banner's family (its sea, tugboat, type):

    ../night-boat.svg     the night: /night-boat, the login check, the proof on each boat, Claude reads, night/<date>, /ahoy
    ../push-pipeline.svg  glendonize's push pipeline: second reviewer, Claude checks, unusual inputs, the pull request page, your word

    python3 make_features_svg.py [<banner.svg> [<out_dir> [freeze_seconds]]]

Uses the helpers of make_pages_svg.py (same look, same 12 s loop, same sizes: titles 26, words 22).
Needs what family.py needs; set FONT_DIR to the Bricolage Grotesque files folder.
"""
import pathlib
from make_pages_svg import *   # noqa: F401,F403 - Pic, card, arrow, chip, badge, check, w, wrap, the faces, the colours
from make_pages_svg import OUT, W, GLASSFILL


def cards(p, items, y, hh, x0=24, x1=W - 24, gap=18, first=1, first_t=0.6, step=0.8, weights=None):
    """Numbered cards in one row from x0 to x1: (title, words, who). -> [(x, width, t)]; arrows between them."""
    n = len(items); weights = weights or [1] * n; unit = (x1 - x0 - gap * (n - 1)) / sum(weights)
    outs = []; x = x0
    for k, (title, desc, who) in enumerate(items):
        ww = unit * weights[k]; t = first_t + k * step
        g = [card(p, f"{x:.0f}", y, f"{ww:.0f}", hh, ""), badge(x + 26, y + 30, first + k, "")]
        heads = wrap(title, 26, ww - 24, F_NAME)
        for j, ln in enumerate(heads):
            g.append(w(ln, 26, x + 14, y + 80 + j * 30, F_NAME, INK))
        ty = y + 80 + 30 * len(heads) + 4
        for j, ln in enumerate(wrap(desc, 22, ww - 24, F_BODY)):
            g.append(w(ln, 22, x + 14, ty + j * 28, F_BODY, FOAM))
        assert ty + 28 * (len(wrap(desc, 22, ww - 24, F_BODY)) - 1) < y + hh - 56, (title, "words run into the chip")
        if who:
            g.append(chip(x + 14, y + hh - 48, who, F_NAME, "", SUN if who in ("you", "your choice") else FOAM)[0])
        p.add(f'<g class="{p.anim(t, dy=12)}">' + "".join(g) + "</g>")
        outs.append((x, ww, t)); x += ww + gap
    for k in range(n - 1):
        x, ww, t = outs[k]
        p.add(arrow(x + ww + 3, y + hh / 2, x + ww + gap - 3, y + hh / 2, p.anim(t + 0.45, dy=0)))
    return outs


def bar(p, y, words_, t, mark=True, hh=58, size=24):
    """A full-width glass bar with a check and one line of words."""
    x = 96 if mark else 56
    return (f'<g class="{p.anim(t)}"><rect x="24" y="{y}" width="{W-48}" height="{hh}" rx="16" {GLASSFILL}/>'
            + (check(60, y + hh / 2, 16) if mark else "") + w(words_, size, x, y + hh / 2 + 8, F_BODY, INK) + "</g>")


def night():
    p = Pic(462)
    p.add(f'<g class="{p.anim(0.2)}">' + w("one night, the laptop closed", 22, 24, 32, F_NAME, SUN, track=1.2) + "</g>")
    p.add(f'<path class="{p.anim(0.2, dy=0)}" d="M24 44H876" stroke="{SUN}" stroke-opacity=".55" stroke-width="3" stroke-linecap="round"/>')
    items = [("Hand over", "close the laptop after /night-boat 2", "you"),
             ("Login", "a missing Claude login is said before you close", "night boat"),
             ("Proof", "the tests run on each task's own boat", "crew boat"),
             ("Read", "Claude reads what passed: fine, or send back", "Claude"),
             ("Merge", "into night/<date>, never into main", "night boat")]
    cards(p, items, 60, 300)
    p.add(bar(p, 380, "/ahoy: the morning report; main moves only after your yes", 5.0))
    return p.svg("night-boat", "One night with the laptop closed, in five steps: 1 you type /night-boat 2 and close the laptop; "
                 "2 the night boat checks its Claude login, and a missing login is said before you close the laptop; "
                 "3 each task's tests run on its own crew boat; 4 the night boat's Claude reads what passed and finds it fine or sends it back; "
                 "5 what passed is merged into night/<date>, never into main. In the morning /ahoy shows the report, and main moves only after your yes.")


def pipeline():
    p = Pic(640)
    p.add(f'<g class="{p.anim(0.2)}">' + w("glendonize: from a push to a merge", 22, 24, 32, F_NAME, SUN, track=1.2) + "</g>")
    p.add(f'<path class="{p.anim(0.2, dy=0)}" d="M24 44H876" stroke="{SUN}" stroke-opacity=".55" stroke-width="3" stroke-linecap="round"/>')
    cards(p, [("Second review", "a fresh Claude session, Codex or Copilot", "your choice"),
              ("Claude checks", "each finding, whoever reviewed", "Claude"),
              ("Unusual inputs", "tried before the pull request opens", "pipeline")], 60, 210, first_t=0.5, step=0.6)
    cards(p, [("Pull request page", "in plain words, with the table below", "pipeline"),
              ("Your word", "a person states what it does and its risk", "you"),
              ("Merge", "only after that", "")], 290, 210, first=4, first_t=2.3, step=0.6)
    # the small table of the pull request page: its three columns, with grey lines for the words
    y = 522; cols = [("What goes in", 40), ("Before", 330), ("Now", 600)]
    g = [f'<rect x="24" y="{y}" width="{W-48}" height="96" rx="16" {GLASSFILL}/>', f'<path d="M24 {y+46}H876" stroke="{FOAM}" stroke-opacity=".35" stroke-width="1.5"/>']
    for k, (name, x) in enumerate(cols):
        g.append(w(name, 24, x, y + 32, F_NAME, SUN if k == 0 else INK))
        if k: g.append(f'<path d="M{x-16} {y+10}V{y+86}" stroke="{FOAM}" stroke-opacity=".35" stroke-width="1.5"/>')
        g.append(f'<rect x="{x}" y="{y+62}" width="{150 if k == 0 else 190}" height="12" rx="6" fill="{FOAM}" fill-opacity=".35"/>')
    p.add(f'<g class="{p.anim(4.6)}">' + "".join(g) + "</g>")
    return p.svg("push-pipeline", "glendonize's push pipeline, from a push to a merge, in six steps: 1 a second reviewer reads the change, "
                 "a fresh Claude session, Codex or GitHub Copilot, the repo owner's choice; 2 Claude checks each finding, whoever reviewed; "
                 "3 unusual inputs are tried before the pull request opens; 4 the pull request page is written in plain words, with a small table "
                 "of three columns: What goes in, Before, Now; 5 a person states what the change does and its risk; 6 only then the merge.")


PICTURES = {"night-boat": night, "push-pipeline": pipeline}

if __name__ == "__main__":
    for name, make in PICTURES.items():
        (OUT / f"{name}.svg").write_text(make())
        print(name, (OUT / f"{name}.svg").stat().st_size)
