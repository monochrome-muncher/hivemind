"""The migration runner: applying the chain, locking, refusing, and the rollback guards (ADR 0020)."""

from __future__ import annotations

import asyncio
import logging
import os

import asyncpg
import pytest
from tests.integration.migrations.helpers import (
    CHAIN,
    HEAD,
    ID,
    audit_actions,
    connected,
    database_url,
    insert_audit,
    require_postgres,
    reset_chain,
    rollback,
    rollback_via_runner,
    start_at,
    start_at_head,
)
from tests.pg import ensure_migrated

from hivemind.config import Settings
from hivemind.store.migrate import (
    MIGRATION_LOCK_KEY,
    RollbackRefused,
    current_embedding_dim,
    current_schema_version,
    migrate,
)
from hivemind.store.migrate import (
    rollback as _guarded_rollback,
)


async def test_migrate_applies_the_chain_and_reports_its_head() -> None:
    dsn, dim = database_url(), Settings().embedding_dim
    await require_postgres(dsn)
    await reset_chain(dsn)

    await migrate(dsn, dim)
    assert await current_schema_version(dsn) == HEAD

    # Re-running is a no-op: same head, still one row (the entrypoint
    # runs migrate on every pod start — ADR 0018).
    await migrate(dsn, dim)
    assert await current_schema_version(dsn) == HEAD

    async with connected(dsn) as conn:
        # One row per migration in the chain (ADR 0020).
        assert await conn.fetchval("SELECT count(*) FROM _yoyo_migration") == len(CHAIN)
        # 0013: the two new indexes exist and valid; the superseded one is gone.
        for index in ("entry_links_to_created_idx", "entries_agent_created_idx"):
            assert await conn.fetchval(
                "SELECT indisvalid FROM pg_index WHERE indexrelid = to_regclass($1)", index
            )
        assert await conn.fetchval("SELECT to_regclass('entry_links_to_idx')") is None


async def test_concurrent_migrators_are_serialised_by_the_advisory_lock() -> None:
    """ADR 0020: two projects x 2-3 replicas all migrate on start.

    Without the lock this is not merely theoretical — the first
    statement (`CREATE EXTENSION IF NOT EXISTS vector`) raises
    `UniqueViolation` for the losers, which under ADR 0018 exits the
    entrypoint before the runner execs.

    Since `0004` (ADR 0025) this also covers the interaction that lock
    has with `CREATE INDEX CONCURRENTLY`: a migrator that *blocks* inside
    `pg_advisory_lock` holds a virtual xid for the whole wait, which the
    winner's concurrent index build waits on forever — an undetectable
    deadlock, because the lock holder is idle and never enters the wait
    graph. `migrate` polls `pg_try_advisory_lock` instead, and this test
    is what says so: before that change it hung here indefinitely rather
    than failing.
    """
    dsn, dim = database_url(), Settings().embedding_dim
    await require_postgres(dsn)
    await reset_chain(dsn)

    results = await asyncio.gather(*[migrate(dsn, dim) for _ in range(6)], return_exceptions=True)
    failures = [r for r in results if isinstance(r, BaseException)]
    assert not failures, f"concurrent migrators failed: {failures}"

    assert await current_schema_version(dsn) == HEAD
    async with connected(dsn) as conn:
        # Each migration applied exactly once, not once per migrator.
        assert await conn.fetchval("SELECT count(*) FROM _yoyo_migration") == len(CHAIN)
        assert await conn.fetchval("SELECT to_regclass('entries') IS NOT NULL")


async def test_migrate_releases_the_lock_for_the_next_caller() -> None:
    """The advisory lock must not leak: a second migrate in the same
    process (and a third from a fresh connection) must not block."""
    dsn, dim = database_url(), Settings().embedding_dim
    await require_postgres(dsn)
    await reset_chain(dsn)

    await migrate(dsn, dim)
    await asyncio.wait_for(migrate(dsn, dim), timeout=30)

    async with connected(dsn) as conn:
        held = await conn.fetchval(
            "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' "
            "AND database = (SELECT oid FROM pg_database WHERE datname = current_database()) "
            "AND ((classid::bigint << 32) | objid::bigint) = $1",
            MIGRATION_LOCK_KEY,
        )
        assert held == 0, "advisory lock still held after migrate returned"


async def test_current_schema_version_is_none_when_unmigrated() -> None:
    dsn = database_url()
    await require_postgres(dsn)
    await reset_chain(dsn)
    assert await current_schema_version(dsn) is None


