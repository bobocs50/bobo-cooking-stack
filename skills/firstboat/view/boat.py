"""One pane of the live view: `boat.py boat-2` shows the Claude session on that boat. It only reads."""

import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import fb_boat
import fb_common
import text

EVERY = 3   # seconds between two looks


def crew(state):
    """The boats that work now, in the order of their numbers."""
    boats = [boat for boat in state["boats"] if boat["state"] == "running" and boat.get("kind") == "crew"]
    return sorted(boats, key=lambda boat: int(boat["name"].split("-")[1]))


def left(boat):
    try:
        return "%d min left" % max(0, (boat["runs"][-1]["deadline"] - time.time()) / 60)
    except (KeyError, IndexError, TypeError):
        return ""


def screen(boat):
    """The lines of the boat's Claude session with their colours, without anything that looks like a login. There are no
    earlier ones to ask for: Claude draws on the alternate screen, of which tmux keeps no history (measured 2026-12-16)."""
    try:
        code, out, _ = fb_boat.Client().exec(boat["id"], "tmux -u capture-pane -e -p -t '=%s:'" % boat["name"], 20)
    except (fb_common.FirstboatError, OSError) as error:
        return ["no answer just now (%s)" % type(error).__name__]
    return [line.rstrip() for line in fb_common.scrub(out).splitlines()] if code == 0 else ["no Claude session on this boat"]


def rows(name, boat, lines, width, height, key="Alt+%s"):
    """The pane: a strip with the boat's name, key, task and time, below it the end of Claude's screen."""
    if boat is None:
        return [text.STRIP + text.DIM + (" %s" % name).ljust(width), "", text.DIM + " finished or switched off; this pane closes in a moment"]
    count = text.agents(lines)
    info = ("%d agent%s   " % (count, "" if count == 1 else "s") if count else "") + left(boat)
    number = name.split("-")[1]
    label = (key % number + "  " if len(number) == 1 else "") + (boat.get("task") or "")
    room = max(0, width - len(name) - len(info) - 5)   # 5: the spaces around the three parts
    strip = "%s%s%s %s\x1b[22m%s  %s %s " % (text.STRIP, text.BOLD, text.colour(name), name, text.DIM, label[:room].ljust(room), info)
    return text.wrap(strip, width, 1) + text.claude(lines, width)[-(height - 1):]


def main(name):
    while True:
        try:
            boat = next((boat for boat in crew(fb_common.load()) if boat["name"] == name), None)
            lines = screen(boat) if boat else []
            text.show(lambda width, height: rows(name, boat, lines, width, height), EVERY)
        except (fb_common.FirstboatError, OSError) as error:
            fault = text.ROSE + " could not read (%s), trying again" % error
            text.show(lambda width, height: text.wrap(fault, width, 3), EVERY)


if __name__ == "__main__":
    fb_common.utf8_output()
    try:
        main(sys.argv[1])
    except KeyboardInterrupt:
        pass
