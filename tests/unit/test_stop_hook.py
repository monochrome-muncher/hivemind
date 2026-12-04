"""The Claude Code and Codex Stop hook and the post-compaction line (report §7 row 10)."""

import json
import os
import subprocess
from pathlib import Path

import pytest

from tests.unit.agent_plugin.common import COMPACT_LINE

PLUGIN = Path(__file__).resolve().parents[2] / "plugins" / "hivemind"
SCRIPTS = PLUGIN / "skills" / "hivemind-setup" / "scripts"
STOP = SCRIPTS / "hivemind-stop.sh"
START = SCRIPTS / "hivemind-session-start.sh"


def _env(tmp_path: Path, **extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("HIVEMIND_")}
    env.pop("XDG_RUNTIME_DIR", None)  # the host's value must not leak in
    env.pop("COPILOT_CLI", None)  # nor the flat Copilot CLI output form
    env.update(TMPDIR=str(tmp_path / "tmp"), HIVEMIND_API_KEY="hm_key", **extra)
    (tmp_path / "tmp").mkdir(exist_ok=True)
    return env


def _transcript(tmp_path: Path, tool_uses: int, *names: str) -> Path:
    path = tmp_path / "t.jsonl"
    lines = [
        json.dumps({"message": {"content": [{"type": "tool_use", "name": n, "input": {}}]}})
        for n in ("Bash",) * tool_uses + names
    ]
    path.write_text("\n".join(lines) + "\n")
    return path


def _stop(
    tmp_path: Path,
    transcript: Path | None,
    env: dict[str, str] | None = None,
    session_id: str = "s1",
    **fields: object,
) -> subprocess.CompletedProcess[str]:
    payload: dict[str, object] = {"session_id": session_id, "hook_event_name": "Stop"}
    if transcript is not None:
        payload["transcript_path"] = str(transcript)
    payload.update(fields)
    return subprocess.run(
        ["sh", str(STOP)],
        input=json.dumps(payload),
        env=env or _env(tmp_path),
        capture_output=True,
        text=True,
    )


def test_hooks_json_registers_the_stop_script() -> None:
    [stop] = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]["Stop"]
    [hook] = stop["hooks"]
    assert "skills/hivemind-setup/scripts/hivemind-stop.sh" in hook["command"]


def test_a_substantial_session_is_blocked_once_with_a_reason(tmp_path: Path) -> None:
    t = _transcript(tmp_path, 25)
    first = _stop(tmp_path, t)
    assert first.returncode == 0
    out = json.loads(first.stdout)
    assert out["decision"] == "block"
    assert "hive_write" in out["reason"] and "hive_feedback" in out["reason"]
    again = _stop(tmp_path, t)
    assert (again.returncode, again.stdout) == (0, "")
    other = _stop(tmp_path, t, session_id="s2")
    assert json.loads(other.stdout)["decision"] == "block"


def _snapshot_transcript(tmp_path: Path, tool_uses: int, *names: str) -> Path:
    """Claude Code lists every tool definition in a prompt_snapshot attachment line."""
    path = _transcript(tmp_path, tool_uses, *names)
    tools = [
        {
            "name": f"mcp__plugin_hivemind_hivemind__{t}",
            "description": "d",
            "schema": {"type": "object", "properties": {}},
            "server": "plugin:hivemind:hivemind",
        }
        for t in ("hive_write", "hive_feedback")
    ]
    snapshot = {"type": "attachment", "attachment": {"type": "prompt_snapshot", "tools": tools}}
    path.write_text(json.dumps(snapshot) + "\n" + path.read_text())
    return path


def test_tool_definitions_in_a_prompt_snapshot_are_not_calls(tmp_path: Path) -> None:
    t = _snapshot_transcript(tmp_path, 25)
    assert json.loads(_stop(tmp_path, t).stdout)["decision"] == "block"


def test_a_real_call_after_a_prompt_snapshot_keeps_it_quiet(tmp_path: Path) -> None:
    t = _snapshot_transcript(tmp_path, 25, "mcp__plugin_hivemind_hivemind__hive_write")
    out = _stop(tmp_path, t)
    assert (out.returncode, out.stdout) == (0, "")


