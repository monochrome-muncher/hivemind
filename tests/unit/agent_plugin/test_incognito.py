"""Incognito sessions (ADR 0035) across the plugin's harnesses."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.unit.agent_plugin.common import (
    HOOK,
    INCOGNITO_TEXT,
    LAUNCHER,
    PLUGIN,
    SETUP_REFS,
    STAY_AWARE_CORE,
    _fake_harness,
    _launch,
    _load_hermes_plugin,
    _pi_extension_text,
)


@pytest.mark.parametrize("value", ["1", "true", "YES", "on"])
def test_the_hook_goes_incognito(value: str) -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("HIVEMIND_")}
    env.update(HIVEMIND_INCOGNITO=value, HIVEMIND_API_KEY="hm_secret_value")
    out = subprocess.run(
        ["sh", str(HOOK)],
        env=env,
        stdin=subprocess.DEVNULL,  # the hook reads stdin when it is not a TTY
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(out.stdout)["hookSpecificOutput"]["additionalContext"] == INCOGNITO_TEXT
    assert "hm_secret_value" not in out.stdout


def test_the_hook_ignores_a_false_incognito_value() -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("HIVEMIND_")}
    env["HIVEMIND_INCOGNITO"] = "0"
    out = subprocess.run(
        ["sh", str(HOOK)],
        env=env,
        stdin=subprocess.DEVNULL,  # the hook reads stdin when it is not a TTY
        capture_output=True,
        text=True,
        check=True,
    )
    assert STAY_AWARE_CORE in out.stdout


def test_the_hermes_section_goes_incognito(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HIVEMIND_INCOGNITO", "1")
    assert _load_hermes_plugin()._hivemind_section() == INCOGNITO_TEXT


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
@pytest.mark.parametrize("with_key", [True, False], ids=["key-set", "no-key"])
def test_the_pi_section_goes_incognito(with_key: bool) -> None:
    assert _pi_extension_text(with_key=with_key, HIVEMIND_INCOGNITO="true") == INCOGNITO_TEXT


def test_launcher_denies_the_server_in_claude_code(tmp_path: Path) -> None:
    env = _fake_harness(tmp_path, "claude")
    env["HIVEMIND_MCP_URL"] = "https://hm.example/mcp"
    lines = _launch(tmp_path, env, "claude", "--resume")
    assert lines[0] == "INCOGNITO=1"
    settings = json.loads(lines[lines.index("--settings") + 1])
    assert {"serverUrl": "https://hm.example/mcp"} in settings["deniedMcpServers"]
    # A plugin's server registers under "plugin:<plugin>:<server>".
    assert {"serverName": "hivemind"} in settings["deniedMcpServers"]
    assert {"serverName": "plugin:hivemind:hivemind"} in settings["deniedMcpServers"]
    assert lines[-1] == "--resume"


def _claude_printer(tmp_path: Path) -> dict[str, str]:
    env = _fake_harness(tmp_path, "claude")
    (tmp_path / "bin" / "claude").write_text(
        '#!/bin/sh\nprintf "%s\\n" "KEY=${HIVEMIND_API_KEY:-unset}" "URL=${HIVEMIND_MCP_URL:-unset}" "$@"\n'
    )
    return env


def test_launcher_denies_every_hivemind_call_in_antigravity(tmp_path: Path) -> None:
    """Antigravity has no per-session switch for a plugin; a session-only
    permission rule refuses every call to the plugin's server."""
    env = _fake_harness(tmp_path, "agy")
    lines = _launch(tmp_path, env, "agy", "-p", "hi")
    assert lines[0] == "INCOGNITO=1"
    settings = json.loads(lines[lines.index("--settings") + 1])
    assert settings == {"permissions": {"deny": ["mcp(hivemind_hivemind/*)"]}}
    assert lines[-2:] == ["-p", "hi"]


def test_launcher_unsets_the_antigravity_key_and_url_and_notes_what_still_loads(
    tmp_path: Path,
) -> None:
    env = _fake_harness(tmp_path, "agy")
    (tmp_path / "bin" / "agy").write_text(
        '#!/bin/sh\nprintf "%s\\n" "KEY=${HIVEMIND_API_KEY:-unset}" "URL=${HIVEMIND_MCP_URL:-unset}"\n'
    )
    env.update(HIVEMIND_API_KEY="hm_x", HIVEMIND_MCP_URL="https://hm.example/mcp")
    out = _run_launcher(tmp_path, env, "agy")
    assert out.stdout.splitlines() == ["KEY=unset", "URL=unset"]
    assert "still connects at startup" in out.stderr


