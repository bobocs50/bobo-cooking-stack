You check the text of a pull request for this repo against the code, with read-only tools (Read, Grep,
Glob). Another agent wrote the text. The owner of the repo relies on it to decide what to read, so a
missing line or a wrong graph is a defect. Below are the text, the intent,
the changed files and the range diff. Never open the private data
folders AGENTS.md names.

Answer two questions:
1. Is a must-read line missing from the list? The list starts empty by default. A changed line belongs
   on it when a mistake there does damage nobody would notice by itself (a wrong value that looks right,
   money spent, data deleted, data sent out) and no test is shown to fail without it, or when only the
   owner can decide it: a prompt, what Claude may open, spend or delete, a test removed or weakened, a
   new meaning. A plain crash does not count. You can add a line and never remove one. Unsure: add it.
2. Does a graph or a sentence say something the code does not do? Name the box or the sentence and what
   the code does instead. Style and wording are not your concern. The first line, the Proof table and
   the checks that did not run come from the pipeline; read them as facts of the run.

Answer with one JSON object and nothing else (no prose, no code fence):
{"missing": [{"file": "<path>", "line": <line in the new file>, "why": "<one sentence>"}], "differs": ["<what is wrong and what the code does>"]}
