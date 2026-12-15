"""The Hivemind client: one MCP session as one agent."""

from __future__ import annotations

import asyncio
import json
import math
import os
import re
import time
import uuid
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager
from typing import Any, Literal, cast, overload

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import Implementation, RequestParamsMeta, TextContent

from hivemind_memory import retry, text
from hivemind_memory._version import __version__
from hivemind_memory.conversation import Conversation
from hivemind_memory.errors import AUTH_CODES, AuthenticationError, HivemindError
from hivemind_memory.formats import (
    ToolDefinitions,
    ToolNames,
    ToolSpecs,
    anthropic_tools,
    openai_responses_tools,
    openai_tools,
    select_tools,
)
from hivemind_memory.replies import (
    BatchFeedbackReply,
    CheckReply,
    Entries,
    Entry,
    EntryDetail,
    EntryKind,
    FeedbackReply,
    ListReply,
    PinnedReply,
    PinReply,
    Recency,
    RegisterReply,
    SearchReply,
    Verdict,
    WhoAmI,
    WriteReply,
)
from hivemind_memory.retry import HttpFailure
from hivemind_memory.tool_calls import OnCall, Outcome, ToolCall, report

EntryIds = list[str] | tuple[str, ...]

URL_ENV = "HIVEMIND_MCP_URL"
KEY_ENV = "HIVEMIND_API_KEY"

_CONNECT_TIMEOUT = 30.0
_REPLY_TIMEOUT = 300.0
_ASCII_WHITESPACE = " \t\r\n"
_DECIMAL_SECONDS = re.compile(r"[0-9]+(\.[0-9]+)?")
_REJECTED = "the server rejected the API key (HTTP 401)"


def _setting(value: str | None, env_name: str, what: str) -> str:
    resolved = (value or os.environ.get(env_name) or "").strip(_ASCII_WHITESPACE)
    if not resolved:
        raise ValueError(f"no {what}: pass it as an argument or set {env_name}")
    return resolved


def _api_key(value: str | None) -> str:
    key = _setting(value, KEY_ENV, "API key")
    if not (key.isascii() and key.isprintable()) or any(c.isspace() for c in key):
        raise ValueError("the API key must be visible ASCII characters without spaces")
    return key


def _present(arguments: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in arguments.items() if value is not None}


def _entry_arguments(entry: str | Sequence[str]) -> dict[str, Any]:
    if isinstance(entry, str):
        return {"entry_id": entry}
    return {"entry_ids": list(entry)}


def _error_text(code: str, message: str) -> str:
    return json.dumps({"error": {"code": code, "message": message}})


def _model_arguments(arguments: Mapping[str, Any] | str) -> dict[str, Any]:
    if not isinstance(arguments, str):
        return dict(arguments)
    if not arguments.strip():
        return {}
    try:
        parsed = json.loads(arguments)
    except json.JSONDecodeError as exc:
        raise ValueError(f"the arguments are not valid JSON: {exc.msg}") from exc
    if not isinstance(parsed, dict):
        raise ValueError("the arguments must be a JSON object")
    return parsed


