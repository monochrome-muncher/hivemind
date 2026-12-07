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
2. The skill's write section opens with that test and its two halves (your systems, people, decisions and ways of working; niche lessons learned the hard way). Its delta rule says not to restate textbook knowledge or docs, and gives three shapes for writing a general fact as the team's own: where it hit you, what your contacts do, or which common practice your team chose and why. It adds "In `self`, note anything you may want again."
3. The server `instructions` add "not textbook knowledge". `hive_write`'s description is unchanged, so `self` writes get no extra friction.
4. The server checks nothing: there is no warning and no refusal. A heuristic could not tell a team's finding from a textbook one without a language model on every write, which Hivemind does not run.

## Considered and not done

- **An advisory warning on generic-looking fleet writes.** Without a language model on the server it would be a word list, as the removed `tentative` warning was (ADR 0157).
- **A clause in `hive_write`'s description.** It would reach `self` writes too, where the owner wants no friction; the server `instructions` already reach agents that never load the skill.
- **Clean-up of generic entries already stored.** They are not wrong, so `stale` or `wrong` would misuse the ratings; they are left alone.
- **"Public docs" as the boundary.** A niche library gotcha is usually in public docs somewhere, and the owner wants it written when it hit the team.

## Consequences

- The always-on text grows by 581 bytes, to 17,864 of the 18,000-byte budget. The next addition must trim elsewhere.
- A simulated check (Haiku, Sonnet and Opus, each given the old or the new always-on text and nine finished tasks in five fields with 38 labelled findings) placed every textbook fact outside the fleet and every organization-specific, niche or team-choice finding in it, with either text; Haiku with the old text wrote one ruled-out general pitfall to the fleet as a dead end, and with the new text did not. Strong models already mostly follow the intent when the findings are listed; the change makes the rule explicit for long sessions where findings are not separated for them, and for the end-of-task and after-compaction prompts, which said only "could reuse".
- The `hivemind-memory` packages carry the same text (`make sync-client-text`), and so does the Antigravity skill copy.
