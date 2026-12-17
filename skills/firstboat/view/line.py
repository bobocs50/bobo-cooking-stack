"""The input line of the live view: the owner writes to a boat's Claude from its pane, or to all working boats from the board.

Enter in a boat's pane opens the line at the bottom of that pane (in the Python view: Enter while one boat is shown large, or
while only one is shown); A on the board opens it for every boat that works now. Type, edit with Backspace, Delete, the arrows,
Home and End, paste, any Unicode; Enter sends, Esc leaves without sending. The picture above goes on meanwhile.
A pasted text is one message even when it holds line breaks, and the paste itself never sends it: a terminal that marks a
paste (bracketed paste) says where it ends, and until a terminal has marked one, a line break that comes in one piece with
other text counts as part of a paste, not as Enter (then a fast "x" and Enter can become a line break: Enter again sends).

Only text goes to a boat: Ctrl keys, Esc and every other control character never enter the line. Sending is fb_crew.from_owner,
the code of fb_crew.py tell with its lock per boat, in a thread of its own, so the picture never waits for it. The line says
sending, arrived, or not arrived with the reason; a text that did not arrive stays in the line.
"""

import codecs
import os
import re
import sys
import threading
import time
import unicodedata

import text

PANE_KEY, BOARD_KEY = "Enter", "A"
PASTE_START, PASTE_END = "\x1b[200~", "\x1b[201~"
SEQUENCE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1bO[@-~]")
NAMED = {"\x1b[D": "left", "\x1b[C": "right", "\x1b[H": "home", "\x1b[F": "end", "\x1bOH": "home", "\x1bOF": "end", "\x1b[1~": "home",
         "\x1b[4~": "end", "\x1b[7~": "home", "\x1b[8~": "end", "\x1b[3~": "delete", "\x1bOD": "left", "\x1bOC": "right",
         "\x1b[I": "front", "\x1b[O": "behind"}
SHOWN = 10.0   # seconds the line's last word stays on the pane after it closed
WINDOWS = os.name == "nt"


# ---------------------------------------------------------------- keys

def clean(pasted):
    """A pasted text as text only: line breaks stay (as \\n), a tab is a space, every other control character goes."""
    pasted = pasted.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
    return "".join(char for char in pasted if char == "\n" or unicodedata.category(char) != "Cc")


class Keys:
    """Turns what the terminal sends into events: ("text", s), ("paste", s), ("enter",), ("esc",), ("back",), ("delete",),
    ("left",), ("right",), ("home",), ("end",), ("front",), ("behind",), ("quit",). Feed it as it comes; a paste or an
    escape code cut in two is kept until its end arrives."""

    def __init__(self):
        self.pending, self.paste, self.marks = "", None, False   # marks: this terminal has marked a paste, so it marks every one

    def feed(self, chunk):
        data, self.pending, out, at = self.pending + chunk, "", [], 0
        while at < len(data):
            if self.paste is not None:
                end = data.find(PASTE_END, at)
                if end < 0:
                    keep = next((size for size in range(len(PASTE_END) - 1, 0, -1) if data.endswith(PASTE_END[:size])), 0)
                    self.paste += data[at:len(data) - keep]
                    self.pending = data[len(data) - keep:]
                    return out
                out.append(("paste", clean(self.paste + data[at:end])))
                self.paste, at = None, end + len(PASTE_END)
                continue
            if data[at] == "\x1b":
                if data.startswith(PASTE_START, at):
                    self.paste, self.marks, at = "", True, at + len(PASTE_START)
                    continue
                found = SEQUENCE.match(data, at)
                if found:
                    name = NAMED.get(found.group())
                    if name:
                        out.append((name,))
                    at = found.end()
                    continue
                rest = data[at:]
                if rest in ("\x1b[", "\x1bO") or (rest.startswith("\x1b[") and re.fullmatch(r"\x1b\[[0-?]*[ -/]*", rest)):
                    self.pending = rest   # the rest of the code comes with the next piece
                    return out
                if at + 1 == len(data):
                    out.append(("esc",))
                at += 2   # Alt and a key: nothing for the line
                continue
            end = data.find("\x1b", at)
            run = data[at:] if end < 0 else data[at:end]
            at += len(run)
            out += self.plain(run)
        return out

    def plain(self, run):
        """Characters without escape codes. A line break that comes in one piece with other text is part of a paste, unless the
        terminal marks its pastes."""
        if not self.marks and len(run) > 1 and re.search("[\r\n]", run) and re.search("[^\r\n]", run):
            return [("paste", clean(run))]
        out = []
        for char in run:
            if char in "\r\n":
                out.append(("enter",))
            elif char in "\x7f\x08":
                out.append(("back",))
            elif char == "\x03":
                out.append(("quit",))
            elif char == "\t":
                out.append(("text", " "))
            elif unicodedata.category(char) != "Cc":
                if out and out[-1][0] == "text":
                    out[-1] = ("text", out[-1][1] + char)
                else:
                    out.append(("text", char))
        return out


