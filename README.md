<div align="center">

<img src="assets/readme/hero.svg" width="100%" alt="bobo-cooking-stack, the only way to use agents. Five plates drop into a stack, one per skill: /glendonize, /grilling, /whiteboard, /firstclaude, /firstboat. Steam rises above it. One plate after the other lifts while its claim shows on the left.">

# bobo-cooking-stack

**The only way to use agents.**

Five Claude Code skills for building real software with AI agents.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE) [![Claude Code plugin](https://img.shields.io/badge/Claude%20Code-plugin-orange.svg)](.claude-plugin/plugin.json)

</div>

<br>

<img src="assets/readme/skills.svg" width="100%" alt="What each skill does, in five scenes played one after the other. glendonize: a repo gets its notes (AGENTS.md, decision log), its checks (drills, boundary checks) and its harness (push pipeline, guards), a source file cites decision D-014 from the log, and a shield with a check comes last. grilling: the open nodes of a decision tree are settled one by one. whiteboard: three boxes and their arrows are drawn by hand. firstclaude: one terminal hands tasks to three terminals, they get a check and report back. firstboat: one laptop sends tasks to three boats, the work comes back and the boats are gone.">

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
<a href="skills/firstclaude/README.md"><img src="assets/firstclaude.svg" width="64" alt="firstclaude"></a><br>
<h3><a href="skills/firstclaude/README.md">firstclaude</a></h3>
<b>One session, a whole crew.</b> The terminals you have open take the tasks, a watcher wakes it when something happens, and it checks every report itself. <code>/ahoy</code> catches you up, and finished work lands as a merge or a pull request.<br><br>
<code>/firstclaude</code>
</td>
<td width="50%" align="center" valign="top">
<a href="skills/firstboat/README.md"><img src="assets/firstboat.svg" width="64" alt="firstboat"></a><br>
<h3><a href="skills/firstboat/README.md">firstboat</a></h3>
<b>The crew on rented machines.</b> You name the maximum, and one session on your laptop starts that many Boat VMs at most, gives each one a task, checks what comes back and deletes them. Needs a Boat account on the $100 plan and a Claude plan. Each running boat costs about 7 cents an hour. <code>/firstboat-view</code> shows them all live in one window.<br><br>
<code>/firstboat</code> <code>/firstboat-view</code>
</td>
</tr>
</table>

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
