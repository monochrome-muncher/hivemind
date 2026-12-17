"""A background server an incognito launch started (ADR 0210).

The OpenCode v2 service and the KiloCode daemon keep the environment of the
launch that started them. The plugin inside an incognito one marks itself
and tells the agent; normal launches that join it warn.
"""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.unit.agent_plugin.common import INCOGNITO_TEXT, OPENCODE_PLUGIN, PLUGIN, ROOT, needs_node

TUI_PLUGIN = PLUGIN / "opencode" / "tui.js"

# Runs the plugin as the process the record names when AS_SERVER is set,
# then prints the reminder the agent would get.
_SERVER_SCRIPT = """
import { mkdirSync, writeFileSync } from "node:fs"
import { dirname, join } from "node:path"
const record = join(process.env.XDG_STATE_HOME, ...(process.env.KILO === "1" ? ["kilo", "daemon.json"] : ["opencode", "service.json"]))
if (process.env.AS_SERVER) {
  mkdirSync(dirname(record), { recursive: true })
  writeFileSync(record, JSON.stringify({ pid: process.pid }))
}
const hooks = await (await import(process.argv[1])).default.server({})
const out = { system: [] }
await hooks["experimental.chat.system.transform"]({ model: {} }, out)
console.log(JSON.stringify({ pid: process.pid, system: out.system }))
"""

_TUI_SCRIPT = """
const toasts = []
process.argv.push(...JSON.parse(process.env.ARGS ?? "[]"))
await (await import(process.argv[1])).default.setup({ ui: { toast: { show: (t) => toasts.push(t) } } })
console.log(JSON.stringify(toasts))
"""


def _run(script: str, module: Path, state: Path, **env: str) -> subprocess.CompletedProcess[str]:
    clean = {k: v for k, v in os.environ.items() if not k.startswith("HIVEMIND_") and k != "KILO"}
    return subprocess.run(
        ["node", "--input-type=module", "-e", script, module.as_uri()],
        env={**clean, "XDG_STATE_HOME": str(state), **env},
        capture_output=True,
        text=True,
        check=True,
    )


@pytest.fixture
def server_pid() -> Iterator[int]:
    """A live process standing in for the background server."""
    proc = subprocess.Popen(["sleep", "60"])
    yield proc.pid
    proc.kill()
    proc.wait()


def _background(state: Path, harness: str, pid: int, marker: int | None) -> None:
    record = state / harness / ("daemon.json" if harness == "kilo" else "service.json")
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({"pid": pid, "url": "http://127.0.0.1:49374"}))
    if marker is not None:
        (state / "hivemind").mkdir()
        (state / "hivemind" / f"{harness}-incognito-server").write_text(f"{marker}\n")


@needs_node
@pytest.mark.parametrize(
    ("kilo", "label", "stop"),
    [
        ({}, "OpenCode background service", "opencode service stop"),
        ({"KILO": "1"}, "KiloCode daemon", "kilo daemon stop"),
    ],
)
def test_an_incognito_background_server_marks_itself_and_tells_the_agent(
    tmp_path: Path, kilo: dict[str, str], label: str, stop: str
) -> None:
    r = json.loads(
        _run(
            _SERVER_SCRIPT, OPENCODE_PLUGIN, tmp_path, AS_SERVER="1", HIVEMIND_INCOGNITO="1", **kilo
        ).stdout
    )
    [text] = r["system"]
    assert text.startswith(INCOGNITO_TEXT)
    assert f"This session runs in the {label}, which an incognito session started" in text
    assert f"`{stop}`" in text
    name = "kilo" if kilo else "opencode"
    assert (tmp_path / "hivemind" / f"{name}-incognito-server").read_text() == f"{r['pid']}\n"


_V2_SERVER_SCRIPT = """
import { mkdirSync, writeFileSync } from "node:fs"
import { join } from "node:path"
const record = join(process.env.XDG_STATE_HOME, "opencode", "service.json")
mkdirSync(join(process.env.XDG_STATE_HOME, "opencode"), { recursive: true })
writeFileSync(record, JSON.stringify({ pid: process.pid }))
let context
const ctx = { session: { hook: async (name, cb) => { context = cb } } }
await (await import(process.argv[1])).default.setup(ctx)
const event = { sessionID: "s1", system: [] }
await context(event)
console.log(JSON.stringify({ pid: process.pid, system: event.system.map((p) => p.text) }))
"""


@needs_node
def test_the_v2_service_marks_itself_and_tells_the_agent(tmp_path: Path) -> None:
    r = json.loads(
        _run(_V2_SERVER_SCRIPT, OPENCODE_PLUGIN, tmp_path, HIVEMIND_INCOGNITO="1").stdout
    )
    [text] = r["system"]
    assert text.startswith(INCOGNITO_TEXT)
    assert "This session runs in the OpenCode background service" in text
    assert (tmp_path / "hivemind" / "opencode-incognito-server").read_text() == f"{r['pid']}\n"


@needs_node
def test_a_normal_background_server_clears_an_old_marker(tmp_path: Path) -> None:
    (tmp_path / "hivemind").mkdir()
    (tmp_path / "hivemind" / "opencode-incognito-server").write_text("4242\n")
    r = json.loads(
        _run(_SERVER_SCRIPT, OPENCODE_PLUGIN, tmp_path, AS_SERVER="1", HIVEMIND_API_KEY="k").stdout
    )
    assert "incognito" not in r["system"][0]
    assert not (tmp_path / "hivemind" / "opencode-incognito-server").exists()