def test_a_definition_line_does_not_add_to_the_tool_count(tmp_path: Path) -> None:
    path = _transcript(tmp_path, 4)
    deferred = {"type": "deferred_tools_record", "tools": [{"type": "tool_use", "name": "x"}]}
    snapshot = {"type": "attachment", "attachment": {"type": "prompt_snapshot", "x": "tool_use"}}
    schema = {"type": "tool_use", "name": "y", "input_schema": {"type": "object"}}
    extra = [json.dumps(d) for d in (deferred, snapshot, schema)]
    path.write_text(path.read_text() + "\n".join(extra) + "\n")
    out = _stop(tmp_path, path, env=_env(tmp_path, HIVEMIND_STOP_MIN_TOOLS="5"))
    assert (out.returncode, out.stdout) == (0, "")


def _codex_transcript(tmp_path: Path, calls: int, *mcp_names: str) -> Path:
    """A Codex rollout as Codex 0.162 writes it: each call a compact
    `response_item` of type `function_call` with its output in a separate
    `function_call_output` item; an MCP call carries the server as
    `namespace`."""
    path = tmp_path / "rollout.jsonl"
    items: list[dict[str, object]] = []
    for i in range(calls):
        items.append({"type": "function_call", "name": "exec_command", "call_id": f"c{i}"})
        items.append({"type": "function_call_output", "call_id": f"c{i}", "output": "ok"})
    for name in mcp_names:
        items.append({"type": "function_call", "name": name, "namespace": "mcp__hivemind"})
    lines = [
        json.dumps({"type": "response_item", "payload": item}, separators=(",", ":"))
        for item in items
    ]
    path.write_text("\n".join(lines) + "\n")
    return path


def test_a_substantial_codex_session_is_blocked(tmp_path: Path) -> None:
    out = _stop(tmp_path, _codex_transcript(tmp_path, 25))
    assert json.loads(out.stdout)["decision"] == "block"


@pytest.mark.parametrize("item_type", ["function_call", "custom_tool_call", "local_shell_call"])
def test_every_codex_call_item_type_counts_as_a_tool_use(tmp_path: Path, item_type: str) -> None:
    def rollout(calls: int) -> Path:
        path = tmp_path / f"{item_type}-{calls}.jsonl"
        items = [{"type": item_type, "call_id": f"c{i}"} for i in range(calls)]
        items += [{"type": f"{item_type}_output", "call_id": f"c{i}"} for i in range(calls)]
        path.write_text(
            "\n".join(json.dumps({"type": "response_item", "payload": i}) for i in items) + "\n"
        )
        return path

    blocked = _stop(tmp_path, rollout(25))
    assert json.loads(blocked.stdout)["decision"] == "block"
    quiet = _stop(tmp_path, rollout(15), session_id="s2")
    assert (quiet.returncode, quiet.stdout) == (0, "")


def test_codex_call_outputs_are_not_counted_as_calls(tmp_path: Path) -> None:
    out = _stop(tmp_path, _codex_transcript(tmp_path, 15))
    assert (out.returncode, out.stdout) == (0, "")


def test_a_codex_session_that_already_wrote_is_not_blocked(tmp_path: Path) -> None:
    out = _stop(tmp_path, _codex_transcript(tmp_path, 25, "hive_write"))
    assert (out.returncode, out.stdout) == (0, "")


def _gemini_transcript(tmp_path: Path, calls: int, *names: str) -> Path:
    """A Gemini CLI 0.63 chat log: JSONL whose model message is written again
    each time a call progresses, so every call (and its functionResponse id)
    appears several times."""
    path = tmp_path / "session.jsonl"

    def call(i: int, name: str) -> dict[str, object]:
        cid = f"{name}__{name}_17917305_{i}"
        response = {"id": cid, "name": name, "response": {"output": "ok"}}
        return {"id": cid, "name": name, "args": {}, "result": [{"functionResponse": response}]}

    tool_calls = [call(i, "run_shell_command") for i in range(calls)]
    tool_calls += [call(calls + i, n) for i, n in enumerate(names)]
    record = {"id": "m1", "type": "gemini", "content": "", "toolCalls": tool_calls}
    lines = [json.dumps({"sessionId": "s1", "kind": "main"})]
    lines += [json.dumps(record, separators=(",", ":"))] * 3
    path.write_text("\n".join(lines) + "\n")
    return path


