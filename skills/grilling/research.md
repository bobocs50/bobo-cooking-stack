# Where the cheapest test and the not-included line come from

Read on 2026-12-18 by research agents. "Checked" means that a quote, a number or the abstract was also compared with the original page afterwards.

## What it says

- **Clear tasks are merged more often.** In 3,180 pull requests by a coding agent, 77.11% were merged when the issue was rated high quality, 45.91% when it was rated low. This is a link, not a cause, and an AI model did the rating. [Sayagh 2025](https://arxiv.org/html/2512.21426v1), checked
- **Agents' rejected changes tend to be larger.** Of 600 rejected ones looked at closely, 23% were duplicates. [Ehsani et al. 2026](https://arxiv.org/html/2601.15195v1), 33,596 pull requests, checked in part
- **Write down what is not included and which alternative lost.** [Design Docs at Google](https://www.industrialempathy.com/posts/design-docs-at-google/), checked
- **Have a few people approve the plan before the work starts.** [Orosz on RFCs](https://blog.pragmaticengineer.com/scaling-engineering-teams-via-writing-things-down-rfcs/), checked
- **Let the AI interview you before it builds.** [Claude Code best practices](https://code.claude.com/docs/en/best-practices), checked
- **Name the known traps and what is left out.** [Shape Up](https://basecamp.com/shapeup/1.5-chapter-06)
- **Test the riskiest assumption with the simplest try; heavy plans can be a step back.** [The Waterfall Strikes Back](https://marmelab.com/blog/2025/11/12/spec-driven-development-waterfall-strikes-back.html)

## On learning while agents build

- 52 people learned a new library. Those with AI help scored 17% lower on a quiz, most of all in debugging. Those who asked for explanations did better, in very small groups. [Shen and Tamkin 2026](https://arxiv.org/html/2601.20245v1), checked
- 220 students: judging an AI's answer instead of solving one hard problem made no significant difference in exams. They still solved the other problems themselves. [Dickey et al. 2026](https://arxiv.org/abs/2607.27586), abstract checked
- Comparing cases beat other ways of teaching over 57 experiments. Not tested on software design. [Alfieri et al. 2011](https://files.eric.ed.gov/fulltext/ED528947.pdf)
- Beginners reviewing code caught at most 45% of the wrong solutions, and felt sure. [Strickroth 2026](https://www.tel.ifi.lmu.de/pubs/2026/sigcse-virt/evaluating-the-effects-of-automated-test-results-model-solutions-and-checklists-on-peer-code-review-a-quantitative-study.pdf)

## What nobody has shown

No source found tests the cheapest test and the not-included line together, or follows people over years who never write code. Both are a working rule: drop one that never changes a decision.

On 2026-12-18 a list of six lines to fill in before any build was added and removed the same day. Four of the six asked again for what phases 1 to 4 already collect (the problem, how it works today, done when, the other option); only these two were new.
