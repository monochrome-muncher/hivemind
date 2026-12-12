from __future__ import annotations

import pytest

from hivemind.services.ttl_cache import TtlCache


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class Loader:
    def __init__(self) -> None:
        self.calls = 0

    async def __call__(self) -> int:
        self.calls += 1
        return self.calls


async def test_a_loaded_value_is_reused_until_the_ttl_passes() -> None:
    clock = Clock()
    cache: TtlCache[str, int] = TtlCache(10.0, clock=clock)
    load = Loader()
    assert await cache.get_or_load("k", load) == 1
    clock.now = 9.9
    assert await cache.get_or_load("k", load) == 1
    assert cache.get("k") == 1
    clock.now = 10.0
    assert cache.get("k") is None
    assert await cache.get_or_load("k", load) == 2


async def test_the_oldest_entry_is_evicted_past_max_size() -> None:
    cache: TtlCache[int, int] = TtlCache(10.0, max_size=2)
    load = Loader()
    for key in (1, 2, 3):
        await cache.get_or_load(key, load)
    assert cache.get(1) is None
    assert cache.get(2) is not None
    assert cache.get(3) is not None


async def test_invalidate_drops_every_entry() -> None:
    cache: TtlCache[str, int] = TtlCache(10.0)
    load = Loader()
    await cache.get_or_load("k", load)
    cache.invalidate()
    assert cache.get("k") is None


async def test_a_load_that_began_before_invalidate_is_returned_but_not_stored() -> None:
    cache: TtlCache[str, int] = TtlCache(10.0)

    async def load() -> int:
        cache.invalidate()
        return 7

    assert await cache.get_or_load("k", load) == 7
    assert cache.get("k") is None


async def test_a_load_that_began_after_invalidate_is_stored() -> None:
    cache: TtlCache[str, int] = TtlCache(10.0)
    cache.invalidate()
    await cache.get_or_load("k", Loader())
    assert cache.get("k") == 1


async def test_a_failed_load_stores_nothing() -> None:
    cache: TtlCache[str, int] = TtlCache(10.0)

    async def load() -> int:
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        await cache.get_or_load("k", load)
    assert cache.get("k") is None


async def test_a_fresh_read_loads_and_stores_its_value() -> None:
    cache: TtlCache[str, int] = TtlCache(10.0)
    load = Loader()
    assert await cache.get_or_load("k", load) == 1
    assert await cache.get_or_load("k", load, fresh=True) == 2
    assert await cache.get_or_load("k", load) == 2