def test_a_substantial_gemini_session_is_blocked_counting_each_call_once(tmp_path: Path) -> None:
    assert (
        json.loads(_stop(tmp_path, _gemini_transcript(tmp_path, 20)).stdout)["decision"] == "block"
    )
    short = _stop(tmp_path, _gemini_transcript(tmp_path, 10), session_id="s2")
    assert (short.returncode, short.stdout) == (0, "")


def test_a_gemini_session_that_already_wrote_is_not_blocked(tmp_path: Path) -> None:
    out = _stop(tmp_path, _gemini_transcript(tmp_path, 25, "mcp_hivemind_hive_write"))
    assert (out.returncode, out.stdout) == (0, "")


def _copilot_transcript(tmp_path: Path, calls: int, *names: str) -> Path:
    """A Copilot CLI 1.0.95 `events.jsonl`: one `tool.execution_start` event
    per call (the call also appears in the `assistant.message` that asked
    for it, as a `toolRequests` entry carrying `name`). An MCP tool is
    named `<server>-<tool>`."""
    path = tmp_path / "events.jsonl"
    lines = [json.dumps({"type": "session.start", "data": {"sessionId": "s1"}})]
    for i, name in enumerate(["bash"] * calls + list(names)):
        request = {"toolCallId": f"call_{i}", "name": name, "arguments": {}, "type": "function"}
        lines.append(json.dumps({"type": "assistant.message", "data": {"toolRequests": [request]}}))
        start = {"toolCallId": f"call_{i}", "toolName": name, "arguments": {}}
        lines.append(json.dumps({"type": "tool.execution_start", "data": start}))
        done = {"toolCallId": f"call_{i}", "success": True, "result": {"content": "ok"}}
        lines.append(json.dumps({"type": "tool.execution_complete", "data": done}))
    path.write_text("\n".join(lines) + "\n")
    return path


def test_a_substantial_copilot_session_is_blocked_counting_each_call_once(tmp_path: Path) -> None:
    out = _stop(tmp_path, _copilot_transcript(tmp_path, 20))
    assert json.loads(out.stdout)["decision"] == "block"
    short = _stop(tmp_path, _copilot_transcript(tmp_path, 19), session_id="s2")
    assert (short.returncode, short.stdout) == (0, "")


@pytest.mark.parametrize("tool", ["hivemind-hive_write", "hivemind-hive_feedback"])
def test_a_copilot_session_that_already_wrote_or_rated_is_not_blocked(
    tmp_path: Path, tool: str
) -> None:
    out = _stop(tmp_path, _copilot_transcript(tmp_path, 25, tool))
    assert (out.returncode, out.stdout) == (0, "")


def _antigravity_transcript(tmp_path: Path, calls: int, *hive_tools: str) -> Path:
    """An Antigravity CLI 1.5.3 `transcript_full.jsonl` (captured live): one
    line per step, a model step's calls in `tool_calls`, and a lazily loaded
    MCP tool called through `call_mcp_tool` with its name in `ToolName`.
    Before a call the agent may read the tool's schema file, whose path
    names the tool."""
    path = tmp_path / "transcript_full.jsonl"
    schema = "/home/u/.gemini/antigravity-cli/mcp/hivemind_hivemind/hive_feedback.json"
    steps: list[dict[str, object]] = [
        {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "hi"},
        {
            "step_index": 1,
            "source": "MODEL",
            "type": "PLANNER_RESPONSE",
            "tool_calls": [{"name": "read_file", "args": {"AbsolutePath": schema}}],
        },
    ]
    for _ in range(calls):
        call = {"name": "run_command", "args": {"CommandLine": "ls", "Cwd": "/w"}}
        steps.append({"source": "MODEL", "type": "PLANNER_RESPONSE", "tool_calls": [call, call]})
        steps.append({"source": "MODEL", "type": "GENERIC", "status": "DONE", "content": "ok"})
    for tool in hive_tools:
        args = {"Arguments": {}, "ServerName": "hivemind_hivemind", "ToolName": tool}
        call = {"name": "call_mcp_tool", "args": args}
        steps.append({"source": "MODEL", "type": "PLANNER_RESPONSE", "tool_calls": [call]})
    path.write_text("\n".join(json.dumps(s, separators=(",", ":")) for s in steps) + "\n")
    return path


