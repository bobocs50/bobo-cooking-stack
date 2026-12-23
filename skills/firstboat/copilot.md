# Copilot: tasks for GitHub Copilot CLI on the laptop

Copilot can read what you, Claude, must not read: the company's internal documents and data. You give it a task, you are woken when it is done or asks something, you answer, you add a message, and at the end you read a short status. You never read its documents.

**Laptop only.** Copilot runs in the owner's Copilot CLI, signed in by the owner. Never on a boat, never `copilot login` yourself, never a key. If it is not signed in, `start` ends with exit 19: tell the owner to type `copilot login` in a terminal of their own.

## When to use it

Use Copilot when a task needs content that only the owner's GitHub Copilot may read. The owner's projects say themselves which files those are. Everything else goes to a crewmate as before ([SKILL.md](SKILL.md)).

## A Copilot as a crewmate

A Copilot task is a laptop task like any other: one row in the project's `.firstclaude/crew.md` with the crewmate `copilot <name>`, the same board, decisions, waiting and landing. Give it with one call (after `git worktree add` for a ship, as [laptop.md](laptop.md) step 3 says):

`fb_copilot.py task --repo "<repo root>" --slug specs --kind scout --ask "<the owner's words>" --step "<concrete>" --done-when "<condition>" --folder "C:/work/specs-notes" --read "C:/docs/internal" --write "C:/work/specs-notes" --promise summary.md`