async def test_migrate_fails_loudly_on_dim_mismatch() -> None:
    """ADR 0015: a pool provisioned at a different dim is a deployment
    error. The guard fires under the lock (so racing replicas cannot both
    pass it) but before any DDL, so there is no partial state, and the
    lock is released again when it fails.
    """
    dsn, dim = database_url(), Settings().embedding_dim
    await require_postgres(dsn)
    await reset_chain(dsn)
    await migrate(dsn, dim)

    pool_dim = await current_embedding_dim(dsn)
    assert pool_dim is not None
    other_dim = 1024 if pool_dim != 1024 else 512

    with pytest.raises(RuntimeError) as excinfo:
        await migrate(dsn, other_dim)
    message = str(excinfo.value)
    assert f"{pool_dim}-dim" in message
    assert str(other_dim) in message
    assert "HIVEMIND_EMBEDDING_DIM" in message
    assert "pg-reset" in message

    # No partial state, and the lock is released after the failure.
    assert await current_embedding_dim(dsn) == pool_dim
    async with connected(dsn) as conn:
        held = await conn.fetchval(
            "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' "
            "AND database = (SELECT oid FROM pg_database WHERE datname = current_database())"
        )
        assert held == 0


async def test_rollback_refuses_to_drop_the_initial_schema() -> None:
    """ADR 0020: a rollback that would destroy data is not written.

    Rolling back `0001` drops every entry in the pool, so `rollback`
    refuses and names the two real remediations instead — even when the
    requested count would also take later (legal) migrations with it
    (the whole chain from HEAD, taking every later migration with it),
    and equally when `0001` is already the head in its own right
    (`count=1` after the rest have already been rolled back) — both are
    the same refusal, exercised from both approaches.
    """
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at_head(dsn, dim)

    with pytest.raises(RuntimeError) as excinfo:
        await _guarded_rollback(dsn, dim, count=len(CHAIN))
    message = str(excinfo.value)
    assert "0001.initial-schema" in message
    assert "pg-reset" in message or "backup" in message

    # The refusal left the pool intact.
    assert await current_schema_version(dsn) == HEAD

    # Now put 0001 in as the head for real (a legal rollback of everything
    # above it), and confirm count=1 refuses it exactly the same way.
    rolled = await _guarded_rollback(dsn, dim, count=len(CHAIN) - 1)
    assert rolled == list(reversed(CHAIN[1:]))
    assert await current_schema_version(dsn) == "0001.initial-schema"

    with pytest.raises(RuntimeError) as excinfo:
        await _guarded_rollback(dsn, dim, count=1)
    message = str(excinfo.value)
    assert "0001.initial-schema" in message
    assert "pg-reset" in message or "backup" in message

    assert await current_schema_version(dsn) == "0001.initial-schema"


async def _backend_count(dsn: str, application: str) -> int:
    """Open backends that identify themselves as ``application`` (set through
    the DSN), so another client of the database does not change the count."""
    async with connected(dsn) as conn:
        return int(
            await conn.fetchval(
                "SELECT count(*) FROM pg_stat_activity "
                "WHERE backend_type = 'client backend' AND application_name = $1",
                application,
            )
        )


async def test_migrate_and_rollback_leave_no_connection_open() -> None:
    """yoyo's backend holds a psycopg connection and has no close(); the
    runner must close it, or every migrate() call (each pod start, every
    integration fixture) leaks one connection until the process exits."""
    plain, dim = database_url(), Settings().embedding_dim
    await require_postgres(plain)
    # Empty tables first: an earlier test on this worker's database can leave a
    # `schema.rollback` row, and the rollback below (which steps over 0027)
    # would then be refused without --discard-audit-rows.
    await start_at_head(plain, dim)
    application = f"hm-migration-test-{os.getpid()}"
    dsn = f"{plain}{'&' if '?' in plain else '?'}application_name={application}"
    for _ in range(3):
        await migrate(dsn, dim)
    await rollback(dsn, dim, count=1)
    await migrate(dsn, dim)
    assert await _backend_count(plain, application) == 0


async def test_migrate_fails_loudly_on_an_invalid_hnsw_index() -> None:
    """A crashed CREATE INDEX CONCURRENTLY leaves the index INVALID; the
    migration's IF NOT EXISTS skips it, so migrate must detect it."""
    dsn, dim = database_url(), Settings().embedding_dim
    await require_postgres(dsn)
    await reset_chain(dsn)
    await migrate(dsn, dim)

    async with connected(dsn) as conn:
        await conn.execute(
            "UPDATE pg_index SET indisvalid = false "
            "WHERE indexrelid = 'entries_embedding_hnsw_idx'::regclass"
        )

    with pytest.raises(RuntimeError, match=r"INVALID.*REINDEX INDEX CONCURRENTLY"):
        await migrate(dsn, dim)

    async with connected(dsn) as conn:
        await conn.execute("REINDEX INDEX CONCURRENTLY entries_embedding_hnsw_idx")
    await migrate(dsn, dim)  # repaired: clean again


