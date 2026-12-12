"""What each migration adds, backfills and rolls back, in migration-number order."""

from __future__ import annotations

import re

import asyncpg
import pytest
from tests.integration.migrations.helpers import (
    HEAD,
    ID,
    audit_actions,
    connected,
    database_url,
    insert_audit,
    rollback,
    start_at,
    start_at_head,
)
from tests.pg import ensure_migrated

from hivemind.config import Settings
from hivemind.store.migrate import (
    RollbackRefused,
    current_schema_version,
    migrate,
)
from hivemind.store.migrate import (
    rollback as _guarded_rollback,
)


async def test_0006_backfills_revoked_and_rolls_back_without_loss() -> None:
    """ADR 0028: an `active` agent with no agent credential is a pre-0006
    revocation, so 0006 marks it `revoked`; an active agent that holds a
    key stays `active`. The rollback maps `revoked` back to the pre-0006
    shape (`active`, no key) and destroys no row."""
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at_head(dsn, dim)
    await rollback(dsn, dim, count=20)  # 0026, 0025, 0024 down to 0006
    assert await current_schema_version(dsn) == "0005.audit-log"

    async with connected(dsn) as conn:
        await conn.execute(
            "INSERT INTO agents (name, status, trust_level) VALUES "
            "('keyed', 'active', 2), ('keyless', 'active', 2), ('waiting', 'pending', 0)"
        )
        await conn.execute(
            "INSERT INTO credentials (key_hash, kind, user_id, agent_id, agent_name) "
            "VALUES ('h-keyed', 'agent', 'keyed', 'keyed', 'keyed')"
        )

    await migrate(dsn, dim)  # applies 0006 to 0024
    statuses = "SELECT name, status FROM agents ORDER BY name"
    async with connected(dsn) as conn:
        assert [tuple(r) for r in await conn.fetch(statuses)] == [
            ("keyed", "active"),
            ("keyless", "revoked"),
            ("waiting", "pending"),
        ]
        await conn.execute("UPDATE agents SET status = 'revoked' WHERE name = 'waiting'")

    await rollback(
        dsn, dim, count=20
    )  # 0026, 0025, 0024, 0023, 0022, 0021, 0020, 0019, 0017, 0016, 0015, 0014, 0013, 0012, 0011, 0010, 0009, 0008, 0007, then 0006
    async with connected(dsn) as conn:
        assert [tuple(r) for r in await conn.fetch(statuses)] == [
            ("keyed", "active"),
            ("keyless", "active"),
            ("waiting", "active"),
        ]
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute("UPDATE agents SET status = 'revoked' WHERE name = 'keyed'")
        await conn.execute("DELETE FROM credentials")
        await conn.execute("DELETE FROM agents")


async def test_0007_dedupes_keeping_the_newest_then_enforces_uniqueness() -> None:
    """ADR 0039: duplicate live keys (the pre-0007 race) are resolved
    deterministically before the unique indexes go on: per agent name and
    for the org key the NEWEST row survives, older ones are deleted.
    Legacy ``user`` / name-less rows are untouched. The rollback drops only
    the indexes."""
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at_head(dsn, dim)
    await rollback(
        dsn, dim, count=19
    )  # 0026, 0025, 0024, 0023, 0022, 0021, 0020, 0019, 0017, 0016, 0015, 0014, 0013, 0012, 0011, 0010, 0009, 0008 (indexes) then 0007
    assert await current_schema_version(dsn) == "0006.agent-revoked-status"

    async with connected(dsn) as conn:
        await conn.execute(
            "INSERT INTO credentials (key_hash, kind, user_id, agent_id, agent_name, created_at) "
            "VALUES ('a-old', 'agent', 'bob', 'bob', 'bob', '2026-01-01'), "
            "('a-new', 'agent', 'bob', 'bob', 'bob', '2026-02-01'), "
            "('c-only', 'agent', 'carol', 'carol', 'carol', '2026-01-01'), "
            "('tie-a', 'agent', 'dan', 'dan', 'dan', '2026-03-01'), "
            "('tie-b', 'agent', 'dan', 'dan', 'dan', '2026-03-01')"
        )
        await conn.execute(
            "INSERT INTO credentials (key_hash, kind, user_id, created_at) VALUES "
            "('o-old', 'org', 'org', '2026-01-01'), ('o-new', 'org', 'org', '2026-02-01'), "
            "('u1', 'user', 'legacy', '2026-01-01'), ('u2', 'user', 'legacy', '2026-01-02')"
        )

    await migrate(dsn, dim)
    async with connected(dsn) as conn:
        rows = await conn.fetch("SELECT key_hash FROM credentials ORDER BY key_hash")
        assert [r["key_hash"] for r in rows] == ["a-new", "c-only", "o-new", "tie-b", "u1", "u2"]
        with pytest.raises(asyncpg.UniqueViolationError):
            await conn.execute(
                "INSERT INTO credentials (key_hash, kind, user_id, agent_name) "
                "VALUES ('x', 'agent', 'carol', 'carol')"
            )
        with pytest.raises(asyncpg.UniqueViolationError):
            await conn.execute(
                "INSERT INTO credentials (key_hash, kind, user_id) VALUES ('y', 'org', 'o')"
            )

    await rollback(
        dsn, dim, count=19
    )  # 0026, 0025, 0024, 0023, 0022, 0021, 0020, 0019, 0017, 0016, 0015, 0014, 0013, 0012, 0011, 0010, 0009, 0008 (indexes) then 0007
    async with connected(dsn) as conn:
        assert await conn.fetchval("SELECT to_regclass('credentials_one_agent_key')") is None
        assert await conn.fetchval("SELECT to_regclass('credentials_one_org_key')") is None
        assert await conn.fetchval("SELECT count(*) FROM credentials") == 6
    await migrate(dsn, dim)


async def test_0015_adds_the_explore_counter_over_existing_search_counts() -> None:
    """ADR 0078: rows counted before 0015 keep their searches and empty
    counts and start at zero explore searches; the CHECK is in force."""
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at_head(dsn, dim)
    await rollback(dsn, dim, count=11)
    assert await current_schema_version(dsn) == "0014.pin-audit"

    async with connected(dsn) as conn:
        await conn.execute(
            "INSERT INTO search_counts (fleet_id, searches, empty) VALUES ('', 5, 2), ('f1', 1, 0)"
        )

    await migrate(dsn, dim)
    assert await current_schema_version(dsn) == HEAD
    async with connected(dsn) as conn:
        rows = await conn.fetch(
            "SELECT fleet_id, searches, empty, explore FROM search_counts ORDER BY fleet_id"
        )
        assert [tuple(r) for r in rows] == [("", 5, 2, 0), ("f1", 1, 0, 0)]
        with pytest.raises(asyncpg.CheckViolationError):  # never more explore than searches
            await conn.execute("UPDATE search_counts SET explore = 6 WHERE fleet_id = ''")
        await conn.execute("DELETE FROM search_counts")


