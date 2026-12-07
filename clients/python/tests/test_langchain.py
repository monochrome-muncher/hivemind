from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import aclosing
from typing import Any

import pytest
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage

from hivemind_memory import Conversation
from hivemind_memory.langchain import (
    ainvoke_with_reminder,
    astream_with_reminder,
    langchain_tools,
    system_message,
)
from tests.conftest import Connected


async def test_one_tool_per_server_tool_with_its_schema(connected: Connected) -> None:
    async with connected() as hive:
        tools = {tool.name: tool for tool in langchain_tools(hive)}
        assert set(tools) == {"hive_whoami", "hive_search", "hive_get"}
        assert tools["hive_search"].description == "Search the pool."
        assert tools["hive_search"].args["query"]["type"] == "string"


async def test_invoking_a_tool_returns_the_reply_text(connected: Connected) -> None:
    async with connected() as hive:
        search = next(t for t in langchain_tools(hive) if t.name == "hive_search")
        reply = await search.ainvoke({"query": "pgvector"})
        assert json.loads(reply)["hits"][0]["summary"] == "pgvector"


async def test_a_refusal_reaches_the_model_as_text(connected: Connected) -> None:
    async with connected() as hive:
        get = next(t for t in langchain_tools(hive) if t.name == "hive_get")
        reply = await get.ainvoke({"entry_id": "missing"})
        assert json.loads(reply)["error"]["code"] == "not_found"


async def test_system_message_carries_the_instructions(connected: Connected) -> None:
    async with connected() as hive:
        message = system_message(hive)
        assert isinstance(message, SystemMessage)
        assert message.content == hive.instructions()


class _ScriptedAgent:
    """Stands in for a compiled agent: answers each run with the scripted new messages."""

    def __init__(self, *runs: list[BaseMessage]) -> None:
        self.runs = list(runs)
        self.inputs: list[dict[str, Any]] = []

    async def ainvoke(self, input: dict[str, Any], /, *args: Any, **kwargs: Any) -> dict[str, Any]:
        self.inputs.append(input)
        return {"messages": [*input["messages"], *self.runs.pop(0)]}


def _calling(*names: str) -> AIMessage:
    return AIMessage(
        content="", tool_calls=[{"name": name, "args": {}, "id": name} for name in names]
    )


async def test_ainvoke_with_reminder_runs_once_more_when_due(connected: Connected) -> None:
    async with connected() as hive:
        conversation = hive.conversation(min_tool_calls=2)
        agent = _ScriptedAgent(
            [_calling("hive_search", "app_tool"), AIMessage(content="the answer")],
            [AIMessage(content="nothing new")],
        )
        task = {"messages": [HumanMessage(content="the task")]}
        state, reminded = await ainvoke_with_reminder(conversation, agent, task)
        assert state["messages"][-1].content == "the answer"
        assert reminded is not None
        assert reminded["messages"][-1].content == "nothing new"
        assert agent.inputs[1]["messages"][-1].content == hive.reminder()
        assert conversation.tool_calls == 2


async def test_ainvoke_with_reminder_stops_when_not_due(connected: Connected) -> None:
    async with connected() as hive:
        conversation = hive.conversation(min_tool_calls=5)
        agent = _ScriptedAgent([AIMessage(content="the answer")])
        task = {"messages": [HumanMessage(content="the task")]}
        _state, reminded = await ainvoke_with_reminder(conversation, agent, task)
        assert reminded is None
        assert len(agent.inputs) == 1


async def test_ainvoke_with_reminder_counts_a_returned_thread_once(connected: Connected) -> None:
    async with connected() as hive:
        conversation = hive.conversation(min_tool_calls=3)
        agent = _ScriptedAgent([_calling("hive_feedback", "app_tool")], [AIMessage(content="ok")])
        first, _ = await ainvoke_with_reminder(conversation, agent, {"messages": []})
        await ainvoke_with_reminder(conversation, agent, first)
        assert conversation.tool_calls == 2


async def test_ainvoke_with_reminder_skips_a_run_paused_for_approval(connected: Connected) -> None:
    async with connected() as hive:
        conversation = hive.conversation(min_tool_calls=1)

        class Pausing:
            async def ainvoke(self, input: dict[str, Any], /, **kwargs: Any) -> dict[str, Any]:
                return {"messages": [_calling("hive_search")], "__interrupt__": ["approve?"]}

        _state, reminded = await ainvoke_with_reminder(conversation, Pausing(), {"messages": []})
        assert reminded is None
        assert conversation.tool_calls == 1
        assert conversation.reminder_due() == hive.reminder()


