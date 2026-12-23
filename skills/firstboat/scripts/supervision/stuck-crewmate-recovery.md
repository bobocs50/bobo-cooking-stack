<!-- Ported from firstmate (https://github.com/kunchenguid/firstmate), Copyright (c) 2026 Kun Chen, MIT License.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

firstmate: .agents/skills/stuck-crewmate-recovery/SKILL.md. The words are its own; the commands are firstboat's. -->
# stuck-crewmate-recovery

Use this playbook when a crewmate is gone, stopped, stalled, looping, repeatedly confused, asking a question its brief already answers, or unresponsive, or when a message to it failed to land.
A stall or a dead session of a crewmate whose work is already reported and fetched is not a recovery case: the work is finished and waits for MAIN.
A boat that is stopped after its report was fetched, or while its question is with the captain, is stopped on purpose; leave it.

Treat the watcher's event as a sign that something happened, not as proof of what is true now.
Read the current state before you act: `fb_crew.py look --boat <boat>` and `fb_crew.py read --boat <boat>` for a boat, `fc_launch.py status --slug <slug> --repo <root>` and its History in `<root>/.firstclaude/crew.md` for a laptop crewmate, `fb_copilot.py read <name>` for a Copilot.
Before a restart, prove that no live agent still owns the task.
Never go around a refusal of a script; a refusal is reported with its exact words.

## A boat

Escalate in order:

1. Look at the evidence, the screen and the boat's state.
   A crewmate that has said what it is waiting for (its own long command, a download) is waiting, not stuck; when that condition has already cleared, tell it to read the result and go on.
2. A question its brief already answers, asked on the screen and not in `question.md`: point it to the brief in one line with `fb_crew.py tell --boat <boat> --text "<line>"`.
   A question in `question.md` is a decision and MAIN's.
3. Idle with no report, confused, or looping: one corrective line with `tell`, once.
   "Are you blocked? If so write question.md." is the usual line.
4. The boat stopped by itself while its task was open: `fb_boat.py resume --boat <boat>`, then `fb_crew.py restart --boat <boat>`.
   Claude ended while the boat runs: `fb_crew.py restart --boat <boat>`, once.
   The conversation, the files and the commits on the boat are kept.
5. Genuinely wedged after the corrective line (looping, unresponsive, repeating the same obstacle, truly dead): one `restart` with `--note "<progress so far>"`.
   A low context reading is not wedging; Claude compacts by itself and goes on.
6. A second restart for the same trouble, a boat that is gone for good, or one that does not answer: verdict captain, with the plain failure, what work is kept, and the consequence.

A dialog on the screen that only the captain can answer, a refused login, and a money limit are verdict captain at once.
For a refused login first check whether it still holds: `fb_crew.py look --boat <boat>`; when the crewmate works again, that is a routine outcome.
A model's limit that is used up: `fb_task.py model --task <task> --to <next>` (fable to opus, opus to sonnet), then `fb_crew.py restart --boat <boat>`; routine, and say which model it runs on now.

## A laptop crewmate

1. `gone`, or `never-started` with a status other than `alive`: `fc_launch.py relaunch --slug <slug> --repo <root>` once, when its history shows no earlier relaunch for the same trouble.
   A crewmate the captain opened has no pid record, and the script refuses it: verdict captain.
2. `never-started` with status `alive`: a prompt most likely waits on its screen; verdict captain, naming the tab `fc-<slug>`.
3. `stalled` or `long-running`: read the evidence, the history and the report file.
   You can not send a laptop crewmate a message; only MAIN can.
   When the evidence shows that it works or waits for something it declared, that is routine.
   When it needs a word or is slower than its brief expected, verdict captain, naming the bottleneck and the line MAIN should send.
4. A relaunch that is refused or fails, and a task that is gone a second time: verdict captain.

## A crewmate that says a shared service is dead

A timed-out or killed command leaves a crewmate waiting on an answer it never got, and the "it is gone" it draws from that is a guess, not evidence.
Look at its screen and its last lines before you believe the claim, and tell it that a timeout is not proof.
Never restart, stop, or update anything other crewmates use on one crewmate's claim.