async def test_0016_backfills_withdrawn_entries_and_rolls_back_without_loss() -> None:
    """ADR 0098: an entry withdrawn before 0016 gets the migration's time (so a
    helpful rating older than that lists it once); active and superseded
    entries stay NULL; the rollback drops only the column."""
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at_head(dsn, dim)
    await rollback(
        dsn, dim, count=10
    )  # 0026, 0025, 0024, 0023, 0022, 0021, 0020, 0019, 0017, then 0016
    assert await current_schema_version(dsn) == "0015.search-counts-explore"

    async with connected(dsn) as conn:
        await conn.execute(
            "INSERT INTO entries (kind, summary, author, agent, state, withdrawn_reason, occurred_at) "
            "VALUES ('fact', 'gone', 'a', 'x', 'withdrawn', 'obsolete', now()), "
            "('fact', 'live', 'a', 'x', 'active', NULL, now())"
        )

    await migrate(dsn, dim)
    assert await current_schema_version(dsn) == HEAD
    async with connected(dsn) as conn:
        rows = await conn.fetch("SELECT summary, withdrawn_at FROM entries ORDER BY summary")
        by_summary = {r["summary"]: r["withdrawn_at"] for r in rows}
        assert by_summary["gone"] is not None and by_summary["live"] is None

    await rollback(dsn, dim, count=10)
    async with connected(dsn) as conn:
        assert await conn.fetchval("SELECT count(*) FROM entries") == 2  # no row lost
        row = await conn.fetchrow("SELECT withdrawn_reason FROM entries WHERE summary = 'gone'")
        assert row is not None and row["withdrawn_reason"] == "obsolete"
        await conn.execute("DELETE FROM entries")
    await migrate(dsn, dim)


async def test_0017_adds_the_merge_columns_and_tables_and_rolls_back_without_losing_fleets() -> (
    None
):
    """ADR 0107: existing fleets get NULL ``merged_into`` / ``merged_at`` (not
    merged); the audit CHECK takes the two new actions; the rollback drops
    the columns and the record tables and keeps every fleet and entry."""
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at_head(dsn, dim)
    await rollback(dsn, dim, count=9)  # 0026, 0025, 0024, 0023, 0022, 0021, 0020, 0019, then 0017
    assert await current_schema_version(dsn) == "0016.entry-withdrawn-at"

    async with connected(dsn) as conn:
        await conn.execute("INSERT INTO fleets (name) VALUES ('old')")

    await migrate(dsn, dim)
    assert await current_schema_version(dsn) == HEAD
    async with connected(dsn) as conn:
        row = await conn.fetchrow("SELECT merged_into, merged_at FROM fleets WHERE name = 'old'")
        assert row is not None and (row["merged_into"], row["merged_at"]) == (None, None)
        merge_id = await conn.fetchval(
            "INSERT INTO fleet_merges (source_fleet_id, target_fleet_id, merged_by) "
            "VALUES (gen_random_uuid(), gen_random_uuid(), 'admin:1') RETURNING id"
        )
        await conn.execute(
            "INSERT INTO fleet_merge_entries (merge_id, entry_id) VALUES ($1, gen_random_uuid())",
            merge_id,
        )
        for action in ("fleet.merge", "fleet.unmerge"):
            await conn.execute(
                "INSERT INTO audit_log (actor_kind, actor, action) "
                "VALUES ('admin_key', 'admin:1', $1)",
                action,
            )
        defaults = await conn.fetchrow(
            "SELECT moved_agents, dropped_pins, undone_at FROM fleet_merges WHERE id = $1", merge_id
        )
        assert defaults is not None
        assert (
            list(defaults["moved_agents"]),
            defaults["dropped_pins"],
            defaults["undone_at"],
        ) == (
            [],
            "[]",
            None,
        )

    await rollback(
        dsn, dim, count=9, discard_audit_rows=True
    )  # 0026, 0025, 0024, 0023, 0022, 0021, 0020, 0019, then 0017
    async with connected(dsn) as conn:
        assert await conn.fetchval("SELECT count(*) FROM fleets") == 1
        assert await conn.fetchval("SELECT count(*) FROM audit_log") == 0
        await conn.execute("DELETE FROM fleets")
    await migrate(dsn, dim)


async def test_0020_takes_the_key_replace_action_and_rolls_back_dropping_only_its_rows() -> None:
    """ADR 0108: the audit CHECK takes `agent_key.replace` next to everything
    0019 allowed; the rollback deletes those rows, keeps every other audit row
    and credential, and narrows the CHECK to 0019's list (`fleet.rename` stays)."""
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at_head(dsn, dim)
    await rollback(dsn, dim, count=6)  # 0026, 0025, 0024, 0023, 0022, then 0021
    assert await current_schema_version(dsn) == "0020.agent-key-replace"

    async with connected(dsn) as conn:
        await conn.execute(
            "INSERT INTO audit_log (actor_kind, actor, action, target, detail) VALUES "
            "('admin_key', 'admin:1', 'agent_key.replace', 'a', "
            '\'{"old_key": "aaaaaaaaaaaa", "new_key": "bbbbbbbbbbbb"}\'), '
            "('admin_key', 'admin:1', 'fleet.rename', 'f', '{}'), "
            "('admin_key', 'admin:1', 'agent.revoke', 'a', '{}')"
        )
        await conn.execute(
            "INSERT INTO credentials (key_hash, kind, user_id, agent_id, agent_name) "
            "VALUES ('h-a', 'agent', 'a', 'a', 'a')"
        )

    assert await rollback(dsn, dim, count=1, discard_audit_rows=True) == ["0020.agent-key-replace"]
    async with connected(dsn) as conn:
        assert [
            r["action"] for r in await conn.fetch("SELECT action FROM audit_log ORDER BY action")
        ] == [
            "agent.revoke",
            "fleet.rename",
        ]
        assert await conn.fetchval("SELECT count(*) FROM credentials") == 1
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                "INSERT INTO audit_log (actor_kind, actor, action) "
                "VALUES ('admin_key', 'admin:1', 'agent_key.replace')"
            )
        await conn.execute("DELETE FROM audit_log")
        await conn.execute("DELETE FROM credentials")
    await migrate(dsn, dim)


async def test_0021_adds_a_nullable_last_use_and_rolls_back_without_touching_keys() -> None:
    """ADR 0110: an active agent's existing key gets the migration's time as
    ``last_used_at`` (a grace period); other keys stay NULL; the rollback
    drops only the column and keeps every key."""
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at_head(dsn, dim)
    await rollback(dsn, dim, count=6)  # 0026, 0025, 0024, 0023, 0022, then 0021
    assert await current_schema_version(dsn) == "0020.agent-key-replace"

    async with connected(dsn) as conn:
        await conn.execute(
            "INSERT INTO agents (name, status, trust_level) VALUES "
            "('live', 'active', 1), ('waiting', 'pending', 0)"
        )
        await conn.execute(
            "INSERT INTO credentials (key_hash, kind, user_id, agent_id, agent_name) "
            "VALUES ('h-wait', 'agent', 'waiting', 'waiting', 'waiting')"
        )
        await conn.execute(
            "INSERT INTO credentials (key_hash, kind, user_id, agent_id, agent_name) "
            "VALUES ('h-live', 'agent', 'live', 'live', 'live')"
        )
        await conn.execute(
            "INSERT INTO credentials (key_hash, kind, user_id) VALUES ('h-old', 'admin', 'admin')"
        )

    await migrate(dsn, dim)  # applies 0021 up to the head
    assert await current_schema_version(dsn) == HEAD
    async with connected(dsn) as conn:
        stamps = {
            r["key_hash"]: r["last_used_at"]
            for r in await conn.fetch("SELECT key_hash, last_used_at FROM credentials")
        }
        # An active agent's key starts at the upgrade; other kinds stay NULL.
        assert stamps["h-live"] is not None
        assert stamps["h-old"] is None
        assert stamps["h-wait"] is None  # a key of a non-active agent

    await rollback(dsn, dim, count=6)  # 0026, 0025, 0024, 0023, 0022, then 0021
    assert await current_schema_version(dsn) == "0020.agent-key-replace"
    async with connected(dsn) as conn:
        assert await conn.fetchval("SELECT count(*) FROM credentials") == 3  # no key lost
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM information_schema.columns "
                "WHERE table_name = 'credentials' AND column_name = 'last_used_at'"
            )
            == 0
        )
        await conn.execute("DELETE FROM credentials")
        await conn.execute("DELETE FROM agents")
    await migrate(dsn, dim)


