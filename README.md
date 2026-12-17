<div align="center">

<img src="assets/readme/hero.svg" width="100%" alt="bobo-cooking-stack, the only way to use agents. Five tugboats tow a fried egg across a blue sea, one tug per skill: glendonize, grilling, whiteboard, firstclaude, firstboat.">

**The only way to use agents.**

Five Claude Code skills for building real software with AI agents.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE) [![Claude Code plugin](https://img.shields.io/badge/Claude%20Code-plugin-orange.svg)](.claude-plugin/plugin.json)

</div>

<br>

<img src="assets/readme/skills.svg" width="100%" alt="Five skills in a list, glendonize, grilling, whiteboard, firstclaude and firstboat, beside one stage where their scenes take turns. glendonize: a repo gets its notes (AGENTS.md, decision log), its checks (drills, boundary checks) and its harness (push pipeline, guards), a source file cites decision D-014 from the log, and a shield comes last. grilling: the open nodes of a decision tree are settled one by one. whiteboard: boxes and their arrows are drawn by hand. firstclaude: one terminal hands tasks to three terminals, they get a check and report back. firstboat: one laptop sends tasks to three boats, the work comes back and the boats are gone.">

<table>
<tr>
<td colspan="2" align="center" valign="top">
<a href="skills/glendonize/README.md"><img src="assets/glendonize.svg" width="64" alt="glendonize"></a><br>
<h3><a href="skills/glendonize/README.md">glendonize</a></h3>
<b>The only harness you need.</b> Drills for every function, a push pipeline that verifies, screenshot proof, and every decision remembered. You check proof, not code.<br><br>
<code>/glendonize</code>
</td>
</tr>
<tr>
<td width="50%" align="center" valign="top">
<a href="skills/grilling/README.md"><img src="assets/grilling.svg" width="64" alt="grilling"></a><br>
<h3><a href="skills/grilling/README.md">grilling</a></h3>
<b>Nothing gets built by guess.</b> Outcome first, Claude researches and proposes, then grills you on every decision and ends with what good looks like.<br><br>
<code>/grilling</code>
</td>
<td width="50%" align="center" valign="top">
<a href="skills/whiteboard/README.md"><img src="assets/whiteboard.svg" width="64" alt="whiteboard"></a><br>
<h3><a href="skills/whiteboard/README.md">whiteboard</a></h3>
Opens a hand-drawn board in your browser. You draw the structure, Claude reads it back.<br><br>
<code>/whiteboard</code>
</td>
</tr>
<tr>
<td width="50%" align="center" valign="top">
<a href="skills/firstboat/README.md"><img src="assets/firstboat.svg" width="64" alt="firstboat"></a><br>
<h3><a href="skills/firstboat/README.md">firstboat</a></h3>
<b>One session, a whole crew, on your laptop and on rented machines.</b> The first mate puts each task where it fits: the terminals you have open, or Boat VMs (at most as many as you name), checks what comes back and lands it. Say where yourself with <code>on the laptop</code> or <code>on boats</code>. <code>/firstclaude</code> is the old name for the laptop side in 2.x and hands over to <code>/firstboat</code>. Works with Boat's $20 plan and a Claude plan. A running boat costs about 4 cents an hour, a large one ($100 plan) about 7. <code>/firstboat-view</code> shows them all live in one window.<br><br>
<code>/firstboat</code> <code>/firstboat-view</code>
</td>
</tr>
</table>

## Commands

- `/glendonize`: gives a repo its rules, checks and decision log
- `/grilling`: grills you on a plan, decision by decision
- `/whiteboard`: opens a hand-drawn board that Claude reads back
- `/firstboat <order>`: the first mate splits the order and picks laptop or boats for each task; add `on the laptop` or `on boats` to decide for all, or name the split in your words (`/firstclaude <order>` still works in 2.x: it means `on the laptop`)
- `/ahoy` and `/bearings`: where the crew stands, as a catch-up or a fresh board; one board over the laptop and boats
- `/afk` and `/quiet`: away mode, and fewer routine updates
- `/stow`: saves what is only in the chat before a reset
- `/firstboat max 5 boats: <order>`: at most 5 boats at once
- `/firstboat make the template`: the one-time template
- `/firstboat cost`: what the boats cost, this order and the last 24 hours
- `/firstboat help`: the commands, what runs now and the next step
- `/night-boat [hours]`: the crew works on while the laptop is off; `/ahoy` takes the night back
- `/firstboat-view`: all running boats live in one window; Enter in a boat's pane opens a line, and what you type goes to that boat's Claude
- Pull requests: only when you ask for them (`/firstboat ... as pull requests: <order>`); nothing is pushed unasked
- Each boat's desktop shows its Claude live in a terminal that only looks

## Install

<img src="assets/readme/install.svg" width="100%" alt="A terminal types /plugin marketplace add bobocs50/bobo-cooking-stack, then /plugin install bobo-cooking-stack@bobo-cooking-stack. Five chips with a check appear: glendonize, grilling, whiteboard, firstclaude, firstboat.">

As a Claude Code plugin:

```
/plugin marketplace add bobocs50/bobo-cooking-stack
/plugin install bobo-cooking-stack@bobo-cooking-stack
```

Or as editable files, for any agent:

```bash
npx skills@latest add bobocs50/bobo-cooking-stack                   # all five, with their commands
npx skills@latest add bobocs50/bobo-cooking-stack --skill grilling  # just one
```

Pick one way, not both. Each skill's own page has the details.

## Credits

[glendonC/1321](https://github.com/glendonC/1321), Kun Chen's [no-mistakes](https://github.com/kunchenguid/no-mistakes) and poteto's [pstack](https://github.com/cursor/plugins/tree/main/pstack) for glendonize, Matt Pocock's [skills](https://github.com/mattpocock/skills) for grilling, [nykooi1/vibe-wise](https://github.com/nykooi1/vibe-wise) for grilling's learning mode, [kunchenguid/firstmate](https://github.com/kunchenguid/firstmate) (MIT) for the idea behind firstclaude.

MIT licensed. Issues and pull requests welcome.
