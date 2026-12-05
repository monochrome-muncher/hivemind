# Reviews

Security, performance and design reviews of Hivemind, kept as a record of what was checked, what was found and what was fixed. Each one names the commit it read, so line numbers point into that commit, not into today's code. The fixes they mention are in the linked pull requests and, where a decision was needed, in an [ADR](../adr/README.md).

| Date | Review | Read against |
|---|---|---|
| 2026-10-01 | [Security and performance review of main](2026-10-01-main-review.md) | v2.0.2 |
| 2026-10-01 | [Security and performance review of v2.1.0](2026-10-01-v2.1.0-review.md) | v2.1.0 |
| 2026-10-01 | [Plugins and skills review](2026-10-01-plugins-skills-review.md): install steps checked live per harness, and the case for a shorter skill | c2aeb3e |
| 2026-10-02 | [Security and performance review](2026-10-02-full-review.md) | v2.3.1 |
| 2026-10-02 | [Architecture and maintainability review](2026-10-02-architecture-review.md) | v2.3.2 |
| 2026-10-02 | [Minor-fixes sweep](2026-10-02-minor-fixes-sweep.md) | v2.3.3 |
| 2026-10-10 | [Feedback system review](2026-10-10-feedback-system-review.md), including why Elo does not fit | fc9f387 |
| 2026-10-10 | [Index measurements](2026-10-10-index-measurements.md) behind migration 0013 | v2.4.0 |
| 2026-10-11 | [Post-2.5.0 review](2026-10-11-post-2.5.0-review.md) | after v2.5.0 |
| 2026-11-11 | [Changes since 2.19.0](2026-11-11-changes-since-2.19.0.md): the readability refactor checked for behaviour changes, and every ADR reference in the shortened comments | v2.20.0 |
| 2026-11-11 | [Changes from 2.21.0 to 2.23.0](2026-11-11-changes-2.21.0-to-2.23.0.md): the update skill, re-extraction and the `not_english` warning, with a fix for its false alarms | v2.23.0 |
| 2026-11-12 | [Changes since 2.23.1](2026-11-12-changes-since-2.23.1.md): the admin panel and portal features of 2.24.0 (ADRs 0135 to 0141) | b627590 |
| 2026-11-12 | [Memories as data, relevance, and self versus fleet](2026-11-12-memories-as-data-and-scope.md): how agents are told to weigh entries, what the search score means, why brainstorms reach the fleet, and a live check of [ADR 0146](../adr/0146-scope-by-evidence.md) | 88c4170 |
| 2026-11-15 | [Plugins and skills review](2026-11-15-plugins-skills-review.md): docs against code, skill text against the server, weak-model failure modes (switching, payload stuffing, general questions answered through one incident), with live and simulated checks | e2bea82 |
| 2026-11-15 | [Always-on text trim](2026-11-15-always-on-trim.md): what the always-on text can lose without making agents worse ([ADR 0154](../adr/0154-the-skill-does-not-repeat-descriptions-or-replies.md)) | dba48fd |
| 2026-11-16 | ["May be wrong" and the `unverified` tag](2026-11-16-may-be-wrong-and-unverified.md): a live check of [ADRs 0155](../adr/0155-always-on-text-says-entries-may-be-wrong.md) and [0156](../adr/0156-unverified-tag-convention.md) | PRs 462, 463 |
| 2026-11-17 | [What Hivemind carries for weak agent models](2026-11-17-weak-model-accommodations.md): what exists mainly for small models, and what could go | 348fd71 |
| 2026-11-19 | [Full review of v2.30.0](2026-11-19-full-review.md): bugs, security, performance, refactors, tests, migrations, deploy, metrics and docs; drift fixed in #478, dead helpers removed in #479 | 2eeac4f |
| 2026-11-19 | [Review of the `hivemind-memory` client packages](2026-11-19-client-packages-review.md): code, publishing, and the READMEs read by a person and used by an agent, with the quickstarts run against a local server | f2a633d |
| 2026-11-19 | [Review of the human-facing docs](2026-11-19-human-docs-review.md): the READMEs, DEPLOY.md, the ops runbook and the CHANGELOG read by a newcomer; operator gaps fixed, plain-voice and CHANGELOG restructures left to the owner | dcfcd70 |
| 2026-11-24 | [Changes from 2.31.0 to 2.32.1](2026-11-24-review-2-31-0-to-2-32-1.md): the portal fleet activity chart (ADR 0165), the OpenCode single system message fix and the Docker push retry; ADR 0165 drift fixed, cache key tidied | 586ccb8 |
| 2026-11-26 | [Refactoring review](2026-11-26-refactoring-review.md): duplicated rules across the surfaces, untyped store errors, hand-written route guards, test wiring and large files; fixed in #516 to #524 and the shared test builders PR | d9b4438 |
| 2026-11-26 | [Changes since 2.32.3](2026-11-26-review-2-32-3-to-latest.md): the MCP schema bounds (ADR 0166), the refactors #516 to #525 checked for behaviour changes, and the admin panel and portal refresh with the stacked fleet chart (ADR 0167), timed at 600k entries | 21ae5c4 |
| 2026-11-27 | [Docs for humans and agents](2026-11-27-docs-review.md): the READMEs, DEPLOY.md, AGENTS.md, CONTEXT.md, ROADMAP.md and the skills checked against v2.33.2; small drift fixed, plain voice in SPEC/CONTEXT/ROADMAP and new screenshots left to the owner | a8677a2 |
| 2026-11-28 | [Changes since 2.33.2](2026-11-28-review-since-2-33-2.md): the docs PRs, the harness fixes including the Hermes incognito gateway check, and the client packages' reminder tracker, helpers and formats; two bugs and a gap in the gateway check fixed | bfdac26 |
| 2026-11-29 | [Test suite review](2026-11-29-test-suite-review.md): every suite timed (server, plugin, client packages, CI); a flaky Postgres vector test fixed in #551, the CPU-bound CI test job split into three shards in #552 | 7cfc95a |
| 2026-11-29 | [Bug and security hunt](2026-11-29-bug-security-hunt.md): everything since the last weekly audit (#495 to #560) read line by line, the rest read and fuzzed over MCP and REST on both stores; one low bug (a lone surrogate in an entry id broke the answer) fixed in #561, the two API key formats found to make no security difference | b1c38a2 |
| 2026-11-30 | [Deep security review](2026-11-30-deep-security-review.md): the whole repository read by trust boundary, pipelines and manifests included; the GitLab deploy now applies the built image by digest (#570) and the API no longer serves Swagger UI or ReDoc (#571) | ed2453c |
| 2026-11-30 | [Similarity threshold on 8B](2026-11-30-similarity-threshold-8b.md): `HIVEMIND_VECTOR_MIN_SIMILARITY` re-measured on Qwen3-Embedding-8B with Postgres and the shipped search defaults, per domain and pooled; 0.45 stays, and nine mislabelled data analysis queries in the eval corpus were fixed | 3586ad4 |
| 2026-12-01 | [Changes since 2.34.3](2026-12-01-changes-since-2.34.3.md): the near-copy list, topic tags in keyword search (migration 0037), the tag directory and the gap hint checked for scope leaks, cache sharing and migration safety; nothing to fix, one low cache note left to the owner | 107a202 |
| 2026-12-04 | [Refactoring review](2026-12-04-refactoring-review.md): the whole codebase read for rules and values written twice; sixteen pure refactors (#582-#597): shared admin dialogs, one source for error codes, front-end enums checked against Python, a shared TTL cache and own-agent guard, named SQL fragments, whoami's scopes as domain rules, the migration runner's lock flow, split test modules and shared test builders; the TypeScript client aligned with the Python one at the owner's choice (#599) | fe8294d |
| 2026-12-04 | [Adversarial review since 2.34.3](2026-12-04-adversarial-review-since-2.34.3.md): every PR since v2.34.3 (#574-#600) read as an attacker: scope and cache leaks, whoami and guard parity, SQL and page injection, scan cost, the cross-spawn bump and CI; nothing to fix, two info notes and one low note on forced tag directory scans | 26fa591 |
| 2026-12-05 | [Review since the adversarial review](2026-12-05-review-since-adversarial-review.md): the three follow-ups #602-#604 (tag directory loads once per reader, repeated tool list cursor, lowercase status tags with migration 0038) read as an attacker; nothing to fix, one info note on an empty cursor | 40c0717 |
| 2026-12-05 | [Plugins, harnesses, skills and client packages](2026-12-05-plugins-harnesses-review.md): all 14 harnesses checked live on their newest releases; incognito leaks through the KiloCode daemon and through OpenCode/KiloCode attach flags fixed (#606), `hivemind-as` profile file check (#608), Hermes pin (#607) and doc drift (#609); client packages clean | c83d520 |

Retrieval measurements live in [retrieval-experiments.md](../retrieval-experiments.md), and research proposals in [proposals/](../proposals/).
