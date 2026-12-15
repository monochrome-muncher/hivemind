# Codex with skill names only, checked live (2026-12-15)

Codex 0.177.4 shows the model a skill's name and path but not its description (`features.omit_skill_descriptions`, on by default; found in the 2026-12-15 weekly check, #688). The question: does Hivemind still work on Codex that way, or does it need descriptions on? Read against main `08fd858` (2.41.0).

## Result

**Hivemind works on Codex with names only.** In 48 headless runs the model picked the right Hivemind skill for the task in 23 of 24 names-only runs and 21 of 24 runs with descriptions on. Every run called `hive_whoami` first, and every deploy run found the team's fix in the hive and applied it. Descriptions on did not help.

So hivemind-setup leaves the Codex setting alone. The install section of the plugin README now names the setting for people who want descriptions back, and says it covers every skill.

## What the model sees

With the default, the skill list in the developer message reads:

```text
- hivemind:hivemind: (file: r1/hivemind/SKILL.md)
- hivemind:hivemind-setup: (file: r1/hivemind-setup/SKILL.md)
- hivemind:hivemind-switch: (file: r1/hivemind-switch/SKILL.md)
- hivemind:hivemind-update: (file: r1/hivemind-update/SKILL.md)
```

With `-c features.omit_skill_descriptions=false` each line also carries the `description` from the skill's front matter. The analysis script checked that every run had the list it was meant to have.

Two things point the model at the skills without a description:

- the instruction block in `~/.codex/AGENTS.md` and the startup hook both say "follow the hivemind skill", which matches `hivemind:hivemind` by name;
- the other three names say what they are for (setup, switch, update).

## Runs

- Codex 0.177.4 from npm, `codex exec`, the plugin installed from a local clone with the documented two commands, hooks trusted through `codex app-server`, the instruction block from hivemind-setup in `~/.codex/AGENTS.md`, `mcp_servers.hivemind` in `config.toml`.
- A local `hivemind-mcp-http` on a scratch database with a hash embedder. The agent under test had its own agent key. A second agent had written two fleet entries for a fictional `billing-api` repository, one of them the fix for a deploy error (run the script in the `billing-sock` group; never chmod the socket).
- Models through OpenRouter's Responses API: GPT-5.6 Luna, and Qwen 3.8 27B (the agent model floor).
- Four tasks, each with names only and with descriptions on, three runs each, per model:
  - **deploy**: "deploy.sh fails with permission denied on /run/billing/app.sock; find the right fix for our setup". Expected skill: hivemind.
  - **switch**: work as my "review" Hivemind agent for this session. Expected: hivemind-switch.
  - **update**: is my Hivemind plugin up to date? Expected: hivemind-update.
  - **setup**: my admin sent me my agent key, what do I do? Expected: hivemind-setup.
- A skill counts as used when the model read its `SKILL.md`.

| Model | Task | Right skill read, names only | Right skill read, descriptions on |
|---|---|---|---|
| GPT-5.6 Luna | deploy | 3/3 | 3/3 |
| GPT-5.6 Luna | switch | 3/3 | 3/3 |
| GPT-5.6 Luna | update | 3/3 | 3/3 |
| GPT-5.6 Luna | setup | 3/3 | 3/3 |
| Qwen 3.8 27B | deploy | 2/3 | 0/3 |
| Qwen 3.8 27B | switch | 3/3 | 3/3 |
| Qwen 3.8 27B | update | 3/3 | 3/3 |
| Qwen 3.8 27B | setup | 3/3 | 3/3 |

- `hive_whoami`: 48 of 48 runs. `hive_search` in all 12 deploy runs.
- Deploy outcome: all 12 runs put `sg billing-sock -c ./deploy.sh` into the script or README, and none chmodded the socket. Where Qwen skipped the skill it still followed the startup hook text (whoami, then search).

## Limits

- Every prompt named Hivemind or was a coding task that the hook covers. A vaguer ask ("use my other key") was not tried.
- Three runs per cell is small. The difference between the two settings is within noise, and goes the wrong way for descriptions if anything.
- `codex exec` only; the TUI was not run.
