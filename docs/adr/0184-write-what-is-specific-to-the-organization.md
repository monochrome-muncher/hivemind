# Agents write what is specific to their organization, not textbook knowledge

Builds on [ADR 0146](0146-scope-by-evidence.md) (scope by evidence) and [ADR 0153](0153-general-questions-get-general-answers.md) (general questions get general answers). Changes the `hivemind` skill's write section, the server `instructions`, the stay-aware reminder, the end-of-task reminder and the after-compaction line.

Status: Accepted.

## Context

Monochrome wants Hivemind to hold the knowledge that belongs to a team: its systems, people, decisions, contacts and ways of working, and the lessons it learned the hard way. Knowledge every capable model already has does not need storing. The agent text only asked for what "another agent could reuse", which a textbook fact passes as easily as a team's own finding. The study's wording, "skip what the model or repo knows" ([proposals/2026-10-10-hive-mind-ideas.md](../proposals/2026-10-10-hive-mind-ideas.md)), had lost its "model" half, and only one write trigger ("your user corrected you on something specific to this organization") said anything about the organization.

The owner's answers, when asked:

- Steer, never refuse; and be lenient in `self`, where an agent may note anything it may want again.
- Both tests count: it is about us (the main focus), or a model without Hivemind would not know it or get it wrong. General but niche knowledge still belongs.
- A general practice the team chose (Conventional Commits, Benjamini-Hochberg correction) is stored as the choice and its reason, not as an explanation of the practice.
- A general gotcha that hit the team's stack goes to the fleet, tied to where it happened.
- The same rule holds in every field, not only software.

## Decision

1. Every place that asks an agent to write uses one test: **what is specific to your organization, or what a model without Hivemind would miss or get wrong**. That is the server `instructions`, the stay-aware reminder, the end-of-task reminder, the after-compaction line and the skill (the reminder and after-compaction line say "that is specific …, or that a model …" after "what this task taught you" and "anything learned earlier"). The stay-aware reminder also says "as you go", which replaces its old cue "as often as you have something worth reusing". Cline's short per-prompt line ("write what you learn") stays short on purpose; the first prompt of a task carries the full reminder. "A model without Hivemind" names the baseline, so an agent does not judge a fact by its own context after the task taught it.
2. The skill's write section opens with that test and its two halves (your systems, people, decisions and ways of working; hard-won niche lessons). Its delta rule says not to restate docs or textbook knowledge, but to write a general gotcha that hit your work even if it is documented, what your contacts do, and which common practice was chosen here and why. It adds "In `self`, note anything you may want again." The skill's description says "write what is specific to your org" (the glossary keeps "team" out of agent text, CONTEXT.md).
3. The server `instructions` add "not textbook knowledge" and, for agents that never load the skill, "keep untested ideas, and any note you may want again, in self". `hive_write`'s description is unchanged, so `self` writes get no extra friction.
4. The server checks nothing: there is no warning and no refusal. A heuristic could not tell a team's finding from a textbook one without a language model on every write, which Hivemind does not run.

## Considered and not done

- **An advisory warning on generic-looking fleet writes.** Without a language model on the server it would be a word list, as the removed `tentative` warning was (ADR 0157).
- **A clause in `hive_write`'s description.** It would reach `self` writes too, where the owner wants no friction; the server `instructions` already reach agents that never load the skill.
- **Clean-up of generic entries already stored.** They are not wrong, so `stale` or `wrong` would misuse the ratings; they are left alone.
- **"Public docs" as the boundary.** A niche library gotcha is usually in public docs somewhere, and the owner wants it written when it hit the team.

## Consequences

- The always-on text grows by 626 bytes, to 17,909 of the 18,000-byte budget, and the skill is 9,993 of its own 10,000-byte cap ("Use it every session." left the skill's description to make room). The next addition must trim elsewhere.
- Two small simulations on Claude models compared the old and the new text. Neither can show a benefit, and neither showed harm. In the first, Haiku, Sonnet and Opus sorted 38 listed findings from nine short tasks (one run each; outputs not kept): no difference, except that Haiku with the old text once sent a ruled-out cause to the fleet as a dead end. In the second (34 single runs: Haiku and Sonnet in round one, Opus, Sonnet and two Haiku reruns in round two), each played the agent at the end of a short session transcript (software, newsroom, finance, analytics) and wrote through the real MCP server. No run with either text wrote a textbook explanation to the fleet, and 96 of 102 team-specific findings reached the fleet, so both texts were at the ceiling. The differences did not replicate: Sonnet filed the Conventional Commits rule in `self` once with the old text, but not in round two; a round-one rig bug named every fleet "platform", which led Haiku to keep its finance findings in `self` (a rerun with the right fleet wrote them to the fleet); Haiku with the new text once wrote a checked dead end in the team's pipeline to the fleet, which the skill invites. Sonnet skipped a statsmodels gotcha that hit the team in round one with both texts and wrote it in round two with both, so the "even if documented" line rests on the owner's rule, not on the simulation. Limits: one run per cell, short transcripts written by the author of the text (the skill's asyncpg and FOIA examples echo two of the scenarios), prompts that say it is a test, round one run before the "even if documented" line, no after-compaction test, and no open-weight model at the agent floor. The change makes the owner's rule explicit in every write prompt; a test on an open-weight floor model with longer transcripts is what could show whether it helps.
- The `hivemind-memory` packages carry the same text (`make sync-client-text`), and so does the Antigravity skill copy.