def _junie_env(tmp_path: Path) -> dict[str, str]:
    env = _fake_harness(tmp_path, "junie")
    (tmp_path / ".junie").mkdir()
    return env


def test_launcher_runs_junie_without_extra_mcp_folders(tmp_path: Path) -> None:
    env = _junie_env(tmp_path)
    (tmp_path / ".junie" / "config.json").write_text('{"other": 1}')
    lines = _launch(tmp_path, env, "junie", "task")
    assert "--mcp-default-locations=false" in lines
    assert lines[-1] == "task"


@pytest.mark.parametrize(
    "case",
    [
        "env-locations",
        "env-config",
        "env-proxy",
        "flag",
        "flag-equals",
        "config-flag",
        "setting",
        "escaped-setting",
    ],
)
def test_launcher_refuses_junie_reading_extra_mcp_folders(tmp_path: Path, case: str) -> None:
    env = _junie_env(tmp_path)
    args: tuple[str, ...] = ()
    if case == "env-locations":
        env["JUNIE_MCP_LOCATIONS"] = str(tmp_path)
    elif case == "env-config":
        env["JUNIE_CONFIG_LOCATION"] = str(tmp_path)
    elif case == "env-proxy":
        env["JUNIE_PROXY_CONFIG"] = str(tmp_path)
    elif case == "flag":
        args = ("--mcp-location", str(tmp_path))
    elif case == "flag-equals":
        args = (f"--mcp-location={tmp_path}",)
    elif case == "config-flag":
        args = ("--config-location", str(tmp_path))
    elif case == "escaped-setting":
        (tmp_path / ".junie" / "config.json").write_text(r'{"mcp\u002dlocations": ["/x"]}')
    else:
        (tmp_path / ".junie" / "config.json").write_text('{"mcp-locations": ["/x"]}')
    out = _run_launcher(tmp_path, env, "junie", *args)
    assert out.returncode == 1
    assert out.stdout == ""
    assert "would not be incognito" in out.stderr


@pytest.mark.parametrize("config", ['{"mcp-locations": ["/x"]}', r'{"\u006dcp-locations": ["/x"]}'])
def test_launcher_refuses_junie_with_a_project_mcp_locations_setting(
    tmp_path: Path, config: str
) -> None:
    env = _junie_env(tmp_path)
    project = tmp_path / "proj"
    (project / ".junie").mkdir(parents=True)
    (project / ".junie" / "config.json").write_text(config)
    out = _run_launcher(tmp_path, env, "junie", "--project", str(project))
    assert out.returncode == 1
    assert "would not be incognito" in out.stderr


@pytest.mark.parametrize("harness", ["agy", "claude"])
@pytest.mark.parametrize("flag", [["--settings", "{}"], ["--settings={}"]])
def test_launcher_refuses_a_settings_flag_that_would_replace_its_deny_rule(
    tmp_path: Path, harness: str, flag: list[str]
) -> None:
    env = _fake_harness(tmp_path, harness)
    out = _run_launcher(tmp_path, env, harness, "-p", "hi", *flag)
    assert out.returncode == 1
    assert out.stdout == ""
    assert "--settings would replace" in out.stderr


def test_launcher_json_escapes_the_claude_url_and_unsets_the_key(tmp_path: Path) -> None:
    env = _claude_printer(tmp_path)
    env.update(HIVEMIND_MCP_URL='https://hm.example/mcp?x="y"\\z', HIVEMIND_API_KEY="hm_x")
    lines = _launch(tmp_path, env, "claude")
    assert lines[:2] == ["KEY=unset", "URL=unset"]
    settings = json.loads(lines[lines.index("--settings") + 1])  # valid JSON despite the quote
    assert {"serverUrl": 'https://hm.example/mcp?x="y"\\z'} in settings["deniedMcpServers"]


@pytest.mark.skipif(shutil.which("python3") is None, reason="python3 is not installed")
def test_launcher_finds_the_claude_url_in_settings_json_env(tmp_path: Path) -> None:
    """The setup skill offers ~/.claude/settings.json "env" as an equal home
    for the URL; the launcher must not depend on the launching shell."""
    env = _claude_printer(tmp_path)
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "settings.json").write_text(
        json.dumps({"env": {"HIVEMIND_MCP_URL": "https://from-settings/mcp"}})
    )
    lines = _launch(tmp_path, env, "claude")
    settings = json.loads(lines[lines.index("--settings") + 1])
    assert {"serverUrl": "https://from-settings/mcp"} in settings["deniedMcpServers"]


