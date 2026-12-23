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

firstmate: .agents/skills/captain-hold-lifecycle/SKILL.md. The words are its own; the commands are firstboat's. -->
# Captain-hold lifecycle

A decision is a record that waits on the captain: a row of `decisions.md` for a laptop task, an open decision in the boats' state for a boat task.
Only MAIN writes, holds, answers or closes one; `fb_task.py` and `fc_decisions.py` refuse you.
You perform the semantic inventory, because scripts must not infer the captain's calls from the prose of a report or from a screen.

## Policy

Every unresolved question that belongs to the captain and is discovered while reading a report, a question or a screen must reach MAIN before that work may be treated as complete.
So inventory the whole report, and name each such question in a captain outcome of its task: the question, its options, and the recommendation the report gives.
Prefer one outcome that carries all questions of one report over one for each.
A question that already stands under the open decisions the drain printed is not reported a second time; say that it is still open only when something new bears on it.
Do not treat a decision as answered because the investigation completed, its report was fetched, or its boat was stopped or deleted.
Only the captain's own words, recorded by MAIN, resolve it.
A mirrored sentence of the captain that seems to answer an open decision goes to MAIN as a captain outcome that quotes it; you never enter it yourself.
"Later" is an answer too, and MAIN records it.
Resolved findings, recommendations that need no choice of the captain, and prose that merely sounds like a decision are not questions.

Two records of one call can disagree, for example an open decision whose task has already landed.
Read that as "these two records disagree", never as "the captain ruled and someone forgot to file it", and report it with verdict captain and what each record says.
