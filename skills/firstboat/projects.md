# Projects: one firstboat session for several repos

A firstboat session can work for several of the user's projects at once, as firstmate's does. It then lives in a folder of its own outside every project, keeps one list of the projects, finds the project of each request, and sends every task into that project. Each project keeps its own `.firstclaude/` folder with its crew table, tasks, backlog, decisions, landing mode and briefs, exactly as [laptop.md](laptop.md) describes for one repo. The projects are the user's existing checkouts; nothing is cloned.

Script: `scripts/fc_projects.py` (Python 3, standard library). It reads the projects' folders and never writes into one, and it runs no git.

## The registry

One file for the user, `~/.claude/firstclaude/projects.md` (under `CLAUDE_CONFIG_DIR` when that is set), one line per project:

```markdown
- <name> `<absolute path>` - <description> (added <YYYY-MM-DD>)
```

The name is letters, digits, `.`, `_` and `-`, at most 64, and defaults to the folder's name. The path is the root of a checkout and must hold a `.git`. Only `fc_projects.py` writes the file; lines it cannot read are kept as they are and skipped.

| Command | What it does |
|---|---|
| `python <skill>/scripts/fc_projects.py add --path "<abs path>" [--name <name>] [--desc "<text>"]` | Registers a checkout. Refused (exit 7) when the name or the path is already there; exit 2 for a folder that does not exist or holds no `.git` |
| `python <skill>/scripts/fc_projects.py list` | Every project, with `exists` (the folder is there) and `has_state` (it holds `.firstclaude/crew.md`) |
| `python <skill>/scripts/fc_projects.py find -- <the user's words>` | Which project a request is for (step 2). The `--` keeps a word such as `--version` from being read as an option |
| `python <skill>/scripts/fc_projects.py path <name>` | The bare path, for `--repo "<path>"`; exit 1 for an unknown name |
| `python <skill>/scripts/fc_projects.py remove --name <name>` | Takes the line out (step 5). Refused (exit 3) while the project's `crew.md` lists tasks that are not `landed` or `dropped` (a scout at `reported` has ended too), and (exit 5) while its `crew.md` is there but cannot be read, since its open tasks are then unknown |

Every command but `path` prints one JSON line. Exit 4: the registry file cannot be read or written; say so and stop.

## Step 1: Starting outside a repo

