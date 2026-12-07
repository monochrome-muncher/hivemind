from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast

import pytest
from mcp import Client

from hivemind_memory import AuthenticationError, Hivemind, HivemindError
from hivemind_memory.client import _FailedResponse
from tests.conftest import (
    GOOD_KEY,
    LOCKED_DETAIL,
    LOCKED_KEY,
    Connected,
    HttpServer,
    build_fake_server,
)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HIVEMIND_MCP_URL", raising=False)
    monkeypatch.delenv("HIVEMIND_API_KEY", raising=False)


def test_missing_url_names_the_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HIVEMIND_API_KEY", "k")
    with pytest.raises(ValueError, match="HIVEMIND_MCP_URL"):
        Hivemind.connect()


def test_missing_key_names_the_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HIVEMIND_MCP_URL", "http://x/mcp")
    with pytest.raises(ValueError, match="HIVEMIND_API_KEY"):
        Hivemind.connect()


async def test_arguments_win_over_the_environment(
    monkeypatch: pytest.MonkeyPatch, http_server: HttpServer
) -> None:
    async with http_server() as url:
        monkeypatch.setenv("HIVEMIND_MCP_URL", "http://127.0.0.1:1/mcp")
        monkeypatch.setenv("HIVEMIND_API_KEY", "wrong")
        async with Hivemind.connect(url, GOOD_KEY) as hive:
            assert hive.whoami["key_kind"] == "agent"


async def test_environment_is_used_when_there_are_no_arguments(
    monkeypatch: pytest.MonkeyPatch, http_server: HttpServer
) -> None:
    async with http_server() as url:
        monkeypatch.setenv("HIVEMIND_MCP_URL", url)
        monkeypatch.setenv("HIVEMIND_API_KEY", GOOD_KEY)
        async with Hivemind.connect() as hive:
            assert hive.whoami["name"] == "fake-agent"


async def test_open_and_close(http_server: HttpServer) -> None:
    async with http_server() as url:
        hive = await Hivemind.open(url, GOOD_KEY)
        assert (await hive.search("x"))["count"] == 1
        await hive.close()
        await hive.close()


async def test_a_401_raises_authentication_error(http_server: HttpServer) -> None:
    async with http_server() as url:
        with pytest.raises(AuthenticationError):
            async with Hivemind.connect(url, "not-the-key"):
                pass


async def test_a_locked_key_raises_key_locked_with_the_servers_message(
    http_server: HttpServer,
) -> None:
    async with http_server() as url:
        with pytest.raises(AuthenticationError) as caught:
            async with Hivemind.connect(url, LOCKED_KEY):
                pass
    assert (caught.value.code, caught.value.message) == ("key_locked", LOCKED_DETAIL)


@pytest.mark.parametrize("code", ["unauthenticated", "key_locked"])
async def test_an_unusable_key_in_whoami_raises_authentication_error(code: str) -> None:
    with pytest.raises(AuthenticationError) as caught:
        async with Hivemind._open_target(build_fake_server(whoami_refusal=code)):
            pass
    assert caught.value.code == code


async def test_connect_keeps_whoami_tools_and_instructions(connected: Connected) -> None:
    async with connected() as hive:
        assert dict(hive.whoami) == {"key_kind": "agent", "name": "fake-agent"}
        assert [tool["name"] for tool in hive.tools] == ["hive_whoami", "hive_search", "hive_get"]


class _LoopingToolList:
    """A session whose tool list keeps answering with the same next cursor."""

    async def list_tools(self, cursor: str | None = None) -> Any:
        return SimpleNamespace(tools=[], next_cursor="2")


async def test_a_server_that_repeats_a_tool_list_cursor_is_refused() -> None:
    hive = Hivemind(cast(Client, _LoopingToolList()), _FailedResponse())
    with pytest.raises(HivemindError) as caught:
        await hive._handshake()
    assert caught.value.code == "invalid_reply"


class _OnePageWithEmptyCursor:
    """A session whose only tool list page ends with an empty next cursor."""

    def __init__(self) -> None:
        self.pages = 0

    async def list_tools(self, cursor: str | None = None) -> Any:
        self.pages += 1
        return SimpleNamespace(tools=[], next_cursor="")


async def test_an_empty_tool_list_cursor_ends_the_list(monkeypatch: pytest.MonkeyPatch) -> None:
    session = _OnePageWithEmptyCursor()
    hive = Hivemind(cast(Client, session), _FailedResponse())
    monkeypatch.setattr(hive, "refresh_whoami", _no_whoami)
    await hive._handshake()
    assert session.pages == 1


async def _no_whoami() -> None:
    return None


async def test_an_error_in_the_body_is_not_wrapped_in_an_exception_group(
    connected: Connected,
) -> None:
    with pytest.raises(KeyError):
        async with connected():
            raise KeyError("mine")
