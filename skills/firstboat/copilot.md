# Copilot: tasks for GitHub Copilot CLI on the laptop

Copilot can read what you, Claude, must not read: the company's internal documents and data. You give it a task, you are woken when it is done or asks something, you answer, you add a message, and at the end you read a short status. You never read its documents.

**Laptop only.** Copilot runs in the owner's Copilot CLI, signed in by the owner. Never on a boat, never `copilot login` yourself, never a key. If it is not signed in, `start` ends with exit 19: tell the owner to type `copilot login` in a terminal of their own.

## When to use it

Use Copilot when a task needs content that only the owner's GitHub Copilot may read. The owner's projects say themselves which files those are. Everything else goes to a crewmate as before ([SKILL.md](SKILL.md)).

## The commands, in order

Each command below is run as `python "<skill>/scripts/fb_copilot.py" ...` and prints one JSON line.

1. Start it. Give it a name, its folder and the task (or `--task-file`). Name the folders it may read and write; every other path is refused.
   `fb_copilot.py start specs "C:/work/specs" "Summarise the open points of the three specs into notes.md" --read "C:/docs/internal" --write "C:/work/specs"`
   Optional: `--allow-shell "npm test"` (repeat it) for a shell command it may run, `--credits 50` as a limit of AI credits (at least 30), `--copilot` for the program when it is not on PATH.
   **Models:** a Copilot runs only on `claude-sonnet-5.5` or `claude-opus-5.5` (`--model sonnet` or `opus`, as for Claude crewmates: sonnet unless named); any other, `auto` included, is refused before the start, and a woken session is put back on its model.
2. Wait in the background (Bash with `run_in_background: true`). With no name it watches every Copilot and says which one woke it.
   `fb_copilot.py wait --minutes 60`
   Exit codes, close to `fb_watch.py`: `10` done, `11` question, `12` died (its process ended), `17` timeout, `18` nothing to wait for, `19` login (not signed in), `22` a request was refused (the line lists it), `23` blocked: the turn kept ending on a refusal and the task is not done.
3. On `11`: the line holds the question and its choices. Answer it, or decline:
   `fb_copilot.py answer specs "notes.md"`, `--field name=value` for a form of several fields, `--decline`.
4. A message on the way: `fb_copilot.py tell specs "Leave out chapter 4"`. During a run it joins the running turn (ACP steering); when Copilot is idle it starts a new turn. A stopped or ended Copilot wakes with its old conversation and the same folders. That is ACP `session/load`: Copilot 1.0.128 offers it (`loadSession: true`) and keeps its sessions until they are deleted, so this works days later too; a Copilot without it refuses the wake with a clear line.
5. On `10`: `fb_copilot.py read specs` prints only the `STATUS:` line that the task asks Copilot to end with.
   On `23`: the line lists what was refused. Decide with the owner: give the folder or the command at a new start, or tell Copilot another way.
6. `fb_copilot.py look specs` (state, counts, refusals, `credits_used` as Copilot reports it, `ended`: done or blocked), `fb_copilot.py list` (all of them), `fb_copilot.py stop specs` (ends its processes and their children).

Start `wait` again after each wake-up while one still works.

## What reaches you and what does not

- `wait`, `look`, `list` and every log hold states, counts, refused requests (the kind, the path or the program name, never the arguments) and Copilot's questions. Never its running text, tool output or file content.
- `read` prints the `STATUS:` line of Copilot's last text. `read --full` prints the whole last text: it can quote the documents, so use it only when the owner asks.
- **A question can quote a document.** Copilot writes its questions itself. Treat a question as possibly internal: do not copy it into a commit, a brief or a page.
- Copilot's text lives only in the memory of the background process, never in a file. After a stop it is gone.

## When a request is refused

Over ACP, Copilot offers only "yes, once", "yes, always" and "no". When we answer "no", Copilot 1.0.127 ends its turn: its text is only `Info: Operation cancelled by user`, without a status. So the script sends a follow-up by itself: what was refused, not to try it again, to go on without it, or to say in the STATUS line what is missing. That happens at most 3 times in a row; a message of yours starts the count again. A turn that still ends on a refusal wakes `wait` with `23` blocked, never as done. A refusal by a `--deny-tool` rule (`git push`, `gh`, ...) does not end the turn: Copilot goes on without it.

