#!/usr/bin/env python3
"""Tests of the input line of the live view (../view/line.py): the keys, the editing, and what the line says while it sends.
Nothing here talks to a boat. python test_fb_line.py"""

import os
import sys
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "view"))
import line  # noqa: E402
import text  # noqa: E402


def typed(*chunks):
    keys = line.Keys()
    return [event for chunk in chunks for event in keys.feed(chunk)]


class Keys(unittest.TestCase):
    def test_editing_keys_and_unicode(self):
        self.assertEqual(typed("ä", "ö", "ß€漢", "\x7f", "\x1b[D", "\x1b[C", "\x1b[H", "\x1b[F", "\x1bOH", "\x1b[3~", "\r"),
                         [("text", "ä"), ("text", "ö"), ("text", "ß€漢"), ("back",), ("left",), ("right",), ("home",), ("end",), ("home",),
                          ("delete",), ("enter",)])

    def test_esc_alone_and_a_code_cut_in_two(self):
        self.assertEqual(typed("\x1b"), [("esc",)])
        self.assertEqual(typed("\x1b[", "D"), [("left",)])
        self.assertEqual(typed("\x1b[3", "~"), [("delete",)])
        self.assertEqual(typed("\x1bx"), [], "Alt and a key is nothing for the line")
        self.assertEqual(typed("\x1b[I", "\x1b[O"), [("front",), ("behind",)])

    def test_no_control_character_enters_the_text(self):
        self.assertEqual(typed("a\x00b\x01\x02\x1fc\x07"), [("text", "abc")])
        self.assertEqual(typed("\t"), [("text", " ")])
        self.assertEqual(typed("\x03"), [("quit",)])
        self.assertEqual(typed("\x1b[200~a\x1b\x07\tb\r\nc\x1b[201~"), [("paste", "a b\nc")])

    def test_a_marked_paste_is_one_message_and_never_enter(self):
        self.assertEqual(typed("\x1b[200~first line\r\nsecond\rthird\n\x1b[201~"), [("paste", "first line\nsecond\nthird\n")])
        self.assertEqual(typed("\x1b[200~one\n", "two\x1b[20", "1~", "\r"), [("paste", "one\ntwo"), ("enter",)], "cut anywhere, even in its end mark")

    def test_an_unmarked_paste_with_line_breaks_is_one_message(self):
        """A terminal without bracketed paste (the Windows console) sends a paste as keys: a line break that comes in one
        piece with other text is no Enter."""
        self.assertEqual(typed("one\r\ntwo\r\n"), [("paste", "one\ntwo\n")])
        self.assertEqual(typed("only one line\r"), [("paste", "only one line\n")])
        self.assertEqual(typed("\r"), [("enter",)])
        keys = line.Keys()
        keys.feed("\x1b[200~x\x1b[201~")
        self.assertEqual(keys.feed("ü\r"), [("text", "ü"), ("enter",)], "a terminal that marks pastes marks every one")


class Editing(unittest.TestCase):
    def edit(self, *chunks):
        value = line.Line()
        for event in typed(*chunks):
            value.key(event)
        return value

    def test_backspace_arrows_home_end_delete(self):
        value = self.edit("Hallo Wlt", "\x1b[D", "\x1b[D", "e", "\x1b[H", "\x1b[3~", "h", "\x1b[F", "!", "\x7f", "\x7f", "t!")
        self.assertEqual((value.value, value.at), ("hallo Welt!", 11))
        self.assertEqual(self.edit("\x7f\x1b[D\x1b[3~").value, "", "nothing to delete is no fault")

    def test_the_row_keeps_the_cursor_in_sight_and_fits(self):
        value = self.edit("x" * 50 + "漢字\x1b[200~a\nb\x1b[201~")
        for width in (10, 20, 40, 80):
            row = value.row(width)
            self.assertEqual(sum(text.cells(char) for char in text.bare(row)), width)
            self.assertIn("\x1b[7m", row)
        self.assertIn("a↵b", text.bare(value.row(20)), "a line break shows as ↵")
        value.key(("home",))
        self.assertTrue(text.bare(value.row(20)).startswith(" › xxx"))


class Clock:
    def __init__(self):
        self.now = 1800000000.0

    def __call__(self):
        return self.now


