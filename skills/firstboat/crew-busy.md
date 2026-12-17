# Crew busy: no crewmate stands idle while work is open

The user gave the order once. Keeping the crew working on it is the first mate's job, not the user's: the user never has to say "use the crew" or "send it". Asking "shall I send this to <crewmate>?" for work the user already asked for is a defect.

## The backlog

`crew.md` has a Backlog table below Tasks ([laptop.md](laptop.md) step 1.7), written only by `scripts/fc_task.py`:

```markdown
# Backlog

| Item | Kind | From | Waits on |
|---|---|---|---|
| <what it achieves> | ship or scout | <the order, a remark, a report, a finding> | <nothing, a task slug, or Dn from decisions.md> |
```

Everything that is open and not sent goes there:
- what the order implies when it is split (step 2), beyond the tasks sent now;
- whenever new work appears: a user remark, a review finding, a follow-up a report names, the check of another crewmate's work, the next unproven "done when".

An item goes in with `python <skill>/scripts/fc_task.py backlog-add --repo "<repo root>" --item <what> --kind ship|scout --from <source> [--waits-on <slug or Dn>]` (Waits on defaults to `nothing`). Once what it waits on is done: `backlog-wait --item <item or its number> --waits-on nothing`. When it is dispatched, `backlog-take --item <item or number> --slug <slug> --crewmate <name> [--worktree <abs> --branch fc/<slug>]` makes it a Tasks row in `sent` with its History line and takes it out of the Backlog in the same write; an item that still waits is refused. Waits on is `nothing` only when the item can start now.

An item that waits on a boat task says `--waits-on boat:<name>`. It is ready when `fb_task.py board` shows that task `landed` (a ship) or `checked` (a scout): then `backlog-wait --waits-on nothing`. If the boat task is dropped, ask the user. You judge this at each check below; no script does it for you.

## When you check

At each of these moments: a report arrives, a task lands, the user sends any message, the watcher wakes you.

1. Call `ListAgents`.
2. For every crewmate that is idle and has no open task (`sent`, `working`; a ship at `reported` that waits for the merge holds nobody), and then, when none is idle, for every launch `Launch up to <N>` still allows: take the top Backlog item whose Waits on is `nothing` and that holds no open decision. Write its brief with `fc_brief.py new` and send it ([laptop.md](laptop.md) steps 3 to 5): no question to the user, no plan announced first. An idle user-opened crewmate gets it first, the emptier of two first (step 5.2); a terminal is launched only when none is idle and `Launch up to <N>` allows one. Nobody is asked for a /clear.
3. Afterwards, one line per dispatch: what was sent, to whom.

## When the backlog is empty

If the order is not proven done, write the next Backlog items yourself and dispatch them like any other; you never do an item instead of dispatching it ([laptop.md](laptop.md), the rule at the top). In this order:
1. an independent check of finished work by a crewmate that did not write it;
2. the live proof of a "done when" that was only shown by unit tests;
3. the open points your own last report to the user listed as not done yet.

Only when nothing is left, say once "crew idle, nothing open" and name what would be next if the user wants more.

## What is never dispatched on your own word

- an item with an open decision (it goes to `decisions.md` and the user, step 6.6);
- anything that costs money or cannot be undone;
- work the user's or the repo's rules route elsewhere. Then say in one line why that crewmate stays free.

Every crewmate busy is never a reason to do an item yourself: it waits in the Backlog, or a terminal is launched within `Launch up to <N>`.
