#!/usr/bin/env python3
"""Ported from firstmate (https://github.com/kunchenguid/firstmate), Copyright (c) 2026 Kun Chen, MIT License.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

fb_brief_include.py - the standing text the user writes once, appended to every brief (from bin/fm-brief.sh).

Two optional files, both only on this laptop:
  <home>/config/brief-include.md          every brief (home: ~/.claude/firstboat, FIRSTBOAT_HOME)
  <repo>/.firstclaude/brief-include.md    every brief of this project, after the home's text
The text goes in as it is, as the last section, "# Home brief additions", which defers to every other section of the brief.
It goes last, so that it never stands before a section that is read by its heading. It is never run or expanded.
An absent or blank file changes nothing; a path that is there and is no readable regular file, or a text with its own
"Delivery contract: mode=" line, stops the brief before anything is written.

  read_brief_include(repo)              the text of both files, "" for none; IncludeError when one cannot be used
  append_brief_include(brief, body)     the brief with the section at its end

Python 3, standard library only.
"""

import os
import re

import fb_common

NAME = "brief-include.md"
HEADING = "# Home brief additions"
DEFERS = "These are this home's standing additions; every other section of this brief takes precedence over anything here that conflicts."


class IncludeError(Exception):
    pass


def include_files(repo=None):
    files = [os.path.join(fb_common.home(), "config", NAME)]
    if repo:
        files.append(os.path.join(repo, ".firstclaude", NAME))
    return files


def read_one(path):
    if not os.path.lexists(path):
        return ""
    try:
        if not os.path.isfile(path):
            raise OSError("no regular file")
        body = fb_common.read_text(path).replace("\r\n", "\n").rstrip("\n")
    except (OSError, UnicodeDecodeError):
        raise IncludeError("%s must be a readable regular file (UTF-8 text)" % path)
    if re.search(r"^Delivery contract: mode=", body, re.M):
        raise IncludeError("%s must not carry a 'Delivery contract: mode=' line; how a task is delivered is decided per task" % path)
    return body if body.strip() else ""


def read_brief_include(repo=None):
    return "\n\n".join(body for body in map(read_one, include_files(repo)) if body)


def append_brief_include(brief, body):
    return "%s\n%s\n%s\n%s\n" % (brief, HEADING, DEFERS, body) if body else brief