def _antigravity_stop(
    tmp_path: Path,
    transcript: Path,
    env: dict[str, str] | None = None,
    cid: str = "c1",
    **extra: object,
) -> subprocess.CompletedProcess[str]:
    """Antigravity's Stop input is camelCase, and its hooks never see the
    plugin's key: the plugin hook passes --antigravity instead."""
    payload = {
        "conversationId": cid,
        "transcriptPath": str(transcript),
        "executionNum": 0,
        "terminationReason": "NO_TOOL_CALL",
        "fullyIdle": True,
        **extra,
    }
    if env is None:
        env = _env(tmp_path)
        env.pop("HIVEMIND_API_KEY")
    return subprocess.run(
        ["sh", str(STOP), "--antigravity"],
        input=json.dumps(payload),
        env=env,
        capture_output=True,
        text=True,
    )


def test_a_substantial_antigravity_session_is_blocked_once(tmp_path: Path) -> None:
    # 10 steps of two calls each, plus the schema read: 21 calls.
    out = _antigravity_stop(tmp_path, _antigravity_transcript(tmp_path, 10))
    assert json.loads(out.stdout)["decision"] == "block"
    again = _antigravity_stop(tmp_path, _antigravity_transcript(tmp_path, 10))
    assert (again.returncode, again.stdout) == (0, "")
    short = _antigravity_stop(tmp_path, _antigravity_transcript(tmp_path, 9), cid="c2")
    assert (short.returncode, short.stdout) == (0, "")


def test_an_antigravity_continuation_never_blocks(tmp_path: Path) -> None:
    """Antigravity 1.5.9 marks a turn a Stop hook kept going with
    continuationActive, not stop_hook_active."""
    transcript = _antigravity_transcript(tmp_path, 10)
    out = _antigravity_stop(tmp_path, transcript, continuationActive=True)
    assert (out.returncode, out.stdout) == (0, "")


@pytest.mark.parametrize("tool", ["hive_write", "hive_feedback"])
def test_an_antigravity_session_that_wrote_or_rated_is_not_blocked(
    tmp_path: Path, tool: str
) -> None:
    out = _antigravity_stop(tmp_path, _antigravity_transcript(tmp_path, 15, tool))
    assert (out.returncode, out.stdout) == (0, "")


def test_reading_a_tool_schema_is_not_calling_the_tool(tmp_path: Path) -> None:
    # The schema read names hive_feedback.json; only a real call keeps it quiet.
    out = _antigravity_stop(tmp_path, _antigravity_transcript(tmp_path, 15))
    assert json.loads(out.stdout)["decision"] == "block"


def test_without_the_flag_an_antigravity_session_needs_the_key(tmp_path: Path) -> None:
    env = _env(tmp_path)
    env.pop("HIVEMIND_API_KEY")
    transcript = _antigravity_transcript(tmp_path, 15)
    payload = {"conversationId": "c1", "transcriptPath": str(transcript)}
    out = subprocess.run(
        ["sh", str(STOP)], input=json.dumps(payload), env=env, capture_output=True, text=True
    )
    assert (out.returncode, out.stdout) == (0, "")


def test_antigravity_incognito_never_blocks(tmp_path: Path) -> None:
    env = _env(tmp_path, HIVEMIND_INCOGNITO="1")
    env.pop("HIVEMIND_API_KEY")
    out = _antigravity_stop(tmp_path, _antigravity_transcript(tmp_path, 15), env=env)
    assert (out.returncode, out.stdout) == (0, "")


JUNIE_SID = "session-261108-043543-1i6y"


