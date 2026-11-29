"""Concurrent first use opens exactly one pool.

``LazyPool`` opens its asyncpg pool on first use. Before the fix, every call that arrived while
the first pool was still being created built its own, and all but the last were orphaned with
their connections open — on a fresh pod, concurrent first requests leaked whole pools (and the
integration suite, running concurrent tests, exhausted ``max_connections``).
"""

from __future__ import annotations

import asyncio

from hivemind.store import pool as pool_module
from hivemind.store.pool import LazyPool


class _FakePool:
    def __init__(self) -> None:
        self.closed = False

    async def close(self) -> None:
        self.closed = True


async def test_concurrent_first_use_creates_one_pool(monkeypatch) -> None:
    created: list[_FakePool] = []

    async def slow_make_pool(*_args, **_kwargs) -> _FakePool:
        await asyncio.sleep(0.01)  # creation takes time: the race window
        pool = _FakePool()
        created.append(pool)
        return pool

    monkeypatch.setattr(pool_module, "make_pool", slow_make_pool)
    lazy = LazyPool("postgresql://x/y")
    pools = await asyncio.gather(*(lazy.get() for _ in range(5)))
    assert len(created) == 1
    assert all(p is created[0] for p in pools)
    await lazy.close()
    assert created[0].closed


async def test_close_before_first_use_is_a_no_op() -> None:
    await LazyPool("postgresql://x/y").close()
