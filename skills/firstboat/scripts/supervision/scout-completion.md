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

firstmate: .agents/skills/scout-completion/SKILL.md. The words are its own; the commands are firstboat's. -->
# Scout outcome and promotion

A completed scout must leave a self-contained report.
The watcher has fetched it: read it (`report` in the event's evidence is its path on the laptop) and carry its findings in your summary, not only that it is done.
A report may recommend implementation but does not authorize it.
Before treating the investigation as complete, apply the captain-hold-lifecycle policy: every open question of the captain in the report is named in your outcome.
A scout that ended without a report, or with one that does not answer its ask, is not complete: point it to the brief once with `fb_crew.py tell`, or report verdict captain when its boat is stopped.
Whether a finding becomes work, and whether a scout is promoted to implementation, is MAIN's and the captain's to decide.
Cleaning up after a scout (its boat, its worktree) is done by firstboat's own housekeeping and by MAIN, never by you.
