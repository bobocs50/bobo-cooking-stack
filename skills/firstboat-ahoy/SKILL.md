---
name: firstboat-ahoy
description: firstboat's morning command. Use when the user types /firstboat-ahoy, or says "ahoy" to a first mate whose crew was given to the night captain. Takes the night back, shows the morning page in plain words and walks the open decisions and the landing one at a time. Not firstclaude's /ahoy.
---

# /firstboat-ahoy

The user is back. `/ahoy` is firstclaude's own command; this one is firstboat's.

1. Run `python "<skill>/../firstboat/scripts/fb_night.py" take` (`<skill>` is this skill's folder). It works at any hour, also while the captain is still working, and ends the laptop lock. It prints one JSON line.
2. No night was given: do what firstboat's ordinary "ahoy" does ([firstboat](../firstboat/SKILL.md) Step 6): the board in plain words, then the open decisions.
3. Otherwise show the field `morning` (the same text is in the file named by `page`) in plain words:
   - per task: merged, held, failed or asked, with its proof (the exit code) and its result in a sentence;
   - the open questions;
   - hours and dollars spent.
4. Then the open decisions, one per message, the weightiest first, as Step 6 does.
5. Landing: the first mate reads each diff, proves it again on the laptop (`fb_land.py check`) and lands it only after the user's yes ([landing.md](../firstboat/landing.md)). In night order: a task built on another lands after it. Never land without the yes.

A refusal or a failed `take`: say its `error` plainly. Never go around it. Details: [night.md](../firstboat/night.md).
