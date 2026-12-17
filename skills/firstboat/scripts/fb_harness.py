#!/usr/bin/env python3
"""fb_harness.py - does a project have the glendonize harness, and which of its own test commands proves a change. It writes nothing.

  look(project, commit)              {"kind": "full" | "yolo" | None, "gate": [commands], "paid": [names] | None, "markers": [...], ...}
  proof_for(project, base, commit)   {"proofs": [commands], "why", "look_at": [...], "paid", "markers"}, or None without the harness
  proofs_for_task(project, base, commit, given)   what fb_land.py check and land and fc_validate.py run: the commands, the markers
                                     to take out of the proof's environment, the paid list and the harness files to read;
                                     refuses with a plain sentence

It reads the files as they stand in git at the commit (git ls-tree, git cat-file) and never runs the project's code: a Python file is
read as text or with ast, never imported.

The harness (../../glendonize/SKILL.md) is recognised by several marks together, never by one name:
- a drill runner: a tracked .py file that globs "<prefix>*.py" in its own folder and blanks the names of .env.example;
- AGENTS.md (or CLAUDE.md) names that runner as a python command in its "Gates" section: that command is the full free gate;
- at least one drill beside the runner.
Full has, under .claude/, the paid-run guard (a PAID_SCRIPTS list and a <NAME>_PAID_OK marker), the push pipeline (select_drills)
and the revert-and-rerun (drills_naming); Yolo has none of the three. One or two of them is half a harness: doubtful, so no harness.
A doubtful case is always no harness, and then firstboat does what it did before.

The paid scripts: the guard's PAID_SCRIPTS and FORMER_PAID_SCRIPTS, every tracked .py with a "Cost: PAID" line, and the paths after
"Paid:" in AGENTS.md. A guard whose list is not a plain literal cannot be read: then every proof is refused, nothing runs.
The targeted tests are those the push pipeline would pick (ship.py select_drills, mutation_check.drills_naming): the changed drills
and the drills naming a changed file or a module that imports it. Only a Full project has them, and only when every changed file is
named by a drill; otherwise the full free gate. A change to the harness itself (the runner, its helpers, the guard, the pipeline,
AGENTS.md, CLAUDE.md, .env.example, the CI workflows, .claude/settings.json) or a drill the base would pick that the change deletes
takes the gate and the paid list from the base, runs the full gate and names those files under look_at.
Python 3, standard library only.
"""

import ast
import os
import re
import shlex
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fb_common import BAD_INPUT, REFUSED, FirstboatError  # noqa: E402

GLOB = re.compile(r"\.glob\(\s*[\"']([\w.-]*)\*\.py[\"']\s*\)")
GATES = re.compile(r"^(#{1,6})\s*Gates?\b.*$", re.M | re.I)
COMMAND = re.compile(r"(?<![\w/.-])python3?\s+(?:-u\s+)?([\w./-]+\.py)(?![\w.-])")
MARKER_NAME = re.compile(r"\b([A-Z][A-Z0-9_]*_PAID_OK)\b")
COST_PAID = re.compile(r"^\s*Cost:\s*PAID\b", re.M)
PAID_LINE = re.compile(r"^[ \t>*-]*Paid:(.*)$", re.M)
BACKTICK = re.compile(r"`([^`]+)`")
SPINE_DEFAULT = "src"
MEMORY_DEFAULT = ("AGENTS.md", "CLAUDE.md")
DATA_FOLDERS = frozenset({"__pycache__", "node_modules", "dist", "build", "data", "runtime"})   # as mutation_check.py
TEMPLATE_MARKER = "PROJECT_PAID_OK"


# ---------------------------------------------------------------- reading git, never the working tree

def _git(project, *args):
    try:
        return subprocess.run(["git", "-c", "core.hooksPath=" + os.devnull, "-C", project] + list(args), stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=120, env=dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_NO_REPLACE_OBJECTS="1", LC_ALL="C"))
    except (OSError, subprocess.TimeoutExpired):
        return None