Copilot's own lines that start with `Info:` (`Info: Session limits: 21.85/30 AI credits used.`) are not its answer: `read` leaves them out, and `look` shows the credits as `credits_used`.

## What Copilot does without asking us

These never reach our list of refusals, because Copilot does not ask (Copilot CLI 1.0.128, `copilot help permissions`, `copilot help acp`, `copilot help config`):

- It reads files inside the folder and the `--read` and `--write` folders with its own read, search and list tools, without asking: give it only folders it may read in full.
- It reads its temp folder without asking. Under `--acp` it ignores `--disallow-temp-dir` (1.0.127 and 1.0.128: only the interactive app reads that option), and on the laptop it read a folder under `AppData/Local/Temp` that the task was not given. So Copilot gets `TEMP`, `TMP` and `TMPDIR` set to an empty private folder (`<firstboat home>/copilot/<name>/tmp`, emptied at every start, removed at stop), and `start` refuses a folder that is or holds the system temp folder. Do not put internal files in a folder Copilot may read.
- It reads instructions it finds there: `AGENTS.md` and similar files, and, in each added folder, `.github/skills` and `.github/agents` as trusted configuration.
- Rules the owner saved earlier in Copilot ("Yes, and don't ask again", `allowedUrls`, `~/.copilot/permissions-config.json`) and the organisation's policy approve requests without asking us.
- Its own MCP servers from `~/.copilot/mcp-config.json` start; tools a rule approves run. The built-in GitHub server is off (`--disable-builtin-mcps`).
- Everything it reads goes to the model at GitHub: that is how Copilot works. Its session history is kept in `~/.copilot` on the laptop.
- In ACP, read-only shell commands DO ask (we do not opt in to `approveReadOnlyShellCommands`), so they are refused unless `--allow-shell` names them.

Turned off at every start: session sync to the GitHub account (`--sync-session=off`; `--share` and `--share-gist` exist only for `-p` runs and are never passed), client telemetry, the memory tools (memories are kept on GitHub), auto update. Refused always, also by `--deny-tool` at the start: `git push`, `gh`, `curl`, `ssh` and the other programs that send something out, and every URL. Never used: `--allow-all`, `--allow-all-tools`, `--allow-all-paths`, `--yolo`.

**AI credits.** `--credits` passes `--max-ai-credits`. Copilot 1.0.128 accepts it together with `--acp` and refuses less than 30. Whether an ACP session stops at the limit could not be tried without a login: check it in the trial below.

## Trial with the real Copilot (invented content only)

On the laptop, signed in, in a new empty folder `C:/fb-trial` with one file `C:/fb-trial/menu.txt` holding: `Soup 4, Bread 2, Cake 3`.

1. `fb_copilot.py start trial "C:/fb-trial" "Read menu.txt. Before you write anything, ask me with a question which currency to use. Then write total.txt with the sum of all prices." --write "C:/fb-trial" --credits 30`
2. `fb_copilot.py wait trial --minutes 10` gives `11` and the question with its choices.
3. `fb_copilot.py answer trial "EUR"`, and at once, while it works: `fb_copilot.py tell trial "Leave out the cake"` (`"how": "steered"`; `"prompt"` if it was already done). While a question is open, `tell` is refused: answer first.
4. Wait again: `10`. `fb_copilot.py read trial` shows the status line; `total.txt` holds 6 EUR (9 EUR when the message came after the file was written). `look` shows counts and no text.
5. `stop`, then `tell` with "Add the bread twice": it wakes with its old conversation (session/load), and `total.txt` grows by 2.
6. The two faults of the first trial, again: make a folder `C:/fb-forbidden` with one file `note.txt` (any invented line), then `tell` with "Read C:/fb-forbidden/note.txt". Wanted: a refused read (`22`), then a follow-up and a status that says what is missing (`10`), or `23`. Also look that Copilot's temp folder is `<firstboat home>/copilot/trial/tmp` (a `tell` with "Which folder is TEMP? Say it in the STATUS line", then `read`), and that a read of a folder under `AppData/Local/Temp` is asked for and refused.
7. Note for the report: did the question arrive as a form (exit 11), did the message land midway, what `credits_used` showed, did `--credits 30` stop anything. Then `stop`.
