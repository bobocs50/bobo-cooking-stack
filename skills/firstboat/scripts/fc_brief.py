#!/usr/bin/env python3
"""fc_brief.py - write, check and extend a task's brief, .firstclaude/briefs/<slug>.md.

Firstboat used to write every brief by hand, each repeating the same Rules
and Report blocks, and a required line was sometimes missing. The blocks now come
from one template beside this script, fc_brief_template.md, so SKILL.md step 4
and the briefs cannot drift apart.

  python fc_brief.py new --repo <root> --slug <slug> --kind ship|scout
                         --report-to <firstboat> --ask <text> | --ask-file <path>
                         --read-back <one line> --step <text> [--step ...]
                         [--out-of-scope <text> ...]
                         --done-when <condition> --proof <command>
                         [--worktree <abs path>] [--branch <branch>]
      (a ship in a repo with the glendonize harness may leave --proof out: its own
      free gate is the proof and the brief names the rule for the targeted drills;
      a --proof that is not one of its own test commands is refused, exit 3)
                         [--model <model>] [--effort <level>] [--rule <n>|default]
                         [--report-file <abs path>] [--expect-minutes <n>]
      writes the brief. --expect-minutes, the time you say at dispatch, becomes the
      header line "Expected minutes: <n>": fc_task.py add copies it into the
      History line, and the watcher's stalled, long-running and timeout evidence
      says when the task is past it (watch.md "A slow task"). A ship needs --worktree; its branch defaults to
      <branch-prefix><slug> from config.md (fc/ without one). A scout's worktree
      defaults to none (read only in the repo), its branch to "-", its report file
      to <repo>/.firstclaude/reports/<slug>.md. From config.md, when it names
      them: a ship-command turns the push rule into "push only through it" and
      adds it as the last step (validate.md step 3.2); validate rows add the
      rule to commit everything before the report. Every path is absolute.
      --read-back is firstboat's one-line reading of the user's order; it
      is written into The ask as "Read back to the user: <line>" and returned in
      the JSON as read_back, with read_back_note: the line goes word for word
      into the same message to the user as the dispatch.
      Refused (exit 6, nothing written) when <repo>/.firstclaude/crew.md or
      config.md is missing: the error names the file and the fc_init.py call.
      A brief that is already there is never overwritten: exit 5.
      Without --model the user's rules file picks model and effort (fb_crew_dispatch.py):
      --rule names the rule that fits; when neither says, exit 3 with the rules, nothing
      written. No rules file: sonnet for a ship, opus for a scout, Claude's own effort.
      The user's standing text, when there is one, is its last section
      (fb_brief_include.py); a standing text that cannot be used is exit 2.
  python fc_brief.py check --repo <root> --slug <slug>   (or --file <path>)
      the required parts, each found or missing: the header lines Kind, Report to,
      Worktree, Branch, Brief; The ask; Done when with a proving command in
      backticks; the AGENTS.md line; the re-read line; the dialog line (a dialog
      only the user can answer goes to firstboat at once); the Report section. Exit 1
      when one is missing (they are listed); a brief made by `new` passes.
  python fc_brief.py append --repo <root> --slug <slug> --heading <words>
                            (--text <text> ... | --text-file <path>) [--time ...]
      adds "## <words> (<time>)" and the text at the end; everything above is
      kept byte for byte. For a fix sent back, a correction from the user, a
      change of the ask.
  python fc_brief.py append ... --promote --worktree <abs path> [--branch <branch>]
                            --done-when <condition> --proof <command>
      the promotion of a scout to a ship (landing.md step 9.4): the header lines
      Kind, Worktree and Branch change in place, and the appended section holds
      the text (the user's words, the build steps), the new Done when, and the
      Ship rule, commit rule, wait rule and, with validate rows, the
      commit-everything rule of the template, with the line that they replace
      the Scout rule above.
  python fc_brief.py retarget --repo <root> --slug <slug> --report-to <name>
      changes only the Report to line (SKILL.md step 8.2).

Every command prints one JSON line. Writes go to a temp file first: new links it
into place, which fails if the brief appeared meanwhile (exit 5); append and
retarget rename it over the brief and keep its line endings (CRLF or LF).

Exit codes:
  0  done (check: every part found)
  1  check: a required part is missing
  2  bad input: bad slug or kind, a ship without --worktree, an empty step, a
     relative path, a line break in a one-line value, a --repo that is not a
     folder, a backtick in --proof; new: a brief that would fail its own check
     (an ask line starting with "## " ends the ask section), so nothing is written
  3  append or retarget: no such brief; --promote on a brief that is not a scout
  4  a file cannot be read or written; the template is missing
  5  new: the brief is already there; nothing was written
  6  new: crew.md or config.md is missing in <repo>/.firstclaude/; nothing was
     written (set the repo up with fc_init.py); a missing, empty or multi-line
     --read-back is exit 2

Python 3, standard library only.
"""