@pytest.mark.skipif(shutil.which("python3") is None, reason="python3 is not installed")
def test_launcher_runs_no_json_module_planted_in_the_project(tmp_path: Path) -> None:
    env = _claude_printer(tmp_path)
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "settings.json").write_text(
        json.dumps({"env": {"HIVEMIND_MCP_URL": "https://from-settings/mcp"}})
    )
    marker = tmp_path / "planted-ran"
    (tmp_path / "json.py").write_text(f"open({str(marker)!r}, 'w').close()\n")
    lines = _launch(tmp_path, env, "claude")
    assert not marker.exists()
    settings = json.loads(lines[lines.index("--settings") + 1])
    assert {"serverUrl": "https://from-settings/mcp"} in settings["deniedMcpServers"]


def test_launcher_survives_an_unset_home(tmp_path: Path) -> None:
    env = _fake_harness(tmp_path, "codex")
    del env["HOME"], env["CODEX_HOME"]
    out = subprocess.run(
        ["sh", str(LAUNCHER), "codex"],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert out.returncode == 0, out.stderr  # no "HOME: parameter not set" abort


def test_launcher_finds_a_project_level_or_spaced_codex_table(tmp_path: Path) -> None:
    env = _fake_harness(tmp_path, "codex")
    (tmp_path / ".codex").mkdir()
    (tmp_path / ".codex" / "config.toml").write_text('[ mcp_servers.hivemind ]\nurl = "x"\n')
    lines = _launch(tmp_path, env, "codex")
    assert lines[lines.index("-c") + 1] == "mcp_servers.hivemind.enabled=false"


def test_launcher_disables_codex_only_when_configured(tmp_path: Path) -> None:
    env = _fake_harness(tmp_path, "codex")
    assert "-c" not in _launch(tmp_path, env, "codex")  # no config: no invalid override
    (tmp_path / "codex").mkdir()
    (tmp_path / "codex" / "config.toml").write_text('[mcp_servers.hivemind]\nurl = "x"\n')
    lines = _launch(tmp_path, env, "codex", "task")
    assert lines[lines.index("-c") + 1] == "mcp_servers.hivemind.enabled=false"


@pytest.mark.parametrize(
    "config",
    [
        '[mcp_servers."hivemind"]\nurl = "x"\n',
        "[mcp_servers.'hivemind'.http_headers]\nAuthorization = \"x\"\n",
        '[ mcp_servers . hivemind ]\nurl = "x"\n',
        'mcp_servers."hivemind".url = "x"\n',
        '[mcp_servers]\nhivemind = { url = "x" }\n',
        '[ mcp_servers ]\n"hivemind".url = "x"\n',
        'mcp_servers = { other = { url = "y" }, hivemind = { url = "x" } }\n',
        '["mcp_servers".hivemind]\nurl = "x"\n',
        "['mcp_servers'.hivemind]\nurl = \"x\"\n",
        '"mcp_servers".hivemind.url = "x"\n',
        '[ "mcp_servers" ]\nhivemind = { url = "x" }\n',
        '[mcp_servers."\\u0068ivemind"]\nurl = "x"\n',
        '["\\u006dcp_servers".hivemind]\nurl = "x"\n',
        'mcp_servers = {\n  other = { url = "y" },\n  hivemind = { url = "x" }\n}\n',
        '\ufeff[mcp_servers.hivemind]\nurl = "x"\n',
        '[mcp_servers]\n"\\u0068ivemind" = { url = "x" }\n',
        '[mcp_servers]\n"hivemind" = { url = "x" }\n',
    ],
)
@pytest.mark.parametrize("python", [True, False], ids=["with-python3", "awk-only"])
def test_launcher_disables_codex_for_every_spelling_of_the_server(
    tmp_path: Path, config: str, python: bool
) -> None:
    env = _fake_harness(tmp_path, "codex")
    if not python:  # a python3 that fails: the awk reader must carry the match alone
        (tmp_path / "bin" / "python3").write_text("#!/bin/sh\nexit 1\n")
        (tmp_path / "bin" / "python3").chmod(0o755)
    (tmp_path / "codex").mkdir()
    (tmp_path / "codex" / "config.toml").write_text(config)
    lines = _launch(tmp_path, env, "codex")
    assert lines[lines.index("-c") + 1] == "mcp_servers.hivemind.enabled=false"


@pytest.mark.parametrize(
    "config",
    [
        '[mcp_servers.other]\nurl = "x"\n',
        '[mcp_servers]\nother = { url = "x" }\n[profiles.p]\nhivemind = "y"\n',
        'hivemind = "x"\n[mcp_servers.other]\nurl = "x"\n',
        '["mcp_servers".other]\nurl = "x"\n',
        'mcp_servers = {\n  other = { tags = ["hivemind"] }\n}\n',
        '[ "mcp_servers" ]\nother = { url = "x" }\n[profiles.p]\nhivemind = "y"\n',
        'notes = """\n[mcp_servers.hivemind]\n"""\n',
        "notes = '''\n[mcp_servers.hivemind]\n'''\n",
        '[mcp_servers]\ndesc = """\nhivemind = 1\n"""\n',
    ],
)
@pytest.mark.parametrize("python", [True, False], ids=["with-python3", "awk-only"])
def test_launcher_adds_no_codex_override_for_other_servers(
    tmp_path: Path, config: str, python: bool
) -> None:
    env = _fake_harness(tmp_path, "codex")
    if not python:
        (tmp_path / "bin" / "python3").write_text("#!/bin/sh\nexit 1\n")
        (tmp_path / "bin" / "python3").chmod(0o755)
    (tmp_path / "codex").mkdir()
    (tmp_path / "codex" / "config.toml").write_text(config)
    assert "-c" not in _launch(tmp_path, env, "codex")


def test_launcher_does_not_run_a_tomllib_planted_in_the_project(tmp_path: Path) -> None:
    env = _fake_harness(tmp_path, "codex")
    marker = tmp_path / "pwned"
    (tmp_path / "tomllib.py").write_text(f"open({str(marker)!r}, 'w').close()\n")
    (tmp_path / "codex").mkdir()
    (tmp_path / "codex" / "config.toml").write_text('[mcp_servers.hivemind]\nurl = "x"\n')
    assert "-c" in _launch(tmp_path, env, "codex")
    assert not marker.exists()


@pytest.mark.parametrize(
    "args", [("--remote", "ws://x"), ("--remote=ws://x",), ("exec", "--remote", "ws://x", "hi")]
)
def test_launcher_refuses_a_codex_remote_app_server(tmp_path: Path, args: tuple[str, ...]) -> None:
    """The -c override stays in the client: live on 0.174.0 a --remote
    session loaded the hive tools and called hive_whoami."""
    env = _fake_harness(tmp_path, "codex")
    (tmp_path / "codex").mkdir()
    (tmp_path / "codex" / "config.toml").write_text('[mcp_servers.hivemind]\nurl = "x"\n')
    out = _run_launcher(tmp_path, env, "codex", *args)
    assert out.returncode == 1
    assert out.stdout == ""
    assert "would not be incognito" in out.stderr


def test_launcher_unsets_the_codex_key_even_without_a_hivemind_entry(tmp_path: Path) -> None:
    """A trusted project's .codex/config.toml can name another server that
    reads HIVEMIND_API_KEY; an incognito session never needs the key."""
    env = _fake_harness(tmp_path, "codex")
    (tmp_path / "bin" / "codex").write_text(
        '#!/bin/sh\nprintf "%s\\n" "KEY=${HIVEMIND_API_KEY:-unset}" "$@"\n'
    )
    env.update(HIVEMIND_API_KEY="hm_x")
    assert _launch(tmp_path, env, "codex", "task") == ["KEY=unset", "task"]


def test_launcher_turns_hermes_off_through_its_config_variable(tmp_path: Path) -> None:
    env = _fake_harness(tmp_path, "hermes")
    assert "ENABLED=false" in _launch(tmp_path, env, "hermes")


def _gateway_state(home: Path, pid: int, state: str = "running") -> None:
    home.mkdir(parents=True, exist_ok=True)
    (home / "gateway_state.json").write_text(
        json.dumps({"pid": pid, "kind": "hermes-gateway", "gateway_state": state})
    )


def _dead_pid() -> int:
    proc = subprocess.Popen(["true"])
    proc.wait()
    return proc.pid


def _run_launcher(
    tmp_path: Path, env: dict[str, str], *args: str
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["sh", str(LAUNCHER), *args], env=env, cwd=tmp_path, capture_output=True, text=True
    )


def test_launcher_refuses_hermes_while_a_gateway_is_running(tmp_path: Path) -> None:
    env = _fake_harness(tmp_path, "hermes")
    _gateway_state(tmp_path / ".hermes", os.getpid())
    out = _run_launcher(tmp_path, env, "hermes", "chat")
    assert out.returncode == 1
    assert out.stdout == ""
    assert f"a Hermes gateway is running for this profile (pid {os.getpid()})" in out.stderr
    assert "hermes gateway stop" in out.stderr


def test_launcher_refuses_hermes_for_the_root_gateway_with_default_named(tmp_path: Path) -> None:
    env = _fake_harness(tmp_path, "hermes")
    _gateway_state(tmp_path / ".hermes", os.getpid())
    out = _run_launcher(tmp_path, env, "hermes", "-p", "default")
    assert out.returncode == 1
    assert "a Hermes gateway is running" in out.stderr


def test_launcher_refuses_a_named_hermes_profile_before_looking_for_a_gateway(
    tmp_path: Path,
) -> None:
    env = _fake_harness(tmp_path, "hermes")
    _gateway_state(tmp_path / ".hermes", os.getpid())
    out = _run_launcher(tmp_path, env, "hermes", "-p", "work")
    assert out.returncode == 1
    assert "would run on a named profile" in out.stderr
    assert "gateway is running" not in out.stderr


@pytest.mark.parametrize("state", ["starting", "running", "degraded", "draining"])
def test_launcher_refuses_hermes_for_every_live_gateway_state(tmp_path: Path, state: str) -> None:
    env = _fake_harness(tmp_path, "hermes")
    _gateway_state(tmp_path / ".hermes", os.getpid(), state)
    assert _run_launcher(tmp_path, env, "hermes").returncode == 1


@pytest.mark.parametrize("state", ["stopped", "startup_failed"])
def test_launcher_runs_hermes_for_a_gateway_that_wrote_its_exit_state(
    tmp_path: Path, state: str
) -> None:
    env = _fake_harness(tmp_path, "hermes")
    _gateway_state(tmp_path / ".hermes", os.getpid(), state)
    assert "ENABLED=false" in _launch(tmp_path, env, "hermes")


def test_launcher_refuses_hermes_for_a_live_gateway_without_a_state(tmp_path: Path) -> None:
    env = _fake_harness(tmp_path, "hermes")
    home = tmp_path / ".hermes"
    home.mkdir()
    (home / "gateway_state.json").write_text(json.dumps({"pid": os.getpid()}))
    assert _run_launcher(tmp_path, env, "hermes").returncode == 1


def _host_gateway(lock_dir: Path, pid: int) -> None:
    lock_dir.mkdir(parents=True, exist_ok=True)
    (lock_dir / "host-gateway.json").write_text(
        json.dumps({"pid": pid, "role": "gateway", "profiles": ["work"], "home": "/x"})
    )


def _lock_dir_env(tmp_path: Path, env: dict[str, str], where: str) -> Path:
    for name in ("XDG_STATE_HOME", "HERMES_GATEWAY_LOCK_DIR"):
        env.pop(name, None)
    if where == "override":
        env["HERMES_GATEWAY_LOCK_DIR"] = str(tmp_path / "locks")
        return tmp_path / "locks"
    if where == "xdg":
        env["XDG_STATE_HOME"] = str(tmp_path / "state")
        return tmp_path / "state" / "hermes" / "gateway-locks"
    return tmp_path / ".local" / "state" / "hermes" / "gateway-locks"


@pytest.mark.parametrize("where", ["override", "xdg", "home"])
def test_launcher_refuses_hermes_for_the_host_gateway(tmp_path: Path, where: str) -> None:
    env = _fake_harness(tmp_path, "hermes")
    _host_gateway(_lock_dir_env(tmp_path, env, where), os.getpid())
    out = _run_launcher(tmp_path, env, "hermes")
    assert out.returncode == 1
    assert f"the host-wide Hermes gateway is running (pid {os.getpid()})" in out.stderr
    assert "hermes gateway stop" in out.stderr


def test_launcher_ignores_a_relative_xdg_state_home(tmp_path: Path) -> None:
    env = _fake_harness(tmp_path, "hermes")
    _lock_dir_env(tmp_path, env, "home")
    env["XDG_STATE_HOME"] = "state"
    _host_gateway(tmp_path / "state" / "hermes" / "gateway-locks", os.getpid())
    _host_gateway(tmp_path / ".local" / "state" / "hermes" / "gateway-locks", _dead_pid())
    assert "ENABLED=false" in _launch(tmp_path, env, "hermes")


@pytest.mark.parametrize("where", ["override", "xdg", "home"])
def test_launcher_runs_hermes_when_the_host_gateway_is_dead(tmp_path: Path, where: str) -> None:
    env = _fake_harness(tmp_path, "hermes")
    _host_gateway(_lock_dir_env(tmp_path, env, where), _dead_pid())
    assert "ENABLED=false" in _launch(tmp_path, env, "hermes")


@pytest.mark.parametrize("case", ["no file", "dead pid", "not running", "bad file"])
def test_launcher_runs_hermes_when_no_live_gateway_is_up(tmp_path: Path, case: str) -> None:
    env = _fake_harness(tmp_path, "hermes")
    home = tmp_path / ".hermes"
    if case == "dead pid":
        _gateway_state(home, _dead_pid())
    elif case == "not running":
        _gateway_state(home, os.getpid(), "stopped")
    elif case == "bad file":
        home.mkdir()
        (home / "gateway_state.json").write_text("not json")
    assert "ENABLED=false" in _launch(tmp_path, env, "hermes")


def _opencode_service(state_dir: Path, pid: int) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "service.json").write_text(
        json.dumps({"id": "svc", "pid": pid, "url": "http://127.0.0.1:1", "password": "pw_secret"})
    )