async def test_0022_adds_the_set_aside_mark_and_the_cleanup_table_and_rolls_back_keeping_ratings() -> (
    None
):
    """ADR 0111: ratings written before 0022 are not set aside (NULL mark) and
    keep counting; the audit CHECK takes the two new actions; the rollback drops
    the mark and the record table and keeps every rating."""
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at_head(dsn, dim)
    await rollback(dsn, dim, count=5)  # 0026, 0025, 0024, 0023, then 0022
    assert await current_schema_version(dsn) == "0021.credential-last-used"

    entry = "00000000-0000-0000-0000-000000000002"
    async with connected(dsn) as conn:
        await conn.execute(
            "INSERT INTO entries (id, kind, summary, author, agent, occurred_at) "
            "VALUES ($1, 'fact', 'e', 'good', 'x', now())",
            entry,
        )
        await conn.execute(
            "INSERT INTO feedbacks (entry_id, \"user\", agent, verdict) VALUES ($1, 'bad', 'x', 'wrong')",
            entry,
        )

    await migrate(dsn, dim)
    assert await current_schema_version(dsn) == HEAD
    async with connected(dsn) as conn:
        assert await conn.fetchval("SELECT set_aside_by FROM feedbacks") is None
        cleanup_id = await conn.fetchval(
            "INSERT INTO agent_cleanups (agent, since, until, cleaned_by) "
            "VALUES ('bad', now(), now(), 'admin:1') RETURNING id"
        )
        defaults = await conn.fetchrow(
            "SELECT withdrawn_ids, restored, ratings_set_aside, unpinned_pins, revoked, undone_at "
            "FROM agent_cleanups WHERE id = $1",
            cleanup_id,
        )
        assert defaults is not None
        assert (
            list(defaults["withdrawn_ids"]),
            defaults["restored"],
            defaults["ratings_set_aside"],
            defaults["unpinned_pins"],
            defaults["revoked"],
            defaults["undone_at"],
        ) == ([], "[]", 0, "[]", False, None)
        await conn.execute("UPDATE feedbacks SET set_aside_by = $1", cleanup_id)
        for action in ("agent.cleanup", "agent.cleanup_undo"):
            await conn.execute(
                "INSERT INTO audit_log (actor_kind, actor, action) "
                "VALUES ('admin_key', 'admin:1', $1)",
                action,
            )

    await rollback(dsn, dim, count=5, discard_audit_rows=True)  # 0026, 0025, 0024, 0023, then 0022
    assert await current_schema_version(dsn) == "0021.credential-last-used"
    async with connected(dsn) as conn:
        assert await conn.fetchval("SELECT count(*) FROM feedbacks") == 1  # the rating is kept
        assert await conn.fetchval("SELECT count(*) FROM audit_log") == 0
        await conn.execute("DELETE FROM feedbacks")
        await conn.execute("DELETE FROM entries")
    await migrate(dsn, dim)


async def test_0023_adds_the_move_kind_and_rolls_back_keeping_merge_records() -> None:
    """ADR 0112: merge records written before 0023 read as kind ``merge``; the
    kind CHECK and the audit CHECK take the new values (the cleanup actions of
    0022 stay allowed); the rollback removes the move records (and their entry
    lists) and the two move audit actions and keeps every merge record, the
    cleanup records and the earlier audit actions."""
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at_head(dsn, dim)
    await rollback(dsn, dim, count=4)  # 0026, 0025, 0024, then 0023
    assert await current_schema_version(dsn) == "0022.agent-cleanup"

    async with connected(dsn) as conn:
        old_merge = await conn.fetchval(
            "INSERT INTO fleet_merges (source_fleet_id, target_fleet_id, merged_by) "
            "VALUES (gen_random_uuid(), gen_random_uuid(), 'admin:1') RETURNING id"
        )

    await migrate(dsn, dim)
    assert await current_schema_version(dsn) == HEAD
    async with connected(dsn) as conn:
        assert await conn.fetchval("SELECT kind FROM fleet_merges WHERE id = $1", old_merge) == (
            "merge"
        )
        move = await conn.fetchval(
            "INSERT INTO fleet_merges (source_fleet_id, target_fleet_id, merged_by, kind) "
            "VALUES (gen_random_uuid(), gen_random_uuid(), 'admin:1', 'move') RETURNING id"
        )
        await conn.execute(
            "INSERT INTO fleet_merge_entries (merge_id, entry_id) VALUES ($1, gen_random_uuid())",
            move,
        )
        await conn.execute(
            "INSERT INTO agent_cleanups (agent, since, until, cleaned_by) "
            "VALUES ('bad', now(), now(), 'admin:1')"
        )
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                "INSERT INTO fleet_merges (source_fleet_id, target_fleet_id, merged_by, kind) "
                "VALUES (gen_random_uuid(), gen_random_uuid(), 'admin:1', 'split')"
            )
        for action in (
            "fleet.move_agents",
            "fleet.move_undo",
            "fleet.rename",
            "agent_key.replace",
            "agent.cleanup",
            "agent.cleanup_undo",
        ):
            await conn.execute(
                "INSERT INTO audit_log (actor_kind, actor, action) "
                "VALUES ('admin_key', 'admin:1', $1)",
                action,
            )

    await rollback(dsn, dim, count=4, discard_audit_rows=True)  # 0026, 0025, 0024, then 0023
    assert await current_schema_version(dsn) == "0022.agent-cleanup"
    async with connected(dsn) as conn:
        assert [str(r["id"]) for r in await conn.fetch("SELECT id FROM fleet_merges")] == [
            str(old_merge)
        ]
        assert await conn.fetchval("SELECT count(*) FROM fleet_merge_entries") == 0
        assert await conn.fetchval("SELECT count(*) FROM agent_cleanups") == 1
        assert sorted(r["action"] for r in await conn.fetch("SELECT action FROM audit_log")) == [
            "agent.cleanup",
            "agent.cleanup_undo",
            "agent_key.replace",
            "fleet.rename",
        ]
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                "INSERT INTO audit_log (actor_kind, actor, action) "
                "VALUES ('admin_key', 'admin:1', 'fleet.move_agents')"
            )
        await conn.execute("DELETE FROM audit_log")
        await conn.execute("DELETE FROM fleet_merges")
        await conn.execute("DELETE FROM agent_cleanups")
    await migrate(dsn, dim)


