# Boats

`fb_boat.py` is the only script that runs the `boat` program. Its state is one file on the laptop, `~/.claude/firstboat/state.json`; never edit it by hand.

| Exit | Meaning | What you do |
|---|---|---|
| 0 | done | go on |
| 2 | bad input, or the `boat` program is missing | fix the call |
| 3 | refused by a rule | tell the user what it says; do not go around it |
| 4 | the state file is damaged | stop; `state.json.bak` is the state before the last change; ask before copying it back |
| 5 | the boat did not answer, or an answer was lost | `fb_boat.py sync`, then the same call again |
| 6 | another script holds the state | the same call again |
| 7 | Boat's start limit stayed full | wait some minutes, the same call again |
| 8 | the maximum is reached | after a sleep of the laptop `fb_boat.py sync` first: boats that stopped meanwhile still count until then. Otherwise the task waits; send it when a place is free |
| 9 | the spending limit is reached | after a sleep of the laptop `fb_boat.py sync` first, then the same call again. Still refused: tell the user what is spent and ask for a new limit |

## Onboarding

The first-time setup of a computer, in one place. When the user asks for boats and `fb_boat.py ready` says `"ready": false`, lead with this, one step at a time. `step` names the step that is next and `say` says it in words for the user. After each step run `ready` again, until `step` is empty and `ready` is true. Until then ask nothing else and do not move the work to the laptop.

| `step` | The user, with their own hands | Firstboat |
|---|---|---|
| `install` | runs the install command below in a terminal of their own, signs in in the browser and takes a plan | gives them the command and waits |
| `sign-in` | runs `boat onboard` in a terminal of their own | gives them the command and waits |
| `adopt` | nothing | runs `fb_boat.py template-adopt`: the template of another computer is on the account already and is taken over |
| `template` | logs Claude in on the desktop that opens, with `claude` and `/login`, and installs what the projects need | runs `fb_boat.py template-make`, and when they are done `fb_boat.py template-save` |

1. **Install.** macOS and Linux: `curl -fsSL https://boat.dev/install | sh`. Windows, in PowerShell: `irm https://boat.dev/install.ps1 | iex`. Never run it yourself. Run by an agent it installs the program, but its sign-in cannot run without a terminal of the user's own.
2. **Sign-in.** The installer signs in at its end. If that did not happen, the user runs `boat onboard`. On a second computer they sign in the same way as on the first (GitHub, Google or email). Another way can open a second account that is empty, and the old template is then not found.
3. **Plan.** Boat needs a plan of $20 a month or more. Its free trial is not enough for firstboat. The user chooses and pays it in the browser. What each plan gives: "The plans" below.
4. **Template.** An old one is always used again, and a second one is never made. `template-adopt` writes the boat `firstboat-template` into this computer's list, switches it on, looks that a Claude login is there and no GitHub login is, and stops it (about a cent). When the Claude login is missing it says so: then `template-make` switches the same boat on for the login, and `template-save` checks it. `template-make` takes an old one over too. A boat of that name without firstboat's label is refused, because firstboat did not make it: the user gives it another name.
5. **The first boat is the proof.** Start one task on one boat. Only when Claude works there is the login in the copy, and still good. An expired login shows here (`login`, [watch.md](watch.md)): renew it as "The template" says.

When Boat does not answer, `ready` has no `step` and `why` says it. That is no missing setup: try again.

## The maximum and the numbers