class Tree:
    """The tracked files of one commit, read from git."""

    def __init__(self, project, commit):
        self.project, self.commit, self.texts = project, commit, {}
        done = _git(project, "ls-tree", "-r", "-z", "--name-only", commit) if commit else None
        self.ok = bool(done) and done.returncode == 0
        self.paths = sorted(name for name in done.stdout.decode("utf-8", "replace").split("\0") if name) if self.ok else []
        self.known = set(self.paths)

    def text(self, path):
        if path not in self.known:
            return None
        if path not in self.texts:
            done = _git(self.project, "cat-file", "blob", "%s:%s" % (self.commit, path))
            self.texts[path] = done.stdout.decode("utf-8", "replace") if done and done.returncode == 0 else None
        return self.texts[path]

    def read_many(self, paths):
        """Many blobs in one git call."""
        wanted = [path for path in paths if path in self.known and path not in self.texts]
        if not wanted:
            return
        try:
            done = subprocess.run(["git", "-C", self.project, "cat-file", "--batch"], input="".join("%s:%s\n" % (self.commit, path) for path in wanted).encode(),
                                  capture_output=True, timeout=300, env=dict(os.environ, GIT_NO_REPLACE_OBJECTS="1"))
        except (OSError, subprocess.TimeoutExpired):
            done = None
        data, at = done.stdout if done and done.returncode == 0 else b"", 0
        for path in wanted:
            end = data.find(b"\n", at)
            head = data[at:end].split() if end >= 0 else []
            if len(head) != 3 or head[1] != b"blob":
                self.texts[path] = None
                at = end + 1 if end >= 0 else len(data)
                continue
            size = int(head[2])
            self.texts[path] = data[end + 1:end + 1 + size].decode("utf-8", "replace")
            at = end + 1 + size + 1


def _literal(text, names):
    """{name: value} of the plain literal assignments to names at the top of a module; a name whose value is not a literal maps to
    Ellipsis. Read with ast, never run."""
    found = {}
    try:
        module = ast.parse(text)
    except (SyntaxError, ValueError):
        return {name: Ellipsis for name in names if re.search(r"^%s\s*=" % name, text, re.M)}
    for node in module.body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) and node.value else []
        for target in targets:
            if isinstance(target, ast.Name) and target.id in names:
                try:
                    found[target.id] = ast.literal_eval(node.value)
                except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
                    found[target.id] = Ellipsis
    return found


def _docstring(text):
    try:
        return ast.get_docstring(ast.parse(text)) or ""
    except (SyntaxError, ValueError):
        return ""


# ---------------------------------------------------------------- the marks

def _gates_section(text):
    match = GATES.search(text or "")
    if not match:
        return ""
    level = len(match.group(1))
    after = re.compile(r"^#{1,%d}\s" % level, re.M).search(text, match.end())
    return text[match.end():after.start() if after else len(text)]


def _runner(tree, path):
    """The drill prefix when path looks like a drill runner, else None."""
    text = tree.text(path)
    if not text or ".env.example" not in text or "subprocess" not in text:
        return None
    match = GLOB.search(text)
    return match.group(1) if match else None


def _gate(tree):
    """[(command, runner path, drill prefix)] that AGENTS.md (or CLAUDE.md) itself names in its Gates section."""
    found = []
    for memory in ("AGENTS.md", "CLAUDE.md"):
        for path in COMMAND.findall(_gates_section(tree.text(memory))):
            path = os.path.normpath(path).replace(os.sep, "/")
            prefix = _runner(tree, path)
            if prefix is not None and path not in [row[1] for row in found]:
                found.append(("python3 " + path, path, prefix))
        if found:
            break
    return found


def _drills(tree, runner, prefix):
    folder = os.path.dirname(runner)
    return [path for path in tree.paths if os.path.dirname(path) == folder and os.path.basename(path).startswith(prefix)
            and path.endswith(".py") and path != runner]


def _under_claude(tree, needle):
    tree.read_many([path for path in tree.paths if path.startswith(".claude/") and path.endswith(".py")])
    return [path for path in tree.paths if path.startswith(".claude/") and path.endswith(".py") and needle.search(tree.text(path) or "")]


def _paid(tree, guard):
    """(names, markers, error): the paid scripts by their stem, the marker names; error when the guard's list cannot be read."""
    names, markers, error = set(), {TEMPLATE_MARKER}, ""
    if guard:
        text = tree.text(guard) or ""
        values = _literal(text, ("PAID_SCRIPTS", "FORMER_PAID_SCRIPTS"))
        for key in ("PAID_SCRIPTS", "FORMER_PAID_SCRIPTS"):
            value = values.get(key, () if key != "PAID_SCRIPTS" else Ellipsis)
            if value is Ellipsis or not isinstance(value, (tuple, list)) or not all(isinstance(item, str) and item.strip() for item in value):
                error = "the list of paid scripts in %s (%s) cannot be read as a plain list of names" % (guard, key)
                continue
            names.update(value)
        markers.update(MARKER_NAME.findall(text))
    tree.read_many([path for path in tree.paths if path.endswith(".py")])
    for path in tree.paths:
        if path.endswith(".py") and "Cost:" in (tree.text(path) or "") and COST_PAID.search(_docstring(tree.text(path))):
            names.add(path)
    for memory in ("AGENTS.md", "CLAUDE.md"):
        for line in PAID_LINE.findall(tree.text(memory) or ""):
            for quoted in BACKTICK.findall(line):
                if re.fullmatch(r"[\w./-]+\.py", quoted.split()[0] if quoted.split() else ""):
                    names.add(quoted.split()[0])
    stems = sorted({os.path.splitext(os.path.basename(name.replace("\\", "/")))[0].split(".")[-1] for name in names} - {""})
    return stems, sorted(markers), error


