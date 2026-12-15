from __future__ import annotations

import json
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from typing import Any

import httpx2
import pytest
from mcp.server.mcpserver import MCPServer
from starlette.types import ASGIApp, Receive, Scope, Send

from hivemind_memory import AuthenticationError, Hivemind, HivemindError, retry
from hivemind_memory.client import ATTEMPT_META, _FailedResponse, _seconds
from hivemind_memory.retry import HttpFailure
from tests.conftest import GOOD_KEY, RequireBearer, _serve, build_fake_server


@pytest.fixture(autouse=True)
def waits(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[float]]:
    """The seconds each retry waited, without waiting."""
    waited: list[float] = []

    async def record(seconds: float) -> None:
        waited.append(seconds)

    monkeypatch.setattr(retry, "sleep", record)
    yield waited


class Refusing:
    """A fake server whose tools refuse with ``code`` for their first ``times`` calls."""

    def __init__(self, code: str, times: int) -> None:
        self.code, self.times = code, times
        self.calls: list[str] = []
        self.server = MCPServer("refusing")
        for name in ("hive_whoami", "hive_search", "hive_write"):
            self.server.add_tool(self._tool(name), name=name, description=name)

    def _tool(self, name: str) -> Any:
        def tool() -> dict[str, Any]:
            if name == "hive_whoami":
                return {"key_kind": "agent", "name": "fake-agent"}
            self.calls.append(name)
            if self.times > 0:
                self.times -= 1
                return {"error": {"code": self.code, "message": "try again"}}
            return {"id": "e1"}

        return tool

    def connect(self, retries: int = retry.DEFAULT_RETRIES) -> Any:
        return Hivemind._open_target(self.server, retries=retries)


async def test_a_read_is_retried_after_store_unavailable(waits: list[float]) -> None:
    fake = Refusing("store_unavailable", times=2)
    async with fake.connect() as hive:
        assert await hive.search("deploys") == {"id": "e1"}
    assert fake.calls == ["hive_search"] * 3
    assert len(waits) == 2


async def test_a_write_is_not_retried_after_store_unavailable(waits: list[float]) -> None:
    fake = Refusing("store_unavailable", times=1)
    async with fake.connect() as hive:
        with pytest.raises(HivemindError) as caught:
            await hive.write("fact", "The billing service deploys on Fridays.")
    assert caught.value.code == "store_unavailable"
    assert fake.calls == ["hive_write"]
    assert waits == []


async def test_a_write_is_retried_after_fleet_busy() -> None:
    fake = Refusing("fleet_busy", times=1)
    async with fake.connect() as hive:
        assert json.loads(await hive.run_tool("hive_write", {})) == {"id": "e1"}
    assert fake.calls == ["hive_write"] * 2


async def test_when_retries_run_out_the_refusal_stands() -> None:
    fake = Refusing("fleet_busy", times=5)
    async with fake.connect(retries=2) as hive:
        reply = json.loads(await hive.run_tool("hive_write", {}))
    assert reply["error"]["code"] == "fleet_busy"
    assert len(fake.calls) == 3


async def test_no_retries_with_retries_zero(waits: list[float]) -> None:
    fake = Refusing("fleet_busy", times=1)
    async with fake.connect(retries=0) as hive:
        with pytest.raises(HivemindError):
            await hive.search("deploys")
    assert fake.calls == ["hive_search"]
    assert waits == []


async def test_other_refusals_are_not_retried() -> None:
    fake = Refusing("not_found", times=1)
    async with fake.connect() as hive:
        with pytest.raises(HivemindError):
            await hive.search("deploys")
    assert fake.calls == ["hive_search"]


def test_negative_retries_are_refused() -> None:
    with pytest.raises(ValueError, match="retries"):
        Hivemind.connect("http://localhost/mcp", "key", retries=-1)


