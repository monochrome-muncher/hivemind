# Normal launches warn about an incognito background server

Amends [ADR 0035](0035-incognito-sessions.md) (what an incognito session leaves behind for later sessions).

Status: Accepted.

## Context

OpenCode v2 runs sessions in a background service (`opencode serve --service`, record `~/.local/state/opencode/service.json`), and KiloCode can run them in a daemon (`kilo daemon start`, record `~/.local/state/kilo/daemon.json`). Both keep the environment of the launch that started them. `hivemind-incognito` refuses while one is live (PR #566, #606), but nothing covers the reverse: a service started by an incognito launch keeps Hivemind off for every later normal session until it is stopped. The OpenCode TUI and `opencode mini` start the service on their own, so a plain `hivemind-incognito opencode` leaves one behind. A normal session then got the incognito text, which tells the agent not to mention Hivemind, so nothing told the user (checked live with OpenCode 2.5.1).

The owner chose a warning in normal launches over refusing to start the service from incognito (which the TUI's own start makes impossible anyway).

Where code runs (checked live with a probe plugin, OpenCode 2.5.1 and KiloCode 7.9.0):

- OpenCode v2 loads server plugins only in the server process (the service, or `serve --stdio` for a standalone run), never in the terminal client. Its TUI loads a package's `./tui` export in the client process, with the client's environment, and offers `ui.toast.show`. `opencode mini` and `opencode run` load no TUI plugin.
- `kilo run` loads the plugin in its own process as well as in the daemon; the KiloCode TUI loads none and does not start the daemon. KiloCode does not load `./tui`.
- OpenCode v1 (1.19.6) has no service and ran unchanged with the `./tui` export present.

Neither a service nor a client can see the other's environment portably (`/proc/<pid>/environ` is Linux-only).

## Decision

- The plugin inside a server whose pid is the one in the harness's record, and which runs incognito, writes that pid to `$XDG_STATE_HOME/hivemind/<opencode|kilo>-incognito-server` (else `~/.local/state/hivemind/`); a recorded server that is not incognito removes the marker, so a pid reused after a reboot cannot match an old one. The incognito text it gives the agent gains one sentence: the session runs in that service or daemon, every session it runs is incognito, also normal ones, so tell the user once that Hivemind stays off until `opencode service stop` / `kilo daemon stop`. The agent cannot tell a normal launch from an incognito one, so it says this in both; for the incognito user it is the same caveat the launcher prints.
- A normal launch warns when the record's pid is alive and equals the marker's: the OpenCode v2 TUI plugin (`opencode/tui.js`, root `./tui` export) shows a warning toast, skipped with `--standalone`, `--server`, `--attach` or `attach`; a KiloCode process outside the daemon (`kilo run`) prints the warning on stderr. Both look once more two seconds later, because the server loads the plugin (and leaves its marker) only when a session reaches it. A restarted service has a new pid, so a stale marker never matches.

## Consequences

- A normal OpenCode TUI or `kilo run` launch says at once why Hivemind is off and how to get it back; `opencode run`, `opencode mini`, the KiloCode TUI and other clients rely on the agent's sentence.
- The plugin writes one small file outside the harness's own folders, only in an incognito background server; nothing reaches the Hivemind server.
- The shared check lives in `opencode/background.js`, so the TUI half loads without the server module and the server module keeps a single default export.