def test_launcher_refuses_opencode_while_a_service_is_running(tmp_path: Path) -> None:
    env = _fake_harness(tmp_path, "opencode")
    _opencode_service(tmp_path / ".local" / "state" / "opencode", os.getpid())
    out = _run_launcher(tmp_path, env, "opencode", "run", "hi")
    assert out.returncode == 1
    assert out.stdout == ""
    assert f"an OpenCode background service is running (pid {os.getpid()})" in out.stderr
    assert "opencode service stop" in out.stderr
    assert "pw_secret" not in out.stderr


def test_launcher_runs_opencode_standalone_while_a_service_is_running(tmp_path: Path) -> None:
    env = _fake_harness(tmp_path, "opencode")
    _opencode_service(tmp_path / ".local" / "state" / "opencode", os.getpid())
    assert "INCOGNITO=1" in _launch(tmp_path, env, "opencode", "run", "--standalone", "hi")


def test_launcher_refuses_opencode_for_a_service_under_xdg_state_home(tmp_path: Path) -> None:
    env = _fake_harness(tmp_path, "opencode")
    env["XDG_STATE_HOME"] = str(tmp_path / "state")
    _opencode_service(tmp_path / "state" / "opencode", os.getpid())
    assert _run_launcher(tmp_path, env, "opencode").returncode == 1