def _junie_session(
    tmp_path: Path, calls: int, *names: str, sid: str = JUNIE_SID
) -> tuple[Path, dict[str, str]]:
    """A Junie 26.9.7 session: `$HOME/.junie/sessions/<id>/events.jsonl`, one
    `<X>BlockUpdatedEvent` line with `IN_PROGRESS` and one with `COMPLETED`
    per tool use (X: `Terminal`, `Mcp`; an MCP call carries
    `toolName: <server>/<tool>`), and a final `ResultBlockUpdatedEvent` with
    no status. Returns the file and an environment whose HOME holds it."""
    home = tmp_path / "home"
    path = home / ".junie" / "sessions" / sid / "events.jsonl"
    path.parent.mkdir(parents=True)

    def event(kind: str, status: str | None, **agent: str) -> str:
        body: dict[str, object] = {"kind": kind, "agent": {"id": "a"}, "stepId": "4ce1", **agent}
        if status:
            body["status"] = status
        line = {
            "kind": "SessionA2uxEvent",
            "event": {"state": "IN_PROGRESS", "agentEvent": body},
            "timestampMs": 1794112548502,
        }
        return json.dumps(line, separators=(",", ":"))

    lines = []
    for name in ["Terminal"] * calls + list(names):
        mcp = name != "Terminal"
        kind = "McpBlockUpdatedEvent" if mcp else "TerminalBlockUpdatedEvent"
        extra = {"toolName": f"hivemind/{name}"} if mcp else {"command": "ls"}
        lines.append(event(kind, "IN_PROGRESS", **extra))
        lines.append(event(kind, "COMPLETED", **extra))
    lines.append(event("ResultBlockUpdatedEvent", None))
    path.write_text("\n".join(lines) + "\n")
    return path, _env(tmp_path, HOME=str(home))


def _junie_stop(
    tmp_path: Path, env: dict[str, str], sid: str = JUNIE_SID
) -> subprocess.CompletedProcess[str]:
    """Junie's Stop input: no `transcript_path`, but a `project_path`."""
    payload = {
        "hook_event_name": "Stop",
        "session_id": sid,
        "cwd": str(tmp_path / "home" / ".junie"),
        "project_path": str(tmp_path / "project"),
        "stop_hook_active": False,
        "last_assistant_message": "done",
    }
    return subprocess.run(
        ["sh", str(STOP)], input=json.dumps(payload), env=env, capture_output=True, text=True
    )


def test_a_substantial_junie_session_is_blocked_counting_each_call_once(tmp_path: Path) -> None:
    _, env = _junie_session(tmp_path, 20)
    first = _junie_stop(tmp_path, env)
    assert first.returncode == 0
    assert json.loads(first.stdout)["decision"] == "block"
    assert (_junie_stop(tmp_path, env).stdout) == ""  # once per session
    # 19 calls are 38 BlockUpdatedEvent lines: the IN_PROGRESS ones do not count.
    short_sid = "session-short"
    _, env = _junie_session(tmp_path / "s2", 19, sid=short_sid)
    short = _junie_stop(tmp_path / "s2", env, sid=short_sid)
    assert (short.returncode, short.stdout) == (0, "")


def test_a_junie_session_that_wrote_but_did_not_read_is_not_blocked(tmp_path: Path) -> None:
    _, env = _junie_session(tmp_path, 25, "hive_write")
    out = _junie_stop(tmp_path, env)
    assert (out.returncode, out.stdout) == (0, "")


def test_a_junie_session_that_wrote_and_read_without_rating_is_blocked(tmp_path: Path) -> None:
    _, env = _junie_session(tmp_path, 25, "hive_write", "hive_search")
    assert json.loads(_junie_stop(tmp_path, env).stdout)["decision"] == "block"
    _, env = _junie_session(tmp_path / "s2", 25, "hive_write", "hive_get", "hive_feedback")
    assert _junie_stop(tmp_path / "s2", env).stdout == ""


def test_a_junie_session_with_no_log_fails_open(tmp_path: Path) -> None:
    env = _env(tmp_path, HOME=str(tmp_path / "empty-home"))
    out = _junie_stop(tmp_path, env)
    assert (out.returncode, out.stdout) == (0, "")
    # A directory where the log should be is not a readable regular file.
    (tmp_path / "home" / ".junie" / "sessions" / JUNIE_SID / "events.jsonl").mkdir(parents=True)
    out = _junie_stop(tmp_path, _env(tmp_path, HOME=str(tmp_path / "home")))
    assert (out.returncode, out.stdout) == (0, "")


