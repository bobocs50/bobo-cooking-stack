# Preferences and learned facts

Two files keep what the user and the crew taught the first mate, so a wish said once holds in every later session. Both live in `.firstclaude/` and are read at every start ([laptop.md](laptop.md) step 8).

## `.firstclaude/preferences.md`: how the user wants to work

Written the moment the user says it, in their own words, with the date. One line each:

```markdown
# Preferences

- 2026-12-08: "always run the full test suite before you show me a merge"
- 2026-12-08: "no more than two crewmates at once"
```

What goes here: how they want to be worked with in this repo (how often to report, what to ask and what to decide, which checks they trust). What does not: a landing choice (`config.md`), a decision on one task (`decisions.md`), a rule of the repo (its `AGENTS.md` or `CLAUDE.md`: if the user states a repo rule, say it belongs there and ask before writing anything to a project file).

A later wish that contradicts an earlier one replaces it in place, with the new date. A line the user takes back is deleted.

## `.firstclaude/learned.md`: facts about this repo

Facts the crew found that cost time once and a later brief needs: a command that works, a trap, a slow or flaky check. One line each, with the date and where it came from:

```markdown
# Learned

- 2026-12-08 (version-flag): the tests run with `python test_cli.py` from the repo root; there is no test runner
- 2026-12-08 (env-reads): `output.py` reads TALLY_WIDTH at import, so a test must set it before importing
```

Written when a report or your own proof shows it, never from a guess. A fact that turns out wrong is corrected in place.

## Size

Each file stays under 40 lines. When one grows past it, merge lines that say the same thing and drop facts that no longer hold, and tell the user in one line what you dropped. Claude Code's own memory is for the user across all repos; these files are for this repo's crew.

## Where they are used

- Step 8, every start: read both, before anything is sent.
- Step 4, every brief: pass the lines that bind this task to `fc_brief.py new` as a `--step` or an `--out-of-scope`: a preference that changes how the crewmate works, a fact it needs. Not the whole file.
- [/stow](../stow/SKILL.md): a preference or a learned fact that so far lives only in the chat is written here.
