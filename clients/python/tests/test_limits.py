from __future__ import annotations

import asyncio
import json
import logging

import pytest
from starlette.types import ASGIApp, Receive, Scope, Send

from hivemind_memory import Hivemind, client
from tests.conftest import GOOD_KEY, RequireBearer, _serve, build_fake_server


class Stalling:
    """ASGI middleware: never answers, or only trickles SSE keep-alives for one tool."""

    def __init__(self, app: ASGIApp, tool: str | None) -> None:
        self.app, self.tool = app, tool

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return
        body = b""
        while True:
            message = await receive()
            body += message.get("body", b"")
            if not message.get("more_body"):
                break
        if self.tool is not None and json.loads(body).get("params", {}).get("name") != self.tool:
            replayed = False

            async def replay() -> dict[str, object]:
                nonlocal replayed
                if replayed:
                    return await receive()
                replayed = True
                return {"type": "http.request", "body": body}

            await self.app(scope, replay, send)
            return
        if self.tool is None:
            await self._until_disconnected(receive)
            return
        headers = [(b"content-type", b"text/event-stream")]
        await send({"type": "http.response.start", "status": 200, "headers": headers})
        disconnected = asyncio.create_task(self._until_disconnected(receive))
        while not disconnected.done():
            await send({"type": "http.response.body", "body": b": ping\n\n", "more_body": True})
            await asyncio.sleep(0.05)

    @staticmethod
    async def _until_disconnected(receive: Receive) -> None:
        while (await receive())["type"] != "http.disconnect":
            pass


@pytest.fixture(autouse=True)
def short_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client, "_CONNECT_TIMEOUT", 0.5)
    monkeypatch.setattr(client, "_REPLY_TIMEOUT", 0.5)


async def test_connecting_gives_up_on_a_server_that_never_answers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(client, "_REPLY_TIMEOUT", 30.0)
    app = Stalling(RequireBearer(build_fake_server().streamable_http_app()), None)
    async with _serve(app) as url:
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(Hivemind.open(url, GOOD_KEY, retries=0), 10)


async def test_a_call_gives_up_when_the_reply_only_trickles_keep_alives() -> None:
    app = Stalling(RequireBearer(build_fake_server().streamable_http_app()), "hive_search")
    async with _serve(app) as url, Hivemind.connect(url, GOOD_KEY, retries=0) as hive:
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(hive.search("x"), 10)


class Recorded:
    def __init__(self, app: ASGIApp) -> None:
        self.app, self.authorization = app, set[bytes]()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            self.authorization.add(dict(scope["headers"]).get(b"authorization", b""))
        await self.app(scope, receive, send)


async def test_a_key_is_sent_without_its_surrounding_whitespace() -> None:
    app = Recorded(RequireBearer(build_fake_server().streamable_http_app(stateless_http=True)))
    async with _serve(app) as url, Hivemind.connect(url, f" \t{GOOD_KEY}\r\n"):
        pass
    assert app.authorization == {f"Bearer {GOOD_KEY}".encode()}


@pytest.mark.parametrize(
    "key",
    [
        "hm_SECRET\r\nX-Evil: 1",
        "hm_SECRET KEY",
        "hm_SECRÉT",
        "hm_SECRET\x00",
        "\ufeffhm_SECRET",
        "hm_SECRET\x85",
        "hm_SECRET\x1f",
        "hm_SECRET\x0b",
    ],
)
def test_a_key_that_is_not_visible_ascii_is_refused_without_echoing_it(
    key: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    with pytest.raises(ValueError) as caught:
        Hivemind.connect("http://127.0.0.1:9/mcp", key)
    assert "SECR" not in repr(caught.value) + caplog.text


def test_a_key_of_only_whitespace_counts_as_missing() -> None:
    with pytest.raises(ValueError, match="HIVEMIND_API_KEY"):
        Hivemind.connect("http://127.0.0.1:9/mcp", "  \n")
