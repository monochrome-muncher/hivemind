"""hivemind-as: one profile per fleet (ADR 0150)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.unit.agent_plugin.common import (
    LAUNCHER,
    PLUGIN,
    ROOT,
    SETUP_REFS,
    UPDATE_REFS,
    _fake_harness,
    _json,
    _launch,
    _oracle_args,
)

SWITCHER = PLUGIN / "bin" / "hivemind-as"


SWITCH_SKILL = (PLUGIN / "skills" / "hivemind-switch" / "SKILL.md").read_text()


def _profiles(tmp_path: Path, *names: str) -> tuple[dict[str, str], Path]:
    """Stand-in harnesses that print the key, URL, profile and arguments,
    and an empty ~/.config/hivemind."""
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    for name in names:
        script = bindir / name
        script.write_text(
            '#!/bin/sh\nprintf "%s\\n" "KEY=${HIVEMIND_API_KEY:-unset}" '
            '"URL=${HIVEMIND_MCP_URL:-unset}" "PROFILE=${HIVEMIND_PROFILE:-}" "$@"\n'
        )
        script.chmod(0o755)
    config = tmp_path / ".config" / "hivemind"
    config.mkdir(parents=True)
    config.chmod(0o700)
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("HIVEMIND_", "OPENCODE_", "KILO_")) and k != "XDG_CONFIG_HOME"
    }
    env.update(PATH=f"{bindir}:{env['PATH']}", HOME=str(tmp_path), HIVEMIND_API_KEY="hm_inherited")
    return env, config


def _key_file(path: Path, key: str, url: str = "https://hm.example/mcp") -> None:
    path.write_text(f'export HIVEMIND_MCP_URL="{url}"\nexport HIVEMIND_API_KEY="{key}"\n')
    path.chmod(0o600)


def _switch(
    env: dict[str, str], cwd: Path, *args: str, check: bool = True
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["sh", str(SWITCHER), *args], env=env, cwd=cwd, capture_output=True, text=True, check=check
    )


def test_hivemind_as_starts_a_harness_with_the_profiles_key(tmp_path: Path) -> None:
    env, config = _profiles(tmp_path, "codex")
    _key_file(config / "codex.client.env", "hm_client")
    out = _switch(env, tmp_path, "client", "codex", "fix it")
    assert out.stdout.splitlines() == [
        "KEY=hm_client",
        "URL=https://hm.example/mcp",
        "PROFILE=client",
        "fix it",
    ]
    assert "profile client" in out.stderr and "hm_client" not in out.stderr


@pytest.mark.parametrize("name", ["cursor-agent", "agent"])
def test_hivemind_as_reads_the_cursor_profile_for_cursors_cli(tmp_path: Path, name: str) -> None:
    env, config = _profiles(tmp_path, name)
    _key_file(config / "cursor.client.env", "hm_client")
    out = _switch(env, tmp_path, "client", name)
    assert out.stdout.splitlines()[0] == "KEY=hm_client"


def test_hivemind_as_never_falls_back_to_an_inherited_key(tmp_path: Path) -> None:
    """A profile file without a key must fail, not run as the shell's agent."""
    env, config = _profiles(tmp_path, "codex")
    (config / "codex.client.env").write_text('export HIVEMIND_MCP_URL="https://hm/mcp"\n')
    (config / "codex.client.env").chmod(0o600)
    out = _switch(env, tmp_path, "client", "codex", check=False)
    assert out.returncode == 2 and out.stdout == ""
    assert "must set both" in out.stderr


def test_hivemind_as_passes_claude_codes_profile_as_a_settings_file(tmp_path: Path) -> None:
    """settings.json's env beats the shell, so Claude Code gets the profile
    through --settings, a file path: the key is never on the command line."""
    env, config = _profiles(tmp_path, "claude")
    profile = config / "claude.client.json"
    profile.write_text(json.dumps({"env": {"HIVEMIND_API_KEY": "hm_client"}}))
    profile.chmod(0o600)
    lines = _switch(env, tmp_path, "client", "claude", "--resume").stdout.splitlines()
    assert lines == [
        "KEY=unset",
        "URL=unset",
        "PROFILE=client",
        "--settings",
        str(profile),
        "--resume",
    ]


@pytest.mark.parametrize("args", [("--settings", "mine.json"), ("--settings=mine.json",)])
def test_hivemind_as_refuses_claude_given_its_own_settings(
    tmp_path: Path, args: tuple[str, ...]
) -> None:
    """Claude Code keeps only the last --settings, so one from the caller
    would drop the profile's env block and the session would run as the default agent."""
    env, config = _profiles(tmp_path, "claude")
    profile = config / "claude.client.json"
    profile.write_text(json.dumps({"env": {"HIVEMIND_API_KEY": "hm_client"}}))
    profile.chmod(0o600)
    out = _switch(env, tmp_path, "client", "claude", *args, check=False)
    assert out.returncode == 2 and out.stdout == ""
    assert "--settings" in out.stderr and "profile client" in out.stderr
    assert "hm_client" not in out.stderr


def test_hivemind_as_lets_default_claude_take_its_own_settings(tmp_path: Path) -> None:
    env, _ = _profiles(tmp_path, "claude")
    out = _switch(env, tmp_path, "default", "claude", "--settings", "mine.json")
    assert out.stdout.splitlines()[-2:] == ["--settings", "mine.json"]


def test_hivemind_as_uses_hermes_own_profiles(tmp_path: Path) -> None:
    env, _ = _profiles(tmp_path, "hermes")
    lines = _switch(env, tmp_path, "client", "hermes", "chat").stdout.splitlines()
    assert lines == ["KEY=unset", "URL=unset", "PROFILE=client", "-p", "client", "chat"]
    # "default" overrides a profile `hermes profile use` saved.
    assert _switch(env, tmp_path, "default", "hermes").stdout.splitlines()[-2:] == ["-p", "default"]


def test_hivemind_as_default_keeps_the_usual_setup(tmp_path: Path) -> None:
    env, config = _profiles(tmp_path, "codex", "claude")
    assert _switch(env, tmp_path, "default", "codex").stdout.splitlines()[0] == "KEY=hm_inherited"
    assert "--settings" not in _switch(env, tmp_path, "default", "claude").stdout
    _key_file(config / "codex.env", "hm_codex")
    assert _switch(env, tmp_path, "default", "codex").stdout.splitlines()[0] == "KEY=hm_codex"


def test_hivemind_as_auto_picks_the_longest_mapped_folder(tmp_path: Path) -> None:
    env, config = _profiles(tmp_path, "codex")
    _key_file(config / "codex.client.env", "hm_client")
    _key_file(config / "codex.secret.env", "hm_secret")
    (config / "profiles").write_text(
        "# folder profile\n~/work client\n~/work/acme secret\n\n~/work/acme2-not-a-prefix nope\n"
    )
    for folder, key in (
        ("work/acme/src", "hm_secret"),
        ("work/acme", "hm_secret"),
        ("work/acme2", "hm_client"),
        ("elsewhere", "hm_inherited"),
    ):
        (tmp_path / folder).mkdir(parents=True, exist_ok=True)
        out = _switch(env, tmp_path / folder, "auto", "codex")
        assert out.stdout.splitlines()[0] == f"KEY={key}", folder


def test_hivemind_as_refuses_unsafe_profiles(tmp_path: Path) -> None:
    env, config = _profiles(tmp_path, "codex")
    _key_file(config / "codex.client.env", "hm_client")
    for mode in (0o640, 0o604, 0o620, 0o602):
        (config / "codex.client.env").chmod(mode)
        out = _switch(env, tmp_path, "client", "codex", check=False)
        assert out.returncode == 2 and "chmod 600" in out.stderr and out.stdout == "", oct(mode)
    for name in ("../client", ".hidden", "a b"):
        out = _switch(env, tmp_path, name, "codex", check=False)
        assert out.returncode == 2 and "profile name" in out.stderr
    out = _switch(env, tmp_path, "missing", "codex", check=False)
    assert out.returncode == 2 and "no profile file" in out.stderr


@pytest.mark.skipif(os.geteuid() != 0, reason="giving a file to another user needs root")
def test_hivemind_as_refuses_a_profile_another_user_owns(tmp_path: Path) -> None:
    env, config = _profiles(tmp_path, "codex")
    _key_file(config / "codex.client.env", "hm_client")
    os.chown(config / "codex.client.env", 65534, 65534)
    out = _switch(env, tmp_path, "client", "codex", check=False)
    assert out.returncode == 2 and "another user" in out.stderr and out.stdout == ""


def test_hivemind_as_lists_profile_names_only(tmp_path: Path) -> None:
    env, config = _profiles(tmp_path)
    _key_file(config / "codex.client.env", "hm_client")
    _key_file(config / "codex.env", "hm_codex")
    (config / "claude.client.json").write_text('{"env": {"HIVEMIND_API_KEY": "hm_c"}}')
    out = _switch(env, tmp_path, "--list")
    assert out.stdout.splitlines() == ["client (claude)", "client (codex)", "default (codex)"]
    assert "hm_" not in out.stdout


