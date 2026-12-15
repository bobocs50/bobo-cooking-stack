# Landing

One task after another. The project's own rules (`AGENTS.md`, `CLAUDE.md`) come first. The laptop's copy of the project is changed only at step 4, and nothing is ever pushed by you or a boat.

1. **Fetch.** `fb_crew.py fetch --task <name>` brings the commits as a git bundle, checks it, and puts them on the branch `fb/<name>` in the project. Refused because files are not committed: tell the crewmate (`fb_crew.py tell`). Nothing is checked out or run.
2. **Read.** The report (`report` in the output) is a claim. Read the diff: `git -C "<project>" diff <base>...fb/<name>`. Does it do what was asked, and only that? The proof runs the crewmate's code on the laptop, so read it before you run it.
3. **Check.** `fb_land.py check --task <name> --proof "<command>"` merges the branch onto the newest base in a temporary copy and runs the proof there. Several commands: `--proof` again. Folders git ignores and the proof needs: `--link node_modules`.
   - Failed: `fb_task.py append --task <name> --heading "Fix sent back" --text "<the failing lines>"`, `fb_crew.py send --task <name>`, `fb_crew.py tell --boat <boat> --text "The brief changed at its end. Read it and continue."`, `fb_task.py state --task <name> --to working`.
   - `conflicts`: `fb_crew.py base --task <name>` sends the newest base to the boat, and the crewmate merges it.
   - `look_at` names files that run by themselves or reach outside the project: tell the user what changed in them.
   - A boat that was stopped in the meantime: `fb_boat.py resume`, then `fb_crew.py restart`.
4. **Land.** Tell the user what now works, how it was checked, what is open, and ask. Only on their yes for this task: `fb_land.py land --task <name> --proof "<command>" --words "<their yes>"`. It merges and proves again on the base as it is now, then moves the base to exactly the commit that passed. Their checkout must be on the base branch without changed files; if not, say what is in the way. Their yes to the whole order ("merge what passes") counts for each task of it.
5. **Push.** Give the user the line in `push`. They run it.
6. **Delete the boat.** `fb_boat.py delete --boat <boat>` right after the landing. Before it, nothing is deleted: a fix goes back to the same boat. If the user takes a while, stop the boat.
7. **Next.** The tasks under `next` are checked again, because the base moved. Then `fb_task.py next`.

A **scout**: fetch brings its report. Read it, tell the user the findings, `fb_task.py state --task <name> --to checked`, delete the boat. A change it recommends is a new task, on the user's word or when it is plainly inside the order.

A task the user **drops**: `fb_task.py state --task <name> --to dropped --note "<their words>"`, then delete the boat. If its work was never fetched, that needs `--discard` ([boats.md](boats.md)).

The branch `fb/<name>` stays in the project after landing. Delete it with `git branch -d`, never `-D`, when the user wants to tidy up.