- The maximum counts every boat that may cost money now: starting, running, stopping, and one whose answer was lost. A stopped boat costs nothing and does not count, so waking one needs a free place.
- The maximum is 3 at once unless the user names a number, and at most 30 in one order: a ceiling of firstboat's own (`MAX_BOATS`). Boat's plans allow more: 100 sandboxes running at once on the $20 plan, 330 on the $100 plan; a stopped one does not count (https://docs.boat.dev/limits, read on 22 December 2026).
- `fb_boat.py set max <N>` changes it during an order. Lowering it stops no boat; it only holds back new ones.
- A boat gets the lowest free number. A boat of the user that is already called `boat-1` keeps its name; the skill takes `boat-2`.
- On every start and restart, before Claude runs, a crew boat gets `python` as a link to `python3` in `~/.local/bin`, so a project's hooks that call `python` find it; the result's field `python` says it, or `not provided` and why. A project's hooks and settings are never changed.
- A crew boat's desktop (its livestream) shows Claude in a maximised terminal that only looks, from every start and restart on; the result's field `desktop` says when there is none.

## Money

- A `default` boat costs $0.036 an hour, a `large` one $0.072 (`fb_boat.py set size large`, only on the $100 plan). The sum follows the size of each boat. The limit (default $5 in any 24 hours) counts the worst case: what was spent, plus every running boat up to its automatic stop. A start, a resume or a renewal that could pass the limit is refused.
- `fb_boat.py spend` shows it; `fb_boat.py cost` (the user's `/firstboat cost`) shows it in plain words, this order per task and Boat's own count. `fb_boat.py set limit <dollars>` changes it for this order, only on the user's word.
- It is the skill's own sum from list prices. It does not know other boats of the user, saved snapshots, or Claude's own usage. The bill is in `boat billing status`.
- The automatic stop is the guard if the laptop disappears: one hour after the start. While a boat works and the laptop is awake, the watcher moves it to one hour from now again. An idle boat, one that asked and one that is done are not renewed.
- Another time for one order: `fb_boat.py order --max <N> --hours <n>` (0.25 to 24), for example 10 for a night with the laptop closed. The next order without `--hours` is back at 1, and one without `--limit` back at $5. The limit counts all these hours before a start, so a long night needs room: 3 boats for 10 hours are $2.16. Given while boats run, it reaches a boat at its next renewal, so leave the laptop awake until `fb_boat.py list` shows the new time. A shorter time than before reaches a boat only when less than that time is left on it, and an idle one never: `fb_boat.py extend --boat <boat>` sets it at once.
- The limit wins over the hours: a start or a renewal that does not fit is refused.
- **While the user is away** (`/afk`) the away record holds two more caps, beside the maximum and the limit: `--spend <n>`, how many crew boats run at once (not named: as many as ran at the start, at least 4), and `--limit <dollars>`, the boat time of this away period, worst case as above (not named: none). A start or a wake over them is refused with exit 8 or 9; that task waits. A boat that runs is still renewed, so its later hours can pass the dollars; the limit of 24 hours still stops those. The night boat and the template do not count as crew boats. `fb_boat.py cost`, the board and `order` name the caps; `fb_afk_contract.py archive` ends them at the return.
- **The record per task.** When a task is over and its boat is off, what it cost is written once as a line of `data/pipeline-spend.jsonl` in firstboat's folder (`fb_pipeline_spend.py`). `fb_boat.py cost` lists the newest ten and the board names it at each finished task. "Not known" stays that, never 0. An empty file `config/pipeline-spend` in the same folder also reads the tokens of a no-mistakes pipeline, for a project that uses that tool on the laptop; firstboat itself does not use it.

## The plans

| | $20 plan | $100 plan |
|---|---|---|
| Sizes | `small`, `default` | also `large` |
| Saved snapshots | cannot be made | yes |
| Boats are copied from | the stopped template boat (`boat fork`) | the saved snapshot `firstboat`, as before |
| Size of a boat | `default`, $0.036 an hour | `default`, or `large` at $0.072 on your word |

Tried for real on 2026-12-16, on an account with the $100 plan, with `set from boat` and size `default`: the fork was ready in 14 seconds, Claude's login was in the copy, and the crewmate wrote its report (4 processors, 8 GB). A refusal by Boat on the $20 plan was not seen; the refusal paths are tested against the fake boat only.

Boat's docs, quoted: "`large` needs the $100 plan or higher." (pricing, limits). "Below $100 you cannot save a new one." (pricing). "Automatic snapshots are on every plan." "Resume and fork always use the newest snapshot." "boat keeps the newest one for at least 14 days after the stop." (snapshots). "A stopped sandbox does not count as a concurrent sandbox." "Kept for at least 14 days after the stop, then eligible for automated retention cleanup." (limits). "A fork copies the newest snapshot of the source into a new sandbox." "`--type` sets the machine size. A fork gets the size of its source sandbox, unless you pass `--type`." "A fork of a no-env source is always no-env." (cli-reference). Accounts from before the December 2026 plan change keep saved snapshots on any plan.

`fb_boat.py set from auto|snapshot|boat` chooses where boats are copied from. `auto` (the default) takes the snapshot, and the template boat where the template was saved as that boat or the snapshot cannot be used. Every start says which: `copied_from` in its JSON line. A refused size `large` becomes `default`, and `said` tells it; the setting stays.

## The template

The first time on a computer starts with "Onboarding" above. The template is made once for each Boat account, by the user's hand where a login is needed:

1. `fb_boat.py template-make` starts an empty boat and opens its desktop, with a terminal open on it. When a `firstboat-template` is on the account already, also one that another computer made, it switches that one on instead.
2. In that terminal the user runs `claude`, logs in with `/login`, and installs what their projects need. They do not log in to GitHub there.
3. `fb_boat.py template-save` checks that a Claude login is present and no GitHub login is. Then, on the $100 plan, it saves the snapshot `firstboat` and deletes the template boat (one that was named as kept is stopped, and one that was taken over is always kept, because another computer may copy its boats from it). On the $20 plan, where Boat refuses the snapshot, it names the boat as kept and stops it: this boat, `firstboat-template`, is the template. `set from boat` does that on any plan.

The template boat is firstboat's own, never `boat-1` or another boat of the user. While boats are copied from it, the cleaner and `delete` leave it alone (`delete` needs `--discard` with the owner's words). A stopped boat costs nothing, but Boat keeps its data only for at least 14 days. So when it was not switched on for 10 days, the next start says so (`said`), switches it on and off again (about a cent) and goes on.

Whoever can start a boat from the snapshot or the template boat can use that Claude login. Never share either.

**The `boat` program and the price.** The program and its sign-in are Boat's: https://docs.boat.dev/quickstart . The 100-dollar plan is 100 dollars a month.

**Remove it.** The saved snapshot holds a Claude login. When you are done with firstboat, run it yourself: `boat snapshot rm firstboat`. The kept template boat: `boat delete <its name>` (`fb_boat.py list` shows it). Then sign out of that Claude login at claude.ai if you want it gone for good.

To renew it (an expired login, new tools): `fb_boat.py template-make` (it switches the kept template boat on and opens its desktop), log in with `/login` there, `fb_boat.py template-save`. With a snapshot the name then points to the new one.

Why no copy is started with `--no-env`: Boat's docs say that flag removes Claude's login from a copy. The template boat itself is made with it, and the docs say a snapshot of such a boat stays without the account's secrets, and "a fork of a no-env source is always no-env". The docs do not say whether a fork keeps Claude's login on its disk: the check below shows it on the first real start. Each new boat is checked for both: a GitHub login means it is deleted again before any file goes there; no Claude login means it is stopped.

## Stop, resume, delete

- `fb_boat.py stop --boat boat-2` saves the disk and ends the cost. Boat keeps the disk for at least 14 days. Running programs end.
- `fb_boat.py resume --boat boat-2`, then `fb_crew.py restart --boat boat-2`: Claude goes on with its last conversation.
- `fb_boat.py delete --boat boat-2` works only when the boat's work was fetched, nothing changed there since and its task is not under way. Refused: fetch first. A boat that stopped by itself has to be resumed before it can be checked.
- Work nobody wants: `--discard "<the user's words>"`, only after the user said so for this boat. It cannot be undone.
- "Changes that were not fetched" with everything committed: the crewmate left commits on another branch, in a stash or in another worktree (`elsewhere` in `fb_crew.py look`). Tell the crewmate to merge or remove them and to write a new report, then fetch again.
- `fb_boat.py sync` compares the list with what Boat says. A boat that is gone is named there, with the task that lost its work. One that comes back into the list is taken up again.
- `not_in_the_ledger` in its output: boats with this skill's label that this laptop does not know, for example after `state.json.bak` was copied back. They cost money and are not counted. Tell the user; they stop or delete them themselves (`boat list`). A `firstboat-template` among them is an old template: `fb_boat.py template-adopt` takes it over.
- A stopped boat is resumed only through the skill. If the user resumed one by hand, run `fb_boat.py sync` while it runs, so that its new work counts.
- Never change the Boat account or organization (`boat org switch`) while boats are out: the list then shows other boats, and these look gone while they still cost money.

## Housekeeping

`fb_boat.py clean` compares the boats at Boat with the state file, deletes what is left over, and shows every other boat with its age, what it holds and what it costs (`lines` is plain text for the user). `--look` only shows. The same runs without being asked at the start of an order, after a landing and from the watcher; each deletion is one line in `events.log` (`cleaned`).

| Group | What it means | What you do |
|---|---|---|
| working | its task is under way | nothing |
| kept on purpose | a question waits, the work is not fetched or not landed, or the user named it as kept | answer, fetch or land |
| left over | its task is over, but something speaks against deleting it: `why` says what | tell the user the reason; delete it only as `why` says |
| template | the template boat that new boats are copied from: "needed for new boats" | nothing |
| not ours | the user's own boat, or one of another laptop | leave it alone |

For every boat that stays, `why` says in plain words why, and the one thing that ends it: "waits for your yes to merge", "holds work that was not saved: say keep or delete". `fb_task.py board` shows the same words beside each stopped boat, and the template apart. The boats of the account that firstboat did not start are named once, in one line of `lines`: "not mine, I do not touch it". They are never deleted.

- It deletes a boat only if this skill started it, its task is landed, dropped or (a scout) fetched, and it holds nothing that was not fetched. A running boat is looked at first; a stopped one needs the proof from `fb_boat.py stop`.
- A ship task that is reported or checked counts as landed when the commit fetched from its boat is in its base branch on the laptop already (merged by hand, a bundle): its history says "its commits are in <base> already", and its boat goes as after a landing. Not when the fetch brought no commit of its own, and not while the boat holds something that was not fetched. A task whose boat was deleted before (on the owner's word) lands the same way when its fetched commit is in its base: there is no boat left to look at.
- A boat that stopped without that proof (it stopped by itself, or its work was never fetched) and whose task is over, or in its base already: `clean` wakes it once (with the maximum and the spending limit, one boat after another, never while the night boat is on duty), fetches its branch to the laptop (it stays there as `fb/<task>`), looks again and deletes it when nothing is left. That costs about a cent. If that fails, the boat stays stopped and `why` says what happened; it is not tried again. Files that are not committed are never thrown away: such a boat stays, and you tell the user ("holds work that was not saved: say keep or delete"). `stop` a boat that waits for the user, then none of this arises.
- A fetched scout's boat goes at once. A further question to it is a new task.
- **A boat that has to stay**: `fb_boat.py keep --boat <name or id>`. It works for any boat of the account. It is never offered or deleted, not by `delete` either, and `template-save` stops it and does not delete it. `--off` ends that, on the user's word. The template boat that boats are copied from stays anyway, kept or not.
- Files that git ignores are not looked at: they are deleted with the boat, as the brief says.

## Claude's permission mode on a boat

`auto` by default, so nobody has to click. `fb_boat.py set mode bypassPermissions` is freer and only on the user's word: the boat holds a copy of the project and a Claude login, and nothing else of theirs. At a start only Claude's own question about the new folder is answered by the script. Any other dialog there is shown to you, never answered by it. The confirmation of a dynamic workflow does not come at all: each start and restart gives Claude the setting `skipWorkflowUsageWarning`, the one that "Yes, run it" would save.

## How a crewmate writes

Short on its screen by default: [crew_style.md](crew_style.md) goes to the boat with every start of Claude and becomes part of its system prompt. It is one plain sentence on purpose: in a small test of ours, longer rules, caveman's included, saved nothing. Code, commits, question.md and report.md stay in normal sentences. `fb_crew.py style --set normal` switches it off, `fb_crew.py style --set short` on again. Claude keeps the system prompt of a conversation, so a change counts for the next dispatch, not for a conversation that is restarted.