def look(project, commit):
    """What the harness of the project is at commit. Reads git only."""
    tree = Tree(project, commit)
    record = {"kind": None, "gate": [], "paid": [], "markers": [TEMPLATE_MARKER], "paid_error": "", "marks": [], "why": "", "files": [],
              "runner": None, "prefix": None, "drills": [], "spine": SPINE_DEFAULT, "memory": list(MEMORY_DEFAULT)}
    if not tree.ok:
        record["why"] = "git cannot list the files of %s at %s" % (project, commit)
        return record
    gate = _gate(tree)
    if not gate:
        record["why"] = "no Gates section in AGENTS.md or CLAUDE.md names a drill runner of the project"
        return record
    command, runner, prefix = gate[0]
    drills = _drills(tree, runner, prefix)
    if not drills:
        record["why"] = "%s names %s, but there is no %s*.py beside it" % ("AGENTS.md", runner, prefix)
        return record
    guard = _under_claude(tree, re.compile(r"^PAID_SCRIPTS\s*=", re.M))
    ship = _under_claude(tree, re.compile(r"^def select_drills\(", re.M))
    mutation = _under_claude(tree, re.compile(r"^def drills_naming\(", re.M))
    have = [bool(guard), bool(ship), bool(mutation)]
    record.update(gate=[row[0] for row in gate], runner=runner, prefix=prefix, drills=drills,
                  marks=["drill runner %s" % runner, "named in the Gates section", "%d drills" % len(drills)])
    if any(have) and not all(have):
        missing = [name for name, there in zip(("the paid-run guard", "the push pipeline", "the revert-and-rerun"), have) if not there]
        record.update(gate=[], drills=[], why="half a harness: %s missing, so it counts as no harness" % ", ".join(missing))
        return record
    kind = "full" if all(have) else "yolo"
    paid, markers, error = _paid(tree, guard[0] if guard else None)
    if kind == "full":
        spine = _literal(tree.text(mutation[0]) or "", ("SPINE_DIR",)).get("SPINE_DIR", SPINE_DEFAULT)
        memory = _literal(tree.text(ship[0]) or "", ("MEMORY_FILES",)).get("MEMORY_FILES", MEMORY_DEFAULT)
        record["spine"] = spine if isinstance(spine, str) and spine else SPINE_DEFAULT
        record["memory"] = list(memory) if isinstance(memory, (tuple, list)) and all(isinstance(m, str) for m in memory) else list(MEMORY_DEFAULT)
        record["marks"] += ["guard %s" % guard[0], "pipeline %s" % ship[0], "revert-and-rerun %s" % mutation[0]]
    folder = os.path.dirname(runner)
    files = {runner, "AGENTS.md", "CLAUDE.md", ".env.example", ".claude/settings.json"} | set(guard + ship + mutation)
    files |= {path for path in tree.paths if os.path.dirname(path) == folder and path.endswith(".py") and path not in drills}
    files |= {path for path in tree.paths if path.startswith(".github/workflows/")}
    record.update(kind=kind, paid=None if error else paid, markers=markers, paid_error=error, files=sorted(files),
                  why="the %s glendonize harness: %s" % (kind.capitalize() if kind != "yolo" else "Yolo", ", ".join(record["marks"])))
    return record


# ---------------------------------------------------------------- which drills a change needs (ship.py select_drills)

def _import_pattern(module, spine):
    name, spine = re.escape(module), re.escape(spine)
    return re.compile(r"^[ \t]*(?:import|from)\s+(?:" + spine + r"\.)?(?:\w+\.)*" + name + r"\b"
                      r"|^[ \t]*from\s+(?:" + spine + r"\.)?[\w.]+\s+import\s+[^\n(]*\b" + name + r"\b"
                      r"|^[ \t]*from\s+(?:" + spine + r"\.)?[\w.]+\s+import\s*\([^)]*\b" + name + r"\b", re.M)