def _parsed(text: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def _refusal(reply: Any) -> HivemindError | None:
    """The error behind a reply that is the ``{"error": {"code", "message"}}`` envelope."""
    if not isinstance(reply, dict) or set(reply) != {"error"}:
        return None
    error = reply["error"]
    if not isinstance(error, dict):
        return None
    code, message = str(error.get("code") or ""), str(error.get("message") or "")
    return (AuthenticationError if code in AUTH_CODES else HivemindError)(code, message)


def _refusal_code(reply_text: str) -> str | None:
    error = _refusal(_parsed(reply_text))
    return error.code if error is not None else None


def _single_leaf(exc: BaseException) -> BaseException | None:
    while isinstance(exc, BaseExceptionGroup):
        if len(exc.exceptions) != 1:
            return None
        exc = exc.exceptions[0]
    return exc


@asynccontextmanager
async def _without_task_group_wrapping() -> AsyncIterator[None]:
    """The MCP client runs on a task group, which wraps any error in an exception group."""
    try:
        yield
    except BaseExceptionGroup as group:
        leaf = _single_leaf(group)
        if leaf is None:
            raise
        raise leaf from None


ATTEMPT_META = "hivemind/attempt"


class _FailedResponse:
    """Remembers non-2xx answers, by attempt: the MCP SDK reports them only as a generic error.

    Each tool call attempt carries its own id in ``_meta``, so calls running at once on one
    client never read each other's failures. Requests without one, such as the handshake,
    share the ``None`` slot. A 401 body is ``{"error": "key_locked" | "unauthorized",
    "detail": ...}``; a 503 from the key check is ``{"error": "store_unavailable", ...}`` with
    ``Retry-After``.
    """

    def __init__(self) -> None:
        self._failures: dict[str | None, tuple[HttpFailure, str]] = {}

    async def observe(self, response: httpx2.Response) -> None:
        if response.is_success:
            return
        try:
            body = _parsed((await response.aread()).decode(errors="replace"))
        except httpx2.HTTPError:
            body = None
        body = body if isinstance(body, dict) else {}
        error, detail = body.get("error"), body.get("detail")
        failure = HttpFailure(
            response.status_code,
            error if isinstance(error, str) else None,
            _seconds(response.headers.get("retry-after")),
        )
        self._failures[_attempt_of(response.request)] = (
            failure,
            detail if isinstance(detail, str) else "",
        )

    def take(self, attempt: str | None = None) -> HttpFailure | None:
        """The failure an attempt saw, once; a 401 raises :class:`AuthenticationError`."""
        failure, detail = self._failures.pop(attempt, (None, ""))
        if failure is not None and failure.status == 401:
            code = "key_locked" if failure.error == "key_locked" else "unauthenticated"
            raise AuthenticationError(code, detail or _REJECTED)
        return failure

    def drop(self, attempt: str) -> None:
        self._failures.pop(attempt, None)


def _attempt_of(request: httpx2.Request) -> str | None:
    try:
        message = _parsed(request.content.decode(errors="replace"))
    except httpx2.RequestNotRead:
        return None
    params = message.get("params") if isinstance(message, dict) else None
    meta = params.get("_meta") if isinstance(params, dict) else None
    attempt = meta.get(ATTEMPT_META) if isinstance(meta, dict) else None
    return attempt if isinstance(attempt, str) else None


def _seconds(header: str | None) -> float | None:
    text = (header or "").strip(_ASCII_WHITESPACE)
    if not _DECIMAL_SECONDS.fullmatch(text):
        return None
    seconds = float(text)
    return seconds if math.isfinite(seconds) else None


class _Attempts:
    def __init__(self) -> None:
        self.made = 0


class Hivemind:
    """A connected session. Build one with :meth:`connect` or :meth:`open`."""

    def __init__(
        self,
        client: Client,
        responses: _FailedResponse,
        retries: int = retry.DEFAULT_RETRIES,
        on_call: OnCall | None = None,
    ) -> None:
        self._client = client
        self._responses = responses
        self._retries = retry.checked_retries(retries)
        self._on_call = on_call
        self._stack: AsyncExitStack | None = None
        self.whoami = cast(WhoAmI, {})
        self.tools: ToolDefinitions = []

    @classmethod
    def connect(
        cls,
        url: str | None = None,
        api_key: str | None = None,
        *,
        retries: int = retry.DEFAULT_RETRIES,
        on_call: OnCall | None = None,
    ) -> AbstractAsyncContextManager[Hivemind]:
        """Open a session: ``async with Hivemind.connect() as hive``.

        Arguments win over the ``HIVEMIND_MCP_URL`` and ``HIVEMIND_API_KEY`` variables.
        ``retries`` is how often a call that failed on a brief server error runs again, and
        ``on_call`` hears about every tool call.
        """
        return cls._open_http(
            _setting(url, URL_ENV, "server URL"),
            _api_key(api_key),
            retry.checked_retries(retries),
            on_call,
        )

    @classmethod
    async def open(
        cls,
        url: str | None = None,
        api_key: str | None = None,
        *,
        retries: int = retry.DEFAULT_RETRIES,
        on_call: OnCall | None = None,
    ) -> Hivemind:
        """Like :meth:`connect` for code that cannot use ``async with``; end it with :meth:`close`."""
        stack = AsyncExitStack()
        connecting = cls.connect(url, api_key, retries=retries, on_call=on_call)
        hive = await stack.enter_async_context(connecting)
        hive._stack = stack
        return hive

    async def close(self) -> None:
        if self._stack is not None:
            stack, self._stack = self._stack, None
            await stack.aclose()

    @classmethod
    @asynccontextmanager
    async def _open_http(
        cls, url: str, api_key: str, retries: int, on_call: OnCall | None
    ) -> AsyncIterator[Hivemind]:
        responses = _FailedResponse()
        async with httpx2.AsyncClient(
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=httpx2.Timeout(_CONNECT_TIMEOUT, read=_REPLY_TIMEOUT),
            event_hooks={"response": [responses.observe]},
        ) as http:
            transport = streamable_http_client(url, http_client=http)
            async with cls._open_target(transport, responses, retries, on_call) as hive:
                yield hive

    @classmethod
    @asynccontextmanager
    async def _open_target(
        cls,
        target: Any,
        responses: _FailedResponse | None = None,
        retries: int = retry.DEFAULT_RETRIES,
        on_call: OnCall | None = None,
    ) -> AsyncIterator[Hivemind]:
        """Connect to anything the MCP ``Client`` accepts; tests pass an in-process server."""
        responses = responses or _FailedResponse()
        info = Implementation(name="hivemind-memory", version=__version__)
        async with _without_task_group_wrapping(), AsyncExitStack() as stack:
            try:
                async with asyncio.timeout(_CONNECT_TIMEOUT):
                    client = await stack.enter_async_context(Client(target, client_info=info))
                    hive = cls(client, responses, retries, on_call)
                    await hive._handshake()
            except Exception:
                responses.take()
                raise
            yield hive

    async def _handshake(self) -> None:
        cursor: str | None = None
        seen: set[str] = set()
        while True:
            page = await self._client.list_tools(cursor=cursor)
            self.tools.extend(
                {
                    "name": tool.name,
                    "description": tool.description or "",
                    "input_schema": dict(tool.input_schema),
                }
                for tool in page.tools
            )
            cursor = page.next_cursor
            if not cursor:
                break
            if cursor in seen:
                raise HivemindError("invalid_reply", "the server repeated a tool list cursor")
            seen.add(cursor)
        await self.refresh_whoami()

    async def _call_text(self, name: str, arguments: Mapping[str, Any]) -> str:
        """The reply text, after its retries; the ``on_call`` hook hears how it went."""
        started = time.monotonic()
        attempts = _Attempts()
        try:
            reply = await self._retrying(name, arguments, attempts)
        except Exception as exc:
            code = exc.code if isinstance(exc, HivemindError) else None
            self._report(name, started, attempts, "error", code)
            raise
        code = _refusal_code(reply)
        self._report(name, started, attempts, "ok" if code is None else "refused", code)
        return reply

    def _report(
        self, name: str, started: float, attempts: _Attempts, outcome: Outcome, code: str | None
    ) -> None:
        seconds = time.monotonic() - started
        report(self._on_call, ToolCall(name, seconds, outcome, code, attempts.made))

    async def _retrying(self, name: str, arguments: Mapping[str, Any], attempts: _Attempts) -> str:
        """The reply text, once a brief server error has had its retries (ADR 0180)."""
        while True:
            attempts.made += 1
            attempt_id = uuid.uuid4().hex
            failure: HttpFailure | None = None
            try:
                reply = await self._attempt(name, arguments, attempt_id)
            except Exception:
                failure = self._responses.take(attempt_id)
                if attempts.made > self._retries or not retry.worth_retrying(name, http=failure):
                    raise
            else:
                self._responses.drop(attempt_id)
                code = _refusal_code(reply)
                if attempts.made > self._retries or not retry.worth_retrying(name, code=code):
                    return reply
            await retry.sleep(retry.wait_before(attempts.made, failure))

    async def _attempt(self, name: str, arguments: Mapping[str, Any], attempt_id: str) -> str:
        """One call's reply text; a failed call that is not already the error envelope is wrapped."""
        meta = cast(RequestParamsMeta, {ATTEMPT_META: attempt_id})
        async with asyncio.timeout(_REPLY_TIMEOUT):
            result = await self._client.call_tool(name, dict(arguments), meta=meta)
        reply = "".join(b.text for b in result.content if isinstance(b, TextContent))
        if result.is_error and _refusal(_parsed(reply)) is None:
            return _error_text("tool_error", reply or f"{name} failed")
        return reply

    async def _tool(self, tool: str, /, **arguments: Any) -> dict[str, Any]:
        return await self.call(tool, _present(arguments))

    async def call(self, name: str, arguments: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Call a tool and return its JSON reply; a refusal raises :class:`HivemindError`."""
        reply_text = await self._call_text(name, arguments or {})
        reply = _parsed(reply_text)
        if (error := _refusal(reply)) is not None:
            raise error
        if not isinstance(reply, dict):
            raise HivemindError("invalid_reply", reply_text)
        return reply

    async def run_tool(self, name: str, arguments: Mapping[str, Any] | str) -> str:
        """Run a tool for a model: its arguments, as the model wrote them, in; the reply text out.

        A refusal comes back as the reply text, never as an exception, so the model sees its code.
        """
        if name not in {tool["name"] for tool in self.tools}:
            return _error_text("invalid_input", f"unknown tool {name!r}")
        try:
            parsed = _model_arguments(arguments)
        except ValueError as exc:
            return _error_text("invalid_input", str(exc))
        return await self._call_text(name, parsed)

    def instructions(self) -> str:
        """The system prompt for an agent: the server's instructions, then the ``hivemind`` skill."""
        return text.INSTRUCTIONS

    def reminder(self) -> str:
        """The end-of-task text. :meth:`Conversation.reminder_due` says when to send it."""
        return text.REMINDER

    def after_compaction(self) -> str:
        """The line to add after the app compacts or summarizes a conversation's context."""
        return text.COMPACTED

    def conversation(self, *, min_tool_calls: int | None = None) -> Conversation:
        """Start counting a new conversation's tool calls, for the end-of-task reminder."""
        return Conversation(self, min_tool_calls)

    def selected_tools(
        self, *, include: ToolNames | None = None, exclude: ToolNames | None = None
    ) -> ToolDefinitions:
        """The tools to give a model: ``include`` only those, then ``exclude`` these (ADR 0182)."""
        return select_tools(self.tools, include, exclude)

    def anthropic_tools(
        self, *, include: ToolNames | None = None, exclude: ToolNames | None = None
    ) -> ToolSpecs:
        return anthropic_tools(self.selected_tools(include=include, exclude=exclude))

    def openai_tools(
        self, *, include: ToolNames | None = None, exclude: ToolNames | None = None
    ) -> ToolSpecs:
        """The tools for OpenAI Chat Completions."""
        return openai_tools(self.selected_tools(include=include, exclude=exclude))

    def openai_responses_tools(
        self, *, include: ToolNames | None = None, exclude: ToolNames | None = None
    ) -> ToolSpecs:
        """The tools for the OpenAI Responses API."""
        return openai_responses_tools(self.selected_tools(include=include, exclude=exclude))

    async def refresh_whoami(self) -> WhoAmI:
        """Ask ``hive_whoami`` again, for example after an admin changed the key's trust."""
        self.whoami = cast(WhoAmI, await self.call("hive_whoami"))
        return self.whoami

    async def search(
        self,
        query: str,
        *,
        limit: int | None = None,
        offset: int | None = None,
        kind: EntryKind | None = None,
        tags: Sequence[str] | None = None,
        entities: Sequence[str] | None = None,
        scope: str | None = None,
        author: str | None = None,
        agent: str | None = None,
        occurred_from: str | None = None,
        occurred_to: str | None = None,
        created_from: str | None = None,
        created_to: str | None = None,
        include_inactive: bool | None = None,
        flagged: bool | None = None,
        explore: bool | None = None,
        recency: Recency | None = None,
    ) -> SearchReply:
        """Hybrid search over the pool: compact hits, no bodies."""
        reply = await self._tool(
            "hive_search",
            query=query,
            limit=limit,
            offset=offset,
            kind=kind,
            tags=tags,
            entities=entities,
            scope=scope,
            author=author,
            agent=agent,
            occurred_from=occurred_from,
            occurred_to=occurred_to,
            created_from=created_from,
            created_to=created_to,
            include_inactive=include_inactive,
            flagged=flagged,
            explore=explore,
            recency=recency,
        )
        return cast(SearchReply, reply)

    @overload
    async def get(self, entry: str, *, include_history: bool | None = None) -> EntryDetail: ...
    @overload
    async def get(self, entry: EntryIds) -> Entries: ...
    async def get(
        self, entry: str | Sequence[str], *, include_history: bool | None = None
    ) -> EntryDetail | Entries:
        """One entry in full by id, or up to 10 from a list of ids."""
        reply = await self._tool(
            "hive_get", **_entry_arguments(entry), include_history=include_history
        )
        return cast(EntryDetail | Entries, reply)

    async def list(
        self,
        *,
        kind: EntryKind | None = None,
        tags: Sequence[str] | None = None,
        entities: Sequence[str] | None = None,
        scope: str | None = None,
        author: str | None = None,
        agent: str | None = None,
        occurred_from: str | None = None,
        occurred_to: str | None = None,
        created_from: str | None = None,
        created_to: str | None = None,
        include_inactive: bool | None = None,
        flagged: bool | None = None,
        relied_on_changed: bool | None = None,
        limit: int | None = None,
        offset: int | None = None,
        include_body: bool | None = None,
    ) -> ListReply:
        """Filter entries without a query."""
        reply = await self._tool(
            "hive_list",
            kind=kind,
            tags=tags,
            entities=entities,
            scope=scope,
            author=author,
            agent=agent,
            occurred_from=occurred_from,
            occurred_to=occurred_to,
            created_from=created_from,
            created_to=created_to,
            include_inactive=include_inactive,
            flagged=flagged,
            relied_on_changed=relied_on_changed,
            limit=limit,
            offset=offset,
            include_body=include_body,
        )
        return cast(ListReply, reply)

    async def pinned(self, *, fleet_id: str | None = None) -> PinnedReply:
        """A fleet's pinned entries."""
        return cast(PinnedReply, await self._tool("hive_pinned", fleet_id=fleet_id))

    @overload
    async def write(
        self,
        kind: EntryKind,
        summary: str,
        *,
        body: str | None = None,
        payload: Mapping[str, Any] | None = None,
        sources: Sequence[Mapping[str, str]] | None = None,
        tags: Sequence[str] | None = None,
        occurred_at: str | None = None,
        importance: int | None = None,
        scope: str | None = None,
        supersedes: Sequence[str] | None = None,
        agent: str | None = None,
        see_also: Sequence[str] | None = None,
        check: Literal[False] | None = None,
    ) -> WriteReply: ...
    @overload
    async def write(
        self,
        kind: EntryKind,
        summary: str,
        *,
        body: str | None = None,
        payload: Mapping[str, Any] | None = None,
        sources: Sequence[Mapping[str, str]] | None = None,
        tags: Sequence[str] | None = None,
        occurred_at: str | None = None,
        importance: int | None = None,
        scope: str | None = None,
        supersedes: Sequence[str] | None = None,
        agent: str | None = None,
        see_also: Sequence[str] | None = None,
        check: Literal[True],
    ) -> CheckReply: ...
    async def write(
        self,
        kind: EntryKind,
        summary: str,
        *,
        body: str | None = None,
        payload: Mapping[str, Any] | None = None,
        sources: Sequence[Mapping[str, str]] | None = None,
        tags: Sequence[str] | None = None,
        occurred_at: str | None = None,
        importance: int | None = None,
        scope: str | None = None,
        supersedes: Sequence[str] | None = None,
        agent: str | None = None,
        see_also: Sequence[str] | None = None,
        check: bool | None = None,
    ) -> WriteReply | CheckReply:
        """Write an entry (``fact``, ``insight`` or ``decision``); ``check=True`` stores nothing."""
        reply = await self._tool(
            "hive_write",
            kind=kind,
            summary=summary,
            body=body,
            payload=payload,
            sources=sources,
            tags=tags,
            occurred_at=occurred_at,
            importance=importance,
            scope=scope,
            supersedes=supersedes,
            agent=agent,
            see_also=see_also,
            check=check,
        )
        return cast(WriteReply | CheckReply, reply)

    @overload
    async def feedback(
        self, entry: str, verdict: Verdict, *, note: str | None = None, agent: str | None = None
    ) -> FeedbackReply: ...
    @overload
    async def feedback(
        self,
        entry: EntryIds,
        verdict: Verdict,
        *,
        note: str | None = None,
        agent: str | None = None,
    ) -> BatchFeedbackReply: ...
    async def feedback(
        self,
        entry: str | Sequence[str],
        verdict: Verdict,
        *,
        note: str | None = None,
        agent: str | None = None,
    ) -> FeedbackReply | BatchFeedbackReply:
        """Rate an entry by id, or up to 16 from a list, ``helpful``, ``stale`` or ``wrong``."""
        reply = await self._tool(
            "hive_feedback", **_entry_arguments(entry), verdict=verdict, note=note, agent=agent
        )
        return cast(FeedbackReply | BatchFeedbackReply, reply)

    async def withdraw(self, entry_id: str, reason: str | None = None) -> Entry:
        """Retract an entry without replacing it; the reply is the withdrawn entry."""
        return cast(Entry, await self._tool("hive_withdraw", entry_id=entry_id, reason=reason))

    async def pin(self, entry_id: str, *, unpin: bool | None = None) -> PinReply:
        """Pin a fleet entry to its fleet's briefing, or unpin it."""
        return cast(PinReply, await self._tool("hive_pin", entry_id=entry_id, unpin=unpin))

    async def register(self, name: str, *, owner_alias: str | None = None) -> RegisterReply:
        """Register an agent (an org key only)."""
        reply = await self._tool("hive_register", name=name, owner_alias=owner_alias)
        return cast(RegisterReply, reply)
