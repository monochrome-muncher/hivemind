# Thin searches suggest marking the gap

Amends [ADR 0148](0148-match-strength-on-search-hits.md) decision 3 (the text of the loose note). Builds on [ADR 0048](0048-search-falls-back-to-keywords-when-the-embedder-is-down.md) (degraded search), [ADR 0056](0056-count-searches-that-find-nothing.md) (empty searches are counted, never their text) and [ADR 0099](0099-answers-open-question-warning.md) (the `answers_open_question` warning). Implements §5 of the [living-hive proposal](../proposals/2026-11-12-living-hive-ideas.md). Adds no reply key, no setting and no always-on text. REST is unchanged.

Status: Accepted.

## Context

The skill says "No relevant hits after one rephrase: a gap; stop searching" and "A gap you could not fill: tag `open-question`". Nothing in a search reply connects the two, so an agent that finds nothing moves on and the next agent meets the same gap. Production has very few `open-question` entries. The `answers_open_question` warning (ADR 0099) already tells a later writer when their entry answers one, so marking gaps closes the loop.

The search reply already has a `note` for a loose result (ADR 0148) and for a degraded one (ADR 0048), and `SearchResult.loose` already says when no hit is a close match, so the signal exists and the "thin" bar is the one measured for ADR 0148.

## Decision

1. **An empty search with nothing narrowing it** gets a `note`: "Nothing in the hive matches this search. If you work it out, write it with the words you searched with; if you can't, a fact tagged `open-question` tells the next agent it is open."
2. **A loose search with nothing narrowing it** gets the loose note with the same second sentence: "No hit is a close match; treat these as loosely related and check before relying on them. If you work it out, write it with the words you searched with; if you can't, a fact tagged `open-question` tells the next agent it is open." `closest: "loose"` is unchanged.
3. **Nothing narrows a search** when it is the first page (`offset` absent or 0) and no filter other than `include_inactive` is set. The narrowing filters are `kind`, `tags`, `entities`, `scope`, `author`, `agent`, the four date bounds and `flagged`: each can empty a result while the hive holds the answer, so an empty or loose page under one says little about the hive. `include_inactive` only widens the search. A later page that is empty or loose is the end of a list, not a gap. A narrowed search keeps today's reply: no note when empty, the plain loose note when loose.
4. **A degraded search gets no gap hint**: it keeps its own note (ADR 0048), because a keyword-only miss is weak evidence.
5. **Explore searches** are treated like any other; `recency` is a ranking hint and never narrows.
6. **Writing stays the agent's decision.** The note describes and offers ("if you work it out, write it"), never orders, and uses the skill's words (`open-question`, gap).
7. **REST is unchanged.** It has no `note`; its twin of the loose note is the `X-Hivemind-Closest` header, which stays as it is. The client packages pass the MCP reply through and their tests do not pin the note.
8. `HIVEMIND_CLOSE_MATCH_SIMILARITY=0` turns the loose gap hint off with the loose note. An empty result needs no bar.

## Consequences

- Each miss costs the agent about 40 more tokens in its reply. A search that finds a close match costs nothing.
- Writes are not counted or tracked: ADR 0056 still keeps query text out of the counters, and the note asks the agent to write only if it chooses to.
- The empty hint also shows to a level-0 (untrusted) agent, whose searches are always empty (SPEC §12); it can write nothing anyway.
- A wrongly filtered search never gets the hint, so a gap marked this way is a gap the agent searched for plainly.
- A gap fact is an ordinary entry. A later writer whose entry answers it gets the `answers_open_question` warning (ADR 0099) and supersedes it or links it.

## Live check (2026-12-01)

Three open models (Gemma 4 26B, Gemma 4 31B, Qwen 3.8 27B, reasoning off) ran four scenarios with and without the skill, six times each, against the real MCP server with Qwen3-Embedding-8B vectors: 288 runs, old text against new. When the answer could not be found, `open-question` writes rose from 2 to 11 of 36 runs, mostly because Qwen turned hedged untagged guesses into tagged open questions; one run wrote an unhedged guess (none before), within noise. When the agent worked the answer out, nothing changed: summaries already used the searched words. A loosely related but useful hit was still used (31 of 35 old, 29 of 34 new; the misses are Gemma 31B with the skill in both arms), and 3 new runs added an accurate but needless open question beside it. With a close hit the hint never fired and behaviour was identical. Gemma barely writes either way. Claude models were not run. Kit and tables: the project's `reviews/2026-12-01-gap-hint-rig/`.
