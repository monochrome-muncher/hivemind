"""Tool definitions as plain data for the Anthropic Messages, OpenAI Chat Completions and OpenAI
Responses formats."""

from __future__ import annotations

import copy
from collections.abc import Iterable
from typing import Any, TypedDict


class ToolDefinition(TypedDict):
    name: str
    description: str
    input_schema: dict[str, Any]


ToolDefinitions = list[ToolDefinition]
ToolSpecs = list[dict[str, Any]]
ToolNames = Iterable[str]

READ_TOOLS = ("hive_search", "hive_get", "hive_list", "hive_pinned", "hive_whoami")


def select_tools(
    tools: ToolDefinitions, include: ToolNames | None = None, exclude: ToolNames | None = None
) -> ToolDefinitions:
    """The tools named in ``include`` (all when ``None``) less those in ``exclude``, in order.

    A name the server does not have is a ``ValueError``, so a typo never hides a tool.
    """
    known = {tool["name"] for tool in tools}
    kept = set(known if include is None else _checked(include, known))
    kept -= set(() if exclude is None else _checked(exclude, known))
    return [tool for tool in tools if tool["name"] in kept]


def _checked(names: ToolNames, known: set[str]) -> list[str]:
    if isinstance(names, str):
        raise TypeError("include and exclude take a list of tool names, not one string")
    names = list(names)
    if unknown := sorted(set(names) - known):
        raise ValueError(f"no such Hivemind tool: {', '.join(unknown)}")
    return names


def anthropic_tools(tools: ToolDefinitions) -> ToolSpecs:
    return [copy.deepcopy(dict(tool)) for tool in tools]


def openai_tools(tools: ToolDefinitions) -> ToolSpecs:
    return [
        {
            "type": "function",
            "function": {
                "name": tool["name"],
                "description": tool["description"],
                "parameters": copy.deepcopy(tool["input_schema"]),
            },
        }
        for tool in tools
    ]


def openai_responses_tools(tools: ToolDefinitions) -> ToolSpecs:
    return [
        {
            "type": "function",
            "name": tool["name"],
            "description": tool["description"],
            "parameters": copy.deepcopy(tool["input_schema"]),
        }
        for tool in tools
    ]
