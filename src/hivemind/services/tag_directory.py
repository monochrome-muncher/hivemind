"""The tag directory (ADR 0174), served at ``GET /v1/admin/tags`` and ``GET /v1/portal/tags``.

Counts only. The answer is cached per reader, fleet and limit for ``ttl`` seconds: the store scans
every readable active entry, and a person reloading the page should not repeat that scan. A merge,
a cleanup, an owner change or a rename drops the cache; an ordinary write shows up within ``ttl``.
"""

from __future__ import annotations

import time
from collections import OrderedDict
from collections.abc import Callable, Sequence

from hivemind.domain.access import Visibility
from hivemind.domain.tags import DEFAULT_TAG_DIRECTORY_LIMIT, MAX_TAG_DIRECTORY_LIMIT, TagCount
from hivemind.domain.validation import MAX_FILTER_VALUE_CHARS, InvalidInput, check_text
from hivemind.ports import EntryPort

CACHE_SIZE = 256
DEFAULT_TTL = 60.0

_CacheKey = tuple[Visibility, str | None, int]


class TagDirectoryService:
    """The directory of topic tags over what a reader may read."""

    def __init__(
        self,
        store: EntryPort,
        *,
        ttl: float = DEFAULT_TTL,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._store = store
        self._ttl = ttl
        self._clock = clock
        self._cache: OrderedDict[_CacheKey, tuple[float, Sequence[TagCount]]] = OrderedDict()
        # Bumped by invalidate(): a read that started before it must not cache its stale result.
        self._generation = 0

    def invalidate(self) -> None:
        self._generation += 1
        self._cache.clear()

    async def directory(
        self,
        visibility: Visibility,
        *,
        fleet_id: str | None = None,
        limit: int = DEFAULT_TAG_DIRECTORY_LIMIT,
    ) -> Sequence[TagCount]:
        """Topic tags with their counts, most entries first (``EntryPort.tag_directory``)."""
        if not 1 <= limit <= MAX_TAG_DIRECTORY_LIMIT:
            raise InvalidInput(f"limit must be between 1 and {MAX_TAG_DIRECTORY_LIMIT}")
        check_text(fleet_id, "fleet_id", MAX_FILTER_VALUE_CHARS)
        key: _CacheKey = (visibility, fleet_id, limit)
        hit = self._cache.get(key)
        if hit is not None and self._clock() - hit[0] < self._ttl:
            return hit[1]
        generation = self._generation
        rows = await self._store.tag_directory(limit, fleet_id=fleet_id, visibility=visibility)
        if generation == self._generation:
            self._cache[key] = (self._clock(), rows)
            while len(self._cache) > CACHE_SIZE:
                self._cache.popitem(last=False)
        return rows