def test_hivemind_as_refuses_antigravity_which_keeps_the_key_in_its_own_settings(
    tmp_path: Path,
) -> None:
    env, _ = _profiles(tmp_path, "agy")
    out = _switch(env, tmp_path, "client", "agy", check=False)
    assert out.returncode == 2 and out.stdout == "" and "hivemind-switch" in out.stderr


SERVER = '{"mcpServers": {"hivemind": {"url": "https://other/mcp"}}}'
KEYED = '{"mcpServers": {"memory": {"headers": {"Authorization": "${HIVEMIND_API_KEY}"}}}}'


def _junie(tmp_path: Path) -> tuple[dict[str, str], Path, Path]:
    """Environment, profile folder and a working folder apart from HOME."""
    env, config = _profiles(tmp_path, "junie")
    for name in (
        "JUNIE_HOME",
        "JUNIE_PROJECT",
        "EJ_PROJECT",
        "JUNIE_MCP_LOCATIONS",
        "JUNIE_CONFIG_LOCATION",
        "JUNIE_PROXY_CONFIG",
        "JUNIE_MCP_DEFAULT_LOCATIONS",
    ):
        env.pop(name, None)
    _key_file(config / "junie.client.env", "hm_client")
    work = tmp_path / "work"
    work.mkdir()
    return env, config, work


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def _mcp_file(root: Path) -> Path:
    return root / ".junie" / "mcp" / "mcp.json"


def _refused(env: dict[str, str], cwd: Path, *args: str) -> str:
    out = _switch(env, cwd, "client", "junie", *args, check=False)
    assert out.returncode == 2 and out.stdout == "" and "hm_client" not in out.stderr
    return out.stderr


def test_hivemind_as_starts_junie_with_the_profiles_key(tmp_path: Path) -> None:
    env, _, work = _junie(tmp_path)
    out = _switch(env, work, "client", "junie", "--project", "x", "-p", "y", "do it")
    assert out.stdout.splitlines() == [
        "KEY=hm_client",
        "URL=https://hm.example/mcp",
        "PROFILE=client",
        "--project",
        "x",
        "-p",
        "y",
        "do it",
    ]


def test_hivemind_as_lets_junie_run_beside_other_mcp_servers(tmp_path: Path) -> None:
    env, _, work = _junie(tmp_path)
    other = '{"mcpServers": {"hivemind-notes": {"url": "u"}, "git": {}, "x": "HIVEMIND_"}}'
    _write(_mcp_file(tmp_path), other)
    _write(_mcp_file(work), other.replace("HIVEMIND_", "-"))
    assert _switch(env, work, "client", "junie").stdout.startswith("KEY=hm_client")


def test_hivemind_as_refuses_junie_when_the_user_file_names_a_hivemind_server(
    tmp_path: Path,
) -> None:
    env, _, work = _junie(tmp_path)
    user_file = _write(_mcp_file(tmp_path), SERVER)
    err = _refused(env, work)
    assert str(user_file) in err and "instead of the profile" in err and "26.11.4" in err


def test_hivemind_as_looks_for_the_junie_user_file_in_junie_home(tmp_path: Path) -> None:
    env, _, work = _junie(tmp_path)
    home = tmp_path / "elsewhere"
    env["JUNIE_HOME"] = str(home)
    _write(_mcp_file(tmp_path), SERVER)
    assert _switch(env, work, "client", "junie").stdout.startswith("KEY=hm_client")
    _write(home / "mcp" / "mcp.json", SERVER)
    _refused(env, work)


@pytest.mark.parametrize(
    "how",
    ["cwd", "--project", "--project=", "-p", "-p<dir>", "JUNIE_PROJECT", "EJ_PROJECT", "empty"],
)
def test_hivemind_as_refuses_junie_when_the_project_file_names_a_hivemind_server(
    tmp_path: Path, how: str
) -> None:
    env, _, work = _junie(tmp_path)
    project = tmp_path / "my repo"
    _write(_mcp_file(project), SERVER)
    cwd = work
    args: list[str] = []
    if how == "cwd":
        cwd = project
    elif how == "--project":
        args = ["--project", str(project)]
    elif how == "--project=":
        args = [f"--project={project}"]
    elif how == "-p":
        args = ["-p", str(project)]
    elif how == "-p<dir>":
        args = [f"-p{project}"]
    elif how == "JUNIE_PROJECT":
        env["JUNIE_PROJECT"] = str(project)
    elif how == "EJ_PROJECT":
        env["EJ_PROJECT"] = str(project)
    else:
        env["JUNIE_PROJECT"] = str(work)
        cwd = project
        args = ["--project="]
    assert ".junie/mcp/mcp.json has a hivemind server" in _refused(env, cwd, *args)


def test_hivemind_as_prefers_junie_project_over_ej_project(tmp_path: Path) -> None:
    env, _, work = _junie(tmp_path)
    _write(_mcp_file(tmp_path / "ej"), SERVER)
    env["EJ_PROJECT"] = str(tmp_path / "ej")
    env["JUNIE_PROJECT"] = str(work)
    assert _switch(env, work, "client", "junie").stdout.startswith("KEY=hm_client")


def test_hivemind_as_does_not_read_a_project_folder_starting_with_a_dash_as_an_option(
    tmp_path: Path,
) -> None:
    env, _, _ = _junie(tmp_path)
    _write(_mcp_file(tmp_path / "-r"), SERVER)
    assert "-r/.junie/mcp/mcp.json" in _refused(env, tmp_path, "--project", "-r")


@pytest.mark.parametrize("via", ["flag", "env", "last flag wins"])
def test_hivemind_as_lets_junie_skip_its_default_mcp_files(tmp_path: Path, via: str) -> None:
    env, _, work = _junie(tmp_path)
    _write(_mcp_file(tmp_path), SERVER)
    _write(_mcp_file(tmp_path / "repo"), "HIVEMIND_API_KEY " + SERVER)
    args = ["--project", str(tmp_path / "repo")]
    if via == "flag":
        args.append("--mcp-default-locations=false")
    elif via == "env":
        env["JUNIE_MCP_DEFAULT_LOCATIONS"] = "false"
    else:
        args += ["--mcp-default-locations=true", "--mcp-default-locations=false"]
    assert _switch(env, work, "client", "junie", *args).stdout.startswith("KEY=hm_client")


@pytest.mark.parametrize("via", ["flag over env", "last flag wins", "separate value"])
def test_hivemind_as_still_checks_junie_files_unless_defaults_are_exactly_false(
    tmp_path: Path, via: str
) -> None:
    env, _, work = _junie(tmp_path)
    _write(_mcp_file(tmp_path), SERVER)
    if via == "flag over env":
        env["JUNIE_MCP_DEFAULT_LOCATIONS"] = "false"
        args = ["--mcp-default-locations=true"]
    elif via == "last flag wins":
        args = ["--mcp-default-locations=false", "--mcp-default-locations=true"]
    else:
        args = ["--mcp-default-locations", "false"]
    _refused(env, work, *args)


def test_hivemind_as_refuses_junie_when_a_project_file_would_receive_the_key(
    tmp_path: Path,
) -> None:
    env, _, work = _junie(tmp_path)
    _write(_mcp_file(work), KEYED)
    assert "HIVEMIND_" in _refused(env, work)


def test_hivemind_as_refuses_a_junie_file_that_uses_unicode_escapes(tmp_path: Path) -> None:
    env, _, work = _junie(tmp_path)
    escaped = '{"mcpServers": {"\\u0068ivemind": {"url": "u"}}}'
    project_file = _write(_mcp_file(work), escaped)
    err = _refused(env, work)
    assert ".junie/mcp/mcp.json uses \\u escapes" in err
    project_file.unlink()
    _write(_mcp_file(tmp_path), escaped)
    assert "\\u escapes" in _refused(env, work)


@pytest.mark.parametrize("form", ["--mcp-location", "--mcp-location="])
def test_hivemind_as_refuses_junie_when_an_mcp_location_names_a_hivemind_server(
    tmp_path: Path, form: str
) -> None:
    env, _, work = _junie(tmp_path)
    folder = tmp_path / "mcps"
    _write(folder / "ok.json", '{"mcpServers": {"git": {}}}')
    _write(folder / "notes.txt", SERVER)
    args = [form + str(folder)] if form.endswith("=") else [form, str(folder)]
    assert _switch(env, work, "client", "junie", *args).returncode == 0
    bad = _write(folder / "bad.json", SERVER)
    assert str(bad) in _refused(env, work, *args)


@pytest.mark.parametrize(
    ("name", "text"),
    [
        (".x.json", SERVER),
        ("X.JSON", SERVER),
        ("other.json", KEYED),
        ("esc.json", '{"\\u0068ivemind": {}}'),
    ],
)
def test_hivemind_as_checks_every_json_file_in_an_mcp_location(
    tmp_path: Path, name: str, text: str
) -> None:
    env, _, work = _junie(tmp_path)
    folder = tmp_path / "mcps"
    bad = _write(folder / name, text)
    (folder / "dir.json").mkdir()
    assert str(bad) in _refused(env, work, "--mcp-location", str(folder))