async def test_migrate_rejects_an_unindexable_dim_before_any_ddl() -> None:
    dsn = database_url()
    await require_postgres(dsn)
    await reset_chain(dsn)
    with pytest.raises(RuntimeError, match="2000"):
        await migrate(dsn, 3072)
    assert await current_schema_version(dsn) is None


async def test_lost_lock_connection_does_not_mask_the_migration_result(monkeypatch) -> None:
    """If the lock connection dies mid-run the unlock must not raise an
    InterfaceError over the real outcome."""
    from hivemind.store import migrate as m

    dsn, dim = database_url(), Settings().embedding_dim
    await require_postgres(dsn)
    await reset_chain(dsn)

    real_apply = m._apply_chain

    def apply_then_kill_lock(dsn_: str, dim_: int) -> None:
        real_apply(dsn_, dim_)
        import psycopg

        with psycopg.connect(dsn_, autocommit=True) as c:
            c.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_locks WHERE locktype = 'advisory' "
                "AND database = (SELECT oid FROM pg_database WHERE datname = current_database()) "
                "AND pid <> pg_backend_pid()"
            )

    monkeypatch.setattr(m, "_apply_chain", apply_then_kill_lock)
    with pytest.raises(RuntimeError, match="lock connection was lost"):
        await migrate(dsn, dim)
    monkeypatch.undo()
    await migrate(dsn, dim)
    assert await current_schema_version(dsn) == HEAD


async def test_a_rollback_that_lost_its_lock_says_so(monkeypatch, caplog) -> None:
    """As for apply: without the lock another replica may have applied the
    chain during the rollback, so success cannot be reported. The error
    names what was rolled back, and nothing advises re-applying it."""
    from hivemind.store import migrate as m

    dsn, dim = database_url(), Settings().embedding_dim
    await start_at_head(dsn, dim)

    real_rollback = m._rollback_chain

    def rollback_then_kill_lock(dsn_: str, dim_: int, count_: int) -> list[str]:
        rolled = real_rollback(dsn_, dim_, count_)
        import psycopg

        with psycopg.connect(dsn_, autocommit=True) as c:
            c.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_locks WHERE locktype = 'advisory' "
                "AND database = (SELECT oid FROM pg_database WHERE datname = current_database()) "
                "AND pid <> pg_backend_pid()"
            )
        return rolled

    monkeypatch.setattr(m, "_rollback_chain", rollback_then_kill_lock)
    with pytest.raises(RuntimeError, match="lost during the rollback") as exc:
        await _guarded_rollback(dsn, dim, count=1)
    assert HEAD in str(exc.value)
    assert "Re-run `hivemind-migrate`" not in caplog.text
    monkeypatch.undo()
    await migrate(dsn, dim)
    assert await current_schema_version(dsn) == HEAD


# ADR 0119: the rollback guard and the `schema.rollback` row.
# These start at 0027 (see `start_at`): the migrations above it are rolled back first.


async def test_rollback_refuses_to_delete_audit_rows_without_the_flag() -> None:
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at(dsn, dim, ID[27])
    await insert_audit(dsn, "agent_key.lock", "agent_key.lock", "fleet.merge")

    # 0027, 0026, 0025: 0025's rollback would delete the two key-lock rows.
    with pytest.raises(RollbackRefused) as exc:
        await _guarded_rollback(dsn, dim, count=3)
    message = str(exc.value)
    assert ID[25] in message
    assert "agent_key.lock" in message
    assert "2 audit row" in message
    assert "--discard-audit-rows" in message
    assert "fleet.merge" not in message  # 0017 is not in this chain

    # Nothing changed: same head, every row still there.
    assert await current_schema_version(dsn) == ID[27]
    assert await audit_actions(dsn) == ["agent_key.lock", "agent_key.lock", "fleet.merge"]

    # A chain that deletes nothing is not refused.
    assert await _guarded_rollback(dsn, dim, count=2) == [ID[27], ID[26]]
    assert await current_schema_version(dsn) == ID[25]


async def test_rollback_with_the_flag_discards_the_rows_and_warns_past_0027(
    caplog: pytest.LogCaptureFixture,
) -> None:
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at(dsn, dim, ID[27])
    await insert_audit(dsn, "agent_key.lock", "agent_key.lock", "fleet.merge")

    with caplog.at_level(logging.WARNING, logger="hivemind.store.migrate"):
        rolled = await _guarded_rollback(dsn, dim, count=3, discard_audit_rows=True)
    assert rolled == [ID[27], ID[26], ID[25]]
    assert await current_schema_version(dsn) == ID[24]
    # Only the rolled-back actions went; 0027 itself is gone, so no audit row.
    assert await audit_actions(dsn) == ["fleet.merge"]
    assert "discarded_audit_rows" in caplog.text
    assert '"discarded_audit_rows": 2' in caplog.text


