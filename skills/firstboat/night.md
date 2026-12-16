# The night

For `/night-boat` and `/firstboat-ahoy`, or when the user says the laptop will be off. The user's `/afk` and `/ahoy` are firstclaude's and are not meant here.

## The night boat

A plain script (`fb_night.py serve`), no Claude, on one small boat of its own. It keeps the crew boats working, merges what is proven and writes the morning page. It costs a few cents an hour.

## The limited key

The night boat holds a key made with `boat api-key create <NAME> --sandbox <ID> ... --actions sandbox.read,exec,file.read,file.write,sandbox.stop --ttl <hours>h --json` (look, run, read, write, stop): one `--sandbox` for each named boat, never none (a key without a boat reaches every boat). It ends with the night (whole hours, rounded up) and `take` revokes it (`boat api-key revoke <ID>`). The secret is shown once and goes to the night boat as `BOAT_API_KEY`. It cannot create, wake, extend or delete a boat. A lost key can stop boats, nothing more.

## What it merges

| Merged | Held for the morning |
|---|---|
| only into `night/<date>`, never your branch | a task that changes files that run by themselves or steer Claude (hooks, settings, skills, CI) |
| only a commit whose proof passed on the crew boat, in a clean copy of exactly that commit | a commit without such a proof |

## The laptop lock

While the night boat is on duty, every acting firstboat command refuses (exit 3, with the lock text). Read-only ones (`board`, `list`, `status`) work. The watcher ends. Only `fb_night.py take` ends the lock.

## Every 30 seconds

| It sees | It does |
|---|---|
| a report | fetches it and checks the proof |
| a commit | puts it on top of the night branch |
| a waiting task and a finished boat | gives the task to that boat (it begins from the earlier commit) |
| a question | writes it on the morning page; the task waits |
| 15 minutes of silence | stops that boat; the task is marked failed |
| nothing left | stops the boats, revokes nothing it needs, writes the page |

## When something breaks

| It happens | Result |
|---|---|
| `give` fails (exit 3 or 5) | the key is revoked, the laptop unlocked, the crew goes on as in an ordinary order |
| the crew boat is at its end time | it stops by itself |
| the night boat's boat stops | the crew boat still stops at its end time; `take` wakes the night boat's disk and brings everything back |
| the laptop is off | nothing is lost; the night boat does not need it |

## Taking back

`/firstboat-ahoy` = `fb_night.py take`. It works at any hour, stops the night boat, brings back reports and commits, writes the morning page (field `morning`, file in `page`), revokes the key and unlocks the laptop. `fb_night.py status` only looks.

## Real tries

Try 1: the limited key, a throwaway boat, about 1 cent.

```
boat new --name keytest --type small --ttl 900
python skills/firstboat/scripts/fb_night.py keytest --boat keytest
```

It must show a table of 10 rows, every `pass` true, exit 0: look, run, write, read work; create, extend, wake (resume), delete are refused; stop works; the last row, `look after revoke`, is refused. If it says it cannot make the key, `boat api-key create --help` shows the real words; they are in one place (`Client.make_key` and `Client.revoke_key` in `fb_boat.py`). Refusals look like 403 `api_key_action_forbidden`, `api_key_sandbox_forbidden`, `api_key_expired`. Boat's docs name no action for extend: that row must be refused, and only this real try settles it. If delete is NOT refused the boat is gone: stop, the design does not hold.

Try 2: one hour, one crew boat, about $0.09.

1. Add task A (a small file and its test) and task B (waits on A, uses that file) with `fb_task.py add` (B with `--waits-on a`).
2. `/night-boat 1` (= `fb_night.py give --hours 1`). Wait for the line "You can close the laptop".
3. Check that `fb_watch.py --once` is refused (the watcher ended) and `fb_boat.py stop --boat boat-1` is refused with the lock text.
4. Switch off the network for an hour. Then `/firstboat-ahoy` (= `fb_night.py take`).

It passes when:

- both commits are on `night/<date>` (`git log night/<date>`), each with proof exit 0 on the morning page;
- B ran on boat-1 and began from A's commit (`git merge-base --is-ancestor fb/a fb/b`);
- your own branch did not move (`git rev-parse main` as before);
- all boats are stopped (`fb_boat.py list`) and the key is refused;
- A, then B, can be landed (`fb_land.py check`, `land`) on your branch.

Second run: stop the night boat's boat half way (Boat's console, or `boat stop <id>` with the laptop login). The crew boat must stop at its end time, and `take` must bring everything back.
