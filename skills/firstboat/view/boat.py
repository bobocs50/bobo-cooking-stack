"""One pane of the live view: `boat.py boat-2` shows the Claude session on that boat, cell by cell as it is, and gives the
boat's tmux window the size of the pane, so that Claude lays itself out for it. Enter opens the input line at the bottom of
the pane (line.py): what the owner types there goes to this boat's Claude through fb_crew.from_owner, nothing else does.

Looks: about one a second while the window is in front and the screen changes, slower when nothing changes, every
AWAY seconds while the window is behind. A look that fails keeps the last picture and puts a mark on the strip.
One look at a time per boat: the look, the size and the flags are one `boat exec`.
"""

import contextlib
import json
import os
import re
import shlex
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import fb_boat
import fb_common
import fb_crew
import line
import text

EVERY = 3        # seconds between two rounds of the board
FAST, SLOW, AWAY = 1.0, 5.0, 10.0   # seconds between two looks: in front and changing, in front and still, window behind
# Claude's window: never narrower or lower than the scripts that read its screen need, and never 144 columns or wider, where
# Claude opens its diff panel by itself. Measured 2026-12-17 with Claude Code 2.1.351 at 46 columns (six panes in a window
# of 140): the input box, a permission dialog and "esc to interrupt" were read right at 16 rows, the trust question only from
# 20 rows on (at 16 and 18 its first line had scrolled away). At 46 to 60 columns Claude cuts its footer ("· 1 shell · esc to interr…",
# "/tasks to se…"): fb_common.claude_now then reads the status line above the input box, measured right at every width (scripts/screens/).
LEAST, MOST = (46, 20), (143, 200)
STALE = 8        # seconds after which the last picture counts as old and the strip says so
SAID_FRESH, SAID_AGAIN = 60, 20   # seconds: the board believes said-<name>.json this long; the pane writes it again this often


def crew(state):
    """The boats that work now, in the order of their numbers."""
    boats = [boat for boat in state["boats"] if boat["state"] == "running" and boat.get("kind") == "crew"]
    return sorted(boats, key=lambda boat: int(boat["name"].split("-")[1]))


def left(boat):
    try:
        return "%d min left" % max(0, (boat["runs"][-1]["deadline"] - time.time()) / 60)
    except (KeyError, IndexError, TypeError):
        return ""