class Failing:
    """ASGI middleware: answer the next ``times`` requests with ``status`` before the server."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.times = 0
        self.status = 503
        self.body: dict[str, str] = {}
        self.headers: list[tuple[bytes, bytes]] = []

    def fail(self, times: int, status: int, body: dict[str, str], **headers: str) -> None:
        self.times, self.status, self.body = times, status, body
        self.headers = [
            (name.replace("_", "-").encode(), v.encode()) for name, v in headers.items()
        ]

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and self.times > 0:
            self.times -= 1
            headers = [(b"content-type", b"application/json"), *self.headers]
            await send({"type": "http.response.start", "status": self.status, "headers": headers})
            await send({"type": "http.response.body", "body": json.dumps(self.body).encode()})
            return
        await self.app(scope, receive, send)


@asynccontextmanager
async def failing_server() -> AsyncIterator[tuple[str, Failing]]:
    app = build_fake_server().streamable_http_app(stateless_http=True)
    failing = Failing(RequireBearer(app))
    async with _serve(failing) as url:
        yield url, failing


KEY_CHECK_BUSY = {"error": "store_unavailable", "detail": "the database is busy"}


async def test_a_503_from_the_key_check_is_retried_for_any_tool(waits: list[float]) -> None:
    async with failing_server() as (url, failing), Hivemind.connect(url, GOOD_KEY) as hive:
        failing.fail(1, 503, KEY_CHECK_BUSY, retry_after="2")
        reply = json.loads(await hive.run_tool("hive_get", {"entry_id": "e7"}))
    assert reply == {"id": "e7"}
    assert 1.5 <= waits[0] <= 2.5


async def test_a_gateway_error_is_retried_for_a_read() -> None:
    async with failing_server() as (url, failing), Hivemind.connect(url, GOOD_KEY) as hive:
        failing.fail(2, 502, {})
        hits = await hive.search("deploys")
    assert hits["count"] == 1
    assert failing.times == 0


async def test_a_gateway_error_is_not_retried_for_a_write(waits: list[float]) -> None:
    async with failing_server() as (url, failing), Hivemind.connect(url, GOOD_KEY) as hive:
        failing.fail(1, 503, {})
        with pytest.raises(Exception) as caught:
            await hive.write("fact", "The billing service deploys on Fridays.")
    assert not isinstance(caught.value, HivemindError)
    assert waits == []


async def test_when_retries_run_out_the_http_error_raises() -> None:
    async with (
        failing_server() as (url, failing),
        Hivemind.connect(url, GOOD_KEY, retries=1) as hive,
    ):
        failing.fail(3, 504, {})
        with pytest.raises(Exception) as caught:
            await hive.search("deploys")
    assert not isinstance(caught.value, HivemindError)
    assert failing.times == 1


async def test_a_401_is_never_retried() -> None:
    async with failing_server() as (url, failing), Hivemind.connect(url, GOOD_KEY) as hive:
        failing.fail(3, 401, {"error": "unauthorized", "detail": "a key is required"})
        with pytest.raises(AuthenticationError):
            await hive.search("deploys")
        assert failing.times == 2


@pytest.mark.parametrize(
    ("tool", "code", "http", "expected"),
    [
        ("hive_write", "fleet_busy", None, True),
        ("hive_write", "store_unavailable", None, False),
        ("hive_search", "store_unavailable", None, True),
        ("hive_write", None, HttpFailure(503, "store_unavailable"), True),
        ("hive_write", None, HttpFailure(503), False),
        ("hive_list", None, HttpFailure(503), True),
        ("hive_pinned", None, HttpFailure(500), False),
        ("hive_get", "not_found", None, False),
        ("hive_get", None, None, False),
    ],
)
def test_what_is_worth_retrying(
    tool: str, code: str | None, http: HttpFailure | None, expected: bool
) -> None:
    assert retry.worth_retrying(tool, code=code, http=http) is expected


def test_waits_double_from_one_second_with_jitter() -> None:
    assert 0.75 <= retry.wait_before(1) <= 1.25
    assert 1.5 <= retry.wait_before(2) <= 2.5


def test_a_long_retry_after_is_capped() -> None:
    assert retry.wait_before(1, HttpFailure(503, retry_after=60)) == 10


def _answer(status: int, error: str, attempt: str | None) -> httpx2.Response:
    params = {"name": "hive_write"} if attempt is None else {"_meta": {ATTEMPT_META: attempt}}
    request = httpx2.Request(
        "POST", "http://hive/mcp", json={"method": "tools/call", "params": params}
    )
    return httpx2.Response(status, json={"error": error}, request=request)


async def test_each_attempt_sees_only_its_own_failure() -> None:
    responses = _FailedResponse()
    await responses.observe(_answer(503, "store_unavailable", "search-attempt"))
    await responses.observe(_answer(500, "boom", "write-attempt"))
    await responses.observe(_answer(503, "store_unavailable", None))
    assert responses.take("write-attempt") == HttpFailure(500, "boom")
    assert responses.take("write-attempt") is None
    assert responses.take("search-attempt") == HttpFailure(503, "store_unavailable")
    assert responses.take() == HttpFailure(503, "store_unavailable")


@pytest.mark.parametrize(
    "header", ["nan", "inf", "-1", "soon", "0x10", "1_0", "1e1", "+5", "5.", ".5", ""]
)
async def test_an_unusable_retry_after_is_ignored(header: str) -> None:
    response = _answer(503, "store_unavailable", "a")
    response.headers["retry-after"] = header
    responses = _FailedResponse()
    await responses.observe(response)
    assert responses.take("a") == HttpFailure(503, "store_unavailable")


@pytest.mark.parametrize(
    ("header", "seconds"), [("5", 5.0), (" 5 ", 5.0), ("1.5", 1.5), ("\t0\r\n", 0.0)]
)
async def test_a_decimal_retry_after_is_read_without_its_surrounding_whitespace(
    header: str, seconds: float
) -> None:
    response = _answer(503, "store_unavailable", "a")
    response.headers["retry-after"] = header
    responses = _FailedResponse()
    await responses.observe(response)
    assert responses.take("a") == HttpFailure(503, "store_unavailable", seconds)


@pytest.mark.parametrize(
    "header", ["\u0661\u0660", "\uff11\uff10", "0x10", "1_0", "1e1", "5\x0b", "5\x85"]
)
def test_a_retry_after_with_other_than_ascii_decimal_digits_is_ignored(header: str) -> None:
    assert _seconds(header) is None