async def test_0024_adds_successions_and_the_retire_audit_actions() -> None:
    """ADR 0113: one succession per retired agent, never to itself; the audit
    CHECK takes the two new actions next to everything 0023 allowed; the
    rollback drops the table and those rows, keeps every agent and every
    other audit row (the cleanup and move actions of 0022 and 0023 stay), and
    narrows the CHECK back to 0023's list."""
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at_head(dsn, dim)
    assert await current_schema_version(dsn) == HEAD
    async with connected(dsn) as conn:
        await conn.execute(
            "INSERT INTO agents (name, status, trust_level) VALUES ('a', 'revoked', 2)"
        )
        await conn.execute(
            'INSERT INTO successions (retired_agent, successor, "by") '
            "VALUES ('a', 'b', 'admin:1')"
        )
        row = await conn.fetchrow("SELECT at FROM successions WHERE retired_agent = 'a'")
        assert row is not None and row["at"] is not None
        with pytest.raises(asyncpg.UniqueViolationError):
            await conn.execute(
                "INSERT INTO successions (retired_agent, successor, \"by\") VALUES ('a', 'c', 'x')"
            )
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                "INSERT INTO successions (retired_agent, successor, \"by\") VALUES ('z', 'z', 'x')"
            )
        for action in (
            "agent.retire",
            "agent.retire_undo",
            "agent.cleanup",
            "agent.cleanup_undo",
            "fleet.move_agents",
            "fleet.move_undo",
        ):
            await conn.execute(
                "INSERT INTO audit_log (actor_kind, actor, action) "
                "VALUES ('admin_key', 'admin:1', $1)",
                action,
            )
    assert await rollback(dsn, dim, count=3, discard_audit_rows=True) == [
        ID[26],
        ID[25],
        ID[24],
    ]  # 0026, 0025, then 0024
    assert await current_schema_version(dsn) == "0023.fleet-move"
    async with connected(dsn) as conn:
        assert await conn.fetchval("SELECT to_regclass('successions')") is None
        assert sorted(r["action"] for r in await conn.fetch("SELECT action FROM audit_log")) == [
            "agent.cleanup",
            "agent.cleanup_undo",
            "fleet.move_agents",
            "fleet.move_undo",
        ]
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                "INSERT INTO audit_log (actor_kind, actor, action) "
                "VALUES ('admin_key', 'admin:1', 'agent.retire')"
            )
        await conn.execute("DELETE FROM audit_log")
        assert await conn.fetchval("SELECT count(*) FROM agents") == 1
        await conn.execute("DELETE FROM agents")
    await migrate(dsn, dim)


async def test_0025_adds_a_nullable_lock_time_and_rolls_back_without_touching_keys() -> None:
    """ADR 0117: existing keys read as unlocked (NULL); the audit CHECK takes
    ``agent_key.lock`` and keeps the earlier actions; the rollback drops only the
    column and the lock audit rows and keeps every key."""
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at_head(dsn, dim)
    assert await rollback(dsn, dim, count=2) == [ID[26], ID[25]]
    assert await current_schema_version(dsn) == ID[24]

    async with connected(dsn) as conn:
        await conn.execute(
            "INSERT INTO credentials (key_hash, kind, user_id, agent_id, agent_name) "
            "VALUES ('h-old', 'agent', 'a', 'a', 'a')"
        )

    await migrate(dsn, dim)
    assert await current_schema_version(dsn) == HEAD
    async with connected(dsn) as conn:
        assert await conn.fetchval("SELECT locked_at FROM credentials") is None
        await conn.execute("UPDATE credentials SET locked_at = now()")
        for action in ("agent_key.lock", "agent_key.replace", "agent.retire"):
            await conn.execute(
                "INSERT INTO audit_log (actor_kind, actor, action) VALUES ('agent_key', 'a', $1)",
                action,
            )

    assert await rollback(dsn, dim, count=2, discard_audit_rows=True, unlock_locked_keys=True) == [
        ID[26],
        ID[25],
    ]
    async with connected(dsn) as conn:
        assert await conn.fetchval("SELECT count(*) FROM credentials") == 1  # no key lost
        assert sorted(r["action"] for r in await conn.fetch("SELECT action FROM audit_log")) == [
            "agent.retire",
            "agent_key.replace",
        ]
        await conn.execute("DELETE FROM credentials")
        await conn.execute("DELETE FROM audit_log")
    await migrate(dsn, dim)


async def _fleet_index_and_fillfactor(dsn: str) -> tuple[int, list[str] | None]:
    async with connected(dsn) as conn:
        indexes = await conn.fetchval(
            "SELECT count(*) FROM pg_indexes WHERE tablename = 'entries' "
            "AND indexname = 'entries_fleet_idx'"
        )
        options = await conn.fetchval(
            "SELECT reloptions FROM pg_class WHERE oid = 'public.entries'::regclass"
        )
        return int(indexes), options


async def test_0028_drops_the_fleet_index_and_the_rollback_restores_it() -> None:
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at(dsn, dim, ID[28])
    assert await _fleet_index_and_fillfactor(dsn) == (0, ["fillfactor=50"])

    # Rolling back 0028 leaves 0027 applied, so a `schema.rollback` row is written.
    assert await _guarded_rollback(dsn, dim, count=1) == [ID[28]]
    assert await current_schema_version(dsn) == ID[27]
    assert await _fleet_index_and_fillfactor(dsn) == (1, None)
    async with connected(dsn) as conn:
        rows = await conn.fetch("SELECT action, target FROM audit_log")
    assert [(r["action"], r["target"]) for r in rows] == [("schema.rollback", ID[28])]

    # A re-apply is clean, and so is a second drop / set on an applied state.
    await ensure_migrated(dsn, dim)
    assert await current_schema_version(dsn) == HEAD
    assert await _fleet_index_and_fillfactor(dsn) == (0, ["fillfactor=50"])


async def test_0029_widens_the_audit_check_and_rolls_back_to_0028() -> None:
    """ADR 0122: the audit CHECK takes `agent.owner_set` and keeps the earlier
    actions; the rollback deletes only those rows (behind the guard), leaves the
    owner aliases on the agent rows alone, and writes the `schema.rollback`
    row because `0027` stays applied (ADR 0119)."""
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at(dsn, dim, ID[29])
    async with connected(dsn) as conn:
        await conn.execute(
            "INSERT INTO agents (name, owner_alias, status, trust_level) "
            "VALUES ('a', 'jane.doe', 'active', 2)"
        )
    await insert_audit(dsn, "agent.owner_set", "agent_key.lock")

    with pytest.raises(RollbackRefused, match=r"agent\.owner_set"):
        await _guarded_rollback(dsn, dim, count=1)
    assert await current_schema_version(dsn) == ID[29]

    assert await _guarded_rollback(dsn, dim, count=1, discard_audit_rows=True) == [ID[29]]
    assert await current_schema_version(dsn) == ID[28]
    assert await audit_actions(dsn) == ["agent_key.lock", "schema.rollback"]
    async with connected(dsn) as conn:
        assert await conn.fetchval("SELECT owner_alias FROM agents") == "jane.doe"
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                "INSERT INTO audit_log (actor_kind, actor, action) "
                "VALUES ('admin_key', 'x', 'agent.owner_set')"
            )
        await conn.execute("DELETE FROM audit_log")
        await conn.execute("DELETE FROM agents")
    await migrate(dsn, dim)
    await insert_audit(dsn, "agent.owner_set")
    assert await audit_actions(dsn) == ["agent.owner_set"]
    async with connected(dsn) as conn:
        await conn.execute("DELETE FROM audit_log")