WINDOWS_KEYS = {"K": "\x1b[D", "M": "\x1b[C", "G": "\x1b[H", "O": "\x1b[F", "S": "\x1b[3~"}


class Keyboard:
    """The keys of the terminal this runs in, unseen and at once, with pastes marked; as it was afterwards."""

    def __init__(self, out=None):
        self.out, self.undo, self.decoder = out, [], codecs.getincrementaldecoder("utf-8")("replace")

    def __enter__(self):
        out = self.out or sys.stdout
        if not WINDOWS:
            import termios
            import tty
            keyboard = sys.stdin.fileno()
            before = termios.tcgetattr(keyboard)
            self.undo.append(lambda: termios.tcsetattr(keyboard, termios.TCSADRAIN, before))
            tty.setcbreak(keyboard)
        out.write("\x1b[?2004h")
        out.flush()
        self.undo.append(lambda: (out.write("\x1b[?2004l"), out.flush()))
        return self

    def __exit__(self, *_):
        while self.undo:
            try:
                self.undo.pop()()
            except Exception:   # one step that fails must not keep the others from running
                pass

    def read(self, wait):
        """What came within `wait` seconds, as text with its escape codes; "\\x03" when the terminal is gone."""
        if WINDOWS:
            import msvcrt
            end, typed = time.time() + wait, ""
            while True:
                while msvcrt.kbhit():
                    key = msvcrt.getwch()
                    typed += WINDOWS_KEYS.get(msvcrt.getwch(), "") if key in "\x00\xe0" else key
                if typed or time.time() >= end:
                    return typed
                time.sleep(0.01)
        import select
        if not select.select([sys.stdin], [], [], wait)[0]:
            return ""
        data = os.read(sys.stdin.fileno(), 4096)
        return self.decoder.decode(data) if data else "\x03"


# ---------------------------------------------------------------- the line

def cells(value):
    return sum(text.cells(char) for char in value)


class Line:
    """The text being typed and where the cursor stands."""

    def __init__(self, value=""):
        self.chars, self.at = list(value), len(value)

    @property
    def value(self):
        return "".join(self.chars)

    def key(self, event):
        kind = event[0]
        if kind in ("text", "paste"):
            self.chars[self.at:self.at] = list(event[1])
            self.at += len(event[1])
        elif kind == "back" and self.at:
            self.at -= 1
            del self.chars[self.at]
        elif kind == "delete" and self.at < len(self.chars):
            del self.chars[self.at]
        elif kind == "left":
            self.at = max(0, self.at - 1)
        elif kind == "right":
            self.at = min(len(self.chars), self.at + 1)
        elif kind == "home":
            self.at = 0
        elif kind == "end":
            self.at = len(self.chars)

    def row(self, width):
        """One row of `width` cells: the mark, then the part of the text around the cursor; a line break shows as ↵."""
        shown = ["↵" if char == "\n" else char for char in self.chars] + [" "]
        room = max(1, width - 3)
        start = 0
        while cells(shown[start:self.at + 1]) > room:
            start += 1
        out, used = "", 0
        for index in range(start, len(shown)):
            size = text.cells(shown[index])
            if used + size > room:
                break
            char = shown[index]
            look = text.DIM if self.chars[index:index + 1] == ["\n"] else ""
            out += ("\x1b[7m" + look + char + "\x1b[27m" + text.PLAIN if index == self.at else look + char + (text.PLAIN if look else ""))
            used += size
        return text.BOLD + text.TEAL + " › " + "\x1b[22m" + text.PLAIN + out + text.RESET + " " * max(0, width - 3 - used)


BAR = "\x1b[48;2;41;38;64m"