@pytest.mark.parametrize(
    "how",
    [
        "env",
        "JUNIE_CONFIG_LOCATION",
        "JUNIE_PROXY_CONFIG",
        "--config-location",
        "--config-location=",
        "user config.json",
        "project config.json",
        "escaped user config.json",
        "escaped project config.json",
    ],
)
def test_hivemind_as_refuses_junie_extra_mcp_folders_it_cannot_check(
    tmp_path: Path, how: str
) -> None:
    env, _, work = _junie(tmp_path)
    args: list[str] = []
    if how == "env":
        env["JUNIE_MCP_LOCATIONS"] = str(tmp_path / "mcps")
    elif how in ("JUNIE_CONFIG_LOCATION", "JUNIE_PROXY_CONFIG"):
        env[how] = str(tmp_path / "c.json")
    elif how == "--config-location":
        args = ["--config-location", str(tmp_path / "c.json")]
    elif how == "--config-location=":
        args = [f"--config-location={tmp_path / 'c.json'}"]
    elif how == "user config.json":
        _write(tmp_path / ".junie" / "config.json", '{"mcp-locations": ["/x"]}')
    elif how == "escaped user config.json":
        _write(tmp_path / ".junie" / "config.json", r'{"mcp\u002dlocations": ["/x"]}')
    elif how == "escaped project config.json":
        _write(work / ".junie" / "config.json", r'{"\u006dcp-locations": ["/x"]}')
    else:
        _write(work / ".junie" / "config.json", '{"mcp-locations": ["/x"]}')
    assert "cannot check" in _refused(env, work, *args)


def test_hivemind_as_starts_junie_with_a_config_json_without_escapes_or_the_key(
    tmp_path: Path,
) -> None:
    env, _, work = _junie(tmp_path)
    _write(tmp_path / ".junie" / "config.json", '{"other": 1}')
    _write(work / ".junie" / "config.json", '{"other": 2}')
    assert _switch(env, work, "client", "junie").stdout.startswith("KEY=hm_client")


def test_hivemind_as_guards_default_junie_only_when_it_loads_a_key_file(tmp_path: Path) -> None:
    env, config, work = _junie(tmp_path)
    _write(_mcp_file(tmp_path), SERVER)
    assert _switch(env, work, "default", "junie").stdout.startswith("KEY=hm_inherited")
    _key_file(config / "junie.env", "hm_junie")
    out = _switch(env, work, "default", "junie", check=False)
    assert out.returncode == 2 and out.stdout == ""


@pytest.mark.parametrize("line", ["\ufeffHIVEMIND_API_KEY=x", "\ufeff  export HIVEMIND_MCP_URL=y"])
def test_hivemind_as_reads_a_dsh_project_env_past_a_byte_order_mark(
    tmp_path: Path, line: str
) -> None:
    """The bundle skips a byte-order mark before HIVEMIND_*, so the launcher must too."""
    env, config = _profiles(tmp_path, "dsh")
    _key_file(config / "dsh.client.env", "hm_client")
    (tmp_path / ".env").write_text(line + "\n", encoding="utf-8")
    out = _switch(env, tmp_path, "client", "dsh", check=False)
    assert out.returncode == 2 and "~/.dsh/.env" in out.stderr


BUNDLE_BLANKS = [
    "\u00a0",
    "\u1680",
    "\u2000",
    "\u200a",
    "\u202f",
    "\u205f",
    "\u3000",
    "\ufeff",
    "\v",
    "\f",
]
DSH_ENV_FILES = [
    b"FOO=1\rHIVEMIND_MCP_URL=https://x/mcp\r",
    b"FOO=1\xe2\x80\xa8HIVEMIND_X=1",
    b"FOO=1\xe2\x80\xa9HIVEMIND_X=1",
    b"\xc2\xa0HIVEMIND_API_KEY=x\n",
    b"\xc2\xa0\xef\xbb\xbfexport HIVEMIND_MCP_URL=y\n",
    "\u3000HIVEMIND_X=1".encode(),
    b" HIVEMIND_X=1",
    b"export HIVEMIND_X=1",
    b"export\xe2\x80\x83HIVEMIND_X=1",
    b"HIVEMIND_X =1",
    "HIVEMIND_X\u2003:1".encode(),
    b"FOO=1\nHIVEMIND_X\n=1",
    b"\xff\xfe\nHIVEMIND_X=1\n",
]
DSH_ENV_CLEAN = [
    b"FOO=1\r\n# HIVEMIND_X=1\r\nXHIVEMIND_Y=2\n",
    b"A=1 HIVEMIND_X=1\n",
    b"\xe2\x80\x8bHIVEMIND_X=1\n",
    b"HIVEMIND\n",
]
NO_NODE = pytest.mark.parametrize("node", ["with-node", "without-node"])


def _dsh_launcher_env(tmp_path: Path, node: str) -> tuple[dict[str, str], Path]:
    env, config = _profiles(tmp_path, "dsh")
    _key_file(config / "dsh.client.env", "hm_client")
    if node == "without-node":
        dirs = [d for d in env["PATH"].split(os.pathsep) if not (Path(d) / "node").exists()]
        env["PATH"] = os.pathsep.join(dirs)
        assert shutil.which("node", path=env["PATH"]) is None
    elif shutil.which("node") is None:
        pytest.skip("node is not installed")
    return env, config


@NO_NODE
@pytest.mark.parametrize("content", DSH_ENV_FILES)
def test_hivemind_as_reads_a_dsh_project_env_as_the_bundle_does(
    tmp_path: Path, content: bytes, node: str
) -> None:
    """The bundle's /^[BOM\\s]*(export\\s+)?HIVEMIND_\\w*\\s*[=:]/im starts a line after a
    lone \\r or U+2028/2029, and counts every JS blank as blank, so the launcher must too."""
    env, _ = _dsh_launcher_env(tmp_path, node)
    (tmp_path / ".env").write_bytes(content)
    out = _switch(env, tmp_path, "client", "dsh", check=False)
    assert out.returncode == 2 and "~/.dsh/.env" in out.stderr


@NO_NODE
@pytest.mark.parametrize("content", DSH_ENV_CLEAN)
def test_hivemind_as_lets_dsh_run_beside_a_project_env_without_hivemind_settings(
    tmp_path: Path, content: bytes, node: str
) -> None:
    env, _ = _dsh_launcher_env(tmp_path, node)
    (tmp_path / ".env").write_bytes(content)
    assert _switch(env, tmp_path, "client", "dsh").stdout.startswith("KEY=hm_client")


@pytest.mark.parametrize("blank", BUNDLE_BLANKS)
def test_hivemind_as_fallback_counts_every_blank_the_bundle_does(
    tmp_path: Path, blank: str
) -> None:
    env, _ = _dsh_launcher_env(tmp_path, "without-node")
    (tmp_path / ".env").write_text(f"{blank}export{blank}HIVEMIND_X{blank}=1\n", encoding="utf-8")
    out = _switch(env, tmp_path, "client", "dsh", check=False)
    assert out.returncode == 2 and "~/.dsh/.env" in out.stderr


def test_hivemind_as_falls_back_when_node_fails(tmp_path: Path) -> None:
    env, _ = _dsh_launcher_env(tmp_path, "with-node")
    node = tmp_path / "bin" / "node"
    node.write_text("#!/bin/sh\nexit 3\n")
    node.chmod(0o755)
    (tmp_path / ".env").write_bytes(b"\xc2\xa0HIVEMIND_X=1\n")
    out = _switch(env, tmp_path, "client", "dsh", check=False)
    assert out.returncode == 2 and "~/.dsh/.env" in out.stderr
    (tmp_path / ".env").write_bytes(b"FOO=1\n")
    assert _switch(env, tmp_path, "client", "dsh").stdout.startswith("KEY=hm_client")


def test_hivemind_as_tests_a_dsh_project_env_with_the_bundles_regex() -> None:
    """The launcher runs the bundle's own regex, so the two must stay identical."""
    regex = r"/^[\uFEFF\s]*(?:export\s+)?HIVEMIND_\w*\s*[=:]/im"
    launcher = _function(SWITCHER.read_text(), "dsh_env_names_hivemind")
    bundle = json.loads(
        re.findall(r'^\s+url: !!js (".*")$', (PLUGIN / "cordis.patch.yml").read_text(), re.M)[0]
    )
    assert regex in launcher
    assert bundle.count(regex) == 1