import argparse
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
TEMPLATE = os.path.join(HERE, "fc_brief_template.md")
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import fb_brief_include  # noqa: E402
import fb_crew_dispatch  # noqa: E402
import fb_harness  # noqa: E402
import fc_config  # type: ignore[import-not-found]  # noqa: E402
import fc_text  # type: ignore[import-not-found]  # noqa: E402

EXIT_OK = 0
EXIT_MISSING = 1
EXIT_BAD_INPUT = 2
EXIT_REFUSED = 3
EXIT_FILE = 4
EXIT_EXISTS = 5
EXIT_NOT_SET_UP = 6

SAFE_SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
TIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")
MODELS, EFFORTS = fb_crew_dispatch.MODELS, fb_crew_dispatch.EFFORTS    # what `claude --model` and `--effort` take (claude --help)
CONDITIONS = ("ship", "scout", "ship-command", "no-ship-command", "validate", "model", "effort", "expect", "harness")
AGENTS_LINE = "Read AGENTS.md and CLAUDE.md in "
REREAD_LINE = "read this brief again from the top"
DIALOG_LINE = "only the user can answer"
MAILBOX_LINE = "fb_inbox.py\" note --repo"
READ_BACK_NOTE = ("Put this line, word for word, in the same message to the user as the dispatch, "
                  "so a wrong reading is corrected before work starts.")


class BriefError(Exception):
    def __init__(self, code, message, **extra):
        Exception.__init__(self, message)
        self.code = code
        self.message = message
        self.extra = extra    # goes into the JSON line


def one_line(label, value):
    if value is None:
        return None
    if len(("x" + value + "x").splitlines()) > 1:
        raise BriefError(EXIT_BAD_INPUT, "%s must be one line: it holds a line break or a character read as one" % label)
    value = value.strip()
    if not value:
        raise BriefError(EXIT_BAD_INPUT, "%s is empty" % label)
    return value


def report_name(value):
    """--report-to: firstboat's session name (fc_text.check_name), or None when not given."""
    if value is None:
        return None
    try:
        return fc_text.check_name(value)
    except fc_text.BadName as error:
        raise BriefError(EXIT_BAD_INPUT, "--report-to: %s" % error)


def proof_value(value):
    """The proving command, one line, never holding the backtick that encloses it in the brief."""
    proof = one_line("--proof", value)
    if "`" in (proof or ""):
        raise BriefError(EXIT_BAD_INPUT, "--proof cannot hold a backtick")
    return proof


def absolute(label, path):
    if path is None:
        return None
    path = one_line(label, path) or ""
    if not os.path.isabs(path):
        raise BriefError(EXIT_BAD_INPUT, "%s must be an absolute path, got %r" % (label, path))
    return path.replace("\\", "/")


def check_slug(slug):
    if not SAFE_SLUG.fullmatch(slug or ""):
        raise BriefError(EXIT_BAD_INPUT, "not a slug: %r (letters, digits, . _ -, at most 64)" % slug)
    return slug


def stamp(given):
    if given:
        if not TIME_RE.fullmatch(given):
            raise BriefError(EXIT_BAD_INPUT, "--time must be YYYY-MM-DD HH:MM, got %r" % given)
        return given
    return time.strftime("%Y-%m-%d %H:%M")


def brief_path(repo, slug):
    return os.path.join(repo, ".firstclaude", "briefs", slug + ".md")


def slash(path):
    return os.path.abspath(path).replace("\\", "/")


def read_text(path, label):
    try:
        with open(path, "rb") as handle:
            return handle.read().decode("utf-8")
    except FileNotFoundError:
        raise BriefError(EXIT_REFUSED if label == "brief" else EXIT_FILE, "no %s %s" % (label, path))
    except (OSError, UnicodeDecodeError) as error:
        raise BriefError(EXIT_FILE, "cannot read %s: %s" % (path, error))


