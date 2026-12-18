<div align="center">

<img src="assets/readme/hero.svg" width="100%" alt="bobo-cooking-stack, the only way to use agents. Four tugboats tow a fried egg across a blue sea, one tug per skill: glendonize, grilling, whiteboard, firstboat.">

**The only way to use agents.**

Four Claude Code skills for building real software with AI agents.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE) [![Claude Code plugin](https://img.shields.io/badge/Claude%20Code-plugin-orange.svg)](.claude-plugin/plugin.json)

</div>

<br>

## In 30 seconds

- **[firstboat](#firstboat-one-session-runs-a-crew)**: one Claude Code session runs a crew, in your other terminals and on rented machines (boats). Each task is tested on its own boat before it is merged.
- **[The night boat](#the-night-boat-the-crew-works-while-the-laptop-is-closed)**: `/night-boat 2`, close the laptop, the crew works on. Nothing reaches `main` without your yes.
- **[Housekeeping](#housekeeping-that-never-deletes-unsaved-work)**: finished boats and worktrees go by themselves; unsaved work always stays.
- **[glendonize](#glendonize-rules-guards-and-a-push-pipeline-for-a-repo)**: gives a repo written rules, guards and a push pipeline, so agents can work in it safely.
- Plus **grilling** (a plan settled decision by decision) and **whiteboard** (you draw, Claude reads it back).

<img src="assets/readme/skills.svg" width="100%" alt="Four skills in a list, glendonize, grilling, whiteboard and firstboat, beside one stage where their scenes take turns. glendonize: a repo gets its notes (AGENTS.md, decision log), its checks (drills, boundary checks) and its harness (push pipeline, guards), a source file cites decision D-014 from the log, and a shield comes last. grilling: the open nodes of a decision tree are settled one by one. whiteboard: boxes and their arrows are drawn by hand. firstboat: one crew, one laptop sends tasks to a terminal on it and to two boats, the work comes back with a check and the boats are gone.">

## firstboat: one session runs a crew

You talk to one session. It splits your order, gives each task to a terminal on your laptop or to a boat (a rented Linux machine at [Boat](https://boat.dev)), and merges only a version whose tests passed on that task's own boat, after your yes. `/ahoy` gives the report: where each task stands, then the open questions one by one.

<img src="assets/firstboat-flow.svg" width="100%" alt="A laptop gets one order with a maximum of three. One task goes to a terminal on the laptop, two boats sail in for the others, boat-1 and boat-2. Each runs its task in Claude Code, the tests run there, the work comes back to the laptop, the version that passed is merged when you say yes, and the finished boats sail off, deleted.">

A session, shortened:

```
You:    /firstboat max 3: add rate limiting to the API, and tests for it
Claude: boat-1 builds the limiter, boat-2 writes the tests.
You:    /ahoy
Claude: Both reported, and both passed their tests on their boats. Land them?
You:    yes
Claude: Landed, the boats are deleted.
```

More: [skills/firstboat/README.md](skills/firstboat/README.md)

## The night boat: the crew works while the laptop is closed

`/night-boat 2` hands the crew to one small boat for two hours. A script there runs each task's tests on the task's own boat, its Claude reads what passed, and the work is merged into `night/<date>`, never into `main`. In the morning `/ahoy` takes the night back, and a task lands on your branch only after your yes. If the night boat's Claude has no login, you hear it before you close the laptop, not in the morning.

<img src="assets/night-boat.svg" width="100%" alt="One night with the laptop closed, in five steps: 1 you type /night-boat 2 and close the laptop; 2 the night boat checks its Claude login, and a missing login is said before you close the laptop; 3 each task's tests run on its own crew boat; 4 the night boat's Claude reads what passed and finds it fine or sends it back; 5 what passed is merged into night/<date>, never into main. In the morning /ahoy shows the report, and main moves only after your yes.">

When that login is missing, the answer to `/night-boat` starts with it (the words come from `fb_night.py`):

```
You:    /night-boat 2
Claude: The night boat's Claude is not logged in; the night runs without it.
        You can close the laptop. /ahoy takes the work back at any hour.
```

More: [skills/firstboat/night.md](skills/firstboat/night.md)

## Housekeeping that never deletes unsaved work

Finished boats are deleted, and after every landing (and with the board) the laptop's finished worktrees are removed. A worktree with unsaved files, an open task or a branch that is not landed stays, and one line says why. A real run on a test repo, three worktrees, two landed, one with an unsaved file (output shortened):

```
$ python skills/firstboat/scripts/fc_sweep.py --repo . --base main
{"line": "Worktrees: 2 removed; 1 stay: 1 unsaved files.",
 "removed": [{"branch": "fc/menu", ...}, {"branch": "fc/prices", ...}],
 "stays": [{"branch": "fc/search", "why": "unsaved files: notes.txt", ...}], ...}
```

It uses plain `git worktree remove`, never `--force`, and touches only worktrees this crew made. More: [skills/firstboat/laptop-landing.md](skills/firstboat/laptop-landing.md)

## glendonize: rules, guards and a push pipeline for a repo

`/glendonize` prepares a git repo so several agents can work in it safely: written rules (`AGENTS.md`), a numbered log of every decision, a test beside every source file, guards that block paid scripts and private folders, and a push pipeline (`.claude/hooks/ship.py`) that reviews each push before it leaves. It asks first: Full is everything, Yolo has no push pipeline and no guards.

```
You:    /glendonize
Claude: Full or Yolo? (Yolo: no push pipeline, no guards)
You:    Full
```

In Full, a change goes from a push to a merge like this:

1. A second reviewer reads it. Which one is the repo owner's choice: a fresh Claude session (the default, nothing extra needed), Codex or GitHub Copilot.
2. Claude checks each finding, whichever one reviewed.
3. Unusual inputs are tried before the pull request opens.
4. The pull request page says in plain words what the change does, with a small table: What goes in, Before, Now.
5. A person states what the change does and its risk before the merge.

<img src="assets/push-pipeline.svg" width="100%" alt="glendonize's push pipeline, from a push to a merge, in six steps: 1 a second reviewer reads the change, a fresh Claude session, Codex or GitHub Copilot, the repo owner's choice; 2 Claude checks each finding, whoever reviewed; 3 unusual inputs are tried before the pull request opens; 4 the pull request page is written in plain words, with a small table of three columns: What goes in, Before, Now; 5 a person states what the change does and its risk; 6 only then the merge.">

More: [skills/glendonize/README.md](skills/glendonize/README.md)

## All four skills

<table>
<tr>
<td width="50%" align="center" valign="top">
<a href="skills/glendonize/README.md"><img src="assets/glendonize.svg" width="64" alt="glendonize"></a><br>
<h3><a href="skills/glendonize/README.md">glendonize</a></h3>
<b>The only harness you need.</b> Drills for every function, a push pipeline that verifies, screenshot proof, every decision remembered. You check proof, not code.<br><br>
<code>/glendonize</code>
</td>
<td width="50%" align="center" valign="top">
<a href="skills/grilling/README.md"><img src="assets/grilling.svg" width="64" alt="grilling"></a><br>
<h3><a href="skills/grilling/README.md">grilling</a></h3>
<b>Nothing gets built by guess.</b> Outcome first, Claude researches and proposes, then grills you on every decision and ends with what good looks like.<br><br>
<code>/grilling</code>
</td>
</tr>
<tr>
<td width="50%" align="center" valign="top">
<a href="skills/whiteboard/README.md"><img src="assets/whiteboard.svg" width="64" alt="whiteboard"></a><br>
<h3><a href="skills/whiteboard/README.md">whiteboard</a></h3>
<b>Draw it instead of typing it.</b> Opens a hand-drawn board in your browser. You draw the structure, Claude reads it back.<br><br>
<code>/whiteboard</code>
</td>
<td width="50%" align="center" valign="top">
<a href="skills/firstboat/README.md"><img src="assets/firstboat.svg" width="64" alt="firstboat"></a><br>
<h3><a href="skills/firstboat/README.md">firstboat</a></h3>
<b>One session, a whole crew, on your laptop and on rented machines.</b> Firstboat puts each task where it fits, checks what comes back and lands it.<br><br>
<code>/firstboat</code> <code>/firstboat-view</code>
</td>
</tr>
</table>

## Commands

- `/glendonize`: gives a repo its rules, checks and decision log
- `/grilling`: grills you on a plan, decision by decision
- `/whiteboard`: opens a hand-drawn board that Claude reads back
- `/firstboat <order>`: firstboat splits the order and picks laptop or boats for each task; add `on the laptop` or `on boats` to decide for all, or name the split in your words
- `/ahoy` and `/bearings`: where the crew stands, as a catch-up or a fresh board; one board over the laptop and boats
- `/afk` and `/quiet`: away mode, and fewer routine updates
- `/stow`: saves what is only in the chat before a reset
- `/firstboat max 5 boats: <order>`: at most 5 boats at once
- `/firstboat make the template`: the one-time template
- `/firstboat cost`: what the boats cost, this order and the last 24 hours
- `/firstboat help`: the commands, what runs now and the next step
- `/night-boat [hours]`: the crew works on while the laptop is off; `/ahoy` takes the night back; `/night-boat help` explains it
- `/firstboat-view`: all running boats live in one window; Enter in a boat's pane opens a line, and what you type goes to that boat's Claude
- Pull requests: only when you ask for them (`/firstboat ... as pull requests: <order>`); nothing is pushed unasked
- Each boat's desktop shows its Claude live in a terminal that only looks

## Install

<img src="assets/readme/install.svg" width="100%" alt="A terminal types /plugin marketplace add bobocs50/bobo-cooking-stack, then /plugin install bobo-cooking-stack@bobo-cooking-stack. Four chips with a check appear: glendonize, grilling, whiteboard, firstboat.">

As a Claude Code plugin:

```
/plugin marketplace add bobocs50/bobo-cooking-stack
/plugin install bobo-cooking-stack@bobo-cooking-stack
```

Or as editable files, for any agent:

```bash
npx skills@latest add bobocs50/bobo-cooking-stack                   # all four, with their commands
npx skills@latest add bobocs50/bobo-cooking-stack --skill grilling  # just one
```

Pick one way, not both. Each skill's own page has the details.

## Credits

[glendonC/1321](https://github.com/glendonC/1321), Kun Chen's [no-mistakes](https://github.com/kunchenguid/no-mistakes) and poteto's [pstack](https://github.com/cursor/plugins/tree/main/pstack) for glendonize, Matt Pocock's [skills](https://github.com/mattpocock/skills) for grilling, [nykooi1/vibe-wise](https://github.com/nykooi1/vibe-wise) for grilling's learning mode, [kunchenguid/firstmate](https://github.com/kunchenguid/firstmate) (MIT) for the idea behind firstboat's crew.

MIT licensed. Issues and pull requests welcome.