async def test_ainvoke_with_reminder_skips_a_run_ending_on_unanswered_tool_calls(
    connected: Connected,
) -> None:
    async with connected() as hive:
        conversation = hive.conversation(min_tool_calls=1)
        agent = _ScriptedAgent([_calling("hive_search")])
        _state, reminded = await ainvoke_with_reminder(conversation, agent, {"messages": []})
        assert reminded is None
        assert len(agent.inputs) == 1
        assert conversation.reminder_due() == hive.reminder()


class _StreamingAgent:
    """Streams like a LangGraph agent: one ``messages`` and one ``values`` pair per new message."""

    def __init__(self, *runs: list[BaseMessage], interrupt: bool = False) -> None:
        self.runs = list(runs)
        self.interrupt = interrupt
        self.inputs: list[dict[str, Any]] = []
        self.modes: list[list[str]] = []
        self.closed = False

    async def astream(
        self, input: dict[str, Any], /, *, stream_mode: list[str], **kwargs: Any
    ) -> AsyncIterator[tuple[str, Any]]:
        self.inputs.append(input)
        self.modes.append(stream_mode)
        messages = list(input["messages"])
        try:
            for message in self.runs.pop(0):
                messages.append(message)
                yield "messages", (message, {})
                yield "values", {"messages": list(messages)}
        finally:
            self.closed = True
        if self.interrupt:
            yield "values", {"messages": messages, "__interrupt__": ["approve?"]}


async def _streamed(conversation: Conversation, agent: _StreamingAgent, **kwargs: Any) -> list[Any]:
    task = {"messages": [HumanMessage(content="the task")]}
    return [chunk async for chunk in astream_with_reminder(conversation, agent, task, **kwargs)]


async def test_astream_with_reminder_streams_the_reminder_run_when_due(
    connected: Connected,
) -> None:
    async with connected() as hive:
        conversation = hive.conversation(min_tool_calls=2)
        agent = _StreamingAgent(
            [_calling("hive_search", "app_tool"), AIMessage(content="the answer")],
            [AIMessage(content="nothing new")],
        )
        chunks = await _streamed(conversation, agent)
        assert [chunk["messages"][-1].content for chunk in chunks] == [
            "",
            "the answer",
            "nothing new",
        ]
        assert agent.inputs[1]["messages"][-1].content == hive.reminder()
        assert conversation.tool_calls == 2


async def test_astream_with_reminder_yields_only_the_modes_asked_for(
    connected: Connected,
) -> None:
    async with connected() as hive:
        conversation = hive.conversation(min_tool_calls=5)
        agent = _StreamingAgent([AIMessage(content="the answer")])
        single = await _streamed(conversation, agent, stream_mode="messages")
        assert agent.modes[0] == ["messages", "values"]
        assert [message.content for message, _metadata in single] == ["the answer"]

        agent = _StreamingAgent([AIMessage(content="the answer")])
        listed = await _streamed(conversation, agent, stream_mode=["messages"])
        assert [mode for mode, _chunk in listed] == ["messages"]


async def test_astream_with_reminder_closes_the_agent_stream_when_left_early(
    connected: Connected,
) -> None:
    agent = _StreamingAgent([AIMessage(content="one"), AIMessage(content="two")], [])
    async with connected() as hive:
        task = {"messages": [HumanMessage(content="the task")]}
        stream = astream_with_reminder(hive.conversation(), agent, task)
        async with aclosing(stream) as chunks:
            async for _ in chunks:
                break
    assert agent.closed


async def test_astream_with_reminder_stops_when_not_due(connected: Connected) -> None:
    async with connected() as hive:
        conversation = hive.conversation(min_tool_calls=5)
        agent = _StreamingAgent([_calling("hive_search"), AIMessage(content="the answer")])
        await _streamed(conversation, agent)
        assert len(agent.inputs) == 1
        assert conversation.tool_calls == 1


async def test_astream_with_reminder_skips_a_run_paused_for_approval(
    connected: Connected,
) -> None:
    async with connected() as hive:
        conversation = hive.conversation(min_tool_calls=1)
        agent = _StreamingAgent([_calling("hive_search")], interrupt=True)
        await _streamed(conversation, agent)
        assert len(agent.inputs) == 1
        assert conversation.reminder_due() == hive.reminder()


async def test_astream_with_reminder_counts_each_call_once_across_both_runs(
    connected: Connected,
) -> None:
    async with connected() as hive:
        conversation = hive.conversation(min_tool_calls=1)
        agent = _StreamingAgent(
            [_calling("app_tool"), AIMessage(content="the answer")],
            [_calling("hive_write"), AIMessage(content="written")],
        )
        await _streamed(conversation, agent)
        assert conversation.tool_calls == 2


async def test_astream_with_reminder_refuses_subgraphs(connected: Connected) -> None:
    async with connected() as hive:
        with pytest.raises(TypeError, match="subgraphs"):
            await _streamed(hive.conversation(), _StreamingAgent([]), subgraphs=True)