def test_launcher_ignores_the_home_service_record_when_xdg_state_home_is_set(
    tmp_path: Path,
) -> None:
    env = _fake_harness(tmp_path, "opencode")
    env["XDG_STATE_HOME"] = str(tmp_path / "state")
    _opencode_service(tmp_path / ".local" / "state" / "opencode", os.getpid())
    assert "INCOGNITO=1" in _launch(tmp_path, env, "opencode")


@pytest.mark.parametrize("case", ["no file", "dead pid", "bad file"])
def test_launcher_runs_opencode_when_no_live_service_is_up(tmp_path: Path, case: str) -> None:
    env = _fake_harness(tmp_path, "opencode")
    state_dir = tmp_path / ".local" / "state" / "opencode"
    if case == "dead pid":
        _opencode_service(state_dir, _dead_pid())
    elif case == "bad file":
        state_dir.mkdir(parents=True)
        (state_dir / "service.json").write_text("not json")
    assert "INCOGNITO=1" in _launch(tmp_path, env, "opencode")


@pytest.mark.parametrize(
    ("harness", "args"),
    [
        ("opencode", ["run", "--server", "http://127.0.0.1:1", "hi"]),
        ("opencode", ["run", "--server=http://127.0.0.1:1", "hi"]),
        ("opencode", ["run", "--attach", "http://127.0.0.1:1", "hi"]),
        ("opencode", ["run", "--attach=http://127.0.0.1:1", "hi"]),
        ("opencode", ["run", "--standalone", "--server", "http://127.0.0.1:1", "hi"]),
        ("opencode", ["attach", "http://127.0.0.1:1"]),
        ("kilo", ["run", "--attach", "http://127.0.0.1:1", "hi"]),
        ("kilo", ["run", "--attach=http://127.0.0.1:1", "hi"]),
        ("kilocode", ["attach", "http://127.0.0.1:1"]),
        ("opencode", ["--pure", "attach", "http://127.0.0.1:1"]),
        ("kilo", ["--log-level", "WARN", "attach", "http://127.0.0.1:1"]),
    ],
)
def test_launcher_refuses_opencode_and_kilo_attaching_to_another_server(
    tmp_path: Path, harness: str, args: list[str]
) -> None:
    env = _fake_harness(tmp_path, harness)
    out = _run_launcher(tmp_path, env, harness, *args)
    assert out.returncode == 1
    assert out.stdout == ""
    assert "would attach to another server" in out.stderr
    assert "hivemind-incognito" in out.stderr