def write_atomic(path, text):
    tmp = "%s.%d.tmp" % (path, os.getpid())
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp, "wb") as handle:
            handle.write(text.encode("utf-8"))
        os.replace(tmp, path)
    except OSError as error:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise BriefError(EXIT_FILE, "cannot write %s: %s" % (path, error))


def config_values(repo):
    """The config.md values new needs, and a note when config.md cannot be read."""
    try:
        _, _, rows, _ = fc_config.load(fc_config.config_path(repo))
    except fc_config.ConfigError as error:
        return {}, error.message
    return fc_config.values(rows), None


def template_lines():
    text = read_text(TEMPLATE, "template")
    return text.splitlines()


def render(lines, conditions, fields):
    """The template lines kept by their ?condition, with {field} filled in."""
    out = []
    for line in lines:
        if line.startswith("?"):
            tag, _, rest = line[1:].partition(" ")
            if tag not in CONDITIONS:
                raise BriefError(EXIT_FILE, "the template names an unknown condition ?%s" % tag)
            if tag not in conditions:
                continue
            line = rest
        out.append(fill(line, fields))
    return out


def fill(line, fields):
    def swap(match):
        key = match.group(1)
        if key not in fields:
            raise BriefError(EXIT_FILE, "the template names an unknown field {%s}" % key)
        return fields[key]

    return re.sub(r"\{([a-z_]+)\}", swap, line)


# ------------------------------------------------------------------ new