def test_a_short_session_is_not_blocked(tmp_path: Path) -> None:
    out = _stop(tmp_path, _transcript(tmp_path, 5))
    assert (out.returncode, out.stdout) == (0, "")


@pytest.mark.parametrize(
    "tool", ["mcp__hivemind__hive_write", "mcp__plugin_hivemind_hivemind__hive_feedback"]
)
def test_a_session_that_already_wrote_or_rated_is_not_blocked(tmp_path: Path, tool: str) -> None:
    out = _stop(tmp_path, _transcript(tmp_path, 30, tool))
    assert (out.returncode, out.stdout) == (0, "")


@pytest.mark.parametrize("read", ["mcp__hivemind__hive_search", "mcp__hivemind__hive_get"])
def test_a_session_that_wrote_but_never_rated_after_reading_is_blocked(
    tmp_path: Path, read: str
) -> None:
    t = _transcript(tmp_path, 30, read, "mcp__hivemind__hive_write")
    assert json.loads(_stop(tmp_path, t).stdout)["decision"] == "block"


def test_a_session_that_read_and_rated_is_not_blocked_even_if_it_wrote(tmp_path: Path) -> None:
    names = ("mcp__hivemind__hive_search", "mcp__hivemind__hive_write")
    for i, extra in enumerate(((), names)):
        t = _transcript(tmp_path, 30, *extra, "mcp__hivemind__hive_feedback")
        out = _stop(tmp_path, t, session_id=f"r{i}")
        assert (out.returncode, out.stdout) == (0, "")


def test_searching_alone_does_not_count_as_contributing(tmp_path: Path) -> None:
    t = _transcript(tmp_path, 30, "mcp__hivemind__hive_search")
    assert json.loads(_stop(tmp_path, t).stdout)["decision"] == "block"


def test_stop_hook_active_never_blocks(tmp_path: Path) -> None:
    out = _stop(tmp_path, _transcript(tmp_path, 30), stop_hook_active=True)
    assert (out.returncode, out.stdout) == (0, "")


@pytest.mark.parametrize("value", ["1", "true", "YES", "on"])
def test_incognito_never_blocks(tmp_path: Path, value: str) -> None:
    env = _env(tmp_path, HIVEMIND_INCOGNITO=value)
    out = _stop(tmp_path, _transcript(tmp_path, 30), env)
    assert (out.returncode, out.stdout) == (0, "")


def test_an_unconfigured_session_never_blocks(tmp_path: Path) -> None:
    env = _env(tmp_path)
    del env["HIVEMIND_API_KEY"]
    out = _stop(tmp_path, _transcript(tmp_path, 30), env)
    assert (out.returncode, out.stdout) == (0, "")


def test_the_threshold_is_tunable(tmp_path: Path) -> None:
    env = _env(tmp_path, HIVEMIND_STOP_MIN_TOOLS="3")
    assert json.loads(_stop(tmp_path, _transcript(tmp_path, 4), env).stdout)["decision"] == "block"


@pytest.mark.parametrize("stdin", ["", "not json", "{", '{"session_id": "s"}'])
def test_garbage_or_missing_input_fails_open(tmp_path: Path, stdin: str) -> None:
    out = subprocess.run(
        ["sh", str(STOP)], input=stdin, env=_env(tmp_path), capture_output=True, text=True
    )
    assert (out.returncode, out.stdout) == (0, "")


def test_a_missing_transcript_fails_open(tmp_path: Path) -> None:
    out = _stop(tmp_path, tmp_path / "nope.jsonl")
    assert (out.returncode, out.stdout) == (0, "")


def test_an_unwritable_state_dir_fails_open(tmp_path: Path) -> None:
    env = _env(tmp_path)
    blocker = tmp_path / "file"
    blocker.write_text("")
    env["TMPDIR"] = str(blocker)  # a file, so mkdir -p under it fails
    out = _stop(tmp_path, _transcript(tmp_path, 30), env)
    assert (out.returncode, out.stdout) == (0, "")


def _marker_dir(tmp_path: Path) -> Path:
    return tmp_path / "tmp" / f"hivemind-stop-reminder-{os.getuid()}"