1. At the start (laptop.md step 1), before the crew: if neither the start folder nor a folder above it holds `.firstclaude/`, this firstboat session works from its own folder. Run `fc_projects.py list`.
2. Show the projects, one line each with the name, the folder and whether a crew already works there (`has_state`). A project whose folder is gone (`exists: false`) is said as such and gets no task.
3. Ask which of the user's checkouts to add: the ones listed stay, and the user names more by their folder. Add each with `add`, the user's words for it as `--desc`. Clone nothing and create no repo; a folder that is not a checkout (exit 2) is told back to the user as the script says it. When a folder's name is an everyday word (notes, app, web, docs, test), suggest a distinct `--name` (`notes-app`, `shop-web`): step 2 matches a name standing as a word of its own, so with a project called `notes` the request "count the words in the notes" goes to it without a question, and "write release notes for tally" asks between tally and notes.
4. From now on "the repo root" in every page means the root of the task's project. Every script call names it: `cd "<project root>" && python <skill>/scripts/<script> ... --repo "<project root>"` (the `fc_launch.py` calls too, since `--repo` works from any folder, [launch.md](launch.md)); every git call is `git -C "<project root>"`. Nothing is written into firstboat's own folder.
5. The crew is chosen once (laptop.md steps 1.1 to 1.6) and serves every project. If `~/.claude/firstclaude/crew.md` (or, from before, a registered project's `crew.md`) already has a crew, show it and ask "same crew?" once for all. The Crew table and `Launch up to <N>` are written once, into `~/.claude/firstclaude/crew.md` (config dir: `CLAUDE_CONFIG_DIR`, else `~/.claude`), and each project's `crew.md` holds its `First mate:` line, Tasks, Backlog and History and no Crew table (laptop.md step 1.7). Only `python <skill>/scripts/fc_crew.py` writes that file: `add --name <crewmate> [--ref <ref>] [--session-id <id>] [--opened user|launched]` per crewmate (again with only the cells that change, such as `--tasks-done <n>`), `set-cap <N>` for the Launch line, `remove --name <crewmate>` (refused while it holds an open task), `list`. The first time a project gets a task, ask its landing mode for that project (laptop.md step 1.8), then set it up with `python <skill>/scripts/fc_init.py --repo "<project root>" --first-mate <your name> --crew global` and the landing answers: it writes the project's `crew.md` without a Crew section, `config.md`, `decisions.md` and the exclude line that hides `.firstclaude/`, never overwriting a file (laptop.md step 1.7).

   The two files, in short. `~/.claude/firstclaude/crew.md`, the one crew; `fc_fill.py` finds the table by its `# Crew` heading:

   ```markdown
   # Crew

   | Crewmate | Ref | Session ID | Opened | Chosen | Tasks done |
   |---|---|---|---|---|---|
   | api | aa11 | | user | 2026-12-08 14:00 | 0 |

   Launch up to 0
   ```

   A project's `<project root>/.firstclaude/crew.md`, as `fc_init.py --crew global` writes it: `First mate:` under `# Crew` and no table, then Tasks, Backlog and History in the shape of laptop.md step 1.7:

   ```markdown
   # Crew

   First mate: <name> [<ref>]

   # Tasks

   | Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |
   |---|---|---|---|---|---|---|---|

   # Backlog

   | Item | Kind | From | Waits on |
   |---|---|---|---|

   # History
   ```

## Step 2: Which project a request is for

1. Before a request is split (laptop.md step 2), find its project: `python <skill>/scripts/fc_projects.py find -- <the user's words>`.
2. Exit 0: the request names exactly one project, in `match`. `how` says how: `name` (its name stands as a whole word, in any letter case; "application" never names `app`, "tally-cli" never names `tally`) or `path` (its name or folder is a folder in a path in the request). With `"guess": false` go on with it. With `"guess": true` the name is made of letters only and may be an everyday word ("the tally cli"), and nothing else in the request names the project: confirm it with the user in one line before the task goes there. A request names a project plainly when it is the name alone, holds a path through it, or reads "in <name>" or "the <name> repo" (or project, repository); then `guess` is false.
3. Exit 1: ask, once. `why` says what went wrong and `candidates` lists what could fit: two projects named, names that a word of the request contains or begins ("shop" for shop-api and shop-web; offered, never chosen), descriptions that share a word with the request (offered, never chosen), or nothing at all (every project offered; with none registered, `why` says so and step 1.3 comes first). Use `AskUserQuestion` with up to 4 candidates; with more, list them and let the user type the name. Never guess and never pick the likelier one. A request the user meant for two projects becomes tasks in each.
4. Name the project in every message about its work: "in tally: the --version flag is ready". Slugs are unique across all registered projects, so a launched terminal's name `fc-<slug>` never meets another.
5. One registered project only: `find` still runs, and a request that does not name it goes there without a question.

## Step 3: Briefs, watchers and landing per project

1. The brief lives in `<project root>/.firstclaude/briefs/<slug>.md`, the worktree beside the project (`../<repo>-fc-<slug>`, made with `git -C "<project root>"`), and the row in that project's `crew.md`.
2. Firstboat's loaded rules are those of its own folder, not of the project, and a crewmate's are those of the folder it was opened in. So every brief carries, as the first line of its Rules, "Read AGENTS.md and CLAUDE.md in <the worktree, or the repo for a scout without one> first, if present." The template of `fc_brief.py new` puts it there, and `fc_brief.py check` names a brief without it. Before landing, firstboat reads the project's `AGENTS.md` and `CLAUDE.md` itself ([laptop-landing.md](laptop-landing.md) step 1).
3. One watcher per project with an open task: `python <skill>/scripts/fc_watch.py --repo "<project root>"`, each in the background, each with its own lock in that project's `.firstclaude/`. That several watchers can wake one session in turn is not verified.
4. The watcher guard and the start-up digest cover every registered project whose `crew.md` names this session as its firstboat ([launch.md](launch.md) "The watcher guard", [compaction.md](compaction.md) "Install"). The guard names one start command per project that needs one.
5. A crewmate has one open task at a time across all projects: its pointer file under `~/.claude/firstclaude/crew/` holds one project's folder, and `fc_pointer.py set` and `fc_launch.py spawn` refuse a second task ([compaction.md](compaction.md)). It gets the next task, in any project, once its task is `reported` or has ended (laptop.md step 6.8); a ship that only waits for the merge holds nobody: `fc_fill.py --free <crewmate>` checks its pointer and every registered project's Tasks table before a dispatch (laptop.md step 5.2). `fc_fill.py --all` prints the one crew with fill, age, and the project and task each holds (`-` free, `?` pointer not checked).
6. Landing follows the project's own `config.md` ([laptop-landing.md](laptop-landing.md)); a merge in one project never lands another's work.

## Step 4: One view over all projects

The board, the backlog, the decisions, a restart and `/stow` each read every project. `python <skill>/scripts/fc_board.py` prints one table over every registered project: the open tasks with state, crewmate and age, then the Backlog items, then the open and held decisions, each row with its project. A project whose folder is gone is listed as `missing`, one whose `crew.md` cannot be read as `broken`, one without a crew as `no crew yet`; none of them stops the board. `--json` gives the same as one JSON line; exit 1 means no project is registered. Run it as `fc_board.py --first-mate <your name>`, which keeps only the projects whose `crew.md` names you; without it, it lists every registered project. It runs no git, `gh` or `ListAgents`: those reads, a restart and `/stow` stay a loop firstboat runs over `fc_projects.py list`, with `--repo` or `git -C` per project.

- The board ([ahoy.md](ahoy.md) step 2) and `/bearings` are one board, built from `fc_board.py` plus the worktree and pull request reads, with the project named on every line once two or more projects are registered.
- The Backlog view is one list over all projects' Backlog tables; the crew-busy check ([crew-busy.md](crew-busy.md)) gives an idle crewmate the top ready item of any project.
- The decision walk ([ahoy.md](ahoy.md) step 4) takes the open decisions of every project's `decisions.md` and picks across them.
- A restart (laptop.md step 8) runs its steps for each project in turn, and `/stow` writes each line to the files of the project it belongs to.

## Step 5: Removing a project

1. Only on the user's word, never because a folder looks unused.
2. `remove --name <name>`. Exit 3 with `open_tasks`: say which tasks are still open there; they are landed or dropped first. Exit 5: its `crew.md` cannot be read (not UTF-8, such as a UTF-16 file from PowerShell), so nobody knows its open tasks; say so, and fix the file first. `--with-open-tasks` is passed only when the user, shown those tasks, still says remove.
3. Removing deletes the line only. The checkout, its `.firstclaude/` and its worktrees stay.

## Limits

- Left to firstboat by the scripts: `fc_board.py` without `--first-mate` shows every registered project, also one whose `crew.md` names another firstboat session. Tasks done is counted in the project where the task ran, for the record only.
- No clones and no new repos: firstmate can create a project; here the user names a checkout that exists.
- One landing mode per project, in its own `config.md`.
- Not yet run with real terminals: two projects, one order each, and several watchers at once.