@needs_node
def test_an_incognito_session_outside_the_service_gets_the_plain_text(tmp_path: Path) -> None:
    r = json.loads(_run(_SERVER_SCRIPT, OPENCODE_PLUGIN, tmp_path, HIVEMIND_INCOGNITO="1").stdout)
    assert r["system"] == [INCOGNITO_TEXT]
    assert not (tmp_path / "hivemind").exists()


@needs_node
def test_the_tui_warns_when_the_live_service_was_started_incognito(
    tmp_path: Path, server_pid: int
) -> None:
    _background(tmp_path, "opencode", server_pid, marker=server_pid)
    [toast] = json.loads(_run(_TUI_SCRIPT, TUI_PLUGIN, tmp_path, HIVEMIND_API_KEY="k").stdout)
    assert toast["variant"] == "warning"
    assert (
        f"OpenCode background service (pid {server_pid}) was started by an incognito session"
        in toast["message"]
    )
    assert "`opencode service stop`" in toast["message"]


@needs_node
@pytest.mark.parametrize(
    ("marker", "env", "args"),
    [
        (None, {}, []),  # no incognito launch started it
        (1, {}, []),  # marker left by an earlier service
        ("same", {"HIVEMIND_INCOGNITO": "1"}, []),  # this launch is incognito too
        ("same", {}, ["--standalone"]),  # private server
        ("same", {}, ["--server=http://elsewhere"]),
        ("same", {}, ["attach", "http://elsewhere"]),
    ],
)
def test_the_tui_stays_quiet_otherwise(
    tmp_path: Path, server_pid: int, marker: object, env: dict[str, str], args: list[str]
) -> None:
    _background(tmp_path, "opencode", server_pid, marker=server_pid if marker == "same" else marker)
    out = _run(_TUI_SCRIPT, TUI_PLUGIN, tmp_path, ARGS=json.dumps(args), **env).stdout
    assert json.loads(out) == []


_TUI_LATE_MARKER_SCRIPT = """
import { writeFileSync, mkdirSync } from "node:fs"
import { join } from "node:path"
const toasts = []
await (await import(process.argv[1])).default.setup({ ui: { toast: { show: (t) => toasts.push(t) } } })
mkdirSync(join(process.env.XDG_STATE_HOME, "hivemind"))
writeFileSync(join(process.env.XDG_STATE_HOME, "hivemind", "opencode-incognito-server"), process.env.SERVICE_PID)
await new Promise((r) => setTimeout(r, 2500))
console.log(JSON.stringify(toasts))
"""


@needs_node
def test_the_tui_warns_when_the_service_marks_itself_just_after_it_starts(
    tmp_path: Path, server_pid: int
) -> None:
    _background(tmp_path, "opencode", server_pid, marker=None)
    out = _run(_TUI_LATE_MARKER_SCRIPT, TUI_PLUGIN, tmp_path, SERVICE_PID=str(server_pid)).stdout
    assert len(json.loads(out)) == 1


@needs_node
def test_the_tui_ignores_a_dead_service(tmp_path: Path) -> None:
    proc = subprocess.Popen(["true"])
    proc.wait()
    _background(tmp_path, "opencode", proc.pid, marker=proc.pid)
    assert json.loads(_run(_TUI_SCRIPT, TUI_PLUGIN, tmp_path).stdout) == []


@needs_node
def test_a_kilocode_launch_warns_on_stderr_when_its_daemon_was_started_incognito(
    tmp_path: Path, server_pid: int
) -> None:
    _background(tmp_path, "kilo", server_pid, marker=server_pid)
    r = _run(_SERVER_SCRIPT, OPENCODE_PLUGIN, tmp_path, KILO="1", HIVEMIND_API_KEY="k")
    assert (
        f"hivemind: The KiloCode daemon (pid {server_pid}) was started by an incognito session"
        in r.stderr
    )
    assert "`kilo daemon stop`" in r.stderr
    assert "incognito" not in json.loads(r.stdout)["system"][0]


_LATE_MARKER_SCRIPT = """
import { mkdirSync, writeFileSync } from "node:fs"
import { join } from "node:path"
await (await import(process.argv[1])).default.server({})
const dir = join(process.env.XDG_STATE_HOME, "hivemind")
mkdirSync(dir)
writeFileSync(join(dir, "kilo-incognito-server"), process.env.DAEMON_PID)
await new Promise((r) => setTimeout(r, 2500))
"""


@needs_node
def test_a_kilocode_launch_warns_when_the_daemon_marks_itself_after_the_launch_started(
    tmp_path: Path, server_pid: int
) -> None:
    # The daemon loads the plugin only when the launch's session reaches it.
    _background(tmp_path, "kilo", server_pid, marker=None)
    r = _run(
        _LATE_MARKER_SCRIPT,
        OPENCODE_PLUGIN,
        tmp_path,
        KILO="1",
        HIVEMIND_API_KEY="k",
        DAEMON_PID=str(server_pid),
    )
    assert r.stderr.count(f"The KiloCode daemon (pid {server_pid})") == 1


@needs_node
def test_an_opencode_server_process_never_warns_on_stderr(tmp_path: Path, server_pid: int) -> None:
    # OpenCode v2 loads server plugins only in a server; a standalone one is
    # not affected by the service, so only the TUI half warns.
    _background(tmp_path, "opencode", server_pid, marker=server_pid)
    assert _run(_SERVER_SCRIPT, OPENCODE_PLUGIN, tmp_path, HIVEMIND_API_KEY="k").stderr == ""


def test_the_root_package_exports_the_tui_half() -> None:
    pkg = json.loads((ROOT / "package.json").read_text())
    assert (ROOT / pkg["exports"]["./tui"]).resolve() == TUI_PLUGIN.resolve()
    assert any(TUI_PLUGIN.relative_to(ROOT).as_posix().startswith(f) for f in pkg["files"])