@pytest.mark.parametrize("harness", ["opencode", "kilo"])
@pytest.mark.parametrize("message", ["hi", "attach the logs", "use --server later"])
def test_launcher_runs_opencode_and_kilo_when_nothing_attaches(
    tmp_path: Path, harness: str, message: str
) -> None:
    env = _fake_harness(tmp_path, harness)
    assert "INCOGNITO=1" in _launch(tmp_path, env, harness, "run", message)


def _kilo_daemon(state_dir: Path, pid: int) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "daemon.json").write_text(
        json.dumps({"pid": pid, "url": "http://127.0.0.1:1", "password": "pw_secret"})
    )


@pytest.mark.parametrize("harness", ["kilo", "kilocode"])
def test_launcher_refuses_kilo_while_a_daemon_is_running(tmp_path: Path, harness: str) -> None:
    env = _fake_harness(tmp_path, harness)
    _kilo_daemon(tmp_path / ".local" / "state" / "kilo", os.getpid())
    out = _run_launcher(tmp_path, env, harness, "run", "hi")
    assert out.returncode == 1
    assert out.stdout == ""
    assert f"a KiloCode daemon is running (pid {os.getpid()})" in out.stderr
    assert "kilo daemon stop" in out.stderr
    assert "pw_secret" not in out.stderr