class Talk:
    """The input line of one pane (one boat) or of the board (all working boats), its sending and what it says.

    targets() gives the boats the line may write to right now; send(name, text) is fb_crew.from_owner; refuse(name, text) the
    quick check before it (fb_crew.owner_refusal against the state), '' when the text may go."""

    def __init__(self, targets, send, refuse=lambda name, value: "", all_boats=False, clock=time.time, why_not=None):
        self.targets, self.send, self.refuse, self.all_boats, self.clock = targets, send, refuse, all_boats, clock
        self.why_not = why_not   # why_not(): why no boat can be written to now, when targets() is empty
        self.line, self.mode, self.names, self.note, self.tone, self.said_at = None, "closed", [], "", text.DIM, 0.0
        self.results, self.thread = {}, None

    @property
    def open(self):
        return self.line is not None

    def start(self):
        names = self.targets()
        if not names:
            why = (self.why_not and self.why_not()) or ("no boat works now: there is nobody to write to" if self.all_boats
                                                        else "this boat cannot be written to now")
            return self.say(why, text.ROSE)
        self.line, self.mode, self.names = Line(), "typing", names
        self.say(self.hint(), text.DIM)

    def hint(self):
        to = ("all working boats: " + ", ".join(self.names)) if self.all_boats else self.names[0]
        return "to %s · Enter sends · Esc leaves" % to

    def say(self, note, tone):
        self.note, self.tone, self.said_at = note, tone, self.clock()

    def key(self, event):
        """One key while the line is open. Returns True when the key was the line's."""
        if not self.open:
            return False
        kind = event[0]
        if self.mode == "sending":
            return True   # the text is on its way; it cannot be called back
        if self.mode == "asking":
            if kind == "enter" or (kind == "text" and event[1].lower() in ("y", "j")):
                self.go()
            elif kind == "esc" or (kind == "text" and event[1].lower() == "n"):
                self.mode = "typing"
                self.say(self.hint(), text.DIM)
            return True
        if kind == "esc":
            self.line, self.mode = None, "closed"
            self.say("", text.DIM)
        elif kind == "enter":
            self.submit()
        elif kind in ("text", "paste", "back", "delete", "left", "right", "home", "end"):
            self.line.key(event)
        return True

    def submit(self):
        value = self.line.value
        if not value.strip():
            return self.say("nothing typed yet · Esc leaves", text.GOLD)
        refused = [(name, self.refuse(name, value)) for name in self.names]
        refused = [(name, why) for name, why in refused if why]
        if refused and (len(refused) == len(self.names) or not self.all_boats):
            return self.say(refused[0][1] if len(self.names) == 1 else "; ".join("%s: %s" % pair for pair in refused), text.ROSE)
        if self.all_boats:
            self.names = [name for name in self.names if name not in dict(refused)]
            self.mode = "asking"
            return self.say("send this to %s? Enter or y sends, n or Esc goes back to the text" % ", ".join(self.names), text.GOLD)
        self.go()

    def go(self):
        value, names = self.line.value, list(self.names)
        self.mode, self.results = "sending", {name: None for name in names}
        self.say("sending to %s …" % ", ".join(names), text.GOLD)
        self.thread = threading.Thread(target=self.deliver, args=(names, value), daemon=True)
        self.thread.start()

    def deliver(self, names, value):
        for name in names:
            try:
                self.send(name, value)
                self.results[name] = ""
            except Exception as error:   # whatever went wrong is said on the pane, and the text stays
                self.results[name] = str(error) or type(error).__name__

    def tick(self):
        """Look whether the sending ended. Returns True when what the line shows changed."""
        if self.mode != "sending":
            return False
        if self.thread.is_alive():
            done = [name for name, result in self.results.items() if result is not None]
            note = "sending to %s …%s" % (", ".join(name for name in self.names if name not in done),
                                          "  (%s)" % ", ".join("%s %s" % (name, "arrived" if not self.results[name] else "not arrived")
                                                                 for name in done) if done else "")
            if note != self.note:
                self.say(note, text.GOLD)
                return True
            return False
        failed = {name: why for name, why in self.results.items() if why}
        arrived = [name for name in self.results if not self.results[name]]
        stamp = time.strftime("%H:%M:%S", time.localtime(self.clock()))
        if not failed:
            self.line, self.mode = None, "closed"
            self.say("arrived on %s at %s" % (", ".join(arrived), stamp), text.TEAL)
            return True
        self.mode, self.names = "typing", list(failed)
        lines = ["not arrived on %s: %s" % (name, why) for name, why in failed.items()]
        self.say(("arrived on %s; " % ", ".join(arrived) if arrived else "") + "; ".join(lines) + " · the text stays: Enter tries again, Esc leaves", text.ROSE)
        return True

    def rows(self, width):
        """The rows at the bottom of the pane: two while the line is open (what it says, the text), one for SHOWN seconds after
        it closed, else none."""
        if not self.open:
            return self.bar(1, width) if self.note and self.clock() - self.said_at <= SHOWN else []
        return self.bar(2, width) + [self.line.row(width)]

    def bar(self, most, width):
        """What the line says, on its own background over the whole width."""
        return [BAR + row.replace(text.RESET, text.RESET + BAR) + text.RESET for row in text.wrap(self.tone + " " + self.note, width, most)]

    def place(self, rows, width):
        """The pane's rows with the line's rows over the bottom ones; the height stays."""
        bottom = self.rows(width)
        if not bottom or len(rows) <= len(bottom):
            return rows
        return rows[:len(rows) - len(bottom)] + bottom