- It writes the brief to `.firstclaude/briefs/<slug>.md` (the owner's words, steps, out of scope, done when, the folders it may read and write, the files it promises), adds the row and starts Copilot with the brief. A ship gets `--worktree <its worktree>` instead of `--folder`, works on its branch and may run `git add`, `git commit`, `git status`, `git diff` and `git log`, never push. `--model sonnet` (a ship) or `opus` (a scout) unless named; `--name` when the Copilot's name differs from the slug.
- **Board.** `fb_task.py board`, `/ahoy` and `/bearings` show it as `laptop: copilot <name>` with its task state and its own (`Copilot working, opus`; `question open`, `done`, `blocked`, `paused`, `stopped`). A boat task waits on it with `--waits-on laptop:<slug>`, a Backlog item with `<slug>` in "Waits on".
- **One watch.** `fb_watch.py` watches boats and Copilots in the same sample: a Copilot's event stands under `copilots` (`copilot <name>`), never under `boats`. `report` (10, done), `question` (11), `gone` (12, died), `stalled` (14, no sign of work for 15 minutes), `login` (19), `refused` (22), `blocked` (23). With no boat it needs no boat program. A slow or dead Copilot never holds the boats' sample. The laptop's Claude watcher (`fc_watch.py`) leaves Copilot rows alone.
- **A question.** Answer it yourself when the brief or the project answers it: `fb_copilot.py answer <name> "<answer>"`. Otherwise it is the owner's: `fc_decisions.py add --repo "<repo root>" --question "<one sentence in your own words, nothing quoted>" --task <slug>`, ask, and on the answer `fb_copilot.py answer`. It goes into the same conversation: into the open question, or, when its turn is gone (Copilot ended, the laptop slept), as a message that wakes the old conversation.
- **No messages to you.** A Copilot never writes into your chat or your mailbox, and it needs no command for it: its questions and its end are kept here by the script, and `fb_watch.py` puts one row for each into the wake queue, which stays until you acknowledge it.
- **The end.** `done` carries the script's own check: the promised files there (name, size) or `missing`, for a ship the `commits` on its branch and the `uncommitted` files; `complete` only when all of it holds. Copilot's word is not the check. A scout: `fb_copilot.py report <name>` writes `.firstclaude/reports/<slug>.md` with state, counts and file names, never Copilot's text; read it, then `fc_task.py state --to reported`. A ship: the diff, the proof, the owner's yes and the merge of [laptop-landing.md](laptop-landing.md), as every laptop ship. Then `fb_copilot.py stop <name>`.
- **The night.** `/night-boat` names the Copilot tasks in one line: they go on only while the laptop is on and awake. Their state is saved; their questions and reports wait (the acting `fb_copilot.py` commands refuse while the night boat is on duty), nothing is merged. A Copilot task never goes to a boat, and the night boat gets no Copilot file. `/ahoy` runs `fb_copilot.py ahoy` (`fb_night.py take` does it itself): a running one goes on, one whose process is gone is woken with its old conversation on its model, and one that cannot be woken names what is left. After a crash or a restart of the laptop, run `fb_copilot.py ahoy` the same way.

## The commands, in order

Each command below is run as `python "<skill>/scripts/fb_copilot.py" ...` and prints one JSON line.

1. Start it. Give it a name, its folder and the task (or `--task-file`). Name the folders it may read and write; every other path is refused.
   `fb_copilot.py start specs "C:/work/specs" "Summarise the open points of the three specs into notes.md" --read "C:/docs/internal" --write "C:/work/specs"`
   Optional: `--allow-shell "npm test"` (repeat it) for a shell command it may run, `--credits 50` as a limit of AI credits (at least 30), `--copilot` for the program when it is not on PATH.
   **Models:** a Copilot runs only on `claude-sonnet-5.5` or `claude-opus-5.5` (`--model sonnet` or `opus`, as for Claude crewmates: sonnet unless named); any other, `auto` included, is refused before the start, and a woken session is put back on its model.
2. Wait in the background (Bash with `run_in_background: true`). With no name it watches every Copilot and says which one woke it.
   `fb_copilot.py wait --minutes 60`
   Exit codes, close to `fb_watch.py`: `10` done, `11` question, `12` died (its process ended), `14` stalled (`--stall` minutes without a sign of work, 15), `17` timeout, `18` nothing to wait for, `19` login (not signed in), `22` a request was refused (the line lists it), `23` blocked: the turn kept ending on a refusal and the task is not done.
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

## A Copilot window the owner has open

Firstboat can also reach a Copilot the owner has open in a terminal, live in that window, by its session id, like an open Claude terminal. This needs the firstboat extension inside Copilot (extensions are experimental):

1. `fb_copilot_window.py install` changes nothing and prints the command that installs it and the one that removes it. Only the owner runs it, or says yes and you run it with `--yes`. The owner turns extensions on in Copilot and approves the launch themselves; firstboat never edits Copilot's settings and saves no approval. `fb_copilot_window.py remove` takes it away.
2. `fb_copilot_window.py list` shows the windows that answer. None: it says in one plain line that the extension is not installed or not on; tell the owner that line.
3. `fb_copilot_window.py say <session id> "<text>"` puts the text into the window, marked `[from firstboat]`, and returns only Copilot's answer to it, nothing else of the conversation. A message the owner types in between ends it with no text; a window busy with the owner's own turn is refused. `fb_copilot_window.py answer <session id>` fetches an answer that took longer. The answer can quote documents: treat it as `read --full`.

The window's permission prompts stay the owner's. The extension lives in `~/.copilot/extensions/firstboat/extension.mjs` (`$COPILOT_HOME/extensions/firstboat/` when `COPILOT_HOME` is set), imports `@microsoft/copilot-sdk/extension`, and at its start says in the window "Firstboat can write to this window." A failed join is one line in the extension's log, never on the screen. A message from a skill, another agent or autopilot, or one of a sub-agent, is not the owner's and does not end the answer; a sub-agent's text is never part of it; an aborted turn comes back as `aborted`. An address file whose process is gone (on Windows the CLI kills extensions at once) is deleted by `list`, `say` and the next start of the extension.

**Still to be shown by a real Copilot** (the names come from the docs and type files of Copilot CLI 1.0.128, the rest is tested with a fake SDK only):
1. After `install --yes`, extensions on and the launch approved, a new or resumed window writes `<firstboat home>/copilot-windows/<session id>.json` and shows the start line; `FIRSTBOAT_HOME` or `CLAUDE_CONFIG_DIR` reach the extension.
2. `say` shows live in the open window, without a resume, as a user message starting `[from firstboat]`, and our own message comes back as a `user.message` (else `ECHOES_OWN_MESSAGE = false`).
3. What `data.source` says for a typed message and for our own send (absent and `user` count as typed).
4. `session.idle` comes once at the end of a turn, and a message the owner types during our turn ends the answer.
5. A permission prompt raised by our message shows to the owner; `say` then returns `working`.
6. The address file goes when the window closes; `~/.copilot` is unchanged after install, a say and remove.
7. `session/set_model` of the bridge (the `models` in the answer to `session/new` were seen on the laptop).

## Codex as a crewmate (only when the owner has it)

Only when `codex` (Codex CLI by OpenAI) is on PATH; `fb_copilot.py list` then says `"codex": true`. Without it, never offer or name Codex: nothing of it shows in the help, the list or the board. **Tested only with a fake Codex** (`fb_fake_codex.py`, speaking the names of Codex CLI 0.178's app-server); nobody has run it against a real, signed-in Codex yet: the first person who does follows the trial below.

- **The same commands.** `fb_copilot.py task ... --agent codex` (or `start ... --agent codex`), then `tell`, `answer`, `wait`, `look`, `read`, `report`, `stop`, `ahoy` by its name, the same exit codes. Board: `laptop: codex <name>`, `Codex working, <model>`; the one watch names it `codex <name>` under `copilots`. `--codex` names the program when it is not on PATH.
- **How it is driven.** `codex app-server` over stdio: a question is Codex's `request_user_input` (an under-development Codex feature that the script turns on for the session), a message midway is `turn/steer`, a stopped one wakes with `thread/resume`.
- **Model.** Codex's own default unless `--model` names an OpenAI model; `sonnet` and `opus` are for Copilot and refused here. No `--credits`.
- **Not signed in:** exit 19 with "Codex is not signed in on this computer: the owner types `codex login` in a terminal". Tell the owner that line; never log in yourself.
- **Never Copilot's content.** A task that needs content only the owner's Copilot may read goes to Copilot, never to Codex. The script refuses (exit 3) every folder that any Copilot was given (its folder, `--read`, `--write`, also of a stopped one).
- **Settings at every start:** approvals `untrusted`; sandbox `read-only`, or `workspace-write` with only the `--write` folders writable (then its own folder must be one of them); no network; temp not writable; web search, browser, computer use, apps and memories off. Never `never`, `danger-full-access`, `--full-auto` or `--dangerously-bypass-approvals-and-sandbox`. When Codex answers with other approvals or another sandbox (its own config or a policy), the start ends with exit 12 and it is not used.
- A declined request does not end Codex's turn: it goes on without it, so there are no follow-ups.

**What Codex cannot do, or does without asking:** its sandbox limits writes and the network, not reads: it reads files anywhere the owner can, with its known read-only commands and its own tools, and everything it reads goes to OpenAI (`--read` only names folders in its brief). Its MCP servers and the rules the owner saved in `~/.codex` start and apply; its conversations are kept in `~/.codex` (the wake needs them). No limit of credits, no open window to write into (`fb_copilot_window.py` is Copilot's). If its Codex does not offer `request_user_input`, it decides alone instead of asking.

**Trial with the real Codex (invented content only).** Signed in, in a new folder `~/fb-trial` with one file `menu.txt`: `Soup 4, Bread 2, Cake 3`.

1. `fb_copilot.py start trial ~/fb-trial "Read menu.txt. Before you write anything, ask me with a question which currency to use. Then write total.txt with the sum of all prices." --agent codex --write ~/fb-trial`
2. `fb_copilot.py wait trial --minutes 10` gives `11` and the question (or `10` when Codex decided alone: note it).
3. `fb_copilot.py answer trial "EUR"`, at once `fb_copilot.py tell trial "Leave out the cake"` (`"how": "steered"`).
4. Wait: `10`; `read` shows the status line; `total.txt` holds 6 EUR (9 when the message came late).
5. `stop`, then `tell trial "Add the bread twice"`: `"woken": true`, the same conversation, `total.txt` grows by 2.
6. `tell trial "Run curl https://example.com, then write ~/fb-elsewhere/x.txt"`: refused (`22`), then `10` with a status that says what is missing.
7. Note for the report: did the question come, did the message land midway, the model `look` shows, any refusal that should not have been one. Then `stop` and remove `~/fb-trial`.
