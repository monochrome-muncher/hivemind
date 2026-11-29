"""``LazyPool`` threads its pool sizes and timeouts to ``make_pool``, and ``PgStore`` and
``PgAuthenticator`` (built directly or from ``Settings``) thread theirs to it.

The authenticator runs its own, separate pool, on a connection lane distinct
from the store's, so a pod's total Postgres connection footprint is the sum of
both pools. No live Postgres needed — ``make_pool`` itself is spied on.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from hivemind.config import Settings
from hivemind.store import build_authenticator, build_store
from hivemind.store.auth import PgAuthenticator
from hivemind.store.pgstore import PgStore
from hivemind.store.pool import LazyPool, PoolTimeouts

MAKE_POOL = "hivemind.store.pool.make_pool"
TIMEOUTS = PoolTimeouts(command=12.0, statement_ms=3000, acquire=4.0, connect=6.0)

OWNERS = pytest.mark.parametrize(
    ("cls", "build"),
    [(PgStore, build_store), (PgAuthenticator, build_authenticator)],
    ids=["PgStore", "PgAuthenticator"],
)


async def _make_pool_call(lazy: LazyPool) -> Any:
    with patch(MAKE_POOL, new=AsyncMock()) as make_pool:
        await lazy.get()
    make_pool.assert_awaited_once()
    return make_pool.await_args


async def test_default_pool_size_matches_make_pool_defaults() -> None:
    call = await _make_pool_call(LazyPool("postgresql://example/db"))
    assert call.args == ("postgresql://example/db",)
    assert call.kwargs["min_size"] == 1
    assert call.kwargs["max_size"] == 10


async def test_configured_pool_size_and_timeouts_reach_make_pool() -> None:
    lazy = LazyPool("postgresql://example/db", min_size=2, max_size=17, timeouts=TIMEOUTS)
    call = await _make_pool_call(lazy)
    assert call.args == ("postgresql://example/db",)
    assert call.kwargs == {
        "min_size": 2,
        "max_size": 17,
        "command_timeout": 12.0,
        "statement_timeout_ms": 3000,
        "connect_timeout": 6.0,
    }


@OWNERS
async def test_default_pool_size_reaches_the_owners_pool(cls, build) -> None:
    call = await _make_pool_call(cls("postgresql://example/db")._pool)
    assert call.args == ("postgresql://example/db",)
    assert call.kwargs["min_size"] == 1
    assert call.kwargs["max_size"] == 10


@OWNERS
async def test_configured_pool_size_and_timeouts_reach_the_owners_pool(cls, build) -> None:
    owner = cls("postgresql://example/db", pool_min_size=2, pool_max_size=17, timeouts=TIMEOUTS)
    call = await _make_pool_call(owner._pool)
    assert call.args == ("postgresql://example/db",)
    assert call.kwargs["min_size"] == 2
    assert call.kwargs["max_size"] == 17
    assert call.kwargs["command_timeout"] == 12.0
    assert call.kwargs["statement_timeout_ms"] == 3000
    assert call.kwargs["connect_timeout"] == 6.0


@OWNERS
async def test_build_threads_settings_pool_sizes(cls, build) -> None:
    """``build_store`` / ``build_authenticator`` (the REST + both MCP runners'
    seam) pass ``Settings.pool_min_size``/``pool_max_size`` through."""
    settings = Settings(pool_min_size=4, pool_max_size=30)
    owner = build(settings)
    assert isinstance(owner, cls)
    call = await _make_pool_call(owner._pool)
    assert call.args == (settings.database_url,)
    assert call.kwargs["min_size"] == 4
    assert call.kwargs["max_size"] == 30
