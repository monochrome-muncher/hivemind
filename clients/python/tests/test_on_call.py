from __future__ import annotations

from collections.abc import Iterator

import pytest

from hivemind_memory import AuthenticationError, Hivemind, HivemindError, ToolCall, retry
from tests.conftest import GOOD_KEY, build_fake_server
from tests.test_retries import Refusing, failing_server


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    async def skip(seconds: float) -> None:
        return None

    monkeypatch.setattr(retry, "sleep", skip)
    yield


async def test_the_hook_hears_ok_refused_and_error() -> None:
    heard: list[ToolCall] = []
    async with Hivemind._open_target(build_fake_server(), on_call=heard.append) as hive:
        await hive.search("deploys")
        await hive.run_tool("hive_get", {"entry_id": "missing"})
        with pytest.raises(HivemindError):
            await hive.get("missing")
    outcomes = [(call.name, call.outcome, call.code, call.attempts) for call in heard]
    assert outcomes == [
        ("hive_whoami", "ok", None, 1),
        ("hive_search", "ok", None, 1),
        ("hive_get", "refused", "not_found", 1),
        ("hive_get", "refused", "not_found", 1),
    ]
    assert all(call.seconds >= 0 for call in heard)


async def test_the_hook_counts_every_attempt_of_a_retried_call() -> None:
    heard: list[ToolCall] = []
    fake = Refusing("fleet_busy", times=2)
    async with Hivemind._open_target(fake.server, on_call=heard.append) as hive:
        await hive.write("fact", "The billing service deploys on Fridays.")
    assert (heard[-1].name, heard[-1].outcome, heard[-1].attempts) == ("hive_write", "ok", 3)


async def test_a_raised_error_is_reported_with_its_code() -> None:
    heard: list[ToolCall] = []
    async with (
        failing_server() as (url, failing),
        Hivemind.connect(url, GOOD_KEY, on_call=heard.append) as hive,
    ):
        failing.fail(1, 401, {"error": "key_locked", "detail": "locked"})
        with pytest.raises(AuthenticationError):
            await hive.search("deploys")
    assert (heard[-1].outcome, heard[-1].code, heard[-1].attempts) == ("error", "key_locked", 1)


async def test_a_failing_hook_does_not_fail_the_call(caplog: pytest.LogCaptureFixture) -> None:
    def broken(call: ToolCall) -> None:
        if call.name == "hive_search":
            raise RuntimeError("metrics are down")

    async with Hivemind._open_target(build_fake_server(), on_call=broken) as hive:
        hits = await hive.search("deploys")
    assert hits["count"] == 1
    assert "metrics are down" in caplog.text
