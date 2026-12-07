from __future__ import annotations

import pytest

from hivemind_memory import READ_TOOLS
from hivemind_memory.formats import ToolDefinition, select_tools
from hivemind_memory.langchain import langchain_tools
from tests.conftest import Connected

SERVER_ORDER = ["hive_whoami", "hive_search", "hive_get"]


async def test_all_tools_by_default(connected: Connected) -> None:
    async with connected() as hive:
        assert [tool["name"] for tool in hive.selected_tools()] == SERVER_ORDER


async def test_include_keeps_the_servers_order(connected: Connected) -> None:
    async with connected() as hive:
        chosen = hive.selected_tools(include=["hive_get", "hive_whoami"])
    assert [tool["name"] for tool in chosen] == ["hive_whoami", "hive_get"]


async def test_exclude_applies_after_include(connected: Connected) -> None:
    async with connected() as hive:
        chosen = hive.selected_tools(include=["hive_get", "hive_search"], exclude=["hive_get"])
    assert [tool["name"] for tool in chosen] == ["hive_search"]


async def test_an_unknown_name_is_refused(connected: Connected) -> None:
    async with connected() as hive:
        with pytest.raises(ValueError, match="hive_serch"):
            hive.selected_tools(exclude=["hive_serch"])


async def test_one_string_is_refused(connected: Connected) -> None:
    async with connected() as hive:
        with pytest.raises(TypeError):
            hive.selected_tools(include="hive_search")


async def test_every_format_and_the_adapter_take_the_selection(connected: Connected) -> None:
    async with connected() as hive:
        only = ["hive_search"]
        assert [t["name"] for t in hive.anthropic_tools(include=only)] == only
        assert [t["function"]["name"] for t in hive.openai_tools(include=only)] == only
        assert [t["name"] for t in hive.openai_responses_tools(include=only)] == only
        assert [t.name for t in langchain_tools(hive, exclude=["hive_whoami", "hive_get"])] == only
        assert len(hive.tools) == 3


def test_read_tools_are_the_five_reads() -> None:
    tools = [
        ToolDefinition(name=name, description="", input_schema={})
        for name in [*READ_TOOLS, "hive_write", "hive_feedback"]
    ]
    chosen = select_tools(tools, include=READ_TOOLS)
    assert [tool["name"] for tool in chosen] == list(READ_TOOLS)
    assert "hive_write" not in READ_TOOLS