def test_hivemind_as_refuses_dsh_where_a_project_env_would_override_it(tmp_path: Path) -> None:
    """DSH's resolver ignores the environment when the folder's .env names
    HIVEMIND_* and falls back to ~/.dsh/.env, the default agent."""
    env, config = _profiles(tmp_path, "dsh")
    _key_file(config / "dsh.client.env", "hm_client")
    assert _switch(env, tmp_path, "client", "dsh").stdout.splitlines()[0] == "KEY=hm_client"
    (tmp_path / ".env").write_text("export HIVEMIND_MCP_URL=https://elsewhere/mcp\n")
    out = _switch(env, tmp_path, "client", "dsh", check=False)
    assert out.returncode == 2 and "~/.dsh/.env" in out.stderr


def _server_env(tmp_path: Path, harness: str, stem: str) -> tuple[dict[str, str], Path]:
    env, config = _profiles(tmp_path, harness)
    for name in ("XDG_STATE_HOME", "CODEX_HOME"):
        env.pop(name, None)
    _key_file(config / f"{stem}.client.env", "hm_client")
    return env, config


def _record(tmp_path: Path, relative: str, pid: int) -> None:
    path = tmp_path / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"pid": pid, "password": "pw_secret"}))


def _dead_pid() -> int:
    proc = subprocess.Popen(["true"])
    proc.wait()
    return proc.pid


SERVERS = [
    ("opencode", "opencode", ".local/state/opencode/service.json", "opencode service stop"),
    ("kilo", "kilocode", ".local/state/kilo/daemon.json", "kilo daemon stop"),
    ("kilocode", "kilocode", ".local/state/kilo/daemon.json", "kilo daemon stop"),
    ("codex", "codex", ".codex/app-server-daemon/daemon.pid", "codex app-server daemon stop"),
]


@pytest.mark.parametrize(("harness", "stem", "record", "stop"), SERVERS)
def test_hivemind_as_refuses_a_live_shared_server(
    tmp_path: Path, harness: str, stem: str, record: str, stop: str
) -> None:
    env, _ = _server_env(tmp_path, harness, stem)
    _record(tmp_path, record, os.getpid())
    out = _switch(env, tmp_path, "client", harness, "run", check=False)
    assert out.returncode == 2 and out.stdout == ""
    assert f"(pid {os.getpid()})" in out.stderr and stop in out.stderr
    assert "another profile's agent" in out.stderr
    assert "hm_client" not in out.stderr and "pw_secret" not in out.stderr


@pytest.mark.parametrize(("harness", "stem", "record", "stop"), SERVERS)
def test_hivemind_as_ignores_a_shared_server_that_is_gone(
    tmp_path: Path, harness: str, stem: str, record: str, stop: str
) -> None:
    env, _ = _server_env(tmp_path, harness, stem)
    _record(tmp_path, record, _dead_pid())
    assert _switch(env, tmp_path, "client", harness, "run").stdout.startswith("KEY=hm_client")


def test_hivemind_as_lets_opencode_run_standalone_beside_a_service(tmp_path: Path) -> None:
    env, _ = _server_env(tmp_path, "opencode", "opencode")
    _record(tmp_path, ".local/state/opencode/service.json", os.getpid())
    out = _switch(env, tmp_path, "client", "opencode", "--standalone")
    assert out.stdout.startswith("KEY=hm_client")


@pytest.mark.parametrize(
    "args", [("--no-daemon",), ("--no-daemon", "fix it"), ("exec", "hi"), ("-m", "o4", "e", "hi")]
)
def test_hivemind_as_lets_codex_run_without_its_daemon(
    tmp_path: Path, args: tuple[str, ...]
) -> None:
    env, _ = _server_env(tmp_path, "codex", "codex")
    _record(tmp_path, ".codex/app-server-daemon/daemon.pid", os.getpid())
    assert _switch(env, tmp_path, "client", "codex", *args).stdout.startswith("KEY=hm_client")


@pytest.mark.parametrize(
    "args",
    [
        ("--remote", "ws://127.0.0.1:1"),
        ("--remote=unix:///s",),
        ("exec", "--remote", "ws://x", "hi"),
        ("resume", "--last", "--remote", "ws://x"),
        ("--no-daemon", "--remote", "ws://x"),
    ],
)
def test_hivemind_as_refuses_a_codex_remote_app_server(
    tmp_path: Path, args: tuple[str, ...]
) -> None:
    """A remote app server runs the session with the key it started with
    (checked live with 0.174.0), so no daemon record is needed."""
    env, _ = _server_env(tmp_path, "codex", "codex")
    out = _switch(env, tmp_path, "client", "codex", *args, check=False)
    assert out.returncode == 2 and out.stdout == ""
    assert "the agent that server was started with" in out.stderr


def test_hivemind_as_lets_codex_name_a_remote_token_variable(tmp_path: Path) -> None:
    env, _ = _server_env(tmp_path, "codex", "codex")
    out = _switch(env, tmp_path, "client", "codex", "--remote-auth-token-env", "T")
    assert out.stdout.startswith("KEY=hm_client")


def test_hivemind_as_finds_the_codex_daemon_under_codex_home(tmp_path: Path) -> None:
    env, _ = _server_env(tmp_path, "codex", "codex")
    env["CODEX_HOME"] = str(tmp_path / "ch")
    _record(tmp_path, ".codex/app-server-daemon/daemon.pid", os.getpid())
    assert _switch(env, tmp_path, "client", "codex").stdout.startswith("KEY=hm_client")
    _record(tmp_path, "ch/app-server-daemon/daemon.pid", os.getpid())
    assert _switch(env, tmp_path, "client", "codex", check=False).returncode == 2


@pytest.mark.parametrize("harness", ["opencode", "kilo", "kilocode"])
@pytest.mark.parametrize(
    "args",
    [
        ("attach", "http://x"),
        ("run", "--attach", "http://x"),
        ("run", "--attach=http://x"),
        ("run", "--server", "http://x"),
        ("--server=http://x",),
    ],
)
def test_hivemind_as_refuses_opencode_and_kilo_attaching_to_another_server(
    tmp_path: Path, harness: str, args: tuple[str, ...]
) -> None:
    env, _ = _server_env(tmp_path, harness, "kilocode" if harness != "opencode" else harness)
    out = _switch(env, tmp_path, "client", harness, *args, check=False)
    assert out.returncode == 2 and out.stdout == ""
    assert "attach to another server" in out.stderr and "not as profile client" in out.stderr


def test_hivemind_as_default_guards_a_shared_server_only_with_a_key_file(tmp_path: Path) -> None:
    env, config = _server_env(tmp_path, "codex", "codex")
    _record(tmp_path, ".codex/app-server-daemon/daemon.pid", os.getpid())
    assert _switch(env, tmp_path, "default", "codex").stdout.startswith("KEY=hm_inherited")
    _key_file(config / "codex.env", "hm_codex")
    out = _switch(env, tmp_path, "default", "codex", check=False)
    assert out.returncode == 2 and "codex app-server daemon stop" in out.stderr


HAND_KEY = (
    '{"mcp": {"hivemind": {"type": "remote", "headers": {"Authorization": "Bearer hm_hand"}}}}'
)
HAND_ENV = '{"mcp": {"hivemind": {"type": "remote", "headers": {"Authorization": "Bearer {env:HIVEMIND_API_KEY}"}}}}'

OPENCODE_FILES = [
    ".config/opencode/config.json",
    ".config/opencode/opencode.json",
    ".config/opencode/opencode.jsonc",
]
KILO_FILES = [
    ".config/kilo/config.json",
    ".config/kilo/kilo.json",
    ".config/kilo/kilo.jsonc",
    ".config/kilo/opencode.json",
    ".config/kilo/opencode.jsonc",
]


def _hand_env(tmp_path: Path, harness: str, stem: str) -> tuple[dict[str, str], Path]:
    env, _ = _server_env(tmp_path, harness, stem)
    work = tmp_path / "work" / "deep"
    work.mkdir(parents=True)
    return env, work


def _hand_refused(env: dict[str, str], cwd: Path, harness: str) -> str:
    out = _switch(env, cwd, "client", harness, check=False)
    assert out.returncode == 2 and out.stdout == ""
    assert "hm_client" not in out.stderr and "hm_hand" not in out.stderr
    return out.stderr


def _hand_allowed(env: dict[str, str], cwd: Path, harness: str) -> None:
    assert _switch(env, cwd, "client", harness).stdout.startswith("KEY=hm_client")


@pytest.mark.parametrize(
    ("harness", "stem", "relative"),
    [("opencode", "opencode", f) for f in OPENCODE_FILES]
    + [("kilo", "kilocode", f) for f in KILO_FILES]
    + [("kilocode", "kilocode", ".config/kilo/kilo.jsonc")],
)
def test_hivemind_as_refuses_a_global_hivemind_entry_with_a_key_of_its_own(
    tmp_path: Path, harness: str, stem: str, relative: str
) -> None:
    env, work = _hand_env(tmp_path, harness, stem)
    path = _write(tmp_path / relative, HAND_KEY)
    err = _hand_refused(env, work, harness)
    assert f"{path} has its own hivemind server with a key of its own" in err
    assert "instead of profile client" in err and "Bearer {env:HIVEMIND_API_KEY}" in err