def _markers(folder: Path) -> list[Path]:
    return [p for p in folder.iterdir() if p.is_file()]


def test_the_marker_folder_is_per_user_and_private(tmp_path: Path) -> None:
    assert json.loads(_stop(tmp_path, _transcript(tmp_path, 25)).stdout)["decision"] == "block"
    folder = _marker_dir(tmp_path)
    [marker] = _markers(folder)
    assert folder.stat().st_mode & 0o777 == 0o700
    assert marker.stat().st_mode & 0o077 == 0
    assert not (tmp_path / "tmp" / "hivemind-stop-reminder").exists()


def test_xdg_runtime_dir_holds_the_marker_when_it_is_ours(tmp_path: Path) -> None:
    runtime = tmp_path / "run"
    runtime.mkdir(mode=0o700)
    env = _env(tmp_path, XDG_RUNTIME_DIR=str(runtime))
    assert json.loads(_stop(tmp_path, _transcript(tmp_path, 25), env).stdout)["decision"] == "block"
    assert len(_markers(runtime / "hivemind-stop-reminder")) == 1
    assert (runtime / "hivemind-stop-reminder").stat().st_mode & 0o777 == 0o700
    assert not _marker_dir(tmp_path).exists()


def test_an_unusable_xdg_runtime_dir_falls_back_to_tmpdir(tmp_path: Path) -> None:
    env = _env(tmp_path, XDG_RUNTIME_DIR=str(tmp_path / "missing"))
    assert json.loads(_stop(tmp_path, _transcript(tmp_path, 25), env).stdout)["decision"] == "block"
    assert len(_markers(_marker_dir(tmp_path))) == 1


def test_a_group_or_other_writable_marker_folder_is_refused(tmp_path: Path) -> None:
    _env(tmp_path)
    folder = _marker_dir(tmp_path)
    folder.mkdir()
    folder.chmod(0o777)
    out = _stop(tmp_path, _transcript(tmp_path, 25))
    assert (out.returncode, out.stdout) == (0, "")
    assert list(folder.iterdir()) == []


