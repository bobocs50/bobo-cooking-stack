# Watch

`fb_watch.py` looks at every running boat twice a minute without a model call, moves the automatic stop of boats that work to one hour from now ([boats.md](boats.md) "Money"), and exits when you are needed. One watcher for all boats, in the background; a second one is refused (exit 3). Start it after each dispatch and after each wake-up while a task is open. After a restart of your own session: `--takeover`, which also tells again what was not handled.

It prints one JSON line: `event`, `boats`, `evidence`, and under `other` what else holds at the same moment. Handle all of them. What it says happened may have changed since: look (`fb_crew.py look --boat <boat>`) before you act.

| Exit | Event | What you do |
|---|---|---|
| 10 | `report`: the crewmate says it is done | [landing.md](landing.md) step 1 |
| 11 | `question` | [SKILL.md](SKILL.md) step 4.2 |
| 12 | `gone`: the boat vanished, or Claude ended on it | Boat still there: `fb_crew.py restart --boat <boat>`, once. Boat vanished: its commits since the last fetch are lost; `fb_task.py state --task <name> --to waiting --note "boat lost"`, tell the user, send it again |
| 13 | `stopped`: the boat stopped by itself | Its files are safe. Task still open: `fb_boat.py resume --boat <boat>`, then `fb_crew.py restart --boat <boat>`. Waiting for the user: leave it |
| 14 | `stalled`: nothing changed for 15 minutes | Read `evidence`. A dialog on the screen: tell the user, who answers it through `fb_boat.py view --boat <boat>`. Claude idle with no report: one line: `fb_crew.py tell --boat <boat> --text "Are you blocked? If so write question.md."` The second time: tell the user |
| 15 | `unreachable`: no answer for five looks | `"network": true`: the laptop is offline, start the watcher again. Otherwise `fb_boat.py sync` |
| 16 | `limit`: a renewal was refused for money | Tell the user which boats stop and when, and ask for a new limit. Their files stay |
| 20 | `usedup`: the boat's own Claude printed that a model's limit is used up (`line` in `evidence`) | Restart it on the next model at once, Fable by Opus, Opus by Sonnet, and say so in the report: `fb_task.py` keeps the model with the task, so `fb_task.py model --task <name> --to <next>`, then restart as for exit 12. Tell the user in one line |
| 17 | `timeout` | Start it again. No message |
| 18 | `nothing` to watch | Go on with landing, or report |
| 3 | another watcher runs | Nothing if you know it runs. If you stopped it or lost it: `--takeover` |
| 4 | the state file cannot be read | [boats.md](boats.md) exit 4 |
| 5 | another watcher took over | Nothing |

- Only a boat where Claude is seen at work is renewed: a running turn, or helpers in the background that still change something. One that is idle, asked or is done stops by itself when its time is up, and keeps its files: within the hour, or within the hours of the order (`--hours 10`: up to 10). That is meant. With long hours, stop a boat that is done yourself.
- The watcher also does the housekeeping ([boats.md](boats.md) "Housekeeping"): a boat whose task is over and that holds nothing unfetched is deleted at its next look, with one line in `events.log` and no event. A boat that has to stay is looked at again every 10 minutes.
- Waiting is silent: a timeout or a restart of the watcher is no message to the user.
- The watcher runs inside your session. If the laptop sleeps or closes, the crew works on until the automatic stop, and nothing is lost.