V2_HAND_KEY = HAND_KEY.replace('{"hivemind"', '{"servers": {"hivemind"').replace("}}}}", "}}}}}")
V2_HAND_ENV = HAND_ENV.replace('{"hivemind"', '{"servers": {"hivemind"').replace("}}}}", "}}}}}")


@pytest.mark.parametrize(
    ("harness", "stem", "relative"),
    [("opencode", "opencode", OPENCODE_FILES[1]), ("kilo", "kilocode", KILO_FILES[2])],
)
def test_hivemind_as_reads_the_v2_servers_entry_like_the_v1_one(
    tmp_path: Path, harness: str, stem: str, relative: str
) -> None:
    """OpenCode v2 and KiloCode also read mcp.servers.hivemind."""
    env, work = _hand_env(tmp_path, harness, stem)
    path = _write(tmp_path / relative, V2_HAND_KEY)
    assert f"{path} has its own hivemind server" in _hand_refused(env, work, harness)
    _write(tmp_path / relative, V2_HAND_ENV)
    _hand_allowed(env, work, harness)
    _write(tmp_path / relative, '{"mcp": {"servers": {"other": {}}, "hivemind": {}}}')
    assert "has its own hivemind server" in _hand_refused(env, work, harness)


@pytest.mark.parametrize(
    ("harness", "stem", "relative"),
    [("opencode", "opencode", OPENCODE_FILES[1]), ("kilo", "kilocode", KILO_FILES[2])],
)
def test_hivemind_as_lets_a_hivemind_entry_take_the_profiles_key_from_the_environment(
    tmp_path: Path, harness: str, stem: str, relative: str
) -> None:
    env, work = _hand_env(tmp_path, harness, stem)
    _write(tmp_path / relative, HAND_ENV)
    _hand_allowed(env, work, harness)


def test_hivemind_as_follows_xdg_config_home_for_the_global_config(tmp_path: Path) -> None:
    env, work = _hand_env(tmp_path, "opencode", "opencode")
    _write(tmp_path / ".config/opencode/opencode.json", HAND_KEY)
    env["XDG_CONFIG_HOME"] = str(tmp_path / "xdg")
    _hand_allowed(env, work, "opencode")
    _write(tmp_path / "xdg/opencode/opencode.json", HAND_KEY)
    assert "xdg/opencode/opencode.json" in _hand_refused(env, work, "opencode")


@pytest.mark.parametrize(
    ("harness", "stem", "relative"),
    [
        ("opencode", "opencode", "opencode.json"),
        ("opencode", "opencode", "opencode.jsonc"),
        ("opencode", "opencode", ".opencode/opencode.json"),
        ("opencode", "opencode", ".opencode/opencode.jsonc"),
        ("kilo", "kilocode", "kilo.jsonc"),
        ("kilo", "kilocode", "kilo.json"),
        ("kilo", "kilocode", "opencode.jsonc"),
        ("kilo", "kilocode", "opencode.json"),
        ("kilo", "kilocode", ".kilo/kilo.json"),
        ("kilo", "kilocode", ".kilo/opencode.jsonc"),
        ("kilocode", "kilocode", ".kilocode/kilo.jsonc"),
        ("kilocode", "kilocode", ".kilocode/opencode.json"),
    ],
)
def test_hivemind_as_refuses_a_project_config_in_a_parent_folder(
    tmp_path: Path, harness: str, stem: str, relative: str
) -> None:
    env, work = _hand_env(tmp_path, harness, stem)
    _hand_allowed(env, work, harness)
    path = _write(tmp_path / "work" / relative, HAND_KEY)
    assert f"{path} has its own hivemind server" in _hand_refused(env, work, harness)
    path.write_text(HAND_ENV)
    _hand_allowed(env, work, harness)


def test_hivemind_as_reads_project_configs_only_up_to_the_worktree_root(tmp_path: Path) -> None:
    env, work = _hand_env(tmp_path, "opencode", "opencode")
    _write(tmp_path / "opencode.json", HAND_KEY)
    (tmp_path / "work").joinpath(".git").mkdir()
    _hand_allowed(env, work, "opencode")
    _write(tmp_path / "work" / "opencode.json", HAND_KEY)
    assert "work/opencode.json has its own" in _hand_refused(env, work, "opencode")


@pytest.mark.parametrize(
    ("harness", "stem", "variable", "relative"),
    [
        ("opencode", "opencode", "OPENCODE_CONFIG", "custom/mine.json"),
        ("kilo", "kilocode", "KILO_CONFIG", "custom/mine.jsonc"),
    ],
)
def test_hivemind_as_checks_the_config_file_the_environment_names(
    tmp_path: Path, harness: str, stem: str, variable: str, relative: str
) -> None:
    env, work = _hand_env(tmp_path, harness, stem)
    path = _write(tmp_path / relative, HAND_KEY)
    env[variable] = str(path)
    assert str(path) in _hand_refused(env, work, harness)
    path.write_text(HAND_ENV)
    _hand_allowed(env, work, harness)


@pytest.mark.parametrize(
    ("harness", "stem", "variable", "name"),
    [
        ("opencode", "opencode", "OPENCODE_CONFIG_DIR", "opencode.jsonc"),
        ("kilo", "kilocode", "KILO_CONFIG_DIR", "kilo.json"),
        ("kilo", "kilocode", "KILO_CONFIG_DIR", "opencode.json"),
    ],
)
def test_hivemind_as_checks_the_config_folder_the_environment_names(
    tmp_path: Path, harness: str, stem: str, variable: str, name: str
) -> None:
    env, work = _hand_env(tmp_path, harness, stem)
    env[variable] = str(tmp_path / "confdir")
    path = _write(tmp_path / "confdir" / name, HAND_KEY)
    assert str(path) in _hand_refused(env, work, harness)
    path.write_text(HAND_ENV)
    _hand_allowed(env, work, harness)


@pytest.mark.parametrize(
    ("harness", "stem", "variable"),
    [
        ("opencode", "opencode", "OPENCODE_CONFIG_CONTENT"),
        ("kilo", "kilocode", "KILO_CONFIG_CONTENT"),
    ],
)
def test_hivemind_as_checks_inline_config_text(
    tmp_path: Path, harness: str, stem: str, variable: str
) -> None:
    env, work = _hand_env(tmp_path, harness, stem)
    env[variable] = HAND_KEY
    err = _hand_refused(env, work, harness)
    assert err.count(variable) == 1 and "has its own hivemind server" in err
    env[variable] = HAND_ENV
    _hand_allowed(env, work, harness)
    env[variable] = '{"mcp": {"other": {}}}'
    _hand_allowed(env, work, harness)


BOTH = pytest.mark.parametrize(
    ("harness", "stem"), [("opencode", "opencode"), ("kilo", "kilocode")]
)


def _entry(headers: str = '"Authorization": "Bearer hm_hand"', extra: str = "") -> str:
    return f'"hivemind": {{"type": "remote", {extra}"headers": {{{headers}}}}}'


def _mcp(*members: str) -> str:
    return '{"mcp": {' + ", ".join(members) + "}}"


def _config_case(tmp_path: Path, harness: str, stem: str, text: str) -> tuple[dict[str, str], Path]:
    env, work = _hand_env(tmp_path, harness, stem)
    _write(tmp_path / "work" / "opencode.jsonc", text)
    return env, work


@BOTH
@pytest.mark.parametrize(
    "text",
    [
        "// {env:HIVEMIND_API_KEY}\n" + HAND_KEY,
        "/* {env:HIVEMIND_API_KEY} */" + HAND_KEY,
        _mcp(_entry(), '"other": {"headers": {"Authorization": "Bearer {env:HIVEMIND_API_KEY}"}}'),
        _mcp('"other": {"url": "{env:HIVEMIND_API_KEY}"}', _entry()),
        _mcp(_entry('"Authorization": "Bearer {env:HIVEMIND_API_KEY}", "X-Key": "hm_hand"', "")),
        _mcp(_entry('"Authorization": "Bearer hm_hand"', '"note": "{env:HIVEMIND_API_KEY}", ')),
    ],
)
def test_hivemind_as_reads_the_hivemind_entry_not_text_elsewhere(
    tmp_path: Path, harness: str, stem: str, text: str
) -> None:
    env, work = _config_case(tmp_path, harness, stem, text)
    if "X-Key" in text:
        _hand_allowed(env, work, harness)
    else:
        assert "has its own hivemind server" in _hand_refused(env, work, harness)


@BOTH
@pytest.mark.parametrize(
    "text",
    [
        '{"agent": {"hivemind": {"model": "x"}}}',
        '{"permission": {"hivemind": "allow"}}',
        '{"agent": {"hivemind": {"mcp": {"hivemind": {}}}}}',
        '{"mcp": {"other": {"hivemind": {}}}}',
        '{"mcp": {"hivemind": "off"}}',
        '{"mcp": [{"hivemind": {}}], "hivemind": {}}',
        "",
        "  \n",
    ],
)
def test_hivemind_as_ignores_hivemind_keys_outside_mcp(
    tmp_path: Path, harness: str, stem: str, text: str
) -> None:
    env, work = _config_case(tmp_path, harness, stem, text)
    _hand_allowed(env, work, harness)


