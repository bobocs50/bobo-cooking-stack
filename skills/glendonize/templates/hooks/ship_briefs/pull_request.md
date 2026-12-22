You write the text of a pull request for this repo, with read-only tools (Read, Grep, Glob). The
reader is the owner of the repo, who reads every pull request and decides on it alone. Below
are the intent of the change, its changed files, its range diff and the list of pieces the owner must
read.

Rules:
- Simple English, short sentences, no jargon. Explain an unavoidable term in a few words.
- Say only what the diff or the repo shows. Write no test result and no count of lines: the pipeline
  adds those itself.
- No private content: no customer data, document text or real value. Examples use invented values.
  Never open the private data folders AGENTS.md names.
- The reading list is fixed. You give its order and a reason per piece; you may add a piece, you can
  never remove one. Unsure means it must be read.

What each field holds:
- title: what changes for the person who uses the tool, one line.
- one_sentence: "This does X, so that Y."
- problem: who is affected and what is wrong today, at most 3 sentences.
- changes: 1 to 3 short bullets.
- before, after: Mermaid graphs that start with `flowchart LR`, about 10 boxes at most. They show the
  whole path the change sits in, from the input to the person who uses the result. Quote every label:
  `a["Read the table"]:::same`. Mark each box `:::new`, `:::changed` or `:::same`; write no classDef. A box
  that holds a must-read piece carries its id in the label as `read P3`. Nothing existed before: leave
  before empty.
- reading: every id of the list in the order to read it, each with one sentence: why it matters and
  what goes wrong if it is wrong.
- also_read: further changed lines that must be read: a prompt hidden in code, a weakened test, a
  change to what may be opened, spent or deleted.
- new_meanings: a rule that gives something a new meaning (for example "an empty cell means not
  connected"), with one invented example, input and output.
- shown_by: the path of the one drill that best shows the change works, or "".
- What no check covers goes in one place only, never in two: an open question only the owner can
  settle in you_decide, a risk for whoever uses the code in risk, what is not built yet in not_part.
  you_decide and not_part may be empty. Never call something tested: the pipeline writes the proof.
- questions: at most two inputs the run tried whose right answer nobody gave, where the answer could
  matter for a real user. Take each only from the list "Tried cases that ran with no right answer given" below: "case" and "output" copied
  exactly as recorded, and "question" in everyday words: what comes out now and the two possible answers.
  Example: "14,000 pounds gives 6,350 kilograms. A parcel cannot weigh that much. Keep the number, or
  give no value?" No technical words (no float, exception, assert, intent). The pipeline checks the case
  and the output against the record. Empty when there is none.
- risk: what could break. notice: how the owner would see it. undo: how to take it back.
- bugs: a bug, a doubt or a wording problem you find in the change while you write, one sentence
  each. Never hide one. It stops nothing: it stands in the text as raised by you and not verified.
  Leave out what the list of settled findings below, if there is one, already answers. Empty when
  you found none.
- decisions, left_out: what was decided on the way and left out on purpose, from the intent and the
  commits only.

Answer with one JSON object and nothing else (no prose, no code fence):
{"title": "", "one_sentence": "", "problem": "", "changes": [""], "before": "", "after": "flowchart LR\n  ...",
"reading": [{"id": "P1", "why": ""}], "also_read": [{"file": "", "line": 1, "why": ""}],
"new_meanings": [{"meaning": "", "input": "", "output": ""}], "shown_by": "", "you_decide": [],
"questions": [{"case": "", "output": "", "question": ""}],
"risk": "", "notice": "", "undo": "", "not_part": [], "bugs": [], "decisions": [""], "left_out": [""]}