def _named_pattern(module, spine):
    name = re.escape(module)
    return re.compile(r"(?<![\w.-])" + name + r"\.py\b|\b" + re.escape(spine) + r"[./](?:\w+[./])*" + name + r"\b|[\"'](?:\w+\.)*" + name + r"[\"']", re.M)


def _spine_files(tree, spine):
    return [path for path in tree.paths if path.startswith(spine + "/") and path.endswith(".py")
            and not any(part in DATA_FOLDERS or part.startswith(".") for part in path.split("/")[1:-1])]


def _naming(tree, harness, path):
    """The drills at this tree that name one changed path, as mutation_check.drills_naming does for its stem."""
    stem, spine = os.path.splitext(os.path.basename(path))[0], harness["spine"]
    files = _spine_files(tree, spine)
    tree.read_many(files + harness["drills"])
    if stem in {os.path.splitext(os.path.basename(name))[0] for name in files}:
        patterns = [_import_pattern(stem, spine), _named_pattern(stem, spine)]
        importer = _import_pattern(stem, spine)
        for other in files:
            if os.path.splitext(os.path.basename(other))[0] != stem and importer.search(tree.text(other) or ""):
                patterns.append(_import_pattern(os.path.splitext(os.path.basename(other))[0], spine))
    else:
        patterns = [re.compile(re.escape(stem))]
    return [drill for drill in harness["drills"] if any(pattern.search(tree.text(drill) or "") for pattern in patterns)]


def _changed(project, base, commit):
    done = _git(project, "diff", "--no-renames", "-z", "--name-only", base, commit)
    if done is None or done.returncode != 0:
        raise FirstboatError(BAD_INPUT, "git cannot compare %s with %s in %s" % (base, commit, project))
    return sorted(name for name in done.stdout.decode("utf-8", "replace").split("\0") if name)


def _pick(project, commit, harness, changed):
    """(drills, uncovered paths) of one tree."""
    tree = Tree(project, commit)
    picked, uncovered = [], []
    for path in changed:
        if path in harness["drills"]:
            picked.append(path)
            continue
        named = _naming(tree, harness, path)
        boundaries = os.path.dirname(harness["runner"]) + "/" + harness["prefix"] + "boundaries.py"
        if (path.endswith(".md") or path in harness["memory"]) and boundaries in harness["drills"]:
            named.append(boundaries)
        picked += named
        if not named:
            uncovered.append(path)
    return list(dict.fromkeys(picked)), uncovered


def proof_for(project, base, commit):
    """The proof of the change base..commit, or None when the base has no harness (then the old rules hold)."""
    old = look(project, base)
    if not old["kind"]:
        return None
    new = look(project, commit)
    changed = _changed(project, base, commit)
    harness_changed = [path for path in changed if path in set(old["files"]) | set(new["files"])]
    paid = None if old["paid"] is None else sorted(set(old["paid"]) | set(new["paid"] or []))
    error = old["paid_error"]
    record = {"kind": old["kind"], "gate": old["gate"], "paid": paid, "paid_error": error, "markers": sorted(set(old["markers"]) | set(new["markers"])),
              "changed": changed, "look_at": [], "proofs": list(old["gate"])}
    if harness_changed:
        record["look_at"] = [{"path": path, "why": "part of the harness: the gate and the paid list come from the base, the full gate runs"}
                             for path in harness_changed]
        record["why"] = "the change touches the harness (%s), so the full gate of the base runs" % ", ".join(harness_changed)
        return record
    if old["kind"] != "full" or not new["kind"]:
        record["why"] = "a Yolo harness has no targeted tests, so its full free gate runs"
        return record
    picked, uncovered = _pick(project, commit, new, changed)
    before, _ = _pick(project, base, old, changed)
    gone = [drill for drill in before if drill not in new["drills"]]
    if gone:
        record["look_at"] = [{"path": path, "why": "a drill the base would run for this change, deleted by it: the full gate runs"} for path in gone]
        record["why"] = "the change deletes a drill the base picks for it (%s), so the full gate runs" % ", ".join(gone)
        return record
    if uncovered or not picked:
        record["why"] = "no drill names %s, so the full free gate runs" % ", ".join(uncovered or changed or ["the change"])
        return record
    picked = sorted(set(picked) | {drill for drill in before if drill in new["drills"]})
    record["proofs"] = ["python3 " + drill for drill in picked]
    record["why"] = "the targeted drills of the changed files, as the project's push pipeline picks them"
    return record


