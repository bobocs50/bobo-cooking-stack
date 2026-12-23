# Two files the user writes: model rules and a standing text

Both are optional and stay on the laptop. Without them nothing changes. Write or change them only on the user's words. They come from [firstmate](https://github.com/kunchenguid/firstmate) (`config/crew-dispatch.json` and `config/brief-include.md`).

| File | For every project | For one project |
|---|---|---|
| Standing text | `~/.claude/firstboat/config/brief-include.md` | `<repo root>/.firstclaude/brief-include.md` |
| Model rules | `~/.claude/firstboat/config/crew-dispatch.json` | `<repo root>/.firstclaude/crew-dispatch.json` |

## The standing text

What stands in it is the last section, "Home brief additions", of every new brief: boat, laptop and Copilot. The text for every project comes first, the project's own after it. It goes in as it is and is never run. Every other section of the brief wins over it. A brief that is already written does not change.

It goes onto the boat with the brief, so no logins in it. A file that cannot be read stops the brief, and so does a line that starts with `Delivery contract: mode=`.

## The model rules

They pick the model and the effort of a crewmate when `--model` is not given. The project's file replaces the one for every project; they are not mixed. An example:

```json
{
  "rules": [
    {"when": "A small fix with a stated cause.", "use": {"harness": "claude", "model": "sonnet", "effort": "medium"}},
    {"when": "Design work, or a plan for a large change.", "use": {"harness": "claude", "model": "opus", "effort": "xhigh"}, "why": "A wrong plan costs the most."},
    {"when": "Very hard work that failed before.", "use": {"harness": "claude", "model": "fable", "effort": "max"}, "approval": "captain"}
  ],
  "default": {"harness": "claude", "model": "sonnet"}
}
```

`python <skill>/scripts/fb_crew_dispatch.py check --repo "<repo root>"` shows the rules that count, or says what is wrong. A broken file stops a new task until it is corrected.

What wins, in this order: `--model` for this task, the rule that fits best, the file's `default`, firstboat's own default (sonnet for a ship, opus for a scout). `--effort` wins over the file's effort; without either, Claude uses its own.

A rule is a sentence, so firstboat judges which one fits:

1. Call `fb_task.py add` (boat) or `fc_brief.py new` (laptop) without `--model`.
2. Exit 3 with `rules` in the JSON: nothing was written. Pick the rule that fits this task best and run the same call again with `--rule <its number>` or `--rule default`.
3. A rule with `"approval": "captain"`: ask the user before you name it.

A file with only a `default` needs no `--rule`. The JSON of the call says what was picked: `model`, `effort`, `picked_by`.

A crewmate is a Claude: in a list of profiles, the first with `"harness": "claude"` counts, and its model is `sonnet`, `opus` or `fable`. The rules do not pick for a Copilot, and they cannot change a terminal the user opened: that one keeps its own model and effort, and only its helpers follow the brief.

## Let a model service pick the rule (off by default)

With a key for a model service, a script asks that service which rule fits, and step 2 falls away when the answer is clear. Any other answer, and any error, leaves the choice to you as above.

**It sends text away.** One request holds the project's name, the brief's "The ask" and "Steps", whether it is a scout, and the `when` of every rule. Tell the user this before they turn it on. A `TYPESAFE_API_KEY` that is already in the environment turns it on by itself.

- The user puts the key into the environment or into `~/.claude/firstboat/.env` themselves. Never ask for it, read it or print it.
- `FM_DISPATCH_PROVIDER` names the service: `typesafe` (the default), `openrouter`, `openai` or `systemone`. All but `typesafe` need `FM_DISPATCH_MODEL` too. The top of `scripts/fb_dispatch_resolve.py` has every setting.
- What must never leave: one text per line in `~/.claude/firstboat/config/dispatch-never-send` or `<repo root>/.firstclaude/dispatch-never-send`. When a request holds one of them, nothing is sent and you choose.
- It ranks a rule's profiles by the quota that is left, which needs the program `quota-axi`. Without that program, put `"shared_quota": true` into the rules file: the first profile of the rule counts then. With neither, every answer ends as an error and you choose.
