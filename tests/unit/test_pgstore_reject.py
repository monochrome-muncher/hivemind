"""A rejection that deadlocks is the retryable ``FleetBusy`` (ADR 0189). No live Postgres: the
connection is a fake whose statements raise."""

from __future__ import annotations

from typing import Any

import asyncpg
import pytest

from hivemind.domain.access import FleetBusy
from hivemind.store.pgstore.agents import reject_pending


class FailingConn:
    def __init__(self, error: Exception, *, fail_on: str) -> None:
        self._error = error
        self._fail_on = fail_on

    async def fetchrow(self, *_a: Any) -> Any:
        if self._fail_on == "fetchrow":
            raise self._error
        return {"name": "bot"}

    async def execute(self, *_a: Any) -> str:
        if self._fail_on == "execute":
            raise self._error
        return "DELETE 0"


@pytest.mark.parametrize("fail_on", ["fetchrow", "execute"])
async def test_a_deadlocked_rejection_is_the_retryable_fleet_busy(fail_on: str) -> None:
    conn = FailingConn(asyncpg.exceptions.DeadlockDetectedError(), fail_on=fail_on)
    with pytest.raises(FleetBusy, match="the rejection deadlocked with a concurrent change"):
        await reject_pending(conn, "bot")  # type: ignore[arg-type]


async def test_a_rejection_that_waits_too_long_for_a_lock_is_the_retryable_fleet_busy() -> None:
    conn = FailingConn(asyncpg.exceptions.LockNotAvailableError(), fail_on="execute")
    with pytest.raises(FleetBusy, match="the rejection waited too long for a lock"):
        await reject_pending(conn, "bot")  # type: ignore[arg-type]
