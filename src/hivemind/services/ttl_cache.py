"""A small time-to-live cache for read-heavy service answers.

Entries expire ``ttl`` seconds after they were stored and the oldest stored entry is evicted past
``max_size``. ``invalidate()`` drops everything, and a load that began before it is returned to its
caller but not stored, so a stale answer never outlives the change that invalidated it. A ``fresh``
read skips the stored value and stores its own.
"""

from __future__ import annotations

import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable

DEFAULT_MAX_SIZE = 256
# The portal's fleet flag backlog and near-copy list (ADR 0204).
FLEET_LIST_TTL = 60.0


class TtlCache[K, V]:
    """Not single-flight: concurrent misses each run their own load."""

    def __init__(
        self,
        ttl: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        max_size: int = DEFAULT_MAX_SIZE,
    ) -> None:
        self._ttl = ttl
        self._clock = clock
        self._max_size = max_size
        self._entries: OrderedDict[K, tuple[float, V]] = OrderedDict()
        self._generation = 0

    def __len__(self) -> int:
        return len(self._entries)

    def get(self, key: K) -> V | None:
        """The stored value while it is younger than ``ttl``, else ``None``."""
        hit = self._entries.get(key)
        if hit is not None and self._clock() - hit[0] < self._ttl:
            return hit[1]
        return None

    async def get_or_load(
        self, key: K, load: Callable[[], Awaitable[V]], *, fresh: bool = False
    ) -> V:
        """The cached value, or the result of ``load()``, stored unless ``invalidate()`` ran while
        it loaded. ``fresh`` always loads. A failed load stores nothing."""
        cached = None if fresh else self.get(key)
        if cached is not None:
            return cached
        generation = self._generation
        value = await load()
        if generation == self._generation:
            self._store(key, value)
        return value

    def invalidate(self) -> None:
        self._generation += 1
        self._entries.clear()

    def _store(self, key: K, value: V) -> None:
        self._entries[key] = (self._clock(), value)
        while len(self._entries) > self._max_size:
            self._entries.popitem(last=False)
