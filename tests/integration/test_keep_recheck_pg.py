"""Keep it re-checks the memory under a row lock on real Postgres (ADRs 0201, 0205): a withdrawal
in flight makes the keep wait, and the keep then finds the memory gone and writes nothing."""

from __future__ import annotations

import asyncio

import asyncpg
import pytest
from tests.pg import ensure_migrated, fleet_draft, reset_tables, wait_until_blocked

from hivemind.config import Settings
from hivemind.ports import EntryNotActiveConflict
from hivemind.store import PgStore


@pytest.fixture
async def pool():
    settings = Settings()
    dsn = settings.database_url
    await ensure_migrated(dsn, settings.embedding_dim)
    await reset_tables(dsn)
    store = PgStore(dsn)
    try:
        yield dsn, store
    finally:
        await store.close()


async def test_a_keep_waits_for_a_withdrawal_in_flight_and_is_then_refused(pool) -> None:
    dsn, store = pool
    fleet = (await store.create_fleet("blue")).id
    entry = await store.create_entry(fleet_draft(fleet, "withdrawn mid-keep"), None)
    withdrawer = await asyncpg.connect(dsn)
    tx = withdrawer.transaction()
    await tx.start()
    await withdrawer.execute("UPDATE entries SET state = 'withdrawn' WHERE id = $1", entry.id)
    keep = asyncio.create_task(store.dismiss_flags(entry.id, "it holds", fleet_id=fleet))
    try:
        await wait_until_blocked(dsn)
        await asyncio.sleep(0.2)
        assert not keep.done()
    finally:
        await tx.commit()
        await withdrawer.close()
    with pytest.raises(EntryNotActiveConflict):
        await keep
    assert await store.get_flag_dismissal(entry.id) is None