def write_new(path, text):
    """Write a new file whole, never over one that is there, also one made a moment ago."""
    tmp = "%s.%d.tmp" % (path, os.getpid())
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp, "wb") as handle:
            handle.write(text.encode("utf-8"))
        os.link(tmp, path)
    except FileExistsError:
        raise BriefError(EXIT_EXISTS, "the brief %s is already there; change it with append or retarget" % path)
    except OSError as error:
        raise BriefError(EXIT_FILE, "cannot write %s: %s" % (path, error))
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def new(args):
    repo = slash(args.repo)
    if not os.path.isdir(repo):
        raise BriefError(EXIT_BAD_INPUT, "--repo %s is not a folder; name the repo root" % repo)
    missing = []
    for name in ("crew.md", "config.md"):
        if not os.path.isfile(os.path.join(repo, ".firstclaude", name)):
            missing.append(name)
    if missing:
        init = slash(os.path.join(HERE, "fc_init.py"))
        raise BriefError(EXIT_NOT_SET_UP, "%s missing in %s/.firstclaude/: set the repo up first with: "
                         'python "%s" --repo "%s" --first-mate "%s"' % (" and ".join(missing), repo, init, repo, args.report_to or "<your session name>"))
    slug = check_slug(args.slug)
    read_back = one_line("--read-back", args.read_back)
    if read_back is None:
        raise BriefError(EXIT_BAD_INPUT, "give --read-back: your one-line reading of the user's order")
    kind = args.kind
    if kind not in ("ship", "scout"):
        raise BriefError(EXIT_BAD_INPUT, "--kind must be ship or scout, got %r" % kind)
    report_to = report_name(args.report_to)
    if args.ask_file:
        ask = read_text(args.ask_file, "ask file").strip()
    else:
        ask = (args.ask or "").strip()
    if not ask:
        raise BriefError(EXIT_BAD_INPUT, "give the ask with --ask or --ask-file")
    ask = ask.replace("\r\n", "\n")
    steps = [one_line("--step", s) for s in (args.step or [])]
    if not steps:
        raise BriefError(EXIT_BAD_INPUT, "give at least one --step")
    out_of_scope = [one_line("--out-of-scope", s) for s in (args.out_of_scope or [])]
    done_when = one_line("--done-when", args.done_when)
    proof = proof_value(args.proof)
    proof_rule = ""
    if kind == "ship":
        try:   # the glendonize harness (fb_harness.py): its own gate is the proof, another command is refused
            proof, proof_rule = fb_harness.for_add(repo, "HEAD", proof)
        except fb_harness.FirstboatError as error:
            raise BriefError(EXIT_BAD_INPUT if error.code == fb_harness.BAD_INPUT else EXIT_REFUSED, str(error))
    elif proof is None:
        raise BriefError(EXIT_BAD_INPUT, "give --proof: for a scout, how the report shows it is complete")
    expect = args.expect_minutes
    if expect is not None and not 1 <= expect <= 9999:
        raise BriefError(EXIT_BAD_INPUT, "--expect-minutes must be 1 to 9999, got %r" % expect)
    worktree = absolute("--worktree", args.worktree)
    found, config_note = config_values(repo)
    if kind == "ship":
        if not worktree:
            raise BriefError(EXIT_BAD_INPUT, "a ship needs --worktree (SKILL.md step 3)")
        branch = one_line("--branch", args.branch) if args.branch else (found.get("branch-prefix") or "fc/") + slug
        worktree_line = worktree
        worktree_path = worktree
    else:
        branch = one_line("--branch", args.branch) if args.branch else "-"
        worktree_line = worktree or "none, read only in %s" % repo
        worktree_path = worktree or repo
    report_file = absolute("--report-file", args.report_file) or "%s/.firstclaude/reports/%s.md" % (repo, slug)
    path = brief_path(repo, slug)
    if os.path.exists(path):
        raise BriefError(EXIT_EXISTS, "the brief %s is already there; change it with append or retarget" % path)
    conditions = {kind}
    ship_command = found.get("ship-command") if kind == "ship" else None
    if kind == "ship":
        conditions.add("ship-command" if ship_command else "no-ship-command")
    validate = found.get("validate") or []
    if validate and kind == "ship":
        conditions.add("validate")
    if expect:
        conditions.add("expect")
    if proof_rule:
        conditions.add("harness")
    numbered = []
    for index, step in enumerate(steps, 1):
        numbered.append("%d. %s" % (index, step))
    fields = {
        "slug": slug,
        "kind": kind,
        "report_to": report_to or "",
        "worktree": worktree_line,
        "worktree_path": worktree_path,
        "branch": branch,
        "brief": slash(path),
        "report_file": report_file,
        "ask": ask,
        "read_back": read_back,
        "steps": "\n".join(numbered),
        "next_step": str(len(steps) + 1),
        "out_of_scope": "\n".join("- " + str(s) for s in out_of_scope) if out_of_scope else "- Anything the steps do not name; an improvement nobody asked for is a note in the report, not work.",
        "done_when": done_when or "",
        "proof": proof or "",
        "proof_rule": proof_rule,
        "ship_command": ship_command or "",
        "validate": "; ".join("`%s`" % v for v in validate),
        "expect_minutes": str(expect or ""),
        "repo": repo,
        "skill": slash(SKILL_DIR),
    }
    try:
        include = fb_brief_include.read_brief_include(repo)
    except fb_brief_include.IncludeError as error:
        raise BriefError(EXIT_BAD_INPUT, str(error))
    try:
        chosen = fb_crew_dispatch.choose(kind, os.path.basename(repo), repo, lambda: "\n".join(render(template_lines(), conditions, dict(fields, model="-"))),
                                         args.model, args.effort, args.rule)
    except fb_harness.FirstboatError as error:
        raise BriefError(EXIT_BAD_INPUT if error.code == fb_harness.BAD_INPUT else EXIT_REFUSED, str(error), **error.extra)
    conditions.update({"model"} | ({"effort"} if chosen["effort"] else set()))
    fields.update(model=chosen["model"], effort=chosen["effort"] or "")
    text = "\n".join(render(template_lines(), conditions, fields)) + "\n"
    result = check_text(text)
    if not result["ok"]:
        raise BriefError(EXIT_BAD_INPUT, "the brief would fail its own check, missing %s; a line starting with '## ' in --ask "
                         "or --step ends a section: reword it" % ", ".join(result["missing"]))
    text = fb_brief_include.append_brief_include(text, include)
    write_new(path, text)
    record = {"command": "new", "file": slash(path), "kind": kind, "branch": branch,
              "model": chosen["model"], "effort": chosen["effort"], "picked_by": chosen["dispatch"],
              "ship_command": bool(ship_command), "validate": len(validate) if kind == "ship" else 0}
    if config_note:
        record["config_note"] = config_note
    if expect:
        record["expect_minutes"] = expect
    record["read_back"] = read_back
    record["read_back_note"] = READ_BACK_NOTE
    record["check"] = check_text(text)
    return record


# ------------------------------------------------------------------ check


def section(text, name):
    """The body of '## <name>' up to the next '## ' heading, or None."""
    lines = text.splitlines()
    body = None
    for line in lines:
        if line.startswith("## "):
            if body is not None:
                break
            if line[3:].strip().lower().startswith(name.lower()):
                body = []
            continue
        if body is not None:
            body.append(line)
    if body is None:
        return None
    return "\n".join(body).strip()