async def test_0030_builds_the_audit_indexes_and_its_rollback_drops_them() -> None:
    """ADR 0123: four concurrent indexes, all valid; the rollback removes them."""
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at(dsn, dim, ID[31])
    names = [
        "audit_log_target_idx",
        "audit_log_withdraw_author_idx",
        "audit_log_move_agents_idx",
        "audit_log_successor_idx",
    ]
    sql = (
        "SELECT c.relname FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
        "WHERE i.indisvalid AND c.relname = ANY($1::text[]) ORDER BY c.relname"
    )
    async with connected(dsn) as conn:
        assert [r[0] for r in await conn.fetch(sql, names)] == sorted(names)
        assert await _guarded_rollback(dsn, dim, count=2) == [ID[31], ID[30]]
        assert await conn.fetch(sql, names) == []
        assert await current_schema_version(dsn) == ID[29]
        await migrate(dsn, dim)
        assert [r[0] for r in await conn.fetch(sql, names)] == sorted(names)


async def test_rolling_back_0031_is_guarded_by_its_own_rows() -> None:
    """ADR 0124: the rollback drops the `entry.restore` audit rows its older
    CHECK cannot hold, so it needs `--discard-audit-rows`; the restored
    memories stay active. 0030 stays applied, so the rollback is recorded."""
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at(dsn, dim, ID[31])
    await insert_audit(dsn, "entry.restore", "fleet.merge")

    with pytest.raises(RollbackRefused, match=r"entry\.restore"):
        await _guarded_rollback(dsn, dim, count=1)
    assert await current_schema_version(dsn) == ID[31]

    assert await _guarded_rollback(dsn, dim, count=1, discard_audit_rows=True) == [ID[31]]
    assert await current_schema_version(dsn) == ID[30]
    assert await audit_actions(dsn) == ["fleet.merge", "schema.rollback"]
    async with connected(dsn) as conn:
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                "INSERT INTO audit_log (actor_kind, actor, action) "
                "VALUES ('cli', 'x', 'entry.restore')"
            )


# ADR 0125: 0032 adds the redaction marker and the `entry.redact` audit action.


async def test_0032_adds_the_redaction_marker_and_the_audit_action() -> None:
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at(dsn, dim, ID[32])
    async with connected(dsn) as conn:
        column = await conn.fetchrow(
            "SELECT data_type, is_nullable, column_default FROM information_schema.columns "
            "WHERE table_name = 'entries' AND column_name = 'redacted_at'"
        )
        assert column is not None
        assert (column["data_type"], column["is_nullable"], column["column_default"]) == (
            "timestamp with time zone",
            "YES",
            None,
        )
        assert (
            await conn.fetchval(
                "SELECT i.indisvalid FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
                "WHERE c.relname = 'audit_log_redact_author_idx'"
            )
            is True
        )
        await conn.execute(
            "INSERT INTO audit_log (actor_kind, actor, action, target) "
            "VALUES ('admin_key', 'admin:1', 'entry.redact', 't')"
        )


async def test_0032_rolls_back_refused_without_the_flag_and_never_restores_text() -> None:
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at(dsn, dim, ID[32])
    async with connected(dsn) as conn:
        await conn.execute(
            "INSERT INTO entries (kind, summary, author, agent, state, withdrawn_reason, "
            "occurred_at, redacted_at) VALUES ('fact', '[redacted]', 'a', 'a', 'withdrawn', "
            "'[redacted]', now(), now())"
        )
    await insert_audit(dsn, "entry.redact", "entry.redact")

    with pytest.raises(RollbackRefused) as exc:
        await _guarded_rollback(dsn, dim, count=1)
    assert ID[32] in str(exc.value)
    assert "entry.redact" in str(exc.value)
    assert "--discard-audit-rows" in str(exc.value)
    assert await current_schema_version(dsn) == ID[32]

    assert await _guarded_rollback(dsn, dim, count=1, discard_audit_rows=True) == [ID[32]]
    async with connected(dsn) as conn:
        # The marker is gone, the memory stays withdrawn with its stub (the
        # text is not coming back), and the older CHECK refuses the action.
        row = await conn.fetchrow(
            "SELECT state, summary, withdrawn_reason FROM entries WHERE author = 'a'"
        )
        assert row is not None
        assert (row["state"], row["summary"], row["withdrawn_reason"]) == (
            "withdrawn",
            "[redacted]",
            "[redacted]",
        )
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM information_schema.columns "
                "WHERE table_name = 'entries' AND column_name = 'redacted_at'"
            )
            == 0
        )
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                "INSERT INTO audit_log (actor_kind, actor, action) "
                "VALUES ('cli', 'x', 'entry.redact')"
            )
    await migrate(dsn, dim)


# ADR 0143: 0033 adds the fleet phase columns and the two phase audit actions.


async def test_0033_adds_the_phase_columns_with_their_checks() -> None:
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at(dsn, dim, ID[33])
    async with connected(dsn) as conn:
        columns = await conn.fetch(
            "SELECT column_name, data_type, is_nullable, column_default "
            "FROM information_schema.columns WHERE table_name = 'fleets' "
            "AND column_name IN ('phase', 'phase_until') ORDER BY column_name"
        )
        assert [
            (c["column_name"], c["data_type"], c["is_nullable"], c["column_default"])
            for c in columns
        ] == [
            ("phase", "text", "YES", None),
            ("phase_until", "timestamp with time zone", "YES", None),
        ]
        await conn.execute("INSERT INTO fleets (name) VALUES ('plain')")
        await conn.execute(
            "INSERT INTO fleets (name, phase, phase_until) "
            "VALUES ('exploring', 'explore', now() + interval '1 day')"
        )
        for bad in (
            "INSERT INTO fleets (name, phase, phase_until) VALUES ('x', 'sprint', now())",
            "INSERT INTO fleets (name, phase) VALUES ('x', 'explore')",
            "INSERT INTO fleets (name, phase_until) VALUES ('x', now())",
        ):
            with pytest.raises(asyncpg.CheckViolationError):
                await conn.execute(bad)
        for action in ("fleet.phase_set", "fleet.phase_clear"):
            await conn.execute(
                "INSERT INTO audit_log (actor_kind, actor, action, target) "
                f"VALUES ('admin_key', 'admin:1', '{action}', 't')"
            )
        await conn.execute("DELETE FROM audit_log")
        await conn.execute("DELETE FROM fleets")


async def test_0033_rolls_back_refused_without_the_flag_and_drops_the_columns() -> None:
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at(dsn, dim, ID[33])
    await insert_audit(dsn, "fleet.phase_set", "fleet.merge")

    with pytest.raises(RollbackRefused) as exc:
        await _guarded_rollback(dsn, dim, count=1)
    assert ID[33] in str(exc.value)
    assert "fleet.phase_set" in str(exc.value)
    assert "--discard-audit-rows" in str(exc.value)
    assert await current_schema_version(dsn) == ID[33]

    assert await _guarded_rollback(dsn, dim, count=1, discard_audit_rows=True) == [ID[33]]
    assert await current_schema_version(dsn) == ID[32]
    assert await audit_actions(dsn) == ["fleet.merge", "schema.rollback"]
    async with connected(dsn) as conn:
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM information_schema.columns "
                "WHERE table_name = 'fleets' AND column_name IN ('phase', 'phase_until')"
            )
            == 0
        )
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                "INSERT INTO audit_log (actor_kind, actor, action) "
                "VALUES ('cli', 'x', 'fleet.phase_clear')"
            )
    await migrate(dsn, dim)


