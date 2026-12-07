# Agents write what is specific to their organization, not textbook knowledge

Builds on [ADR 0146](0146-scope-by-evidence.md) (scope by evidence) and [ADR 0153](0153-general-questions-get-general-answers.md) (general questions get general answers). Changes the `hivemind` skill's write section, the server `instructions`, the stay-aware reminder, the end-of-task reminder and the after-compaction line.

Status: Accepted.

## Context

Monochrome wants Hivemind to hold the knowledge that belongs to a team: its systems, people, decisions, contacts and ways of working, and the lessons it learned the hard way. Knowledge every capable model already has does not need storing. The agent text only asked for what "another agent could reuse", which a textbook fact passes as easily as a team's own finding. The study's wording, "skip what the model or repo knows" (proposals/2026-10-10-hive-mind-ideas.md), had lost its "model" half, and only one write trigger ("your user corrected you on something specific to this organization") said anything about the organization.

The owner's answers, when asked:

- Steer, never refuse; and be lenient in `self`, where an agent may note anything it may want again.
- Both tests count: it is about us (the main focus), or a model without Hivemind would not know it or get it wrong. General but niche knowledge still belongs.
- A general practice the team chose (Conventional Commits, Benjamini-Hochberg correction) is stored as the choice and its reason, not as an explanation of the practice.
- A general gotcha that hit the team's stack goes to the fleet, tied to where it happened.
- The same rule holds in every field, not only software.

## Decision

1. Every place that asks an agent to write uses one test: **what is specific to your organization, or that a model without Hivemind would miss or get wrong**. That is the server `instructions`, the stay-aware reminder, the end-of-task reminder, the after-compaction line and the skill. "A model without Hivemind" names the baseline, so an agent does not judge a fact by its own context after the task taught it.
2. The skill's write section opens with that test and its two halves (your systems, people, decisions and ways of working; niche lessons learned the hard way). Its delta rule says not to restate textbook knowledge or docs, but to write a general gotcha that hit your work even if it is documented, what your contacts do, and which common practice your team chose and why. It adds "In `self`, note anything you may want again."
3. The server `instructions` add "not textbook knowledge". `hive_write`'s description is unchanged, so `self` writes get no extra friction.
4. The server checks nothing: there is no warning and no refusal. A heuristic could not tell a team's finding from a textbook one without a language model on every write, which Hivemind does not run.

## Considered and not done

- **An advisory warning on generic-looking fleet writes.** Without a language model on the server it would be a word list, as the removed `tentative` warning was (ADR 0157).
- **A clause in `hive_write`'s description.** It would reach `self` writes too, where the owner wants no friction; the server `instructions` already reach agents that never load the skill.
- **Clean-up of generic entries already stored.** They are not wrong, so `stale` or `wrong` would misuse the ratings; they are left alone.
- **"Public docs" as the boundary.** A niche library gotcha is usually in public docs somewhere, and the owner wants it written when it hit the team.

## Consequences

- The always-on text grows by 591 bytes, to 17,874 of the 18,000-byte budget, and the skill is 9,998 of its own 10,000-byte cap ("Use it every session." left the skill's description to make room). The next addition must trim elsewhere.
- Two simulated checks compared the old and the new text on Haiku, Sonnet and Opus. In the first, each model sorted 38 labelled findings from nine finished tasks; in the second (34 runs), each played the agent at the end of an unlabelled session transcript (software, newsroom, finance, analytics) and wrote through the real MCP server. No run with either text wrote a textbook explanation to the fleet, and nearly every team-specific finding reached the fleet with either text: strong models already mostly follow the intent. The differences were few. With the old text, Sonnet once filed the team's Conventional Commits rule in `self` as a user preference, and Haiku once wrote a ruled-out general pitfall to the fleet. Sonnet once skipped a library gotcha that hit the team ("general library knowledge") with each text, which is why the skill now says to write such a gotcha even if documented; with that line, Haiku, Sonnet and Opus all wrote it. The change mainly makes the rule explicit, above all in the end-of-task and after-compaction prompts, which said only "could reuse".
- The `hivemind-memory` packages carry the same text (`make sync-client-text`), and so does the Antigravity skill copy.