async def test_rolling_back_0027_is_guarded_by_its_own_rows() -> None:
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at(dsn, dim, ID[27])
    await insert_audit(dsn, "schema.rollback")

    with pytest.raises(RollbackRefused, match=r"schema\.rollback"):
        await _guarded_rollback(dsn, dim, count=1)
    assert await current_schema_version(dsn) == ID[27]

    assert await _guarded_rollback(dsn, dim, count=1, discard_audit_rows=True) == [ID[27]]
    assert await audit_actions(dsn) == []
    async with connected(dsn) as conn:
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                "INSERT INTO audit_log (actor_kind, actor, action) "
                "VALUES ('cli', 'x', 'schema.rollback')"
            )


async def test_a_rollback_that_leaves_0027_applied_writes_a_schema_rollback_row() -> None:
    """The row is written when a rollback leaves `0027` applied: rolling back
    `0029` alone does that, with its real rollback."""
    import json

    dsn, dim = database_url(), Settings().embedding_dim
    await start_at_head(dsn, dim)

    assert await rollback_via_runner(dsn, dim) == [HEAD]
    await ensure_migrated(dsn, dim)
    assert await rollback_via_runner(dsn, dim, discard=True) == [HEAD]

    async with connected(dsn) as conn:
        rows = await conn.fetch(
            "SELECT actor_kind, actor, action, target, detail::text AS detail FROM audit_log"
        )
    assert [r["action"] for r in rows] == ["schema.rollback", "schema.rollback"]
    assert {(r["actor_kind"], r["target"]) for r in rows} == {("cli", HEAD)}
    assert all(r["actor"] for r in rows)

    details = sorted((json.loads(r["detail"]) for r in rows), key=len)
    assert details == [
        {"rolled_back": [HEAD]},
        {"rolled_back": [HEAD], "discarded_audit_rows": 0},
    ]


async def test_rollback_refuses_to_revive_the_keys_of_revoked_agents() -> None:
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at(dsn, dim, ID[27])
    async with connected(dsn) as conn:
        await conn.execute(
            "INSERT INTO agents (name, status, trust_level) VALUES "
            "('gone', 'revoked', 2), ('live', 'active', 2)"
        )
        await conn.execute(
            "INSERT INTO credentials (key_hash, kind, user_id, agent_id, agent_name) VALUES "
            "('h-gone', 'agent', 'gone', 'gone', 'gone'), "
            "('h-live', 'agent', 'live', 'live', 'live')"
        )
    count = CHAIN.index(ID[27]) + 1 - CHAIN.index(ID[6])  # nothing above 0027 is applied here

    with pytest.raises(RollbackRefused) as exc:
        await _guarded_rollback(dsn, dim, count=count, discard_audit_rows=True)
    assert ID[6] in str(exc.value)
    assert "1 credential row" in str(exc.value)
    assert "--revive-revoked-keys" in str(exc.value)
    assert await current_schema_version(dsn) == ID[27]

    # A chain above 0006 does not look at agents at all.
    assert await _guarded_rollback(dsn, dim, count=1) == [ID[27]]

    rolled = await _guarded_rollback(
        dsn, dim, count=count - 1, discard_audit_rows=True, revive_revoked_keys=True
    )
    assert rolled[-1] == ID[6]
    async with connected(dsn) as conn:
        assert await conn.fetchval("SELECT status FROM agents WHERE name = 'gone'") == "active"
        await conn.execute("DELETE FROM credentials")
        await conn.execute("DELETE FROM agents")


async def test_rollback_refuses_to_unlock_locked_keys_without_the_flag() -> None:
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at(dsn, dim, ID[27])
    async with connected(dsn) as conn:
        await conn.execute(
            "INSERT INTO agents (name, status, trust_level) VALUES ('a', 'active', 2)"
        )
        await conn.execute(
            "INSERT INTO credentials (key_hash, kind, user_id, agent_id, agent_name, locked_at) "
            "VALUES ('h-locked', 'agent', 'a', 'a', 'a', now())"
        )

    with pytest.raises(RollbackRefused) as exc:
        await _guarded_rollback(dsn, dim, count=3)  # 0027, 0026, 0025
    assert ID[25] in str(exc.value)
    assert "1 locked key" in str(exc.value)
    assert "--unlock-locked-keys" in str(exc.value)
    assert await current_schema_version(dsn) == ID[27]

    # A chain that stops above 0025 does not count them.
    assert await _guarded_rollback(dsn, dim, count=2) == [ID[27], ID[26]]
    assert await _guarded_rollback(dsn, dim, count=1, unlock_locked_keys=True) == [ID[25]]
    async with connected(dsn) as conn:
        assert await conn.fetchval("SELECT count(*) FROM credentials") == 1  # the key is kept
