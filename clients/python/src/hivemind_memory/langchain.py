"""LangChain and LangGraph adapter: ``pip install hivemind-memory[langchain]``."""

from __future__ import annotations

from collections.abc import AsyncGenerator, AsyncIterator, Mapping, Sequence
from contextlib import aclosing, asynccontextmanager
from typing import Any, Protocol

try:
    from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
    from langchain_core.tools import BaseTool, StructuredTool
except ImportError as exc:
    raise ImportError(
        "hivemind_memory.langchain needs LangChain: pip install hivemind-memory[langchain]"
    ) from exc

from hivemind_memory.client import Hivemind
from hivemind_memory.conversation import Conversation
from hivemind_memory.formats import ToolDefinition, ToolNames

AgentState = dict[str, Any]


class MessagesAgent(Protocol):
    """An agent whose state carries ``messages``: LangChain's ``create_agent``, LangGraph's graphs."""

    async def ainvoke(self, input: AgentState, /, *args: Any, **kwargs: Any) -> AgentState: ...


class StreamingAgent(Protocol):
    """An agent that streams like LangGraph: ``(mode, chunk)`` pairs for a list ``stream_mode``."""

    def astream(self, input: AgentState, /, *args: Any, **kwargs: Any) -> AsyncIterator[Any]: ...


def langchain_tools(
    hive: Hivemind, *, include: ToolNames | None = None, exclude: ToolNames | None = None
) -> list[BaseTool]:
    """One tool per Hivemind tool, or per selected one (``include``, ``exclude``).

    Refusals come back as text, so the model sees the error code.
    """
    selected = hive.selected_tools(include=include, exclude=exclude)
    return [_tool(hive, definition) for definition in selected]


def system_message(hive: Hivemind) -> SystemMessage:
    return SystemMessage(content=hive.instructions())


async def ainvoke_with_reminder(
    conversation: Conversation, agent: MessagesAgent, input: AgentState, **kwargs: Any
) -> tuple[AgentState, AgentState | None]:
    """Run the agent; if the end-of-task reminder is due, run it once more with the reminder.

    Every tool call in the agent's messages is counted once, by its id, so a checkpointer that
    returns the whole thread does not count earlier turns again. Returns the task's state and the
    reminder run's state, or ``None`` when no reminder was due. A run that paused for a human
    approval, or ended on tool calls without results, is not reminded and keeps the reminder due.
    """
    state = await agent.ainvoke(input, **kwargs)
    _count_tool_calls(conversation, state)
    if _awaits_tool_results(state):
        return state, None
    reminder = conversation.reminder_due()
    if reminder is None:
        return state, None
    history: Sequence[BaseMessage] = state["messages"]
    reminded = await agent.ainvoke(
        {**state, "messages": [*history, HumanMessage(content=reminder)]}, **kwargs
    )
    _count_tool_calls(conversation, reminded)
    return state, reminded


async def astream_with_reminder(
    conversation: Conversation,
    agent: StreamingAgent,
    input: AgentState,
    *,
    stream_mode: str | Sequence[str] = "values",
    **kwargs: Any,
) -> AsyncGenerator[Any, None]:
    """Stream the agent's run and then, if the end-of-task reminder is due, the reminder run.

    Yields what ``agent.astream(input, stream_mode=stream_mode, ...)`` would, for both runs in
    turn. The rules are :func:`ainvoke_with_reminder`'s: every tool call counted once by its id,
    and no reminder after a run that paused for approval or ended on unanswered tool calls.
    """
    if kwargs.get("subgraphs"):
        raise TypeError("astream_with_reminder does not stream subgraphs")
    task = _Streamed(agent, stream_mode, kwargs)
    async with aclosing(task.run(input)) as chunks:
        async for chunk in chunks:
            yield chunk
    state = task.final_state
    _count_tool_calls(conversation, state)
    if _awaits_tool_results(state):
        return
    reminder = conversation.reminder_due()
    if reminder is None:
        return
    reminded = _Streamed(agent, stream_mode, kwargs)
    history: Sequence[BaseMessage] = state.get("messages", [])
    next_turn = {**state, "messages": [*history, HumanMessage(content=reminder)]}
    async with aclosing(reminded.run(next_turn)) as chunks:
        async for chunk in chunks:
            yield chunk
    _count_tool_calls(conversation, reminded.final_state)


class _Streamed:
    """One streamed run: asks for ``values`` too, to know the final state, and yields only the
    modes the caller asked for, in the shape they asked for them."""

    def __init__(
        self, agent: StreamingAgent, stream_mode: str | Sequence[str], kwargs: dict[str, Any]
    ) -> None:
        self.agent, self.kwargs = agent, kwargs
        self.single = isinstance(stream_mode, str)
        self.asked = [stream_mode] if isinstance(stream_mode, str) else list(stream_mode)
        self.final_state: AgentState = {}

    async def run(self, input: AgentState) -> AsyncGenerator[Any, None]:
        modes = list(dict.fromkeys([*self.asked, "values"]))
        async with _closing(self.agent.astream(input, stream_mode=modes, **self.kwargs)) as stream:
            async for mode, chunk in stream:
                if mode == "values":
                    self.final_state = chunk
                if mode in self.asked:
                    yield chunk if self.single else (mode, chunk)


@asynccontextmanager
async def _closing(stream: AsyncIterator[Any]) -> AsyncGenerator[AsyncIterator[Any], None]:
    """Close the agent's stream when the caller stops early, as ``aclosing`` does for generators."""
    try:
        yield stream
    finally:
        close = getattr(stream, "aclose", None)
        if close is not None:
            await close()


def _awaits_tool_results(state: Mapping[str, Any]) -> bool:
    messages = state.get("messages") or []
    last = messages[-1] if messages else None
    return "__interrupt__" in state or (isinstance(last, AIMessage) and bool(last.tool_calls))


def _count_tool_calls(conversation: Conversation, state: Mapping[str, Any]) -> None:
    for message in state.get("messages", []):
        if isinstance(message, AIMessage):
            for call in message.tool_calls:
                conversation.count_tool_call(call["name"], call.get("id"))


def _tool(hive: Hivemind, definition: ToolDefinition) -> BaseTool:
    name = definition["name"]

    async def run(**arguments: Any) -> str:
        sent = {key: value for key, value in arguments.items() if value is not None}
        return await hive.run_tool(name, sent)

    return StructuredTool(
        name=name,
        description=definition["description"],
        args_schema=definition["input_schema"],
        coroutine=run,
    )
