# Secondmates

Ported from firstmate (https://github.com/kunchenguid/firstmate), Copyright (c) 2026 Kun Chen, MIT License: `.agents/skills/secondmate-provisioning/SKILL.md`, `docs/secondmate-parent-channel.md` and the secondmate lines of `AGENTS.md`. The full notice stands at the top of each ported script.

A secondmate is a firstboat session in its own home folder, with its own backlog, projects and crewmates, and a charter that says what it owns. It is a crewmate that lasts, not a second kind of crew. Read this page before you create, launch, hand work to, restart, recover or retire one, and before you edit the registry.

Every script prints one JSON line. The home is `--home`, else the variable `FC_HOME`, else the nearest folder with a `.fc-secondmate-home` file, else `firstclaude` in the Claude config folder: your own.

## Route by scope

1. `python <skill>/scripts/fc_secondmate.py list` shows each secondmate with its `scope`, its home and whether its session lives.
2. Compare the nature of the work with each `scope`. The `projects` are the clones a secondmate has, not what it owns.
3. A scope fits: the work goes there, unless it is blocked or the captain says otherwise. No scope fits: do it here, or ask the captain whether a new secondmate should own such work.
4. Work in a `local-only` project stays here.

An idle secondmate is healthy. The Stop hook ([laptop-watch.md](laptop-watch.md) "The hook starts it") keeps a watcher on the wake queue of its home, so a message wakes it; your own home gets one too once you have launched a secondmate, so its line wakes you, never the supervision host's session: `drain` with `--repo "<home>"`, read `state/<id>.status`, act, `ack`. It acts only on work you send, and you never read its chat or steer its crewmates.

## The registry

`data/secondmates.md` in your home, one line for each:

```markdown
- <id> - <one sentence: the charter> (home: <absolute path>; scope: <what it is responsible for>; projects: <a>, <b>; added <date>)
```

The scripts write it. `python <skill>/scripts/fc_secondmate.py validate` checks it: no id or home twice, no home inside another. Lines with `host:` (a home on another machine) are refused here.

## Create one

Only when the captain agrees.

```sh
python <skill>/scripts/fc_secondmate.py seed <id> - <project> ... --charter "<what it owns, for good>" --scope "<which work goes to it>"
python <skill>/scripts/fc_secondmate.py launch <id>
```

- `-` puts the home into `<repo>.secondmates/<id>`; an absolute path puts it there. The home is a git worktree of the repo this skill comes from.
- `--no-projects` in the place of the projects is for a domain without its own clones. One of the two must be there.
- A project must be registered, have an `origin`, and not be `local-only`.
- `brief <id> <project> ...` writes the charter first, to be edited in `data/<id>/brief.md`; `seed` then takes that file and refuses one that still holds `{TASK}`. Keep the generated sections.
- `seed` is all or nothing. It leaves in the home: `data/charter.md`, the clones, `.fc-secondmate-parent` (where its answers go) and `.fc-secondmate-home` (who it is). Both files stay.
- `launch` opens its terminal and counts under the same cap as every launched crewmate ([launch.md](launch.md)).

**A domain that already has work.** Before the new secondmate acts on an old plan: fetch each project and compare every planned item with `origin/main` and what runs live. Hand over only what is still open, plus what is known and still true. What is already shipped is dropped or recorded as done with its proof. What you could not check goes on a list in the new home that says so.

## Send work

**Queued items** move from your `data/backlog.md` into its own:

```sh
python <skill>/scripts/fc_backlog_handoff.py <id> <item> ...
```

Whether an item is in scope is your judgment. The script moves whole items, all or none, and only from `## Queued`; an item and the one it waits for go together. Then it wakes the secondmate. Run it again after a failure: what has moved is skipped. An item is put into the backlog with `python <skill>/scripts/fc_tasks_axi.py add <item> "<title>"`. The laptop crew's own Backlog in `crew.md` ([crew-busy.md](crew-busy.md)) is another list, so an item from there is added first and taken off there after the hand-over.

**A question or an order** goes with

```sh
python <skill>/scripts/fc_pending_reply.py send <id> "<text>"
python <skill>/scripts/fc_pending_reply.py list
```

`send` marks it as yours and gives it an id. `list` shows what is still unanswered. That a message was delivered is no answer.

## The parent channel

Nobody reads a secondmate's chat. What it has to say reaches you in one file, `state/<id>.status` in your home, one line for each outcome. The rule: **the scripts report facts, the secondmate reports judgement.**

| Outcome | Written by |
|---|---|
| A decision held for the captain, and its answer | `fc_captain_hold.py hold` and `answer` |
| The answer to a request of yours | `fc_parent_channel.py report`, with the id of the request |
| A crewmate's task that is reported, landed or dropped, and an open pull request | `fc_task.py` and `fb_land.py` (`fb_task.py`) in the moment they write it, through `fc_inactive_reconcile.py` |
| A merged pull request | the same scripts, or the watcher that sees it, through `fc_merge_outcome.py`: one line for one merge |
| A task that ended while nobody moved its row for 15 minutes | the watcher, once: `inactive terminal child=<task>` |
| What exists only in its reasoning: a recommendation, a blocker | the secondmate, with `append` |

A line that could not be written is not lost: the script says so under `parent`, the secondmate's own queue gets one `check` row, and every poll of the watcher tries again. Until it has arrived, `fc_land.py cleanup`, the sweep and `retire` leave the task's worktree and the home where they are.

A line is added once, however often a script runs. The home knows its own channel, so nobody names a path. A decision of a secondmate is shown to the captain like one of yours; the captain's words go back with `send`.

`python <skill>/scripts/fc_captain_hold.py` also closes an investigation: `complete <task> --none`, or with the ids of the calls that came out of it.

## Recover and restart

- `python <skill>/scripts/fc_secondmate.py liveness` launches each secondmate again whose session is proven gone, with its recorded settings; `--check` only looks. Nothing runs it by itself yet: do it at your own start. One that cannot be proven gone is left alone.
- A launch first moves the home forward to the commit this skill was installed from, when nothing in it was changed.
- After an update of this skill, `python <skill>/scripts/fc_secondmate_restart.py <id> ...` asks each one to write down what only its chat holds, waits for that answer, and only then restarts it. No answer in 15 minutes: it is not restarted, only told to read the pages again. Run it in the background.
- `python <skill>/scripts/fc_secondmate_reconcile.py` asks a secondmate to put its books in order when a snapshot of the crew shows a mismatch, at most once per window.
- Recover only your own secondmates. Each one looks after its own crewmates, and then idles.

## Retire

Only when the captain says so. An empty queue is no reason.

```sh
python <skill>/scripts/fc_secondmate.py retire <id>
```

It refuses while the home has open tasks, live sessions, worktrees or secondmates of its own, or while a request is unanswered. Then it ends the session, removes the home and its registry line, and keeps the status lines in `data/<id>/status.log`. `--force` throws open work away: only when the captain said that this work may be lost.

## Not here

Homes on another machine, preferences pushed to secondmates, and the automatic repeat of an unanswered request. A secondmate shares the Claude config folder with you, so its projects are kept in its own `data/projects.md`, and it uses `--repo` paths.
