"""Shared pieces of the migration tests: the expected chain and how to put the pool at a revision."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import asyncpg
import pytest
from tests.pg import ensure_migrated

from hivemind.config import Settings
from hivemind.store.migrate import current_schema_version
from hivemind.store.migrate import rollback as _guarded_rollback

# Every applied migration id, oldest first. Kept explicit rather than read
# off the filesystem: the point of these assertions is that the runner
# applied exactly what shipped, and deriving the expectation from the same
# directory yoyo reads would assert that against itself.
CHAIN = [
    "0001.initial-schema",
    "0002.importance-source",
    "0003.importance-source-check",
    "0004.hnsw-vector-index",
    "0005.audit-log",
    "0006.agent-revoked-status",
    "0007.credential-uniqueness",
    "0008.history-and-list-indexes",
    "0009.audit-register",
    "0010.search-counts",
    "0011.entry-links",
    "0012.pins",
    "0013.see-also-and-agent-indexes",
    "0014.pin-audit",
    "0015.search-counts-explore",
    "0016.entry-withdrawn-at",
    "0017.fleet-merge",
    "0019.fleet-rename",
    "0020.agent-key-replace",
    "0021.credential-last-used",
    "0022.agent-cleanup",
    "0023.fleet-move",
    "0024.agent-successions",
    "0025.key-lock",
    "0026.cleanup-self-service",
    "0027.schema-rollback-audit",
    "0028.hot-fleet-moves",
    "0029.agent-owner-set",
    "0030.audit-target-index",
    "0031.entry-restore",
    "0032.entry-redact",
    "0033.fleet-phase",
    "0034.agent-role",
    "0035.entry-move-to-self",
    "0036.agent-rename",
    "0037.tags-in-keyword-index",
    "0038.status-tags-lowercase",
    "0039.agent-key-requests",
    "0040.flag-dismissals",
    "0041.dismiss-flags-author-index",
    "0042.undo-dismiss-flags",
]

HEAD = CHAIN[-1]
ID = {int(migration_id[:4]): migration_id for migration_id in CHAIN}


async def rollback(dsn: str, dim: int, count: int = 1, **confirm: bool) -> list[str]:
    """The tests of migrations up to `0026` exercise what each older rollback
    does to its own schema, so they first step over every migration above
    `0026` (in one rollback, so no `schema.rollback` row is written); those
    have their own tests (`test_each_migration.py`, `test_runner.py`). A test
    that seeds rows a guard counts passes the matching confirmation flag
    (ADR 0119); the returned ids are those of the requested `count` migrations
    from `0026` down."""
    current = await current_schema_version(dsn)
    above = CHAIN.index(current) - CHAIN.index(ID[26]) if current in CHAIN else 0
    if above > 0:
        await _guarded_rollback(dsn, dim, above)
    return await _guarded_rollback(dsn, dim, count, **confirm)


@asynccontextmanager
async def connected(dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(dsn)
    try:
        yield conn
    finally:
        await conn.close()


def database_url() -> str:
    return Settings().database_url


async def start_at(dsn: str, dim: int, version: str) -> None:
    """The chain rolled back from the head to ``version``, for the tests whose
    subject is that migration. The `schema.rollback` row that stepping off the
    ones above it writes is cleared, so the audit log starts empty."""
    await start_at_head(dsn, dim)
    above = CHAIN[CHAIN.index(version) + 1 :]
    assert await _guarded_rollback(dsn, dim, len(above)) == list(reversed(above))
    async with connected(dsn) as conn:
        await conn.execute("DELETE FROM audit_log")


async def require_postgres(dsn: str) -> None:
    try:
        probe = await asyncpg.connect(dsn, timeout=5)
    except Exception as exc:  # connection refused / timeout / auth
        pytest.skip(f"Postgres unreachable at {dsn}: {exc}")
    await probe.close()


async def reset_chain(dsn: str) -> None:
    """Drop the whole public schema so the next migrate starts cold."""
    async with connected(dsn) as conn:
        await conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")


async def start_at_head(dsn: str, dim: int) -> None:
    """Leave the pool at the head with every application table empty.

    The per-migration tests need "at head, no rows" as their start, not a
    cold schema: migrating from nothing costs about a second per test, and
    `ensure_migrated` only does that when the pool is not already at head
    (an earlier test may have left it at another revision). Tests that are
    about the cold start itself still call `reset_chain`.
    """
    await ensure_migrated(dsn, dim)
    async with connected(dsn) as conn:
        tables = await conn.fetch(
            "SELECT quote_ident(tablename) AS t FROM pg_tables "
            "WHERE schemaname = 'public' AND tablename NOT LIKE '\\_yoyo\\_%' "
            "AND tablename <> 'yoyo_lock'"
        )
        await conn.execute("TRUNCATE " + ", ".join(r["t"] for r in tables) + " RESTART IDENTITY")


async def audit_actions(dsn: str) -> list[str]:
    async with connected(dsn) as conn:
        return [
            r["action"] for r in await conn.fetch("SELECT action FROM audit_log ORDER BY action")
        ]


async def insert_audit(dsn: str, *actions: str) -> None:
    async with connected(dsn) as conn:
        for action in actions:
            await conn.execute(
                "INSERT INTO audit_log (actor_kind, actor, action, target) "
                "VALUES ('admin_key', 'admin:1', $1, 't')",
                action,
            )


async def rollback_via_runner(dsn: str, dim: int, *, discard: bool = False) -> list[str]:
    return await _guarded_rollback(dsn, dim, count=1, discard_audit_rows=discard)