# ADR 0144: 0034 adds the agent role column and the two role audit actions.


async def test_0034_adds_the_role_column_with_its_check() -> None:
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at(dsn, dim, ID[34])
    async with connected(dsn) as conn:
        column = await conn.fetchrow(
            "SELECT data_type, is_nullable, column_default FROM information_schema.columns "
            "WHERE table_name = 'agents' AND column_name = 'role'"
        )
        assert column is not None
        assert (column["data_type"], column["is_nullable"], column["column_default"]) == (
            "text",
            "YES",
            None,
        )
        await conn.execute(
            "INSERT INTO agents (name, status, trust_level) VALUES ('a', 'pending', 0)"
        )
        await conn.execute("UPDATE agents SET role = 'scout' WHERE name = 'a'")
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute("UPDATE agents SET role = 'queen' WHERE name = 'a'")
        for action in ("agent.role_set", "agent.role_clear"):
            await conn.execute(
                "INSERT INTO audit_log (actor_kind, actor, action, target) "
                f"VALUES ('admin_key', 'admin:1', '{action}', 'a')"
            )
        await conn.execute("DELETE FROM audit_log")
        await conn.execute("DELETE FROM agents")


async def test_0034_rolls_back_refused_without_the_flag_and_drops_the_column() -> None:
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at(dsn, dim, ID[34])
    await insert_audit(dsn, "agent.role_set", "fleet.phase_set")

    with pytest.raises(RollbackRefused) as exc:
        await _guarded_rollback(dsn, dim, count=1)
    assert ID[34] in str(exc.value)
    assert "agent.role_set" in str(exc.value)
    assert "--discard-audit-rows" in str(exc.value)
    assert await current_schema_version(dsn) == ID[34]

    assert await _guarded_rollback(dsn, dim, count=1, discard_audit_rows=True) == [ID[34]]
    assert await current_schema_version(dsn) == ID[33]
    assert await audit_actions(dsn) == ["fleet.phase_set", "schema.rollback"]
    async with connected(dsn) as conn:
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM information_schema.columns "
                "WHERE table_name = 'agents' AND column_name = 'role'"
            )
            == 0
        )
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                "INSERT INTO audit_log (actor_kind, actor, action) "
                "VALUES ('cli', 'x', 'agent.role_clear')"
            )
    await migrate(dsn, dim)


# ADR 0145: 0035 adds the `entry.move_to_self` audit action and its author index.


async def test_0035_adds_the_move_to_self_action_and_its_index() -> None:
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at(dsn, dim, ID[35])
    async with connected(dsn) as conn:
        assert (
            await conn.fetchval(
                "SELECT i.indisvalid FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
                "WHERE c.relname = 'audit_log_move_to_self_author_idx'"
            )
            is True
        )
        await conn.execute(
            "INSERT INTO audit_log (actor_kind, actor, action, target) "
            "VALUES ('admin_key', 'admin:1', 'entry.move_to_self', 't')"
        )


async def test_rolling_back_0035_is_guarded_by_its_own_rows() -> None:
    """The rollback drops the `entry.move_to_self` rows its older CHECK cannot hold, so it needs
    `--discard-audit-rows`; the moved memories stay `self`."""
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at(dsn, dim, ID[35])
    async with connected(dsn) as conn:
        await conn.execute("DELETE FROM audit_log")
        await conn.execute(
            "INSERT INTO entries (kind, summary, author, agent, scope, occurred_at) "
            "VALUES ('fact', 'moved', 'a', 'a', 'self', now())"
        )
    await insert_audit(dsn, "entry.move_to_self", "fleet.merge")

    with pytest.raises(RollbackRefused, match=r"entry\.move_to_self"):
        await _guarded_rollback(dsn, dim, count=1)
    assert await current_schema_version(dsn) == ID[35]

    assert await _guarded_rollback(dsn, dim, count=1, discard_audit_rows=True) == [ID[35]]
    assert await current_schema_version(dsn) == ID[34]
    assert await audit_actions(dsn) == ["fleet.merge", "schema.rollback"]
    async with connected(dsn) as conn:
        assert await conn.fetchval("SELECT scope FROM entries WHERE author = 'a'") == "self"
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM pg_class WHERE relname = 'audit_log_move_to_self_author_idx'"
            )
            == 0
        )
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                "INSERT INTO audit_log (actor_kind, actor, action) "
                "VALUES ('cli', 'x', 'entry.move_to_self')"
            )
    await migrate(dsn, dim)


# ADR 0159: 0036 adds the former-name reservations and the `agent.rename` audit action.


async def test_0036_adds_the_former_names_table_and_the_rename_action() -> None:
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at_head(dsn, dim)
    async with connected(dsn) as conn:
        await conn.execute("INSERT INTO agent_former_names (name, agent) VALUES ('Old', 'new')")
        with pytest.raises(asyncpg.UniqueViolationError):
            await conn.execute("INSERT INTO agent_former_names (name, agent) VALUES ('old', 'x')")
        await conn.execute(
            "INSERT INTO audit_log (actor_kind, actor, action, target) "
            "VALUES ('admin_key', 'admin:1', 'agent.rename', 'new')"
        )


async def test_rolling_back_0036_is_guarded_by_its_own_rows() -> None:
    """The rollback drops the `agent.rename` rows its older CHECK cannot hold, so it needs
    `--discard-audit-rows`; the agents keep their new names and the reservations go."""
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at(dsn, dim, ID[36])
    await insert_audit(dsn, "agent.rename", "fleet.merge")

    with pytest.raises(RollbackRefused, match=r"agent\.rename"):
        await _guarded_rollback(dsn, dim, count=1)
    assert await current_schema_version(dsn) == ID[36]

    assert await _guarded_rollback(dsn, dim, count=1, discard_audit_rows=True) == [ID[36]]
    assert await current_schema_version(dsn) == ID[35]
    async with connected(dsn) as conn:
        assert await conn.fetchval("SELECT to_regclass('agent_former_names')") is None
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                "INSERT INTO audit_log (actor_kind, actor, action) "
                "VALUES ('cli', 'x', 'agent.rename')"
            )
    await migrate(dsn, dim)


# ADR 0172: 0037 puts the topic tags into the keyword index and backfills it.

_TAGGED_ROWS = (
    "INSERT INTO entries (kind, summary, tags, author, agent, occurred_at) VALUES "
    "('fact', 'the pooler runs in transaction mode', '{pgbouncer,unverified}', 'a', 'x', now())"
)


async def _tsv_terms(dsn: str) -> dict[str, str | None]:
    async with connected(dsn) as conn:
        rows = await conn.fetch("SELECT summary, search_tsv::text AS tsv FROM entries")
    return {r["summary"]: r["tsv"] for r in rows}


