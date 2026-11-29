"""Shared asyncpg pool construction and the lazily opened ``LazyPool``. Each connection gets the
pgvector codec and a jsonb codec with a pass-through encoder, since ``PgStore`` already
``json.dumps`` (a real encoder would double-encode).

``command_timeout`` is the client-side guard. ``statement_timeout`` is a server-side startup
parameter a transaction-mode PgBouncer rejects, so it is off (0) unless configured. ``migrate``
opens its own connections, so ``CREATE INDEX CONCURRENTLY`` is never cut short.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import asyncpg
from pgvector.asyncpg import register_vector


@dataclass(frozen=True)
class PoolTimeouts:
    """Bounds for an app pool (``Settings.pool_*_timeout*``; 0 disables the server-side bound,
    ``None`` the client-side ones). ``acquire`` fails fast behind a saturated pool."""

    command: float | None = 30.0
    statement_ms: int = 0
    acquire: float | None = 10.0
    connect: float = 10.0


async def make_pool(
    dsn: str,
    min_size: int = 1,
    max_size: int = 10,
    *,
    command_timeout: float | None = 30.0,
    statement_timeout_ms: int = 0,
    connect_timeout: float = 10.0,
) -> asyncpg.Pool:
    """Build an asyncpg pool with the pgvector codec. ``statement_cache_size=0`` always: the
    prepared statement cache breaks behind a transaction-mode PgBouncer (``__asyncpg_stmt_N__ does
    not exist``)."""

    async def init(conn: asyncpg.Connection) -> None:
        await register_vector(conn)
        for typename in ("json", "jsonb"):
            await conn.set_type_codec(
                typename,
                encoder=_passthrough,
                decoder=json.loads,
                schema="pg_catalog",
            )

    extra: dict[str, Any] = {}
    if statement_timeout_ms > 0:
        extra["server_settings"] = {"statement_timeout": str(statement_timeout_ms)}
    return await asyncpg.create_pool(
        dsn,
        min_size=min_size,
        max_size=max_size,
        init=init,
        statement_cache_size=0,
        command_timeout=command_timeout,
        timeout=connect_timeout,
        **extra,
    )


class LazyPool:
    """An asyncpg pool opened on first use; ``PgConnections`` and ``PgAuthenticator`` each own one,
    so a pod's Postgres footprint is the sum of both. A saturated pool raises ``TimeoutError`` from
    ``acquire`` after ``timeouts.acquire``."""

    def __init__(
        self,
        dsn: str,
        *,
        min_size: int = 1,
        max_size: int = 10,
        timeouts: PoolTimeouts | None = None,
    ) -> None:
        self._dsn = dsn
        self._min_size = min_size
        self._max_size = max_size
        self._timeouts = timeouts or PoolTimeouts()
        self._pool: asyncpg.Pool | None = None
        self._lock = asyncio.Lock()

    async def get(self) -> asyncpg.Pool:
        """Open the pool once, even when the first calls race."""
        if self._pool is None:
            async with self._lock:
                if self._pool is None:
                    self._pool = await make_pool(
                        self._dsn,
                        min_size=self._min_size,
                        max_size=self._max_size,
                        command_timeout=self._timeouts.command,
                        statement_timeout_ms=self._timeouts.statement_ms,
                        connect_timeout=self._timeouts.connect,
                    )
        return self._pool

    @asynccontextmanager
    async def acquire(self) -> AsyncIterator[asyncpg.Connection]:
        pool = await self.get()
        async with pool.acquire(timeout=self._timeouts.acquire) as conn:
            yield conn

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[asyncpg.Connection]:
        """``acquire`` inside one transaction."""
        async with self.acquire() as conn, conn.transaction():
            yield conn

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None


def _passthrough(value: str) -> str:
    return value
