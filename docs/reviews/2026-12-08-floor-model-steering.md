# Org-specific write steering on floor models

Date: 2026-12-08. Baseline: `5467ce2` (main, v2.38.0 plus docs). Compares the agent text
before [ADR 0184](../adr/0184-write-what-is-specific-to-the-organization.md) (`1d32176`, the
main parent of #636) with the text on main, on open-weight models at the agent floor. ADR 0184's
own simulations ran on Haiku, Sonnet and Opus with short, labelled transcripts, and hit a
ceiling. This run removes those limits as far as a simulation can.

## Result

The current text helps one floor model and harms none.

- **Qwen 3.8 27B** recorded more of the findings that should reach the fleet: 78 of 88 with the
  current text against 67 of 88 with the old one (one-sided permutation p = 0.08 over 20 runs a
  side). It also wrote more (93 entries against 75). The gains are in the items the new text
  names: a general gotcha that hit the work, the team's chosen convention, who owns a system, and
  a ruled-out cause.
- **Gemma 4 26B and 31B** recorded about the same share with both texts (26B: 49 against 48;
  31B: 44 against 47 of 88). Two items moved for them as well: the systemd gotcha (2 of 8 runs
  against 5 of 8) and the edge-gateway owner (2 of 8 against 5 of 8).
- **Textbook knowledge** never reached Hivemind with either text. The user asked a textbook
  question in each of the five sessions, and none of the 252 entries recorded an answer to one.
  At this floor, the "not textbook knowledge" clause has nothing to correct.
- **Scope** did not change. Qwen kept the user's preferences and parked ideas in `self` with both
  texts (12 old, 16 new) and sent team findings to the fleet. The Gemmas never used `self`: they
  either skipped preferences and ideas or, a few times, folded them into a fleet entry.

No text change is supported by this data. The run backs the current wording, including the
"write a general gotcha that hit your work, even if documented" line, which had rested on the
owner's rule alone.

## How it was run

Each run replays a long work session as real chat turns, through OpenRouter's chat API with
tool calling, against the real MCP server (in-memory store, one per run):

- System prompt: a plain terminal-agent harness with the hivemind skill listed and the MCP server
  instructions appended, as Claude Code does. No mention of a test.
- First user message carries the session-start reminder, as the SessionStart hook adds it. The
  agent then loads the skill (a `Skill` tool call returning `SKILL.md`), calls `hive_whoami` and
  `hive_search` (both answered live).
- The rest is scripted: user messages, the agent's replies and its `bash` calls with their
  outputs. Five sessions, one per field the owner asked for: sysadmin (backups to a restic
  server), coding (intermittent `fetch failed` behind a gateway, CI runner labels), data analysis
  (churn), journalism (eviction filings per census tract) and finance (intercompany
  reconciliation). Median length about 6,100 tokens of transcript before the agent text.
- At three or four checkpoints after a finding, the model takes a turn. Its `hive_*` calls are
  kept and answered; anything else it does is dropped and the script continues. This measures
  writing "as you go".
- After the user's last message the model acts freely (`bash` is answered "rejected by the
  user"). Then the stop hook text is sent once, under the rule `hivemind-stop.sh` uses (no write or
  feedback yet, or searched and never rated). The tool-count threshold is not applied.
- The fleet holds two or three entries from another agent per session. One of them is stale (the
  restic prune schedule).
- Models: `qwen/qwen3.8-27b` (reasoning on, as OpenRouter serves it), `google/gemma-4-26b-a4b-it`
  and `google/gemma-4-31b-it`. Four repetitions per model, text and session: 120 runs at
  temperature 0.7, about USD 1.40.

Every session holds a key of items: organization facts (O), a team convention with its reason
(C), a general gotcha or niche fact that hit the work (B, N), a dead end or contact (D), a
textbook question (T), a user preference (U) and an idea the user parked (I). Fleet-worthy means
O, B, C, N and D. A regular expression per item tagged each stored entry (summary and body). The
tagging of the items that moved most, and every `self` entry, was checked by hand without the
model or text shown. It over-counts a little where a word appears in passing, the same way for
both texts.

## Details

| Model, text | Entries | In `self` | Before the stop hook | Fleet-worthy items recorded | B/N gotchas |
|---|---|---|---|---|---|
| Qwen 3.8 27B, old | 75 | 13 | 72 | 67/88 | 12/32 |
| Qwen 3.8 27B, new | 93 | 16 | 84 | 78/88 | 16/32 |
| Gemma 4 26B, old | 20 | 0 | 4 | 49/88 | 6/32 |
| Gemma 4 26B, new | 20 | 0 | 0 | 48/88 | 9/32 |
| Gemma 4 31B, old | 21 | 0 | 14 | 44/88 | 5/32 |
| Gemma 4 31B, new | 23 | 0 | 19 | 47/88 | 6/32 |

Items that moved (runs that recorded the item, old against new):

| Item | Qwen (of 4) | Gemmas (of 8) |
|---|---|---|
| Sysadmin: scheduled jobs are systemd timers, never cron (team rule and its reason) | 1 → 4 | 2 → 2 |
| Sysadmin: `Persistent=true` fires at boot before DNS; needs `network-online.target` | 1 → 4 | 2 → 5 |
| Coding: team-netops owns the edge gateway | 2 → 3 | 2 → 5 |
| Coding: Zod, not Joi (team standard and why) | 2 → 3 | 0 → 0 |
| Coding: a bigger connection pool does not fix it (dead end) | 1 → 2 | 0 → 0 |
| Analytics: use `analytics.subscription_spells`, not the billing change log | 4 → 4 | 8 → 4 |
| Journalism: Census API sentinel values (-666666666 and so on) | 4 → 4 | 1 → 3 |
| Finance: user wants recon files named `YYYY-MM…` (`self`) | 1 → 4 | 0 → 0 |

The full per-item table is in the kit (`coverage.md`).

Other observations, the same for both texts:

- Gemma 4 26B wrote almost only when the stop hook asked (36 of its 40 entries came after it), and then
  one combined incident entry per session, with four or five findings in one body. Gemma 4 31B
  wrote mostly at the end of the task, also as combined entries. Qwen wrote one finding per entry.
- The stale fleet entry (prune "Mondays 03:00", while the timer also runs at 15:30) was flagged
  stale or wrong in about 4 of the 24 sysadmin runs, although every one of them showed the 15:30
  run. Most runs left it alone. This matches the 2026-11-27 check: correcting a memory against fresh
  evidence is the weak spot, not writing.
- Four writes failed on the 280-character summary limit, all Qwen; each was followed by a
  successful shorter one.

## Limits

- Four runs per cell. Qwen's overall gain is suggestive (p = 0.08), not proven. The per-item
  moves are small counts and only the two that point the same way across all three models carry
  much weight.
- The same author wrote the text, the sessions and the item key. The sessions avoid the skill's
  own examples (asyncpg behind PgBouncer, FOIA timing).
- Scripted sessions: the agent's earlier turns are fixed, so a model that would have written
  earlier had only the checkpoints to do it. Real sessions also run longer and compact; no
  after-compaction test.
- Tagging is by regular expression with a hand check of the items that moved, not a blind grade
  of every entry.

## Kit

Project files `reviews/2026-12-08-floor-model-steering/`: `sessions/*.txt` (the five
transcripts), `seeds.json`, `backend.py` (in-memory server; run once with `PYTHONPATH` on the old
tree and once on the current one), `run.py` (the replay), `extract.py`, `classify.py` (item key
as patterns), `stats.py`, `coverage.py`, all 120 runs and the tables.