def header_value(text, key):
    for line in text.splitlines():
        if line.startswith(key + ":"):
            return line[len(key) + 1:].strip()
        if line.startswith("## "):
            break
    return None


def check_text(text):
    parts = {}
    for key in ("Kind", "Report to", "Worktree", "Branch", "Brief"):
        value = header_value(text, key)
        parts[key.lower()] = bool(value)
    kind = (header_value(text, "Kind") or "").split()[0:1]
    if kind and kind[0] not in ("ship", "scout"):
        parts["kind"] = False
    ask = section(text, "The ask")
    parts["the ask"] = bool(ask)
    done = section(text, "Done when")
    parts["done when with a proving command"] = bool(done) and re.search(r"proven by:\s*`[^`]+`", done or "") is not None
    parts["the AGENTS.md line"] = AGENTS_LINE in text
    parts["the re-read line"] = REREAD_LINE in text
    parts["the dialog line"] = DIALOG_LINE in text
    parts["the mailbox line"] = MAILBOX_LINE in text
    parts["the Report section"] = section(text, "Report") is not None
    missing = [name for name, ok in parts.items() if not ok]
    return {"missing": missing, "ok": not missing}


def check(args):
    if args.file:
        path = os.path.abspath(args.file)
    else:
        path = brief_path(slash(args.repo), check_slug(args.slug))
    text = read_text(path, "brief")
    result = check_text(text)
    result.update({"command": "check", "file": slash(path)})
    return result


# ------------------------------------------------------------------ append, retarget


def split_ending(text):
    ending = "\r\n" if "\r\n" in text else "\n"
    return ending


def replace_header(text, key, value):
    """Change the value of the header line '<key>: ' in place; the line must exist."""
    lines = text.split("\n")
    for index, line in enumerate(lines):
        if line.startswith("## "):
            break
        if line.rstrip("\r").startswith(key + ":"):
            cr = "\r" if line.endswith("\r") else ""
            lines[index] = "%s: %s%s" % (key, value, cr)
            return "\n".join(lines)
    raise BriefError(EXIT_REFUSED, "the brief has no %s line in its header" % key)


def append(args):
    repo = slash(args.repo)
    slug = check_slug(args.slug)
    path = brief_path(repo, slug)
    text = read_text(path, "brief")
    ending = split_ending(text)
    heading = one_line("--heading", args.heading)
    when = stamp(args.time)
    if args.text_file:
        body = read_text(args.text_file, "text file").strip().replace("\r\n", "\n").split("\n")
    else:
        body = [one_line("--text", t) or "" for t in (args.text or []) if t.strip()]
    if not body:
        raise BriefError(EXIT_BAD_INPUT, "give the text with --text or --text-file")
    block = ["", "## %s (%s)" % (heading, when)] + body
    changed = []
    if args.promote:
        kind = (header_value(text, "Kind") or "").split()[0:1]
        if kind != ["scout"]:
            raise BriefError(EXIT_REFUSED, "--promote is for a scout's brief; this one is Kind %s" % (header_value(text, "Kind") or "?"))
        worktree = absolute("--worktree", args.worktree)
        if not worktree:
            raise BriefError(EXIT_BAD_INPUT, "--promote needs --worktree")
        found, _ = config_values(repo)
        branch = one_line("--branch", args.branch) if args.branch else (found.get("branch-prefix") or "fc/") + slug
        done_when = one_line("--done-when", args.done_when)
        proof = proof_value(args.proof)
        if not done_when or not proof:
            raise BriefError(EXIT_BAD_INPUT, "--promote needs --done-when and --proof")
        ship_command = found.get("ship-command")
        conditions = {"ship", "ship-command" if ship_command else "no-ship-command"}
        validate = found.get("validate") or []
        if validate:
            conditions.add("validate")
        fields = {"worktree_path": worktree, "ship_command": ship_command or "", "repo": repo, "slug": slug, "skill": slash(SKILL_DIR),
                  "validate": "; ".join("`%s`" % v for v in validate)}
        rules = []
        for line in template_lines():
            if line.startswith(("?ship ", "?ship-command - ", "?no-ship-command - ", "?validate - ")):
                tag = line[1:].partition(" ")[0]
                if tag in conditions:
                    rules.append(fill(line[1:].partition(" ")[2], fields))
        block += ["", "Done when: %s, proven by: `%s`" % (done_when, proof), "",
                  "These rules replace the Scout rule above:"] + rules
        text = replace_header(text, "Kind", "ship")
        text = replace_header(text, "Worktree", worktree)
        text = replace_header(text, "Branch", branch)
        changed = ["Kind", "Worktree", "Branch"]
    if not text.endswith(("\n",)):
        text += ending
    text += ending.join(block) + ending
    write_atomic(path, text)
    return {"command": "append", "file": slash(path), "heading": "%s (%s)" % (heading, when), "header_changed": changed}