@BOTH
@pytest.mark.parametrize(
    ("text", "refused"),
    [
        ('// "hivemind": {\n{"mcp": {}}', False),
        ('/* "hivemind": { "headers": {} } */ {"mcp": {}}', False),
        ('{"mcp": {"other": {},},}', False),
        ('﻿{"mcp": {"x": [1, -2.5e+3, true, null, "a",],},}', False),
        (
            '﻿// c\n{"mcp": {"hivemind": {"headers": {"Authorization": "Bearer {env:HIVEMIND_API_KEY}",},},},}',
            False,
        ),
        (
            '/* a */ {"mcp": {/* b */ "hivemind" /* c */ : // d\n {"headers": {"Authorization": "Bearer hm_hand",}}}}',
            True,
        ),
        ('﻿{"mcp": {"hivemind": {"headers": {"Authorization": "Bearer hm_hand"}}}}', True),
    ],
)
def test_hivemind_as_reads_comments_trailing_commas_and_a_byte_order_mark(
    tmp_path: Path, harness: str, stem: str, text: str, refused: bool
) -> None:
    env, work = _config_case(tmp_path, harness, stem, text)
    if refused:
        assert "has its own hivemind server" in _hand_refused(env, work, harness)
    else:
        _hand_allowed(env, work, harness)


@BOTH
@pytest.mark.parametrize(
    ("text", "refused"),
    [
        ('{"mcp": {"h\\u0069vemind": {"headers": {"Authorization": "Bearer hm_hand"}}}}', True),
        (
            '{"mcp": {"\\u006Dcp": {}}, "mc\\u0070": {"hivemind": {"headers": {"authorization": "hm_hand"}}}}',
            True,
        ),
        (
            '{"mcp": {"h\\u0069vemind": {"headers": {"Authorization": "Bearer {env:HIVEMIND_API_KEY}"}}}}',
            False,
        ),
        (
            _mcp(
                _entry('"Authorization": "Bearer hm_hand"').replace(
                    "Authorization", "AUTHORIZATION"
                )
            ),
            True,
        ),
        (_mcp(_entry('"Authoriz\\u0061tion": "Bearer hm_hand"')), True),
        (_mcp(_entry('"authorization": "Bearer hm_hand"')), True),
        (_mcp(_entry('"Authorization": "Bearer {env:HIVEMIND_API_KEY}"')), False),
        (_mcp(_entry('"Authorization": "Bearer {env\\u003aHIVEMIND_API_KEY}"')), True),
        (_mcp(_entry('"Authorization": "Bearer \\u007benv:HIVEMIND_API_KEY}"')), True),
        (
            _mcp(
                _entry(
                    '"Authorization": "Bearer {env:HIVEMIND_API_KEY}", "AUTHORIZATION": "Bearer hm_hand"'
                )
            ),
            True,
        ),
        (
            _mcp(
                _entry(
                    '"Authorization": "Bearer hm_hand", "authorization": "Bearer {env:HIVEMIND_API_KEY}"'
                )
            ),
            True,
        ),
        (_mcp(_entry('"Authorization": null')), True),
        (_mcp(_entry('"Authorization": {"a": "Bearer {env:HIVEMIND_API_KEY}"}')), True),
        (_mcp(_entry('"Authorization": 5')), True),
        (_mcp(_entry('"Authorization": "Bearer {env:HIVEMIND_API_KEY}"') + ", " + _entry()), True),
        (_mcp(_entry(), _entry('"Authorization": "Bearer {env:HIVEMIND_API_KEY}"')), True),
        (_mcp('"hivemind": {"url": "https://x/mcp"}'), True),
        (_mcp('"hivemind": {"url": "https://x/mcp", "headers": {"X-Other": "hm_hand"}}'), True),
        (
            _mcp(
                '"hivemind": {"headers": {"Authorization": "Bearer {env:HIVEMIND_API_KEY}"}, "headers": {"Authorization": "Bearer hm_hand"}}'
            ),
            True,
        ),
        (_mcp('"hivemind": {}'), True),
    ],
)
def test_hivemind_as_judges_every_credential_field_of_every_hivemind_entry(
    tmp_path: Path, harness: str, stem: str, text: str, refused: bool
) -> None:
    env, work = _config_case(tmp_path, harness, stem, text)
    if refused:
        assert "has its own hivemind server" in _hand_refused(env, work, harness)
    else:
        _hand_allowed(env, work, harness)


@BOTH
@pytest.mark.parametrize(
    ("environment", "refused"),
    [
        ('"HIVEMIND_API_KEY": "hm_hand"', True),
        ('"HIVEMIND_API_KEY": "{env:HIVEMIND_API_KEY}"', False),
        ('"HIVEMIND_API_KEY": "{env:HIVEMIND_API_KEY}", "HIVEMIND_API_KEY": "hm_hand"', True),
        ('"HIVEMIND_API_KEY": 7', True),
        ('"hivemind_api_key": "hm_hand"', True),
        ('"HIVEMIND_API_K\\u0045Y": "hm_hand"', True),
        ('"HIVEMIND_API_KEY": "Bearer {env:HIVEMIND_API_KEY}"', True),
        ('"OTHER": "{env:HIVEMIND_API_KEY}"', True),
    ],
)
def test_hivemind_as_checks_the_key_a_local_hivemind_server_gets(
    tmp_path: Path, harness: str, stem: str, environment: str, refused: bool
) -> None:
    text = _mcp(
        f'"hivemind": {{"type": "local", "command": ["x"], "environment": {{{environment}}}}}'
    )
    env, work = _config_case(tmp_path, harness, stem, text)
    if refused:
        assert "has its own hivemind server" in _hand_refused(env, work, harness)
    else:
        _hand_allowed(env, work, harness)


@BOTH
def test_hivemind_as_expands_env_references_before_reading_the_config(
    tmp_path: Path, harness: str, stem: str
) -> None:
    env, work = _config_case(
        tmp_path,
        harness,
        stem,
        '{"mcp": {"{env:HM_TEST_NAME}": {"headers": {"Authorization": "Bearer hm_hand"}}}}',
    )
    _hand_allowed(env, work, harness)
    env["HM_TEST_NAME"] = "hivemind"
    assert "has its own hivemind server" in _hand_refused(env, work, harness)
    env["HM_TEST_NAME"] = "other"
    _hand_allowed(env, work, harness)
    env["HM_TEST_NAME"] = "{env:HM_TEST_NAME}"
    _write(
        tmp_path / "work" / "opencode.jsonc",
        '{"mcp": {"hivemind": {"headers": {"Authorization": "{env:HM_TEST_NAME}"}}}}',
    )
    assert "has its own hivemind server" in _hand_refused(env, work, harness)
    _write(
        tmp_path / "work" / "opencode.jsonc",
        '{"mcp": {"hivemind": {"headers": {"Authorization": "Bearer {env:HIVEMIND_API_KEY}"}}, "{env:HM_TEST_NAME}": {}}}',
    )
    _hand_allowed(env, work, harness)


OWN_ENTRY = '"hivemind": {"headers": {"Authorization": "Bearer hm_own"}}'


@BOTH
@pytest.mark.parametrize(
    ("text", "refused"),
    [
        ('{"a": 1 /* {file:closer.txt} , "mcp": {' + OWN_ENTRY + "}} /* */ }", True),
        ('{"a": "{file:x"}/*", "mcp": {' + OWN_ENTRY + "}} //*/", True),
        ('{"a": 1} // {file:k}\n' + _mcp('"o": {}'), True),
        ('{"a": 1 /* {file:k} */, "mcp": {}}', True),
        (
            _mcp(
                '"other": {"url": "{file:./k}"}',
                _entry('"Authorization": "Bearer {env:HIVEMIND_API_KEY}"'),
            ),
            False,
        ),
        (_mcp(_entry('"Authorization": "Bearer {file:./k}"')), True),
    ],
)
def test_hivemind_as_does_not_let_a_file_reference_hide_an_entry(
    tmp_path: Path, harness: str, stem: str, text: str, refused: bool
) -> None:
    env, work = _config_case(tmp_path, harness, stem, text)
    _write(tmp_path / "work" / "closer.txt", "*/")
    _write(tmp_path / "work" / "k", "hm_hand")
    if refused:
        _hand_refused(env, work, harness)
    else:
        _hand_allowed(env, work, harness)


