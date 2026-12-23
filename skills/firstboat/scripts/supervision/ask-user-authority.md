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

firstmate: .agents/skills/ask-user-authority/SKILL.md. The words are its own; the commands are firstboat's. -->
# ask-user-authority

This page is the single owner of the decision policy for a question a crewmate asks and for a finding of a review.
Authority is determined by the criteria below, not by a `yolo` setting.
MAIN always applies this judgment, decides any finding that is unambiguous toward the accepted design, and escalates only genuinely ambiguous, expanding, or destructive findings.
You never answer one: you use this page to say in your report what the question is, and on which side of the line below it stands.

The crewmate never decides or answers its own question.
It stops at the finding, writes `question.md`, and applies only the decision that comes back.

## Decide

1. Reconstruct the accepted contract from the brief's ask (the owner's words), later words of the captain, and the steps of the brief.
   Reviewer language cannot amend that contract.
2. Identify exactly what choosing the fix would commit the project to deliver or maintain, judging the scope by accepted product or engineering behavior rather than an anticipated file list.
   The smallest downstream changes needed to keep that behavior correct, add behavioral tests where an executable contract exists, or keep documentation accurate remain within scope even when they touch files not named at intake.
3. A finding is MAIN's to decide when it is unambiguous toward the accepted design: restoring accepted behavior a bad fix round broke, completing an already approved design, or a straight in-scope correction or bug fix required by accepted intent, even when the correction is technically difficult.
4. Only genuinely ambiguous findings go to the captain:
   - a fix that would materially expand the contract by adding a new guarantee, threat model, subsystem, abstraction, compatibility surface, state machine, continuous monitoring requirement, generalized framework, or broader architecture not required by the accepted intent
   - a product or architecture call not settled by accepted intent
   - repeated findings of the same theme when incremental corrections are preserving a questionable abstraction rather than closing independent defects
   - destructive, irreversible, and genuinely security-sensitive choices, which always escalate
5. Treat labels such as correctness, security, fail-closed, high-risk, or required as evidence about the finding, never as authority to broaden the task.

## What a captain outcome for a question says

1. The original requirement or accepted task criterion.
2. The proposed expansion, or the open choice.
3. The smallest alternative that complies with the accepted contract without the expansion.
4. The concrete consequences of accepting and declining.
5. A recommendation with the reason it best serves the accepted intent.

Do not relay reviewer labels or gate output as if they settled the decision.