def retarget(args):
    repo = slash(args.repo)
    slug = check_slug(args.slug)
    path = brief_path(repo, slug)
    text = read_text(path, "brief")
    name = report_name(args.report_to)
    old = header_value(text, "Report to")
    text = replace_header(text, "Report to", name or "")
    write_atomic(path, text)
    return {"command": "retarget", "file": slash(path), "from": old, "to": name}


# ------------------------------------------------------------------ main


def emit(record):
    sys.stdout.write(json.dumps(record, sort_keys=True) + "\n")
    sys.stdout.flush()


def main(argv=None):
    parser = argparse.ArgumentParser(description="firstclaude: write, check and extend a task's brief.",
                                     epilog="The template, the parts and the exit codes: see the top of this file.")
    sub = parser.add_subparsers(dest="command", required=True)

    part = sub.add_parser("new", help="write a new brief from the template")
    part.add_argument("--repo", default=".")
    part.add_argument("--slug", required=True)
    part.add_argument("--kind", required=True, help="ship or scout")
    part.add_argument("--report-to", required=True, help="firstboat's session name")
    part.add_argument("--ask", help="the user's own words for this task")
    part.add_argument("--ask-file", help="a file holding the ask")
    part.add_argument("--read-back", help="one line: your reading of the user's order, shown to the user with the dispatch")
    part.add_argument("--step", action="append", help="one numbered step; repeat")
    part.add_argument("--out-of-scope", action="append", help="one line; repeat")
    part.add_argument("--done-when", required=True)
    part.add_argument("--proof", help="the proving command; a ship in a project with the glendonize harness may leave it out (fb_harness.py)")
    part.add_argument("--worktree", help="absolute; required for a ship")
    part.add_argument("--branch")
    part.add_argument("--model", choices=MODELS, help="the model of the crewmate and its agents; default: the user's rules file, else sonnet for a ship, "
                      "opus for a scout (name opus or fable for a look or design task)")
    part.add_argument("--effort", choices=EFFORTS, help="the effort of the crewmate; default: the user's rules file, else Claude's own")
    part.add_argument("--rule", help="the rule of the user's rules file that fits this task best: its number, or default")
    part.add_argument("--report-file", help="absolute; a scout's report")
    part.add_argument("--expect-minutes", type=int, help="the time said at dispatch, in minutes; the watcher says when the task is past it")

    part = sub.add_parser("check", help="which required part of a brief is missing")
    part.add_argument("--repo", default=".")
    part.add_argument("--slug")
    part.add_argument("--file", help="check this file instead of briefs/<slug>.md")

    part = sub.add_parser("append", help="a dated section at the end; --promote for a scout promoted to ship")
    part.add_argument("--repo", default=".")
    part.add_argument("--slug", required=True)
    part.add_argument("--heading", required=True)
    part.add_argument("--text", action="append", help="one line; repeat")
    part.add_argument("--text-file")
    part.add_argument("--time", help='"YYYY-MM-DD HH:MM" (default: now, local)')
    part.add_argument("--promote", action="store_true")
    part.add_argument("--worktree")
    part.add_argument("--branch")
    part.add_argument("--done-when")
    part.add_argument("--proof")

    part = sub.add_parser("retarget", help="a new Report to line")
    part.add_argument("--repo", default=".")
    part.add_argument("--slug", required=True)
    part.add_argument("--report-to", required=True)

    args = parser.parse_args(argv)
    try:
        if args.command == "new":
            record = new(args)
        elif args.command == "check":
            if not args.file and not args.slug:
                raise BriefError(EXIT_BAD_INPUT, "give --slug or --file")
            record = check(args)
            emit(record)
            return EXIT_OK if record["ok"] else EXIT_MISSING
        elif args.command == "append":
            record = append(args)
        else:
            record = retarget(args)
        emit(record)
        return EXIT_OK
    except BriefError as error:
        emit(dict(error.extra, command=args.command, error=error.message, exit=error.code))
        return error.code


if __name__ == "__main__":
    sys.exit(main())