def test_a_symlinked_marker_folder_is_refused(tmp_path: Path) -> None:
    _env(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir(mode=0o700)
    _marker_dir(tmp_path).symlink_to(elsewhere)
    out = _stop(tmp_path, _transcript(tmp_path, 25))
    assert (out.returncode, out.stdout) == (0, "")
    assert list(elsewhere.iterdir()) == []


def _start(tmp_path: Path, stdin: str, **extra: str) -> str:
    out = subprocess.run(
        ["sh", str(START)],
        input=stdin,
        env=_env(tmp_path, **extra),
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(out.stdout)["hookSpecificOutput"]["additionalContext"]


@pytest.mark.parametrize("extra", [{}, {"HIVEMIND_INCOGNITO": "1"}])
def test_copilot_cli_gets_a_flat_additional_context(tmp_path: Path, extra: dict[str, str]) -> None:
    """Copilot CLI 1.0.95 reads only a top-level `additionalContext` and drops
    `hookSpecificOutput`; it sets COPILOT_CLI=1 for its hooks (checked live)."""
    out = subprocess.run(
        ["sh", str(START)],
        input='{"hook_event_name":"SessionStart","source":"new"}',
        env=_env(tmp_path, COPILOT_CLI="1", **extra),
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(out.stdout)
    assert list(payload) == ["additionalContext"]
    assert payload["additionalContext"].startswith("HIVEMIND:")
    assert ("incognito" in payload["additionalContext"]) == bool(extra)


def test_only_the_compact_source_gets_the_post_compaction_line(tmp_path: Path) -> None:
    assert COMPACT_LINE
    line = COMPACT_LINE.group(1)
    compact = _start(tmp_path, '{"hook_event_name":"SessionStart","source":"compact"}')
    assert line in compact and "hive_write" in compact and "hive_feedback" in compact
    for source in ("startup", "resume", "clear", "fork"):
        text = _start(tmp_path, json.dumps({"source": source}))
        assert line not in text and "compacted" not in text
    assert line not in _start(tmp_path, "")


def test_incognito_compact_stays_incognito(tmp_path: Path) -> None:
    assert COMPACT_LINE
    text = _start(tmp_path, '{"source":"compact"}', HIVEMIND_INCOGNITO="1")
    assert "incognito" in text and COMPACT_LINE.group(1) not in text and "compacted" not in text


def _cursor_transcript(tmp_path: Path, shell_calls: int, *hive: str, lookups: str = "") -> Path:
    """A Cursor CLI 2026.11.05 transcript: Claude-like `tool_use` records; a
    Hivemind call is `CallDynamicTool` (signed in) or `CallMcpTool` (local
    model) with `toolName`, and a `GetDynamicTools` lookup names a tool too."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "cursor.jsonl"

    def line(*content: dict[str, object]) -> str:
        return json.dumps({"role": "assistant", "message": {"content": list(content)}})

    shell = {"type": "tool_use", "name": "Shell", "input": {"command": "ls"}}
    lines = [line(shell) for _ in range(shell_calls)]
    if lookups:
        lookup = {"namespace": "hivemind", "toolName": lookups}
        lines.append(line({"type": "tool_use", "name": "GetDynamicTools", "input": lookup}))
    for i, tool in enumerate(hive):
        name, where = ("CallDynamicTool", "namespace") if i % 2 == 0 else ("CallMcpTool", "server")
        call = {where: "hivemind", "toolName": tool, "arguments": {}}
        lines.append(line({"type": "tool_use", "name": name, "input": call}))
    lines.append(json.dumps({"type": "turn_ended", "status": "success"}))
    path.write_text("\n".join(lines) + "\n")
    return path


def _cursor_stop(
    tmp_path: Path, transcript: Path, loop_count: int = 0, sid: str = "c1"
) -> subprocess.CompletedProcess[str]:
    payload = {
        "conversation_id": sid,
        "session_id": sid,
        "hook_event_name": "stop",
        "status": "completed",
        "loop_count": loop_count,
        "cursor_version": "2026.11.05-86047df",
        "transcript_path": str(transcript),
    }
    return subprocess.run(
        ["sh", str(STOP), "--cursor"],
        input=json.dumps(payload),
        env=_env(tmp_path),
        capture_output=True,
        text=True,
    )


def test_a_substantial_cursor_session_gets_one_followup_message(tmp_path: Path) -> None:
    transcript = _cursor_transcript(tmp_path, 20)
    first = _cursor_stop(tmp_path, transcript)
    assert first.returncode == 0
    assert set(json.loads(first.stdout)) == {"followup_message"}
    assert json.loads(first.stdout)["followup_message"].startswith("HIVEMIND: before finishing")
    assert _cursor_stop(tmp_path, transcript).stdout == ""  # once per session
    short = _cursor_stop(tmp_path, _cursor_transcript(tmp_path / "s2", 19), sid="c2")
    assert (short.returncode, short.stdout) == (0, "")


def test_a_cursor_stop_after_a_followup_is_left_alone(tmp_path: Path) -> None:
    out = _cursor_stop(tmp_path, _cursor_transcript(tmp_path, 30), loop_count=1)
    assert (out.returncode, out.stdout) == (0, "")


def test_cursor_hivemind_calls_are_read_from_the_call_records(tmp_path: Path) -> None:
    wrote = _cursor_stop(tmp_path, _cursor_transcript(tmp_path, 25, "hive_write"), sid="w")
    assert wrote.stdout == ""
    rated = _cursor_transcript(tmp_path / "r", 25, "hive_search", "hive_feedback")
    assert _cursor_stop(tmp_path, rated, sid="r").stdout == ""
    unrated = _cursor_transcript(tmp_path / "u", 25, "hive_write", "hive_get")
    assert "followup_message" in json.loads(_cursor_stop(tmp_path, unrated, sid="u").stdout)
    # Looking a tool up is not calling it.
    looked = _cursor_transcript(tmp_path / "l", 25, lookups="hive_write")
    assert "followup_message" in json.loads(_cursor_stop(tmp_path, looked, sid="l").stdout)


def test_without_the_cursor_argument_the_claude_shape_stays(tmp_path: Path) -> None:
    out = _stop(tmp_path, _cursor_transcript(tmp_path, 20), loop_count=0)
    assert json.loads(out.stdout)["decision"] == "block"
