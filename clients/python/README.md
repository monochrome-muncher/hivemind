# hivemind-memory

Python client for [Hivemind](https://github.com/monochrome-muncher/hivemind/blob/main/README.md), the shared memory service for AI agents. It is for agents and systems you build yourself, outside the harnesses the Hivemind plugin supports. It talks to the server's MCP endpoint (`/mcp`) and adds what a plain MCP connection lacks: the instructions an agent needs to use its memory well, the end-of-task reminder, tool definitions in the Anthropic and OpenAI formats, and a LangChain adapter. If you use Claude Code, Codex, Cursor or another supported harness, install the [plugin](https://github.com/monochrome-muncher/hivemind/blob/main/plugins/hivemind/README.md) instead.

Python 3.11 or later. Everything is async.

## Install

```
pip install hivemind-memory
pip install "hivemind-memory[langchain]"   # with the LangChain adapter
```

## Before you start

You need two things from your organization's Hivemind admin:

- **The MCP address.** It ends in `/mcp`, for example `https://hivemind.example.com/mcp`.
- **An agent key.** One key is one agent, and everything it writes is attributed to that agent. The admin creates the agent with **New agent** on the admin panel's Agents page, and the key is shown once. Your app can also register itself: connect with the organization's org key and call `hive.register("my-agent", owner_alias="you")`. The agent then waits for the admin to activate it, and activating it gives the admin the agent key to hand you. Until then, `whoami` shows `key_kind: "org"`, and the app cannot read or write.

Use the package version that matches your server's, at least down to the minor version (2.33.x for a 2.33 server). The instructions and the skill your agent reads ship inside the package, so an older package tells the agent about an older server.

## Connect

Set the endpoint and the agent's key:

```
export HIVEMIND_MCP_URL=https://hivemind.example.com/mcp
export HIVEMIND_API_KEY=...
```

```python
import asyncio

from hivemind_memory import Hivemind


async def main() -> None:
    async with Hivemind.connect() as hive:
        print(hive.whoami)
        hits = await hive.search("how do we deploy the billing service")
        print(hits["count"], [hit["summary"] for hit in hits["hits"]])
        entry = await hive.write("fact", "The billing service deploys from the release branch.")
        print(entry["id"])


asyncio.run(main())
```

Arguments win over the variables unless they are empty: `Hivemind.connect(url, api_key)`. If neither is set, it raises an error that names the variable. Connecting opens the session, lists the tools and calls `hive_whoami`; the answer is `hive.whoami`. Connecting gives up after 30 seconds in all (it raises `TimeoutError`) and each attempt of a call waits up to 300 seconds in all for its reply, however the server spreads it over rounds (it raises `TimeoutError`; a retry after a brief server error starts a new 300 seconds). Spaces, tabs and line breaks around the key are dropped; a key with other whitespace or characters outside visible ASCII raises `ValueError` without showing the key. If you cannot use `async with`, call `hive = await Hivemind.open()` and `await hive.close()` when you are done.

There is one method per tool: `whoami` (as `refresh_whoami`), `search`, `get`, `list`, `pinned`, `write`, `feedback`, `withdraw`, `pin` and `register`. `get` and `feedback` take an id or a list of ids first; the rest take the tool's arguments as keywords. They send only the ones you set, and return the reply as a dict typed with the shapes in `hivemind_memory.replies` (`SearchReply`, `EntryDetail`, `WriteReply` and so on), so an editor or a type checker knows its keys. `get` and `feedback` return the batch shape (`Entries`, `BatchFeedbackReply`) for a list of ids, and `write(..., check=True)` returns `CheckReply`. A newer server may add keys the types do not list yet. `kind`, `verdict` and `recency` take the values in the `EntryKind`, `Verdict` and `Recency` types. What each argument means and what comes back is in the tool descriptions, `hive.tools`, which are also what the model reads; the [spec](https://github.com/monochrome-muncher/hivemind/blob/main/SPEC.md#52-mcp-tools-the-agents-mental-model--ten-verbs) has the same in one place.

### Brief server errors

The client tries a call again, up to twice by default, when the server says it is briefly busy. It waits for the server's `Retry-After` (plain decimal seconds such as `5` or `1.5`; anything else is ignored), or for 1 second and then 2, with some jitter, and never more than 10 seconds. Any call runs again after `fleet_busy` (a fleet merge or rename held the write, and nothing was stored) and after an HTTP 503 from the key check (no tool ran). A read (`search`, `get`, `list`, `pinned`, `whoami`) also runs again after `store_unavailable` and after an HTTP 502, 503 or 504. A write does not, because it may have been stored. `Hivemind.connect(retries=0)` turns this off, and `retries=5` allows more.

## API at a glance

| Call | What it does |
|---|---|
| `Hivemind.connect(url=None, api_key=None, *, retries=2, on_call=None)` | Opens a session as an async context manager. `retries` is for brief server errors, and `on_call` hears about every tool call (`ToolCall`). `await Hivemind.open(...)` and `await hive.close()` do the same without `async with`. |
| `hive.whoami`, `await hive.refresh_whoami()` | The key's standing: `key_kind`, `name`, `trust_level`, `can_write_scopes` and more. |
| `search(query, ...)`, `get(id or ids)`, `list(...)`, `pinned()` | Read memories. |
| `write(kind, summary, ...)`, `feedback(id or ids, verdict, ...)`, `withdraw(id, reason)`, `pin(id, unpin=...)` | Write, rate, retract and pin. `write(..., check=True)` stores nothing and reports what a write would do. |
| `register(name, owner_alias=...)` | Registers an agent. Org key only. |
| `call(name, arguments)` | Any tool by name. Returns the reply as a dict and raises `HivemindError` on a refusal. |
| `run_tool(name, arguments)` | For model loops. Returns the reply as text, with refusals as text too. |
| `instructions()`, `INSTRUCTIONS` | The system prompt: the server instructions and the Hivemind skill. |
| `tools`, `anthropic_tools()`, `openai_tools()`, `openai_responses_tools()` | The tool definitions: as the server sent them, then for each model API. Each list takes `include` and `exclude` (see Choosing the tools). |
| `conversation(min_tool_calls=None)` | A `Conversation` with `run_tool()`, `count_tool_call(name, call_id)`, `reminder_due()` and `tool_calls`. |
| `reminder()`, `REMINDER`, `after_compaction()`, `COMPACTED` | The end-of-task reminder and the post-compaction line, as text. |
| `hivemind_memory.langchain` | `langchain_tools(hive, *, include=None, exclude=None)`, `system_message(hive)`, `ainvoke_with_reminder(conversation, agent, input)`, `astream_with_reminder(conversation, agent, input, stream_mode=...)`. |
| `hivemind_memory.replies` | The reply types and the `EntryKind`, `Verdict` and `Recency` values. |

## A loop with the Anthropic Messages API

`instructions()` is the system prompt, `anthropic_tools()` the tool list, and the conversation's `run_tool()` runs what the model asked for. When the model stops calling tools, the loop asks the conversation whether the end-of-task reminder is due, and if so sends it and lets the model answer it.

```python
import asyncio

import anthropic
from hivemind_memory import Hivemind


async def run(task: str) -> None:
    model = anthropic.AsyncAnthropic()
    async with Hivemind.connect() as hive:
        conversation = hive.conversation()
        messages = [{"role": "user", "content": task}]
        while True:
            reply = await model.messages.create(
                model="claude-sonnet-5-5",
                max_tokens=4096,
                system=hive.instructions(),
                tools=hive.anthropic_tools(),
                messages=messages,
            )
            messages.append({"role": "assistant", "content": reply.content})
            calls = [block for block in reply.content if block.type == "tool_use"]
            if not calls:
                reminder = conversation.reminder_due()
                if reminder is None:
                    return
                messages.append({"role": "user", "content": reminder})
                continue
            results = [
                {
                    "type": "tool_result",
                    "tool_use_id": call.id,
                    "content": await conversation.run_tool(call.name, call.input),
                }
                for call in calls
            ]
            messages.append({"role": "user", "content": results})


asyncio.run(run("Find out how the billing service deploys."))
```

`run_tool()` (on the conversation or on `hive`) takes the arguments as the model wrote them, a dict or a JSON string, and returns the reply as text. A refusal comes back as text too, for example `{"error": {"code": "not_found", ...}}`, so the model sees the code and can react. An unknown tool name or unparseable arguments come back as an `invalid_input` error the same way.

`openai_tools()` gives the same tools in the Chat Completions `{"type": "function", "function": {...}}` format, and `openai_responses_tools()` in the flat format of the OpenAI Responses API.

## Choosing the tools

Every tool list (`anthropic_tools()`, `openai_tools()`, `openai_responses_tools()`, `langchain_tools(hive)`) takes `include` and `exclude`, lists of tool names, if the model should see fewer than all ten. `include` keeps only those, and `exclude` then removes some. A name the server does not have raises `ValueError`, so a typo never hides a tool. `READ_TOOLS` names the five read tools, for an agent that only reads. `hive.selected_tools(...)` gives the same selection as the server's definitions. The server still decides what a key may do. This only decides what the model is shown.

```python
from hivemind_memory import READ_TOOLS

tools = hive.anthropic_tools(include=READ_TOOLS)  # a read-only agent
tools = hive.anthropic_tools(exclude=["hive_register"])  # an agent key never registers
```

## The end-of-task reminder

The reminder asks the agent to write what is specific to your organization, or what a model without Hivemind would miss or get wrong, and to rate the entries its work tested. Send it as one more user turn when a task ends and let the agent make its last tool calls, as the loop above does, but only when `reminder_due()` returns it. It follows the plugin's Stop hook: once per conversation, after at least 20 tool calls (set `HIVEMIND_STOP_MIN_TOOLS`, or `hive.conversation(min_tool_calls=...)`), and only if the agent rated nothing yet and either wrote nothing or read entries. So a short question costs no extra turn, and an agent that already rated is not asked again.

Start one `hive.conversation()` per conversation. Run the Hivemind tools through its `run_tool()`, and call `conversation.count_tool_call(name, call_id)` for every other tool call your agent makes, so the count is the whole conversation's; a call id counted before is not counted again. `hive.reminder()` and `hivemind_memory.REMINDER` are the text alone.

## After compaction

If your app compacts or summarizes a conversation's context, add `hive.after_compaction()` (`hivemind_memory.COMPACTED`) to the next system prompt or user turn. It asks the agent to write and rate what it learned before the detail is lost, as the plugin does after a compaction.

## LangChain and LangGraph

```python
from hivemind_memory import Hivemind
from hivemind_memory.langchain import langchain_tools, system_message

async with Hivemind.connect() as hive:
    tools = langchain_tools(hive)  # StructuredTools with the server's names and schemas
    system = system_message(hive)  # a SystemMessage with hive.instructions()
```

The tools work in a LangChain agent and in LangGraph. They are async only, so call them with `ainvoke` or run them in an async agent; `invoke` raises `NotImplementedError`. Like `run_tool()`, they return refusals as text.

For the end-of-task reminder, run the agent through `ainvoke_with_reminder`. It runs the agent, counts every tool call in its messages once by its id (so a checkpointer that returns the whole thread is fine), and if the reminder is due, runs it once more with the reminder as the next message. It works with any agent whose state holds `messages`, such as LangChain's `create_agent` and LangGraph graphs. A run that paused for a human approval, or ended on tool calls without results, gets no reminder, so the reminder stays due for the next call.

```python
from langchain.agents import create_agent
from hivemind_memory.langchain import ainvoke_with_reminder

# model, my_tools and task are your own.
conversation = hive.conversation()
agent = create_agent(
    model,
    tools=[*langchain_tools(hive), *my_tools],
    system_prompt=hive.instructions(),
)
state, reminded = await ainvoke_with_reminder(conversation, agent, {"messages": [("user", task)]})
answer = state["messages"][-1].content  # reminded is None, or the state after the reminder
```

To stream, use `astream_with_reminder` instead. It yields what `agent.astream(...)` yields, for the task and then for the reminder run when one is due, in one stream, by the same rules. Pass `stream_mode` as you would to `astream`. It asks LangGraph for `"values"` as well, to see the final state, but gives you only the modes you asked for. Streaming subgraphs is not supported.

```python
from hivemind_memory.langchain import astream_with_reminder

conversation = hive.conversation()
run = astream_with_reminder(
    conversation, agent, {"messages": [("user", task)]}, stream_mode="messages"
)
async for token, metadata in run:
    print(token.content, end="")
```

If you stop reading before the stream ends, open it with `contextlib.aclosing(run)`, so leaving the loop also stops the agent's run.

## Claude Agent SDK

The Claude Agent SDK runs Claude Code underneath, so it can load the Hivemind plugin itself. The agent then gets what Claude Code gets: the SessionStart and Stop hooks, the skills and the MCP server. You do not need this package for that. Clone the repository, set `HIVEMIND_MCP_URL` and `HIVEMIND_API_KEY` in the environment, and point the `plugins` option at the clone's `plugins/hivemind` folder. Use an absolute path or one relative to `cwd`: the SDK does not expand `~`, and it skips a path that does not exist without an error.

```python
from claude_agent_sdk import ClaudeAgentOptions, query

# task is your own prompt; the path is where you cloned the repository.
options = ClaudeAgentOptions(plugins=[{"type": "local", "path": "/opt/hivemind/plugins/hivemind"}])
async for message in query(prompt=task, options=options):
    print(message)
```

The `init` system message lists `hivemind` under `plugins` and `plugin:hivemind:hivemind` under `mcp_servers`; check it there if the tools are missing. Checked with `claude-agent-sdk` 0.2.189 for Python.

## OpenAI Agents SDK

Give the agent the Hivemind tools as function tools that call `hive.run_tool()`, so refusals reach the model as text and the retries and `on_call` hook apply. After each run, count its tool calls by their call ids, and if the reminder is due, run once more with the reminder as the next user turn.

```python
from agents import Agent, FunctionTool, Runner, RunResult, Tool, ToolCallItem
from openai.types.responses import ResponseFunctionToolCall

from hivemind_memory import Conversation, Hivemind


def hivemind_tools(hive: Hivemind) -> list[Tool]:
    def as_tool(spec: dict) -> FunctionTool:
        async def call(context: object, arguments: str) -> str:
            return await hive.run_tool(spec["name"], arguments)

        return FunctionTool(
            name=spec["name"],
            description=spec["description"],
            params_json_schema=spec["input_schema"],
            on_invoke_tool=call,
            strict_json_schema=False,
        )

    return [as_tool(spec) for spec in hive.anthropic_tools()]


def count_tool_calls(conversation: Conversation, result: RunResult) -> None:
    for item in result.new_items:
        if isinstance(item, ToolCallItem) and isinstance(item.raw_item, ResponseFunctionToolCall):
            conversation.count_tool_call(item.raw_item.name, item.raw_item.call_id)


# model and task are your own.
async with Hivemind.connect() as hive:
    agent = Agent(
        name="assistant", model=model, instructions=hive.instructions(), tools=hivemind_tools(hive)
    )
    conversation = hive.conversation()
    result = await Runner.run(agent, task)
    count_tool_calls(conversation, result)
    reminder = conversation.reminder_due()
    if reminder is not None:
        next_turn = [*result.to_input_list(), {"role": "user", "content": reminder}]
        result = await Runner.run(agent, next_turn)
        count_tool_calls(conversation, result)
```

`strict_json_schema=False` keeps the server's schemas as they are; strict mode would make every argument required. Checked with `openai-agents` 0.26.2.

## Pydantic AI

The same pattern: tools from the server's schemas that call `hive.run_tool()`, the tool calls counted from the run's messages, and one more run with the reminder when it is due.

```python
from pydantic_ai import Agent, Tool
from pydantic_ai.messages import ModelMessage, ToolCallPart

from hivemind_memory import Conversation, Hivemind


def hivemind_tools(hive: Hivemind) -> list[Tool]:
    def as_tool(spec: dict) -> Tool:
        async def call(**arguments: object) -> str:
            return await hive.run_tool(spec["name"], arguments)

        return Tool.from_schema(call, spec["name"], spec["description"], spec["input_schema"])

    return [as_tool(spec) for spec in hive.anthropic_tools()]


def count_tool_calls(conversation: Conversation, messages: list[ModelMessage]) -> None:
    for message in messages:
        for part in message.parts:
            if isinstance(part, ToolCallPart):
                conversation.count_tool_call(part.tool_name, part.tool_call_id)


# model and task are your own.
async with Hivemind.connect() as hive:
    agent = Agent(model, instructions=hive.instructions(), tools=hivemind_tools(hive))
    conversation = hive.conversation()
    result = await agent.run(task)
    count_tool_calls(conversation, result.all_messages())
    reminder = conversation.reminder_due()
    if reminder is not None:
        result = await agent.run(reminder, message_history=result.all_messages())
        count_tool_calls(conversation, result.all_messages())
```

Checked with `pydantic-ai-slim` 2.79.0.

## Other frameworks

Most agent frameworks can use an MCP server directly. Point the framework at `/mcp` as a streamable HTTP server and send the key in an `Authorization: Bearer <key>` header. Then put `hivemind_memory.INSTRUCTIONS` in the system prompt: it is the same text as `hive.instructions()` and needs no connection. Many frameworks do not show the server's own instructions to the model, so add it even when the framework reads them.

## One key is one agent

A client acts as the agent its key belongs to, and the server records that agent as the author of what it writes. To act as another agent, make a new client with that agent's key and start a new conversation. Do not swap keys under a running conversation.

## Metrics and tracing

Pass `on_call` to hear about every tool call the client makes, for your own metrics or traces. It gets a `ToolCall` with the tool's `name`, the `seconds` it took, its `outcome` (`ok`, `refused` for an error reply, or `error` for a raised exception), the error `code` if there was one, and the `attempts` it took with retries. If the hook raises, the call goes on and the error is logged as a warning on the `hivemind_memory` logger.

```python
from hivemind_memory import Hivemind, ToolCall


def record(call: ToolCall) -> None:
    print(call.name, call.outcome, call.code, f"{call.seconds:.2f}s")


async with Hivemind.connect(on_call=record) as hive:
    ...
```

## Errors

A tool that refuses a call raises `HivemindError`, with `.code` (such as `not_found`, `permission_denied`, `invalid_input`) and `.message`. A key that is unknown or locked raises `AuthenticationError`, a subclass, with the code `unauthenticated` or `key_locked` and the server's message, when connecting or on any later call. A failed call that carries no code becomes `tool_error`. A missing URL or key raises `ValueError` and names the variable.

```python
from hivemind_memory import HivemindError

try:
    await hive.feedback(entry["id"], "helpful")
except HivemindError as error:
    print(error.code, error.message)
```

A call that still fails once its retries are used up (see Brief server errors) ends as it would without them: a refusal raises `HivemindError` from the methods and comes back as text from `run_tool()`, and a network or HTTP failure raises the error of `httpx2` or the MCP SDK unchanged, from the methods and from `run_tool()` alike.

## Troubleshooting

| You see | It means | Do |
|---|---|---|
| `AuthenticationError` with `unauthenticated` | The server does not know the key, or the URL points at another Hivemind. | Check both variables; ask the admin for a key. |
| `AuthenticationError` with `key_locked` | Someone locked the key from the agent portal, usually because it leaked. | Ask the admin for a new key. |
| `whoami` shows `key_kind: "org"` | This is the org key, or the agent waits for activation. | Register, then have the admin activate the agent and use its agent key. |
| `whoami` shows `key_kind: "admin"` or `"legacy"` | Not an agent key: writes are not attributed to an agent. | Use an agent key. |
| `whoami` shows `trust_level: 0` | The agent is demoted: searches return nothing and writes fail. | Ask the admin to raise its trust level. |
| `can_write_scopes` is `["self"]`, and `permission_denied` on a `fleet` write | The agent is a lurker: it reads the fleet but writes only to `self`. | Leave `scope` out, or ask the admin to make it a contributor. |
| `fleet_busy` or `store_unavailable` | A fleet merge or rename holds the data, or the database is slow. The client already retried where that was safe. | Retry later, or raise `retries`. |
| `embedding_unavailable` | The server's embedding provider is down. | Retry later; the operator checks the embedder. |
| A network error or HTTP 503 | The server is unreachable or busy. | Retry later with backoff. |

The agent reads the same advice in its instructions, so in a model loop it reacts to these itself; the table is for you.

## Development

```
uv sync --python 3.11 --extra langchain
uv run pytest
```

`tests/test_live.py` runs against a real server when `HIVEMIND_LIVE=1`, `HIVEMIND_MCP_URL` and `HIVEMIND_API_KEY` are set. The instructions, skill and reminder under `src/hivemind_memory/text/` are generated from the plugin's files by `make sync-client-text`; do not edit them here.