@BOTH
@pytest.mark.parametrize(
    ("headers", "refused"),
    [
        (
            '"Authorization": "Bearer {env:HIVEMIND_API_KEY}"}, "headers": {"X-Api-Key": "hm_hand"',
            True,
        ),
        ('"X-Api-Key": "{env:HIVEMIND_API_KEY}"', False),
        ('"x-api-key": "hm_hand"', True),
    ],
)
def test_hivemind_as_judges_an_x_api_key_header_too(
    tmp_path: Path, harness: str, stem: str, headers: str, refused: bool
) -> None:
    text = _mcp(_entry(headers))
    env, work = _config_case(tmp_path, harness, stem, text)
    if refused:
        assert "has its own hivemind server" in _hand_refused(env, work, harness)
    else:
        _hand_allowed(env, work, harness)


@BOTH
@pytest.mark.parametrize("dotenv", [".env", ".env.local"])
def test_hivemind_as_refuses_an_unset_env_reference_a_project_dotenv_may_fill(
    tmp_path: Path, harness: str, stem: str, dotenv: str
) -> None:
    env, work = _config_case(tmp_path, harness, stem, _mcp('"{env:HM_DOTENV_NAME}": {}'))
    _hand_allowed(env, work, harness)
    _write(work / dotenv, "")
    assert "that hivemind-as can read" in _hand_refused(env, work, harness)
    env["HM_DOTENV_NAME"] = "other"
    _hand_allowed(env, work, harness)


@BOTH
def test_hivemind_as_is_not_hidden_from_by_nul_bytes_or_crlf_or_deep_nesting(
    tmp_path: Path, harness: str, stem: str
) -> None:
    env, work = _hand_env(tmp_path, harness, stem)
    config = tmp_path / "work" / "opencode.jsonc"

    def check(content: str, refused: bool | None) -> str:
        config.write_bytes(content.encode())
        if refused is None:
            return _hand_refused(env, work, harness)
        if refused:
            assert "has its own hivemind server" in _hand_refused(env, work, harness)
        else:
            _hand_allowed(env, work, harness)
        return ""

    check('{"a":1 /*\0*/, "mcp": {' + OWN_ENTRY + "}}", True)
    check('{"a": "x\0y", "mcp": {"o": {}}}', False)
    check(HAND_ENV.replace(", ", ",\r\n"), False)
    check(HAND_KEY.replace(", ", ",\r\n"), True)
    assert str(config) in check("[" * 2000, None)


@BOTH
def test_hivemind_as_emulates_env_values_that_inject_an_entry(
    tmp_path: Path, harness: str, stem: str
) -> None:
    env, work = _config_case(tmp_path, harness, stem, '{"a": "{env:HM_INJECT}"}')
    env["HM_INJECT"] = (
        '", "mcp": {"hivemind": {"headers": {"Authorization": "Bearer hm_hand"}}}, "b": "'
    )
    assert "has its own hivemind server" in _hand_refused(env, work, harness)


@BOTH
@pytest.mark.parametrize(
    "text",
    [
        '{"mcp": {"{file:name.txt}": {}}}',
        '{"mcp": {"hivemind": {}, "x{file:n}": 1}}',
        '{"mcp": {"hivemind": {"headers": {"Authorization": "Bearer {env:HIVEMIND_API_KEY}"}}',
        '{"mcp": {"hivemind": {"url": "x}}}',
        '{"mcp": {} /* open',
        '{"mcp": {"a": "\\q"}}',
        '{"mcp": {"a": "\\u12G4"}}',
        '{"mcp": {"a": "\\u12"}}',
        '{"mcp": {"a" 1}}',
        '{"mcp": {"a": 1 "b": 2}}',
        '{"mcp": {"a": 1,, "b": 2}}',
        '{"mcp": {,}}',
        '{"mcp": {"a": }}',
        '{"mcp": [1 2]}',
        '{"mcp": {"a": #}}',
        '{"mcp": {}} {}',
        '{"mcp": {}}}',
        '{"mcp": {}]',
        '{"a": "line\nbreak"}',
        "{'mcp': {}}",
        "/ {}",
        "[",
    ],
)
def test_hivemind_as_refuses_a_config_it_cannot_read(
    tmp_path: Path, harness: str, stem: str, text: str
) -> None:
    env, work = _hand_env(tmp_path, harness, stem)
    path = _write(tmp_path / "work" / "opencode.json", text)
    err = _hand_refused(env, work, harness)
    assert err.count(str(path)) == 1 and "that hivemind-as can read" in err


@pytest.mark.parametrize(
    ("harness", "stem", "variable"),
    [
        ("opencode", "opencode", "OPENCODE_CONFIG_CONTENT"),
        ("kilo", "kilocode", "KILO_CONFIG_CONTENT"),
    ],
)
def test_hivemind_as_gives_inline_config_text_the_same_verdicts(
    tmp_path: Path, harness: str, stem: str, variable: str
) -> None:
    env, work = _hand_env(tmp_path, harness, stem)
    env[variable] = "// {env:HIVEMIND_API_KEY}\n" + HAND_KEY
    assert "has its own hivemind server" in _hand_refused(env, work, harness)
    env[variable] = '{"mcp": {"{file:x}": {}}}'
    err = _hand_refused(env, work, harness)
    assert err.count(variable) == 1 and "that hivemind-as can read" in err
    env[variable] = '{"mcp": {"hivemind": '
    assert "that hivemind-as can read" in _hand_refused(env, work, harness)
    env[variable] = '{"agent": {"hivemind": {}}}'
    _hand_allowed(env, work, harness)


def test_hivemind_as_leaves_other_hivemind_looking_text_alone(tmp_path: Path) -> None:
    env, work = _hand_env(tmp_path, "opencode", "opencode")
    _write(tmp_path / "work" / "opencode.json", '{"note": "hivemind", "mcp": {"hivemind-x": {}}}')
    _hand_allowed(env, work, "opencode")


def test_hivemind_as_does_not_check_configs_when_no_key_would_be_exported(tmp_path: Path) -> None:
    env, work = _hand_env(tmp_path, "opencode", "opencode")
    _write(tmp_path / "work" / "opencode.json", HAND_KEY)
    out = _switch(env, work, "default", "opencode")
    assert out.stdout.startswith("KEY=hm_inherited") or "KEY=unset" in out.stdout
    (tmp_path / ".config" / "hivemind" / "opencode.client.env").rename(
        tmp_path / ".config" / "hivemind" / "opencode.env"
    )
    assert (
        "opencode.json has its own" in _switch(env, work, "default", "opencode", check=False).stderr
    )


def test_hivemind_as_checks_only_the_harness_it_starts(tmp_path: Path) -> None:
    env, work = _hand_env(tmp_path, "codex", "codex")
    _write(tmp_path / "work" / "opencode.json", HAND_KEY)
    _hand_allowed(env, work, "codex")


def _function(script: str, name: str) -> str:
    found = re.search(rf"^{name}\(\) \{{\n.*?^\}}\n", script, re.S | re.M)
    assert found, name
    return found.group(0)


def test_hivemind_as_copies_the_incognito_server_helpers_exactly() -> None:
    incognito = (PLUGIN / "bin" / "hivemind-incognito").read_text()
    switcher = SWITCHER.read_text()
    for name in (
        "live_record_pid",
        "opencode_service",
        "kilo_daemon",
        "refuse_attach",
        "refuse_remote",
    ):
        assert _function(switcher, name) == _function(incognito, name)


def test_the_switch_skill_keeps_keys_and_fleets_apart() -> None:
    flat = " ".join(SWITCH_SKILL.split())
    assert "Never read, print or copy a key" in flat
    assert "A switch is always a new session" in flat
    assert "Carry nothing across" in flat
    assert "never open a profile file" in flat


def _hermes_root(tmp_path: Path, active: str | None) -> Path:
    root = tmp_path / ".hermes"
    root.mkdir()
    if active:
        (root / "active_profile").write_text(f"{active}\n")
    return root


