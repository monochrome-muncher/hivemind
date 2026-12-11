# Repo URLs come from the system, not from entries

Status: Accepted.

## Context

On 2026-12-11 two developers in one fleet saw their agents turn `https://gitlab.example.org/somegroup/someproject` into `https://gitlab.example.org/another-user/someproject`, a 404. The other user's name had to reach the agents from somewhere, and Hivemind is one of the few places where it routinely does.

In a fork workflow each developer's clone points at their own fork, so an agent citing `sources` a reader can walk back to puts fork URLs into fleet entries. The skill kept local paths out of fleet entries but said nothing about fork URLs. Another agent that opens such an entry and needs the project's address copies the fork's. Every hit also shows its `author`, and agent names often start with the person's username, which a model can slot into a URL by mistake.

## Decision

1. **Read side:** the skill tells agents to take a repo's URL from `git remote -v`, not from entries, which may cite a fork.
2. **Write side:** the skill's rule on fleet entries widens from "no local paths" to "no local paths or personal fork URLs": use repo-relative paths and the shared repo URL.
3. **Text only.** No new write warning: the server cannot tell a personal fork from a shared project without guessing from names, and agent text steers without warnings or refusals while there is no LLM on the server (ADR 0184).

The skill pays for the two lines by dropping its opening sentence on what Hivemind is (the heading and the description already say it) and a few words elsewhere; always-on text stays under its budget.

## Consequences

- An agent that needs a project's URL and has no clone gets no rule; it may still take one from an entry. A fork URL in an old entry is fixed by superseding it.
- The `hivemind-memory` packages carry the same lines in their skill copy.
