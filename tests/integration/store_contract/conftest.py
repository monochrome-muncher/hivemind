"""The ``Store`` port contract, run against both adapters.

AGENTS.md: ``MemoryStore`` "must behave like ``PgStore``", because every
service and surface unit test runs on ``MemoryStore``. These tests hold
both adapters to the behaviour ``ports.Store`` documents, case by case,
so a divergence fails here instead of making the unit suite prove the
wrong thing.

``memory`` always runs; ``pg`` needs the dev Postgres (it skips when the
database is down, and CI's ``HM_TEST_REQUIRE_PG=1`` turns that skip into
a failure). A divergence between the adapters would be marked
``xfail(strict=True)`` on the one that differs, so fixing it turns the mark
into a failure that asks for the mark to be removed; none is open today.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta

import pytest
from tests.builders import TickingClock
from tests.integration.store_contract.helpers import T0, Adapter, _pg_adapter

from hivemind.config import Settings
from hivemind.memstore import MemoryStore

# Postgres's per-transaction now() orders ``created_at`` between writes; a millisecond tick does the same.
WRITE_TICK = timedelta(milliseconds=1)


@pytest.fixture(params=["memory", "pg"])
async def adapter(request: pytest.FixtureRequest) -> AsyncIterator[Adapter]:
    if request.param == "memory":
        clock = TickingClock(start=T0, step=WRITE_TICK)
        yield Adapter("memory", MemoryStore(clock=clock), Settings().embedding_dim)
        return
    async for pg in _pg_adapter():
        yield pg