def works(boat, now=None):
    """How long the boat works on its task, in words."""
    try:
        minutes = int(((now or time.time()) - boat["runs"][0]["from"]) // 60)
    except (KeyError, IndexError, TypeError):
        return ""
    return "works %d min" % minutes if minutes < 60 else "works %d h %02d min" % (minutes // 60, minutes % 60)


def fit(width, height):
    """The size Claude's window gets for a pane of this size."""
    return (min(max(width, LEAST[0]), MOST[0]), min(max(height, LEAST[1]), MOST[1]))


def script(name, size=None):
    """One shell line for the boat: the window gets the size (only when it has another one), then the flags and the screen."""
    target = shlex.quote("=%s:" % name)
    resize = ""
    if size:
        resize = ("[ \"$(tmux display-message -p -t {t} '#{{window_width}}x#{{window_height}}')\" = {w}x{h} ] || "
                  "{{ tmux set-option -w -t {t} window-size manual \\; resize-window -t {t} -x {w} -y {h}; sleep 0.3; }}; ").format(t=target, w=size[0], h=size[1])
    return ("tmux has-session -t {s} 2>/dev/null || {{ echo 'look none'; exit 0; }}; {resize}"
            "echo \"look $(tmux display-message -p -t {t} '#{{pane_dead}} #{{window_width}}x#{{window_height}}')"
            " $(test -f ~/firstboat/report.md && echo report) $(test -f ~/firstboat/question.md && echo question)\"; "
            "tmux -u capture-pane -e -p -t {t}").format(s=shlex.quote("=" + name), t=target, resize=resize)


def parse(out):
    """{"session": none|dead|alive, "size", "report", "question", "lines"} from the answer of script()."""
    head, _, screen = out.partition("\n")
    words = head.split()
    if not words or words[0] != "look":
        raise ValueError("not an answer of the look")
    if words[1:2] == ["none"]:
        return {"session": "none", "size": None, "report": False, "question": False, "busy": False, "lines": []}
    lines = screen.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return {"session": "dead" if words[1] == "1" else "alive", "size": words[2], "report": "report" in words[3:],
            "question": "question" in words[3:], "busy": busy(lines), "lines": text.masked(lines, fb_common.mask)}


RULE = re.compile("─{20,}")


def busy(lines):
    """Is Claude working on a turn? As every script reads it (fb_common.claude_now): also when a narrow pane cuts its footer."""
    return fb_common.claude_now(lines) == fb_common.WORKS


def back_script(name, size):
    """One shell line: the window gets the size of a boat without a view again, but only if it still has `size`, the size this
    viewer gave it; another viewer that is still open keeps its own."""
    target = shlex.quote("=%s:" % name)
    return ("[ \"$(tmux display-message -p -t {t} '#{{window_width}}x#{{window_height}}' 2>/dev/null)\" = {w}x{h} ] && "
            "tmux resize-window -t {t} -x {x} -y {y}; true").format(t=target, w=size[0], h=size[1], x=fb_crew.SIZE[0], y=fb_crew.SIZE[1])


def give_back(pairs, wait=5.0):
    """When the view closes: each (Watch, boat) puts its boat's window back to the size without a view, all at once, waiting
    at most `wait` seconds in all; a boat that does not answer in time keeps the size."""
    import threading
    threads = [threading.Thread(target=watch.give_back, args=(boat,), daemon=True) for watch, boat in pairs if watch.asked and boat]
    for thread in threads:
        thread.start()
    end = time.time() + wait
    for thread in threads:
        thread.join(max(0.0, end - time.time()))


class Watch:
    """What one viewer knows of one boat: the last picture, when it was seen, and when to look next."""

    def __init__(self, name, client=None):
        self.name, self.client = name, client
        self.seen, self.at, self.good, self.failed, self.still = None, 0.0, 0.0, "", 0
        self.asked = None      # the size this viewer gave the window last
        self.wanted = None     # the size of the pane now
        self.of = None         # (id, task) of the boat the picture is of: a new boat under the same name starts without one

    def of_boat(self, boat):
        """The last picture when it is of this boat (its id and its task), else None."""
        return self.seen if self.seen and boat and self.of == (boat.get("id"), boat.get("task")) else None

    def follow_boat(self, boat):
        """Another boat under this name (deleted, started again): forget the picture of the old one."""
        if boat and self.of and self.of != (boat.get("id"), boat.get("task")):
            self.seen, self.of, self.asked, self.still, self.failed = None, None, None, 0, ""

    def due(self, front, now):
        """Seconds until the next look."""
        if self.wanted != self.asked:
            return 0.0
        wait = AWAY if not front else min(SLOW, FAST * (1.5 ** self.still))
        return max(0.0, self.at + wait - now) if not self.failed else max(0.0, self.at + FAST * 2 - now)

    def give_back(self, boat):
        with contextlib.suppress(Exception):   # closing must not fail on a boat that does not answer
            (self.client or fb_boat.Client()).exec(boat["id"], back_script(self.name, self.asked), 10)

    def look(self, boat, now=None):
        """One look. A failure keeps the last picture."""
        size = self.wanted if self.wanted != self.asked else None
        try:
            code, out, _ = (self.client or fb_boat.Client()).exec(boat["id"], script(self.name, size), 20)
            if code != 0:
                raise ValueError("exit code %d" % code)
            seen = parse(out)
        except (fb_common.FirstboatError, OSError, ValueError, IndexError) as error:
            self.failed = type(error).__name__
            self.at = now or time.time()
            return False
        if size:
            self.asked = size
        self.still = self.still + 1 if self.seen and seen["lines"] == self.seen["lines"] else 0
        self.seen, self.failed, self.at, self.of = seen, "", now or time.time(), (boat.get("id"), boat.get("task"))
        self.good = self.at
        return True


FINISHED, ASKS, ENDED = "finished, the first mate checks it", "asks a question", "Claude has ended"
TONE = {FINISHED: text.IRIS, ASKS: text.GOLD, ENDED: text.ROSE, "Claude does not run": text.ROSE}


def says(boat, seen, task=None, live=None, night=False):
    """What the boat is doing in a few words, when it is not simply working; '' while it works. Only a boat that says
    "switched off" loses its pane."""
    task = task or {}
    if live in ("stopped", "stopping", "deleted", "error") or (boat or {}).get("state") in ("stopped", "deleted"):
        if night:
            return "done, switched off by the night boat" if task.get("night_merged") or (seen or {}).get("report") else "switched off by the night boat"
        return "switched off"
    if seen and seen["session"] == "dead":
        return ENDED
    if seen and seen["session"] == "none":
        return "Claude does not run"
    if (seen or {}).get("busy"):   # sent back to work: an old report.md or question.md says nothing now
        return ""
    if task.get("state") in ("reported", "checked", "landed") or (seen or {}).get("report"):
        return FINISHED
    if task.get("state") == "question" or (seen or {}).get("question"):
        return ASKS
    return ""


DOING = re.compile(r"^\s*([●⏺])\s+(\S.*?)\s*(?:│.*)?$")


def doing(lines):
    """What Claude does now, in one line: its last line of talk or work (marked ●) above the input box."""
    plain = [fb_common.plain(line).rstrip() for line in lines]
    rules = [at for at, line in enumerate(plain) if RULE.match(line)]   # Claude's own rules start at column 0
    above = plain[:rules[-2]] if len(rules) >= 2 else plain
    found = [match.group(2) for match in map(DOING.match, above) if match]
    return found[-1][:100] if found else ""


class Rows:
    """Boats without a pane: one look every AWAY seconds each, in its own thread, for their row on the board. Never a size."""

    def __init__(self):
        self.watches, self.boats, self.threads = {}, {}, {}

    def follow(self, state, names):
        byname = {boat["name"]: boat for boat in crew(state)}
        self.boats = {name: byname[name] for name in names if name in byname}
        for name in self.boats:
            self.watches.get(name, Watch(name)).follow_boat(self.boats[name])
            if name not in self.threads or not self.threads[name].is_alive():
                self.watches.setdefault(name, Watch(name))
                self.threads[name] = threading.Thread(target=self.run, args=(name,), daemon=True)
                self.threads[name].start()

    def run(self, name):
        while name in self.boats:
            watch = self.watches[name]
            if watch.due(False, time.time()) <= 0:
                watch.look(self.boats[name])
            time.sleep(0.5)
        self.watches.pop(name, None)

    def seen(self):
        """name -> the last look of each boat without a pane, only when it is of the boat that has the name now."""
        pairs = [(name, watch.of_boat(self.boats.get(name))) for name, watch in list(self.watches.items())]
        return {name: seen for name, seen in pairs if seen}

    def doing(self):
        return {name: doing(seen["lines"]) for name, seen in self.seen().items()}


def strip(name, boat, width, watch=None, key="Alt+%s", state="", now=None):
    """The top row of a pane: the boat's name, key, task, how long it works, and a mark when the picture is old."""
    now = now or time.time()
    lines = watch.seen["lines"] if watch and watch.seen else []
    count = text.agents(lines)
    old = int(now - watch.good) if watch and watch.failed and watch.seen and now - watch.good >= STALE else 0
    info = ("%d agent%s   " % (count, "" if count == 1 else "s") if count else "") + works(boat or {}, now)
    mark = (text.GOLD + "no answer for %d s  " % old) if old else ""
    number = name.split("-")[1]
    label = (key % number + "  " if len(number) == 1 else "") + ((boat or {}).get("task") or "").replace("-", " ")
    said = " · " + state if state else ""
    if len(name) + len(said) + len(info) + len(label) + len(text.bare(mark)) + 5 > width:
        info = ""   # a narrow pane: what the boat does goes before how long it works, and before its key and task
        if state and len(name) + len(state) + len(label) + len(text.bare(mark)) + 8 > width:
            label, said = "", state
    room = max(0, width - len(name) - len(info) - len(text.bare(mark)) - 5)
    said = said[:room]
    label = label[:room - len(said)]
    gap = " " * (room - len(label) - len(said))
    row = (text.STRIP + text.BOLD + text.colour(name) + " " + name + "\x1b[22m" + text.DIM + "  " + label + text.BOLD + TONE.get(state, text.GOLD)
           + said + "\x1b[22m" + text.DIM + gap + " " + mark + text.DIM + info + " ")
    return text.wrap(row, width, 1)[0]


def rows(name, boat, watch, width, height, key="Alt+%s", state="", now=None):
    """The pane: the strip, below it Claude's screen as it is."""
    if boat is None:
        return [strip(name, None, width, None, key, "finished or switched off", now)] + [" " * width] * (height - 1)
    if watch is None or watch.seen is None:
        first = text.DIM + (" no answer yet (%s), trying again" % watch.failed if watch and watch.failed else " looking")
        return [strip(name, boat, width, watch, key, state, now), text.wrap(first, width, 1)[0]] + [" " * width] * max(0, height - 2)
    return [strip(name, boat, width, watch, key, state, now)] + text.copy(watch.seen["lines"], width, height - 1)


# ---------------------------------------------------------------- the pane in WezTerm

def front():
    """Is the view's window in front? boats.lua writes it into a file; without the file: yes."""
    path = os.environ.get("FIRSTBOAT_FOCUS", "")
    try:
        return fb_common.read_text(path).strip() != "0" if path else True
    except OSError:
        return True


def live_states():
    """What the board last heard from Boat: name -> running|stopped|..., and whether the night boat is on duty."""
    try:
        saved = json.loads(fb_common.read_text(os.path.join(fb_common.folder("view"), "live.json")))
        return saved.get("boats", {}), bool(saved.get("night"))
    except (OSError, ValueError, AttributeError):
        return {}, False


def main(name, keyboard):
    watch, last = Watch(name), {}
    try:
        follow(name, watch, last, keyboard.read)
    finally:
        give_back([(watch, last.get("boat"))])


class Follower:
    """The pane's looks, in a thread of their own, so that typing and the picture never wait for a boat."""

    def __init__(self, name, watch, last):
        self.name, self.watch, self.last, self.told = name, watch, last, None
        self.state, self.boat, self.task, self.size = None, None, None, text.size()

    def round(self):
        try:
            state = fb_common.load()
        except (fb_common.FirstboatError, OSError):
            return
        boat = next((boat for boat in crew(state) if boat["name"] == self.name), None)
        self.last["boat"] = boat or self.last.get("boat")
        self.watch.follow_boat(boat)
        self.task = next((task for task in state["tasks"] if boat and task["slug"] == boat.get("task")), None)
        self.state, self.boat = state, boat
        self.watch.wanted = fit(self.size[0], self.size[1] - 1)
        if boat and self.watch.due(front(), time.time()) <= 0 and self.watch.look(boat):
            flags = {key: self.watch.seen.get(key) for key in ("session", "report", "question", "busy")}
            flags.update(id=boat.get("id"), task=boat.get("task"))
            told = self.told
            if not told or flags != told[0] or time.time() - told[1] >= SAID_AGAIN:   # for the board, tied to this very boat
                fb_common.write_text(os.path.join(fb_common.folder("view"), "said-%s.json" % self.name), json.dumps(dict(flags, at=time.time())) + "\n")
                self.told = flags, time.time()

    def run(self):
        while True:
            self.round()
            time.sleep(0.2)


def talk_to(name, follower, send=None):
    """The input line of this boat's pane."""
    def why_not():
        return fb_crew.owner_refusal(name, "x", follower.state) if follower.state else "the state is not read yet; try again in a moment"

    def refuse(_, value):
        return fb_crew.owner_refusal(name, value, follower.state or fb_common.load())
    return line.Talk(lambda: [] if why_not() else [name], send or fb_crew.from_owner, refuse, why_not=why_not)


def follow(name, watch, last, read, send=None, stop=None):
    """Paint the pane and take its keys until Ctrl-C (or until the event `stop` is set, in a test). read(wait): what was typed."""
    painter, keys, follower = text.Painter(), line.Keys(), Follower(name, watch, last)
    threading.Thread(target=follower.run, daemon=True).start()
    talk = talk_to(name, follower, send)
    while not (stop and stop.is_set()):
        for event in keys.feed(read(0.05)):
            if event[0] == "quit":
                raise KeyboardInterrupt
            if not talk.key(event) and event[0] == "enter":
                talk.start()
        talk.tick()
        width, height = follower.size = text.size()
        live, night = live_states()
        bottom = talk.rows(width)
        said = says(follower.boat, watch.of_boat(follower.boat), follower.task, live.get(name), night)
        painter.paint(rows(name, follower.boat, watch, width, height - len(bottom), state=said) + bottom, height)


if __name__ == "__main__":
    fb_common.utf8_output()
    try:
        with text.own_screen(), line.Keyboard() as keyboard:
            main(sys.argv[1], keyboard)
    except KeyboardInterrupt:
        pass