async def test_0037_backfills_topic_tags_and_leaves_the_status_tags_out() -> None:
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at(dsn, dim, ID[36])
    async with connected(dsn) as conn:
        await conn.execute(_TAGGED_ROWS)
        await conn.execute(
            "INSERT INTO entries (kind, summary, tags, author, agent, occurred_at, "
            "state, redacted_at) VALUES ('fact', '[redacted]', '{pgbouncer}', 'a', 'x', "
            "now(), 'withdrawn', now())"
        )
        await conn.execute("UPDATE entries SET search_tsv = NULL WHERE redacted_at IS NOT NULL")
    before = await _tsv_terms(dsn)
    assert "pgbouncer" not in (before["the pooler runs in transaction mode"] or "")

    await migrate(dsn, dim)

    after = await _tsv_terms(dsn)
    tsv = after["the pooler runs in transaction mode"]
    assert tsv is not None and re.search(r"'pgbouncer':\d+C", tsv)
    assert "unverified" not in tsv
    assert after["[redacted]"] is None  # the backfill leaves a redacted memory out


async def test_0037_reindexes_when_the_tags_change() -> None:
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at_head(dsn, dim)
    async with connected(dsn) as conn:
        await conn.execute(
            "INSERT INTO entries (kind, summary, author, agent, occurred_at) "
            "VALUES ('fact', 'plain note', 'a', 'x', now())"
        )
        await conn.execute("UPDATE entries SET tags = '{k8s-upgrade,dead-end}'")
        tsv = await conn.fetchval("SELECT search_tsv::text FROM entries")
    assert "'k8s'" in tsv and "'upgrad'" in tsv and "dead" not in tsv


async def test_rolling_back_0037_rebuilds_the_index_without_tags() -> None:
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at(dsn, dim, ID[39])
    async with connected(dsn) as conn:
        await conn.execute(_TAGGED_ROWS)

    assert await _guarded_rollback(dsn, dim, count=3) == [ID[39], ID[38], ID[37]]
    assert await current_schema_version(dsn) == ID[36]
    tsv = (await _tsv_terms(dsn))["the pooler runs in transaction mode"]
    assert tsv is not None and "pgbouncer" not in tsv and "'pooler'" in tsv
    async with connected(dsn) as conn:
        await conn.execute("UPDATE entries SET tags = '{k8s}'")
        assert "k8s" not in await conn.fetchval("SELECT search_tsv::text FROM entries")
    await migrate(dsn, dim)


# ADR 0175: 0038 lowercases the status tags, in the rows stored and in the trigger.


async def _insert_tagged(conn: asyncpg.Connection, summary: str, *tags: str) -> None:
    await conn.execute(
        "INSERT INTO entries (kind, summary, tags, author, agent, occurred_at) "
        "VALUES ('fact', $1, $2, 'a', 'x', now())",
        summary,
        list(tags),
    )


async def _tags_and_tsv(conn: asyncpg.Connection) -> dict[str, asyncpg.Record]:
    rows = await conn.fetch("SELECT summary, tags, search_tsv::text AS tsv FROM entries")
    return {r["summary"]: r for r in rows}


async def test_0038_rewrites_mixed_case_status_tags_and_keeps_the_rest() -> None:
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at(dsn, dim, ID[37])
    async with connected(dsn) as conn:
        await _insert_tagged(conn, "question", "Open-Question", "Postgres")
        await _insert_tagged(
            conn, "repeat", "UNVERIFIED", "pgbouncer", "unverified", "Postgres", "Postgres"
        )
        await _insert_tagged(conn, "pair", "unverified", "UNVERIFIED")
        await _insert_tagged(conn, "plain", "Postgres", "pgbouncer")
        await _insert_tagged(conn, "lowercase", "unverified", "anomaly")
        await _insert_tagged(conn, "dotted", "unver\u0130fied")
        await _insert_tagged(conn, "withdrawn", "Anomaly")
        await conn.execute("UPDATE entries SET state = 'withdrawn' WHERE summary = 'withdrawn'")
        await conn.execute(
            "INSERT INTO entries (kind, summary, author, agent, occurred_at, state, redacted_at) "
            "VALUES ('fact', '[redacted]', 'a', 'x', now(), 'withdrawn', now())"
        )
        await conn.execute("UPDATE entries SET search_tsv = NULL WHERE redacted_at IS NOT NULL")
        indexed = (await _tags_and_tsv(conn))["question"]["tsv"]
    assert "'open-quest'" in indexed  # the old function indexes the odd-case status tag

    await migrate(dsn, dim)

    async with connected(dsn) as conn:
        rows = await _tags_and_tsv(conn)
    assert rows["question"]["tags"] == ["open-question", "Postgres"]
    assert rows["repeat"]["tags"] == ["unverified", "pgbouncer", "Postgres", "Postgres"]
    assert rows["pair"]["tags"] == ["unverified"]
    assert rows["plain"]["tags"] == ["Postgres", "pgbouncer"]
    assert rows["lowercase"]["tags"] == ["unverified", "anomaly"]
    assert rows["dotted"]["tags"] == ["unver\u0130fied"]
    assert rows["withdrawn"]["tags"] == ["anomaly"]
    assert rows["[redacted]"]["tags"] == []
    assert rows["[redacted]"]["tsv"] is None
    assert "open" not in rows["question"]["tsv"].replace("question", "")
    assert "'postgr'" in rows["question"]["tsv"]
    assert "unverifi" not in rows["repeat"]["tsv"]


async def test_after_0038_the_database_lowercases_status_tags_on_write() -> None:
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at_head(dsn, dim)
    async with connected(dsn) as conn:
        await _insert_tagged(conn, "inserted", "Open-Question", "Postgres")
        await _insert_tagged(conn, "updated", "pgbouncer")
        await conn.execute(
            "UPDATE entries SET tags = '{Unverified,Postgres,UNVERIFIED}' WHERE summary = 'updated'"
        )
        rows = await _tags_and_tsv(conn)
    assert rows["inserted"]["tags"] == ["open-question", "Postgres"]
    assert rows["updated"]["tags"] == ["unverified", "Postgres"]
    assert "unverifi" not in rows["updated"]["tsv"]


async def test_rolling_back_0038_restores_the_0037_function_and_keeps_the_tags() -> None:
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at(dsn, dim, ID[39])
    async with connected(dsn) as conn:
        await _insert_tagged(conn, "stored", "Open-Question", "Postgres")

    assert await _guarded_rollback(dsn, dim, count=2) == [ID[39], ID[38]]
    assert await current_schema_version(dsn) == ID[37]
    async with connected(dsn) as conn:
        await _insert_tagged(conn, "raw", "Open-Question", "unverified", "Postgres")
        rows = await _tags_and_tsv(conn)
    assert rows["stored"]["tags"] == ["open-question", "Postgres"]
    assert rows["raw"]["tags"] == ["Open-Question", "unverified", "Postgres"]
    assert "unverifi" not in rows["raw"]["tsv"]
    await migrate(dsn, dim)


# ADR 0188: 0039 adds the request note, the `agent.reject` action and the `portal` actor kind.