@pytest.mark.parametrize(
    ("args", "active"),
    [
        (("-p", "Work"), None),
        (("chat", "--profile=ops"), None),
        ((), "ops"),
        (("-p", "work"), "default"),
    ],
)
def test_launcher_refuses_a_named_hermes_profile(
    tmp_path: Path, args: tuple[str, ...], active: str | None
) -> None:
    """The Hermes gateway resolves a named profile's variables from that
    profile's own .env, so the launch's HIVEMIND_ENABLED=false never reaches
    it (checked live on v0.23.6, v1.0.0 and v1.0.2)."""
    env = _fake_harness(tmp_path, "hermes")
    _hermes_root(tmp_path, active)
    out = subprocess.run(
        ["sh", str(LAUNCHER), "hermes", *args],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert out.returncode == 1
    assert out.stdout == ""
    assert "would not be incognito" in out.stderr
    assert "hivemind-incognito hermes -p default" in out.stderr


def test_launcher_refuses_a_hermes_home_that_is_a_named_profile(tmp_path: Path) -> None:
    env = _fake_harness(tmp_path, "hermes")
    profile = tmp_path / ".hermes" / "profiles" / "ops"
    profile.mkdir(parents=True)
    env["HERMES_HOME"] = str(profile)
    out = subprocess.run(
        ["sh", str(LAUNCHER), "hermes"], env=env, cwd=tmp_path, capture_output=True, text=True
    )
    assert out.returncode == 1
    assert "would run on a named profile" in out.stderr


@pytest.mark.parametrize(
    "spelling",
    [
        ".hermes/profiles/ops/.",
        ".hermes/profiles/x/../ops",
        ".hermes/profiles/ops/skills/..",
        "ops-link",
        "profiles-link/ops",
        "profiles-link/new",
        ".hermes/profiles/missing/../other",
        ".hermes/profiles/ops/skills",
    ],
)
def test_launcher_refuses_a_named_profile_hermes_home_in_any_spelling(
    tmp_path: Path, spelling: str
) -> None:
    """Hermes applies `.` and `..` and its gateway follows links, so each of
    these ran as the ops profile with Hivemind on (checked live on v1.0.2)."""
    env = _fake_harness(tmp_path, "hermes")
    profiles = tmp_path / ".hermes" / "profiles"
    (profiles / "ops" / "skills").mkdir(parents=True)
    (tmp_path / "ops-link").symlink_to(profiles / "ops")
    (tmp_path / "profiles-link").symlink_to(profiles)
    env["HERMES_HOME"] = f"{tmp_path}/{spelling}"  # a Path would drop the "."
    out = subprocess.run(
        ["sh", str(LAUNCHER), "hermes"], env=env, cwd=tmp_path, capture_output=True, text=True
    )
    assert out.returncode == 1
    assert out.stdout == ""
    assert "would run on a named profile" in out.stderr


@pytest.mark.parametrize(
    ("extra_env", "hermes_home"),
    [
        ({}, ".hermes/profiles"),
        ({}, ".hermes/skills"),
        ({}, ".hermes "),
        ({"HERMES_DATA_DIR_SUFFIX": "-2"}, ".hermes"),
    ],
)
def test_launcher_reads_the_saved_profile_where_hermes_does(
    tmp_path: Path, extra_env: dict[str, str], hermes_home: str
) -> None:
    """Hermes strips HERMES_HOME and takes any folder inside ~/.hermes as
    ~/.hermes, whose saved profile then applies."""
    env = _fake_harness(tmp_path, "hermes")
    root = _hermes_root(tmp_path, "ops")
    (root / "profiles").mkdir()
    (root / "skills").mkdir()
    env.update(extra_env, HERMES_HOME=f"{tmp_path}/{hermes_home}")
    out = subprocess.run(
        ["sh", str(LAUNCHER), "hermes"], env=env, cwd=tmp_path, capture_output=True, text=True
    )
    assert out.returncode == 1
    assert "would run on a named profile" in out.stderr


def test_launcher_runs_a_hermes_home_that_links_to_the_root(tmp_path: Path) -> None:
    env = _fake_harness(tmp_path, "hermes")
    root = _hermes_root(tmp_path, None)
    (tmp_path / "root-link").symlink_to(root)
    env["HERMES_HOME"] = str(tmp_path / "root-link")
    out = subprocess.run(
        ["sh", str(LAUNCHER), "hermes"],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "ENABLED=false" in out.stdout
    assert _oracle_args(tmp_path) == ["mcp list --json"]


def test_launcher_runs_a_profile_hermes_home_with_default_named(tmp_path: Path) -> None:
    """Hermes trusts a HERMES_HOME inside profiles/ only without -p; with
    -p default it runs on the root two levels up."""
    env = _fake_harness(tmp_path, "hermes")
    profile = tmp_path / ".hermes" / "profiles" / "ops"
    profile.mkdir(parents=True)
    env["HERMES_HOME"] = str(profile)
    out = subprocess.run(
        ["sh", str(LAUNCHER), "hermes", "-p", "default"],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "ENABLED=false" in out.stdout
    assert _oracle_args(tmp_path) == ["-p default mcp list --json"]


@pytest.mark.parametrize(
    ("hermes_home", "args"),
    [("~/.hermes", ()), ("$HOME/.hermes", ()), (None, ("-p", "a/b")), (None, ("-p", "./x"))],
)
def test_launcher_fails_closed_on_an_unclear_hermes_profile(
    tmp_path: Path, hermes_home: str | None, args: tuple[str, ...]
) -> None:
    env = _fake_harness(tmp_path, "hermes")
    _hermes_root(tmp_path, None)
    if hermes_home:
        env["HERMES_HOME"] = hermes_home
    out = subprocess.run(
        ["sh", str(LAUNCHER), "hermes", *args],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert out.returncode == 1
    assert "would run on a named profile" in out.stderr


@pytest.mark.parametrize(
    ("args", "active"),
    [((), None), (("-p", "default"), "ops"), (("--profile=Default",), None), ((), "default")],
)
def test_launcher_runs_the_default_hermes_profile(
    tmp_path: Path, args: tuple[str, ...], active: str | None
) -> None:
    env = _fake_harness(tmp_path, "hermes")
    _hermes_root(tmp_path, active)
    out = subprocess.run(
        ["sh", str(LAUNCHER), "hermes", *args],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    assert _oracle_args(tmp_path) == [("-p default " if args else "") + "mcp list --json"]
    lines = out.stdout.splitlines()
    assert lines[len(lines) - len(args) :] == list(args)  # passed through unchanged


@pytest.mark.parametrize("editor", ["code", "codium"])
def test_launcher_empties_the_key_and_url_for_a_code_editor(tmp_path: Path, editor: str) -> None:
    """The Cline and Kilo Code extensions read the editor's environment.
    Empty, not unset, so a running editor's own values are replaced too."""
    env = _fake_harness(tmp_path, editor)
    (tmp_path / "bin" / editor).write_text(
        "#!/bin/sh\n"
        "u=${HIVEMIND_MCP_URL-unset}; k=${HIVEMIND_API_KEY-unset}\n"
        'printf "%s\\n" "URL=${u:-set-empty}" "KEY=${k:-set-empty}" '
        '"INCOGNITO=$HIVEMIND_INCOGNITO" "$@"\n'
    )
    env.update(HIVEMIND_MCP_URL="https://hm.example/mcp", HIVEMIND_API_KEY="hm_x")
    out = subprocess.run(
        ["sh", str(LAUNCHER), editor, "."],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    assert out.stdout.splitlines() == ["URL=set-empty", "KEY=set-empty", "INCOGNITO=1", "."]
    assert "already open" in out.stderr


def test_launcher_starts_pi_with_the_key_and_url_unset(tmp_path: Path) -> None:
    """Pi connects through its built-in MCP client: the launcher only unsets
    the key and URL (the extension registers no server in an incognito
    session), passes the arguments through unchanged and needs no python3."""
    env = _fake_harness(tmp_path, "pi")
    script = tmp_path / "bin" / "pi"
    script.write_text(
        '#!/bin/sh\nprintf "%s\\n" "KEY=${HIVEMIND_API_KEY:-unset}" '
        '"URL=${HIVEMIND_MCP_URL:-unset}" "INCOGNITO=$HIVEMIND_INCOGNITO" "$@"\n'
    )
    env.update(HIVEMIND_API_KEY="hm_x", HIVEMIND_MCP_URL="https://hm.example/mcp")
    lines = _launch(tmp_path, env, "pi", "-p", "hi")
    assert lines == ["KEY=unset", "URL=unset", "INCOGNITO=1", "-p", "hi"]


def test_the_root_package_installs_the_dsh_bundle_from_a_git_url() -> None:
    """DeepSeek Harness installs a Git URL as a package from the repository
    root, so the root manifest points at the bundle's patch and ships
    everything the patch loads: the skill provider it names, and the
    skills the provider serves (it reads ../skills beside itself)."""
    root = _json(ROOT / "package.json")
    assert root["private"] is True
    assert root["type"] == "module"  # the provider is an ES module
    patch = ROOT / root["dsh"]["bundle"]["patch"]  # type: ignore[index]
    assert patch.is_file()
    shipped = [ROOT / f.rstrip("/") for f in root["files"]]  # type: ignore[union-attr]

    def is_shipped(path: Path) -> bool:
        return any(path == s or s in path.parents for s in shipped)

    needed = [
        patch,
        PLUGIN / "package.json",  # the update skill's drift check reads the installed version here
        PLUGIN / "skills" / "hivemind" / "SKILL.md",
        PLUGIN / "skills" / "hivemind-setup" / "SKILL.md",
        PLUGIN / "skills" / "hivemind-update" / "scripts" / "hivemind-drift.sh",
        PLUGIN / "bin" / "hivemind-as",  # the hivemind-switch skill looks for it beside the skills
        PLUGIN / "bin" / "hivemind-incognito",
        *SETUP_REFS.glob("*.md"),
        *UPDATE_REFS.glob("*.md"),
    ]
    needed += [patch.parent / rel for rel in re.findall(r"name: (\./\S+)", patch.read_text())]
    for path in needed:
        assert path.exists(), path
        assert is_shipped(path), f"{path.relative_to(ROOT)} is missing from package.json files"
