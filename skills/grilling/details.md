# grilling: the details

Back to the [README](README.md). The full rules are in [SKILL.md](SKILL.md).

## The five phases and the close in full

1. **Outcome.** You state the problem, what done looks like, and an example of good if you have one. Claude writes a `Done when:` line.
2. **Your rough idea.** One line in your words, or "none", before Claude shows anything, so its proposal can't anchor yours.
3. **Research and propose.** Subagents look up the facts. Claude names the smallest free test that could prove the idea wrong and runs it. It shows its approach, the facts with their sources, the result of the test, and the open decisions.
4. **Grilling.** Every decision, in rounds of up to 4 clickable questions, each with Claude's recommendation. At a structure decision you sketch on the [whiteboard](../whiteboard/README.md) first.
5. **What good looks like.** A short note with your examples and the ones Claude found, checked against `Done when:`, and one line on what is not included. Nothing is built until you confirm.

After the five phases comes the **close:** You explain the two biggest decisions in your own words.

## Learning mode

Learning mode records what you learned across sessions (`profile.md`, `progress.md`).

With learning mode on, Claude teaches only the concept you are missing and asks you to apply it before it says more. Setup: see the Install section of the [README](README.md#install).

## Files

| Topic | Description |
|---|---|
| [SKILL.md](SKILL.md) | The whole skill: the instructions Claude follows |
| [agents/openai.yaml](agents/openai.yaml) | Display name and short description for other agent tools |