async def test_0039_adds_the_note_the_reject_action_and_the_portal_actor_kind() -> None:
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at(dsn, dim, ID[39])
    async with connected(dsn) as conn:
        await conn.execute(
            "INSERT INTO agents (name, status, trust_level, note) "
            "VALUES ('bot', 'pending', 0, 'for the payments team')"
        )
        await conn.execute(
            "INSERT INTO agents (name, status, trust_level) VALUES ('old', 'pending', 0)"
        )
        assert await conn.fetchval("SELECT note FROM agents WHERE name = 'old'") is None
        for action, kind in (("agent.reject", "admin_key"), ("agent.register", "portal")):
            await conn.execute(
                "INSERT INTO audit_log (actor_kind, actor, action, target) "
                "VALUES ($1, 'x', $2, 'bot')",
                kind,
                action,
            )
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                "INSERT INTO audit_log (actor_kind, actor, action) VALUES ('anonymous', 'x', 'agent.register')"
            )


async def test_rolling_back_0039_is_guarded_by_its_own_rows() -> None:
    """The rollback drops the note column and the `agent.reject` and `portal` rows the restored
    0036 CHECKs cannot hold, so it needs `--discard-audit-rows`; every other agent row stays."""
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at(dsn, dim, ID[39])
    async with connected(dsn) as conn:
        await conn.execute(
            "INSERT INTO agents (name, status, trust_level, note) VALUES ('bot', 'pending', 0, 'n')"
        )
    await insert_audit(dsn, "agent.reject", "fleet.merge")
    async with connected(dsn) as conn:
        await conn.execute(
            "INSERT INTO audit_log (actor_kind, actor, action) VALUES ('portal', 'portal', 'agent.register')"
        )

    with pytest.raises(RollbackRefused, match=r"agent\.reject"):
        await _guarded_rollback(dsn, dim, count=1)
    assert await current_schema_version(dsn) == ID[39]

    assert await _guarded_rollback(dsn, dim, count=1, discard_audit_rows=True) == [ID[39]]
    assert await current_schema_version(dsn) == ID[38]
    async with connected(dsn) as conn:
        assert await conn.fetchval("SELECT count(*) FROM agents WHERE name = 'bot'") == 1
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM information_schema.columns WHERE table_name = 'agents' AND column_name = 'note'"
            )
            == 0
        )
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM audit_log WHERE action = 'agent.reject' OR actor_kind = 'portal'"
            )
            == 0
        )
        assert (
            await conn.fetchval("SELECT count(*) FROM audit_log WHERE action = 'fleet.merge'") == 1
        )
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                "INSERT INTO audit_log (actor_kind, actor, action) VALUES ('portal', 'x', 'agent.register')"
            )
    await migrate(dsn, dim)


# ADR 0193: 0040 adds the flag dismissals and the `entry.dismiss_flags` audit action.


async def test_0040_adds_the_flag_dismissals_and_the_audit_action() -> None:
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at(dsn, dim, ID[40])
    async with connected(dsn) as conn:
        entry_id = await conn.fetchval(
            "INSERT INTO entries (kind, summary, author, agent, occurred_at) "
            "VALUES ('fact', 'a claim', 'a', 'x', now()) RETURNING id"
        )
        await conn.execute(
            "INSERT INTO flag_dismissals (entry_id, dismissed_at, reason) "
            "VALUES ($1, now(), 'checked')",
            entry_id,
        )
        with pytest.raises(asyncpg.UniqueViolationError):
            await conn.execute(
                "INSERT INTO flag_dismissals (entry_id, dismissed_at, reason) "
                "VALUES ($1, now(), 'again')",
                entry_id,
            )
        await conn.execute(
            "INSERT INTO audit_log (actor_kind, actor, action, target) "
            "VALUES ('admin_key', 'admin:1', 'entry.dismiss_flags', 'x')"
        )
        await conn.execute("DELETE FROM entries WHERE id = $1", entry_id)
        assert await conn.fetchval("SELECT count(*) FROM flag_dismissals") == 0


async def test_rolling_back_0040_is_guarded_by_its_own_rows() -> None:
    """The rollback drops the dismissals and the `entry.dismiss_flags` rows its older CHECK cannot
    hold, so it needs `--discard-audit-rows`; every other audit row stays."""
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at(dsn, dim, ID[40])
    await insert_audit(dsn, "entry.dismiss_flags", "fleet.merge")

    with pytest.raises(RollbackRefused, match=r"entry\.dismiss_flags"):
        await _guarded_rollback(dsn, dim, count=1)
    assert await current_schema_version(dsn) == ID[40]

    assert await _guarded_rollback(dsn, dim, count=1, discard_audit_rows=True) == [ID[40]]
    assert await current_schema_version(dsn) == ID[39]
    async with connected(dsn) as conn:
        assert await conn.fetchval("SELECT to_regclass('flag_dismissals')") is None
        assert (
            await conn.fetchval("SELECT count(*) FROM audit_log WHERE action = 'fleet.merge'") == 1
        )
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                "INSERT INTO audit_log (actor_kind, actor, action) "
                "VALUES ('cli', 'x', 'entry.dismiss_flags')"
            )
    await migrate(dsn, dim)


# ADR 0197: 0041 indexes `entry.dismiss_flags` rows by their author for the agent history.


async def test_0041_adds_the_dismiss_flags_author_index() -> None:
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at_head(dsn, dim)
    async with connected(dsn) as conn:
        assert (
            await conn.fetchval(
                "SELECT i.indisvalid FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
                "WHERE c.relname = 'audit_log_dismiss_flags_author_idx'"
            )
            is True
        )


async def test_rolling_back_0041_drops_only_its_index() -> None:
    """The index goes; no audit row does, so no confirmation flag is needed."""
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at(dsn, dim, ID[41])
    await insert_audit(dsn, "entry.dismiss_flags")

    assert await _guarded_rollback(dsn, dim, count=1) == [ID[41]]
    assert await current_schema_version(dsn) == ID[40]
    assert await audit_actions(dsn) == ["entry.dismiss_flags", "schema.rollback"]
    async with connected(dsn) as conn:
        assert (
            await conn.fetchval("SELECT to_regclass('audit_log_dismiss_flags_author_idx')") is None
        )
    await migrate(dsn, dim)


# ADR 0203: 0042 adds the `entry.undo_dismiss_flags` audit action.


async def test_0042_adds_the_undo_dismiss_flags_audit_action() -> None:
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at_head(dsn, dim)
    await insert_audit(dsn, "entry.undo_dismiss_flags", "entry.dismiss_flags")
    assert await audit_actions(dsn) == ["entry.dismiss_flags", "entry.undo_dismiss_flags"]


async def test_rolling_back_0042_is_guarded_by_its_own_rows() -> None:
    """The rollback removes the `entry.undo_dismiss_flags` rows its older CHECK cannot hold, so it
    needs `--discard-audit-rows`; every other audit row stays."""
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at_head(dsn, dim)
    await insert_audit(dsn, "entry.undo_dismiss_flags", "entry.dismiss_flags")

    with pytest.raises(RollbackRefused, match=r"entry\.undo_dismiss_flags"):
        await _guarded_rollback(dsn, dim, count=1)
    assert await current_schema_version(dsn) == ID[42]

    assert await _guarded_rollback(dsn, dim, count=1, discard_audit_rows=True) == [ID[42]]
    assert await current_schema_version(dsn) == ID[41]
    assert await audit_actions(dsn) == ["entry.dismiss_flags", "schema.rollback"]
    async with connected(dsn) as conn:
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                "INSERT INTO audit_log (actor_kind, actor, action) "
                "VALUES ('cli', 'x', 'entry.undo_dismiss_flags')"
            )
    await migrate(dsn, dim)