# ---------------------------------------------------------------- the rules for a proof

def _words(line):
    try:
        words = shlex.split(line)
    except ValueError:
        return None
    if words and words[0] in ("python", "python3", "py"):
        words = ["python3"] + [os.path.normpath(word).replace(os.sep, "/") if word.endswith(".py") else word for word in words[1:]]
    return words


def own_commands(harness):
    """The project's own test commands: the full gate and one drill run alone."""
    return list(harness["gate"]) + ["python3 " + drill for drill in harness["drills"]]


def refuse_paid(lines, paid, markers, error=""):
    """Refuse a proof that names a paid script (as a file, a dotted module, after -m, in an option or a wrapper) or sets a marker
    that lets a paid run through. A paid list that cannot be read refuses everything."""
    if error or paid is None:
        raise FirstboatError(REFUSED, "%s; so no proof runs, not even the free gate. The project's harness has to be repaired first"
                             % (error or "the list of paid scripts cannot be read"))
    for line in lines:
        for marker in markers:
            if re.search(r"(?<!\w)%s(?!\w)" % re.escape(marker), line, re.I):
                raise FirstboatError(REFUSED, "the proof %r names %s, the marker that lets a paid run through; it is never set" % (line, marker))
        for name in paid:
            escaped = re.escape(name)
            if re.search(r"(?<!\w)%s(?!\w)" % escaped, line, re.I) or re.search(r"-\w*m\s*(?:\w+\.)*%s(?!\w)" % escaped, line, re.I):
                raise FirstboatError(REFUSED, "the proof %r names %s, a paid script of the project; a proof never runs a paid script" % (line, name))


def check_own(lines, harness):
    """Each given line must be one of the project's own test commands."""
    own = own_commands(harness)
    known = [_words(command) for command in own]
    for line in lines:
        if _words(line) not in known:
            raise FirstboatError(REFUSED, "%r is not one of the project's own test commands; its free gate is: %s (one drill alone: python3 %s)"
                                 % (line, " and ".join(harness["gate"]), harness["drills"][0] if harness["drills"] else "<drill>"),
                                 gate=harness["gate"])


def brief_rule(harness):
    """The lines of the brief for a project with the harness."""
    if harness["kind"] == "full":
        rule = ("the drills that name a changed file, as the project's push pipeline picks them, run alone (python3 <drill>); when no drill "
                "names a changed file, or the change touches the harness itself, the full gate runs")
    else:
        rule = "this Yolo harness has no targeted tests: the full gate runs"
    return ("This project has the glendonize harness (%s). Its own free gate is `%s`; the proof on the boat is worked out from the change: %s. "
            "The project's own rules (AGENTS.md, Gates) decide which tests a change needs; no tests are asked for on top. "
            "Never run a paid script (%s), and never set %s." % (harness["kind"].capitalize(), " ; ".join(harness["gate"]), rule,
                                                                  ", ".join(harness["paid"] or []) or "none listed", " or ".join(harness["markers"])))


def for_add(project, commit, proof):
    """fb_task.py add: (proof, rule for the brief). Without the harness: (proof, "") and a proof is needed, as before."""
    harness = look(project, commit) if project and commit else {"kind": None}
    if not harness["kind"]:
        if proof is None:
            raise FirstboatError(BAD_INPUT, "--proof is needed: %s has no glendonize harness whose gate could be the proof%s"
                                 % (project, " (%s)" % harness["why"] if harness.get("why") else ""))
        return proof, ""
    refuse_paid([proof] if proof else [], harness["paid"], harness["markers"], harness["paid_error"])
    if proof is not None:
        check_own([proof], harness)
    return proof or " ; ".join(harness["gate"]), brief_rule(harness)


def proofs_for_task(project, base, commit, given):
    """fb_land.py check and land: (commands, markers, look_at, why), or None without the harness at the base (then given is used as before)."""
    record = proof_for(project, base, commit)
    if record is None:
        return None
    refuse_paid(list(given) + record["proofs"], record["paid"], record["markers"], record["paid_error"])
    if given:
        check_own(given, look(project, base) if record["look_at"] else look(project, commit))
    proofs = list(dict.fromkeys(record["proofs"] + [" ".join(shlex.quote(word) for word in _words(line)) for line in given]))
    return {"proofs": proofs, "markers": record["markers"], "paid": record["paid"], "look_at": record["look_at"], "why": record["why"]}
