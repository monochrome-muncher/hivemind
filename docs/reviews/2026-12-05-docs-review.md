# Docs review, 2026-12-05

Full review of every document on `main` at `ec1829f` (2.34.3 plus the
unreleased #574 to #610), for people and for agents, and of comments in the
code. The last full docs review was 2026-11-27 at `a8677a2`
([2026-11-27-docs-review.md](2026-11-27-docs-review.md)).

## Verdict

The docs hold up. Links, anchors, file paths, `make` targets, settings,
REST routes, audit actions, metric names, alert thresholds and the ADR
index all match the code. The drift is concentrated where code moved after
the docs that describe it: the 2026-12-05 harness check updated the setup
skill but not the plugin README, migration `0038` had no runbook section,
and two glossary entries had become feature lists that fell behind.

The root README and the plugin README read in a plain human voice, with no
em dashes. The always-on text is 17,283 of 18,000 bytes (skill 9,589,
server instructions 1,256, tool descriptions 6,040, reminder 398).

## Fixed

| PR | Area | What |
|---|---|---|
| #611 | Plugin README, DEVELOPING.md | Junie 26.11.4 expands `${VAR}`, so the plugin's own server connects from the environment (README install, "Where the settings go", incognito; DEVELOPING harness table and MCP notes). Gemini CLI 0.72.0 installs from a Git URL again. |
| #612 | Runbook, DEPLOY, `.env.example`, code tour | Runbook §23 for migration `0038` (ADR 0175); §22 covers non-redacted rows and the status-tag case; contents list gains §22 and §23; key format per ADR 0170 (`ops-runbook.md:410`). DEPLOY §8 and §9 list the Tags page and `GET /v1/portal/tags`. The entry-count TTL also covers the activity view and the fleet chart (`services/wiring.py:77-78`). Version groups are grouped only when on (`retrieval/ordering.py:24-27`). |
| #613 | AGENTS.md, CONTEXT, ROADMAP, CONTRIBUTING, ADR index, Python client README | AGENTS.md maps `domain/tags.py`, `extractor.py` and `make measure-tags` (`Makefile:193`). CONTEXT gains **Gap hint** (ADR 0171, `mcp/app.py:61-66`) and trims the admin panel, portal and vector index entries to definitions. ROADMAP points to the CHANGELOG after 2.18.2 and lists the provisional 0.70 open-question bar (`services/write_warnings.py:32`). ADR 0129's row says amended by 0134. CONTRIBUTING names the Docker build. The Python client README says empty arguments fall back to the variables and gives the 30 s / 300 s limits (`client.py:55, 59-63`). |
| #614 | Code comments | Docstrings that repeat the name, comments that restate the next line and ADR numbers on self-evident lines are cut in 37 files; the misleading `require_stored_keys` and "last confirmed" comments are rewritten. Comments only. |

## Not changed, for a decision

- **`hivemind-as junie`** still refuses (`bin/hivemind-as:120-121`) with "Junie
  reads the key only from `~/.junie/mcp/mcp.json`". On Junie 26.11.4 a profile
  could switch through the environment, but only when no `hivemind` entry in
  `~/.junie/mcp/mcp.json` wins over it; a silent miss would put the agent in
  the wrong fleet. Supporting it needs that check in the launcher.
- **Dev extractor port.** The live extractor test and the runbook use
  `http://localhost:8080/v1` (`tests/integration/test_extractor_live.py:5`,
  `ops-runbook.md:124`), the port `make admin` also uses. Harmless unless
  both run at once.

## Checked and clean

- 72 REST routes against SPEC §5.1; 57 settings against
  `config/.env.example`; 34 audit actions against SPEC §12.5; 38
  migrations; 174 ADRs and their status notes; every metric name in DEPLOY,
  the runbook and SPEC; the alert thresholds.
- Root README walkthrough against the Makefile, the entrypoint
  (migrations run for every runner but admin, portal and migrate) and the
  kustomize replicas.
- The four skills, with the always-on budget above. "Tags reach keyword
  search only" in the `hivemind` skill still holds after ADR 0172.
- Historic records (old ADRs, retrieval experiments, past reviews) keep
  their paths as written; they are not rewritten.