class Talking(unittest.TestCase):
    def setUp(self):
        self.sent, self.failing, self.clock, self.gate = [], {}, Clock(), threading.Event()
        self.gate.set()

    def send(self, name, value):
        self.gate.wait(10)
        if name in self.failing:
            raise RuntimeError(self.failing[name])
        self.sent.append((name, value))
        return {"told": True}

    def talk(self, names=("boat-2",), all_boats=False, refuse=lambda name, value: ""):
        return line.Talk(lambda: list(names), self.send, refuse, all_boats, clock=self.clock)

    def keys(self, talk, *chunks):
        for event in typed(*chunks):
            talk.key(event)

    def settle(self, talk):
        end = time.time() + 10
        while talk.mode == "sending" and time.time() < end:
            talk.tick()
            time.sleep(0.01)

    def shown(self, talk, width=60):
        return [text.bare(row) for row in talk.rows(width)]

    def test_type_send_arrived(self):
        talk = self.talk()
        talk.start()
        self.assertIn("to boat-2 · Enter sends · Esc leaves", self.shown(talk)[0])
        self.gate.clear()
        self.keys(talk, "Prüfe ", "\x1b[200~das\nhier\x1b[201~", "\r")
        self.assertEqual(talk.mode, "sending")
        self.assertIn("sending to boat-2", self.shown(talk)[0])
        self.keys(talk, "x\x7f\x1b")
        self.assertEqual((talk.mode, talk.line.value), ("sending", "Prüfe das\nhier"), "no key changes a text on its way")
        self.gate.set()
        self.settle(talk)
        self.assertEqual(self.sent, [("boat-2", "Prüfe das\nhier")])
        self.assertFalse(talk.open)
        self.assertIn("arrived on boat-2 at", self.shown(talk)[0])
        self.clock.now += line.SHOWN + 1
        self.assertEqual(talk.rows(60), [])

    def test_esc_leaves_without_sending(self):
        talk = self.talk()
        talk.start()
        self.keys(talk, "nicht senden", "\x1b")
        self.assertFalse(talk.open)
        self.assertEqual((self.sent, talk.rows(60)), ([], []))

    def test_not_arrived_keeps_the_text_and_says_why(self):
        self.failing["boat-2"] = "Claude on boat-2 shows a question on its screen"
        talk = self.talk()
        talk.start()
        self.keys(talk, "weiter", "\r")
        self.settle(talk)
        self.assertEqual((talk.open, talk.mode, talk.line.value), (True, "typing", "weiter"))
        self.assertIn("not arrived on boat-2: Claude on boat-2 shows a question", " ".join(self.shown(talk, 200)))
        del self.failing["boat-2"]
        self.keys(talk, "\r")
        self.settle(talk)
        self.assertEqual(self.sent, [("boat-2", "weiter")])

    def test_a_refusal_comes_before_any_sending(self):
        talk = self.talk(refuse=lambda name, value: "a text that starts with / would be a command of Claude Code" if value.startswith("/") else "")
        talk.start()
        self.keys(talk, "\r")
        self.assertIn("nothing typed", self.shown(talk)[0])
        self.keys(talk, "/clear", "\r")
        self.assertEqual((talk.mode, talk.line.value, self.sent), ("typing", "/clear", []))
        self.assertIn("would be a command of Claude Code", self.shown(talk, 120)[0])

    def test_rows_over_the_bottom_of_the_pane(self):
        talk = self.talk()
        pane = ["row %d" % number for number in range(10)]
        self.assertEqual(talk.place(pane, 40), pane)
        talk.start()
        placed = talk.place(pane, 40)
        self.assertEqual((len(placed), placed[:8]), (10, pane[:8]), "the picture above stays")
        for width in (12, 40, 140):
            self.assertTrue(all(sum(text.cells(char) for char in text.bare(row)) == width for row in talk.rows(width)), width)

    def test_all_working_boats_are_named_and_asked_once(self):
        talk = self.talk(("boat-2", "boat-3", "boat-4"), all_boats=True, refuse=lambda name, value: "boat-4 is switched off" if name == "boat-4" else "")
        talk.start()
        self.assertIn("all working boats: boat-2, boat-3, boat-4", self.shown(talk, 120)[0])
        self.keys(talk, "Alle bitte committen", "\r")
        self.assertEqual((talk.mode, self.sent), ("asking", []))
        self.assertIn("send this to boat-2, boat-3? Enter or y sends", self.shown(talk, 120)[0])
        self.keys(talk, "n")
        self.assertEqual((talk.mode, talk.line.value), ("typing", "Alle bitte committen"))
        self.failing["boat-3"] = "another message is being typed into boat-3 right now"
        self.keys(talk, "\r", "y")
        self.settle(talk)
        self.assertEqual(self.sent, [("boat-2", "Alle bitte committen")])
        self.assertEqual((talk.mode, talk.names), ("typing", ["boat-3"]), "a second Enter goes to the boat it failed on only")
        self.assertIn("arrived on boat-2; not arrived on boat-3", self.shown(talk, 200)[0])
        del self.failing["boat-3"]
        self.keys(talk, "\r", "\r")
        self.settle(talk)
        self.assertEqual(self.sent[1:], [("boat-3", "Alle bitte committen")])

    def test_no_working_boat(self):
        talk = self.talk((), all_boats=True)
        talk.start()
        self.assertFalse(talk.open)
        self.assertIn("no boat works now", self.shown(talk)[0])


if __name__ == "__main__":
    unittest.main()