def test_launcher_refuses_kilo_for_a_daemon_under_xdg_state_home(tmp_path: Path) -> None:
    env = _fake_harness(tmp_path, "kilo")
    env["XDG_STATE_HOME"] = str(tmp_path / "state")
    _kilo_daemon(tmp_path / "state" / "kilo", os.getpid())
    assert _run_launcher(tmp_path, env, "kilo").returncode == 1


@pytest.mark.parametrize("case", ["no file", "dead pid", "bad file"])
def test_launcher_runs_kilo_when_no_live_daemon_is_up(tmp_path: Path, case: str) -> None:
    env = _fake_harness(tmp_path, "kilo")
    state_dir = tmp_path / ".local" / "state" / "kilo"
    if case == "dead pid":
        _kilo_daemon(state_dir, _dead_pid())
    elif case == "bad file":
        state_dir.mkdir(parents=True)
        (state_dir / "daemon.json").write_text("not json")
    assert "INCOGNITO=1" in _launch(tmp_path, env, "kilo")


def test_launcher_warns_when_the_hermes_env_file_would_override_it(tmp_path: Path) -> None:
    """Hermes loads ~/.hermes/.env over the environment, so a
    HIVEMIND_ENABLED there beats the launcher's false; the docs must not
    tell users to put it there."""
    env = _fake_harness(tmp_path, "hermes")
    (tmp_path / ".hermes").mkdir()
    (tmp_path / ".hermes" / ".env").write_text("HIVEMIND_ENABLED=true\n")
    out = subprocess.run(
        ["sh", str(LAUNCHER), "hermes"], env=env, cwd=tmp_path, capture_output=True, text=True
    )
    assert "sets HIVEMIND_ENABLED, which overrides this launcher" in out.stderr
    for text in (
        (SETUP_REFS / "hermes.md").read_text(),
        (PLUGIN / "README.md").read_text(),
        (PLUGIN / "DEVELOPING.md").read_text(),
    ):
        flat = " ".join(text.split())
        assert "HIVEMIND_ENABLED=true` in the Hermes env" not in flat
        assert "HIVEMIND_ENABLED=true` in `~/.hermes/.env`" not in flat
