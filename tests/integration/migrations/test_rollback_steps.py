"""Rollbacks peeled off one at a time, newest first (ADR 0020)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field

import asyncpg
import pytest
from tests.integration.migrations.helpers import (
    ID,
    connected,
    database_url,
    rollback,
    start_at_head,
)

from hivemind.config import Settings
from hivemind.store.migrate import (
    current_schema_version,
)

Hook = Callable[[asyncpg.Connection], Awaitable[None]]


@dataclass(frozen=True)
class RollbackStep:
    """One migration peeled off by the rollback walk, newest first.

    ``seed`` runs before the rollback (rows the migration or the guard acts on, and the
    constraints that must still hold); ``check`` runs after it and sees the older schema.
    """

    rolls_back: str
    head_after: str
    purpose: str
    confirm: Mapping[str, bool] = field(default_factory=dict)
    seed: Hook | None = None
    check: Hook | None = None


async def _seed_0026(conn: asyncpg.Connection) -> None:
    await conn.execute(
        "INSERT INTO agent_cleanups (agent, since, until, cleaned_by, self_service) "
        "VALUES ('bad', now(), now(), 'bad', true)"
    )


async def _check_0026(conn: asyncpg.Connection) -> None:
    assert (
        await conn.fetchval(
            "SELECT count(*) FROM information_schema.columns "
            "WHERE table_name = 'agent_cleanups' AND column_name = 'self_service'"
        )
        == 0
    )
    assert await conn.fetchval("SELECT count(*) FROM agent_cleanups") == 1
    await conn.execute("DELETE FROM agent_cleanups")


async def _seed_0025(conn: asyncpg.Connection) -> None:
    await conn.execute(
        "INSERT INTO credentials (key_hash, kind, user_id, agent_id, agent_name, locked_at) "
        "VALUES ('h-locked', 'agent', 'a', 'a', 'a', now())"
    )
    await conn.execute(
        "INSERT INTO audit_log (actor_kind, actor, action, target) "
        "VALUES ('agent_key', 'a', 'agent_key.lock', 'a'), "
        "('admin_key', 'admin:1', 'agent.retire', 'a')"
    )


async def _check_0025(conn: asyncpg.Connection) -> None:
    assert await conn.fetchval("SELECT count(*) FROM credentials") == 1  # the key is kept
    assert (
        await conn.fetchval(
            "SELECT count(*) FROM information_schema.columns "
            "WHERE table_name = 'credentials' AND column_name = 'locked_at'"
        )
        == 0
    )
    assert [r["action"] for r in await conn.fetch("SELECT action FROM audit_log")] == [
        "agent.retire"
    ]
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute(
            "INSERT INTO audit_log (actor_kind, actor, action) "
            "VALUES ('agent_key', 'a', 'agent_key.lock')"
        )
    await conn.execute("DELETE FROM credentials")
    await conn.execute("DELETE FROM audit_log")


async def _seed_0024(conn: asyncpg.Connection) -> None:
    await conn.execute(
        "INSERT INTO successions (retired_agent, successor, \"by\") VALUES ('a', 'b', 'x')"
    )
    await conn.execute(
        "INSERT INTO audit_log (actor_kind, actor, action, target) "
        "VALUES ('admin_key', 'admin:1', 'agent.retire', 'a'), "
        "('admin_key', 'admin:1', 'agent.retire_undo', 'a'), "
        "('admin_key', 'admin:1', 'agent_key.replace', 'r')"
    )


async def _check_0024(conn: asyncpg.Connection) -> None:
    assert await conn.fetchval("SELECT to_regclass('successions')") is None
    assert [r["action"] for r in await conn.fetch("SELECT action FROM audit_log")] == [
        "agent_key.replace"
    ]
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute(
            "INSERT INTO audit_log (actor_kind, actor, action) "
            "VALUES ('admin_key', 'admin:1', 'agent.retire')"
        )
    await conn.execute("DELETE FROM audit_log")


async def _seed_0023(conn: asyncpg.Connection) -> None:
    await conn.execute(
        "INSERT INTO audit_log (actor_kind, actor, action, target) "
        "VALUES ('admin_key', 'admin:1', 'agent_key.replace', 'a'), "
        "('admin_key', 'admin:1', 'agent.cleanup', 'bad'), "
        "('admin_key', 'admin:1', 'agent.cleanup_undo', 'bad'), "
        "('admin_key', 'admin:1', 'fleet.rename', 'f'), "
        "('admin_key', 'admin:1', 'fleet.merge', 'f'), "
        "('admin_key', 'admin:1', 'fleet.move_agents', 'f'), "
        "('admin_key', 'admin:1', 'fleet.create', 'f')"
    )
    await conn.execute(
        "INSERT INTO entries (id, kind, summary, author, agent, occurred_at) "
        "VALUES ('00000000-0000-0000-0000-000000000001', 'fact', 'e', 'bad', 'x', now())"
    )
    await conn.execute(
        'INSERT INTO feedbacks (entry_id, "user", agent, verdict, set_aside_by) '
        "VALUES ('00000000-0000-0000-0000-000000000001', 'bad', 'x', 'wrong', gen_random_uuid())"
    )
    await conn.execute(
        "INSERT INTO agent_cleanups (agent, since, until, cleaned_by) "
        "VALUES ('bad', now(), now(), 'admin:1')"
    )


async def _check_0023(conn: asyncpg.Connection) -> None:
    assert (
        await conn.fetchval(
            "SELECT count(*) FROM information_schema.columns "
            "WHERE table_name = 'fleet_merges' AND column_name = 'kind'"
        )
        == 0
    )
    assert sorted(r["action"] for r in await conn.fetch("SELECT action FROM audit_log")) == [
        "agent.cleanup",
        "agent.cleanup_undo",
        "agent_key.replace",
        "fleet.create",
        "fleet.merge",
        "fleet.rename",
    ]
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute(
            "INSERT INTO audit_log (actor_kind, actor, action) "
            "VALUES ('admin_key', 'admin:1', 'fleet.move_agents')"
        )


async def _check_0022(conn: asyncpg.Connection) -> None:
    has_column = "SELECT count(*) FROM information_schema.columns WHERE column_name = $1"
    assert await conn.fetchval(has_column, "set_aside_by") == 0
    assert await conn.fetchval("SELECT to_regclass('agent_cleanups')") is None
    assert await conn.fetchval("SELECT count(*) FROM feedbacks") == 1  # the rating is kept
    assert sorted(r["action"] for r in await conn.fetch("SELECT action FROM audit_log")) == [
        "agent_key.replace",
        "fleet.create",
        "fleet.merge",
        "fleet.rename",
    ]
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute(
            "INSERT INTO audit_log (actor_kind, actor, action) "
            "VALUES ('admin_key', 'admin:1', 'agent.cleanup')"
        )
    await conn.execute("DELETE FROM feedbacks")
    await conn.execute("DELETE FROM entries")


async def _check_0020(conn: asyncpg.Connection) -> None:
    assert [r["action"] for r in await conn.fetch("SELECT action FROM audit_log")] == [
        "fleet.rename",
        "fleet.merge",
        "fleet.create",
    ]
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute(
            "INSERT INTO audit_log (actor_kind, actor, action) "
            "VALUES ('admin_key', 'admin:1', 'agent_key.replace')"
        )


async def _check_0019(conn: asyncpg.Connection) -> None:
    assert [r["action"] for r in await conn.fetch("SELECT action FROM audit_log")] == [
        "fleet.merge",
        "fleet.create",
    ]
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute(
            "INSERT INTO audit_log (actor_kind, actor, action) "
            "VALUES ('admin_key', 'admin:1', 'fleet.rename')"
        )


async def _check_0017(conn: asyncpg.Connection) -> None:
    has_column = "SELECT count(*) FROM information_schema.columns WHERE column_name = $1"
    assert await conn.fetchval(has_column, "merged_into") == 0
    assert await conn.fetchval(has_column, "merged_at") == 0
    for table in ("fleet_merges", "fleet_merge_entries"):
        assert await conn.fetchval("SELECT to_regclass($1)", table) is None
    assert [r["action"] for r in await conn.fetch("SELECT action FROM audit_log")] == [
        "fleet.create"
    ]
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute(
            "INSERT INTO audit_log (actor_kind, actor, action) "
            "VALUES ('admin_key', 'admin:1', 'fleet.merge')"
        )
    await conn.execute("DELETE FROM audit_log")


async def _check_0016(conn: asyncpg.Connection) -> None:
    has_column = "SELECT count(*) FROM information_schema.columns WHERE column_name = $1"
    assert await conn.fetchval(has_column, "withdrawn_at") == 0
    assert await conn.fetchval(has_column, "withdrawn_reason") == 1  # only the time goes


async def _seed_0015(conn: asyncpg.Connection) -> None:
    await conn.execute(
        "INSERT INTO search_counts (fleet_id, searches, empty, explore) VALUES ('', 2, 1, 1)"
    )
    with pytest.raises(asyncpg.CheckViolationError):  # explore never exceeds searches
        await conn.execute("UPDATE search_counts SET explore = 3")


async def _check_0015(conn: asyncpg.Connection) -> None:
    # Only the explore column goes; the other counters stay.
    row = await conn.fetchrow("SELECT * FROM search_counts")
    assert row is not None and dict(row) == {"fleet_id": "", "searches": 2, "empty": 1}
    await conn.execute("DELETE FROM search_counts")


async def _seed_0014(conn: asyncpg.Connection) -> None:
    await conn.execute(
        "INSERT INTO audit_log (actor_kind, actor, action, target) VALUES "
        "('agent_key', 'lead', 'entry.pin', 'e1'), "
        "('agent_key', 'lead', 'entry.unpin', 'e1'), "
        "('org_key', 'org:abc', 'agent.register', 'alice')"
    )


async def _check_0014(conn: asyncpg.Connection) -> None:
    rows = await conn.fetch("SELECT action FROM audit_log")
    assert [r["action"] for r in rows] == ["agent.register"]  # only 0014's rows go
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute(
            "INSERT INTO audit_log (actor_kind, actor, action) "
            "VALUES ('agent_key', 'lead', 'entry.pin')"
        )
    await conn.execute("DELETE FROM audit_log")


async def _check_0013(conn: asyncpg.Connection) -> None:
    assert await conn.fetchval("SELECT to_regclass('entry_links_to_idx')") is not None
    for index in ("entry_links_to_created_idx", "entries_agent_created_idx"):
        assert await conn.fetchval("SELECT to_regclass($1)", index) is None


async def _check_0012(conn: asyncpg.Connection) -> None:
    assert await conn.fetchval("SELECT to_regclass('pins')") is None


async def _seed_0011(conn: asyncpg.Connection) -> None:
    with pytest.raises(asyncpg.CheckViolationError):  # no entry links to itself
        await conn.execute(
            "INSERT INTO entry_links (from_id, to_id) VALUES "
            "('00000000-0000-0000-0000-000000000001', '00000000-0000-0000-0000-000000000001')"
        )


async def _check_0011(conn: asyncpg.Connection) -> None:
    assert await conn.fetchval("SELECT to_regclass('entry_links')") is None


async def _seed_0010(conn: asyncpg.Connection) -> None:
    await conn.execute("INSERT INTO search_counts (fleet_id, searches, empty) VALUES ('', 2, 1)")
    with pytest.raises(asyncpg.CheckViolationError):  # empty never exceeds searches
        await conn.execute("UPDATE search_counts SET empty = 3")


async def _check_0010(conn: asyncpg.Connection) -> None:
    assert await conn.fetchval("SELECT to_regclass('search_counts')") is None


async def _seed_0009(conn: asyncpg.Connection) -> None:
    await conn.execute(
        "INSERT INTO audit_log (actor_kind, actor, action, target) VALUES "
        "('org_key', 'org:abc', 'agent.register', 'alice'), "
        "('admin_key', 'admin:abc', 'agent.activate', 'alice')"
    )


async def _check_0009(conn: asyncpg.Connection) -> None:
    rows = await conn.fetch("SELECT action FROM audit_log")
    assert [r["action"] for r in rows] == ["agent.activate"]  # only 0009's rows go
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute(
            "INSERT INTO audit_log (actor_kind, actor, action) "
            "VALUES ('org_key', 'org:abc', 'agent.register')"
        )
    await conn.execute("DELETE FROM audit_log")


async def _check_0008(conn: asyncpg.Connection) -> None:
    for index in (
        "entries_superseded_by_idx",
        "entries_created_at_id_idx",
        "entries_author_created_idx",
    ):
        assert await conn.fetchval("SELECT to_regclass($1)", index) is None


async def _check_0007(conn: asyncpg.Connection) -> None:
    for index in ("credentials_one_agent_key", "credentials_one_org_key"):
        assert await conn.fetchval("SELECT to_regclass($1)", index) is None


async def _check_0005(conn: asyncpg.Connection) -> None:
    assert await conn.fetchval("SELECT to_regclass('audit_log')") is None
    # The rest of the schema is untouched.
    assert await conn.fetchval("SELECT to_regclass('entries_embedding_hnsw_idx')") is not None


async def _check_0004(conn: asyncpg.Connection) -> None:
    index = await conn.fetchval("SELECT to_regclass('entries_embedding_hnsw_idx')")
    assert index is None
    # The indexed column is untouched — an index holds nothing the
    # table does not, which is what makes this rollback legal.
    column = await conn.fetchval(
        "SELECT 1 FROM information_schema.columns "
        "WHERE table_name = 'entries' AND column_name = 'embedding'"
    )
    assert column is not None


async def _check_0003(conn: asyncpg.Connection) -> None:
    constraint = await conn.fetchval(
        "SELECT 1 FROM pg_constraint WHERE conname = 'entries_importance_source_check'"
    )
    assert constraint is None
    # The column itself is untouched — only 0002's rollback drops it.
    column = await conn.fetchval(
        "SELECT 1 FROM information_schema.columns "
        "WHERE table_name = 'entries' AND column_name = 'importance_source'"
    )
    assert column is not None


_DISCARD_AUDIT_ROWS = {"discard_audit_rows": True}


# Newest first, so each step starts from the schema the one before it left.
ROLLBACK_STEPS = (
    RollbackStep(
        ID[26],
        ID[25],
        "drops the self-service mark of the cleanup record (ADR 0118)",
        seed=_seed_0026,
        check=_check_0026,
    ),
    RollbackStep(
        ID[25],
        ID[24],
        "drops the credential lock time and the key lock audit rows, narrows the audit CHECK "
        "back to 0024's list, keeps every key (ADR 0117)",
        confirm={"discard_audit_rows": True, "unlock_locked_keys": True},
        seed=_seed_0025,
        check=_check_0025,
    ),
    RollbackStep(
        ID[24],
        "0023.fleet-move",
        "drops the successions and the retirement audit rows, narrows the audit CHECK back "
        "to 0023's list (ADR 0113)",
        confirm=_DISCARD_AUDIT_ROWS,
        seed=_seed_0024,
        check=_check_0024,
    ),
    RollbackStep(
        "0023.fleet-move",
        "0022.agent-cleanup",
        "drops the move record kind and the move audit rows, narrows the audit CHECK back "
        "to 0022's list (ADR 0112)",
        confirm=_DISCARD_AUDIT_ROWS,
        seed=_seed_0023,
        check=_check_0023,
    ),
    RollbackStep(
        "0022.agent-cleanup",
        "0021.credential-last-used",
        "drops the agent cleanup record, the set_aside_by mark (the ratings stay) and the "
        "cleanup audit rows (ADR 0111)",
        confirm=_DISCARD_AUDIT_ROWS,
        check=_check_0022,
    ),
    RollbackStep(
        "0021.credential-last-used",
        "0020.agent-key-replace",
        "drops the credential last-use time (ADR 0110) and touches no key",
    ),
    RollbackStep(
        "0020.agent-key-replace",
        "0019.fleet-rename",
        "deletes the key replacement audit rows and narrows the audit CHECK back (ADR 0108)",
        confirm=_DISCARD_AUDIT_ROWS,
        check=_check_0020,
    ),
    RollbackStep(
        "0019.fleet-rename",
        "0017.fleet-merge",
        "deletes the rename audit rows and narrows the audit CHECK back (ADR 0109)",
        confirm=_DISCARD_AUDIT_ROWS,
        check=_check_0019,
    ),
    RollbackStep(
        "0017.fleet-merge",
        "0016.entry-withdrawn-at",
        "drops the fleet merge record and its two tables, the merged_into marker and the "
        "merge audit rows (ADR 0107)",
        confirm=_DISCARD_AUDIT_ROWS,
        check=_check_0017,
    ),
    RollbackStep(
        "0016.entry-withdrawn-at",
        "0015.search-counts-explore",
        "drops the withdrawal time (ADR 0098) and keeps the state and reason",
        check=_check_0016,
    ),
    RollbackStep(
        "0015.search-counts-explore",
        "0014.pin-audit",
        "drops the explore search counter (ADR 0078)",
        seed=_seed_0015,
        check=_check_0015,
    ),
    RollbackStep(
        "0014.pin-audit",
        "0013.see-also-and-agent-indexes",
        "deletes the pin audit rows and narrows the audit CHECKs back (ADR 0076)",
        confirm=_DISCARD_AUDIT_ROWS,
        seed=_seed_0014,
        check=_check_0014,
    ),
    RollbackStep(
        "0013.see-also-and-agent-indexes",
        "0012.pins",
        "swaps the see-also index back and drops the agent list index",
        check=_check_0013,
    ),
    RollbackStep(
        "0012.pins",
        "0011.entry-links",
        "drops the pins (ADR 0058)",
        check=_check_0012,
    ),
    RollbackStep(
        "0011.entry-links",
        "0010.search-counts",
        "drops the see-also links (ADR 0057)",
        seed=_seed_0011,
        check=_check_0011,
    ),
    RollbackStep(
        "0010.search-counts",
        "0009.audit-register",
        "drops the search counters (ADR 0056)",
        seed=_seed_0010,
        check=_check_0010,
    ),
    RollbackStep(
        "0009.audit-register",
        "0008.history-and-list-indexes",
        "deletes the registration rows and narrows the audit CHECKs back (ADR 0046)",
        confirm=_DISCARD_AUDIT_ROWS,
        seed=_seed_0009,
        check=_check_0009,
    ),
    RollbackStep(
        "0008.history-and-list-indexes",
        "0007.credential-uniqueness",
        "drops its three indexes (PERF-1 / STORE-3) and nothing else",
        check=_check_0008,
    ),
    RollbackStep(
        "0007.credential-uniqueness",
        "0006.agent-revoked-status",
        "drops only its two unique credential indexes (ADR 0039)",
        check=_check_0007,
    ),
    RollbackStep(
        "0006.agent-revoked-status",
        "0005.audit-log",
        "narrows the agent status CHECK back (ADR 0028)",
    ),
    RollbackStep(
        "0005.audit-log",
        "0004.hnsw-vector-index",
        "drops the (empty) audit log (ADR 0027) and nothing else",
        check=_check_0005,
    ),
    RollbackStep(
        "0004.hnsw-vector-index",
        "0003.importance-source-check",
        "drops the HNSW vector index (ADR 0025) and leaves the embedding column alone",
        check=_check_0004,
    ),
    RollbackStep(
        "0003.importance-source-check",
        "0002.importance-source",
        "drops the named CHECK constraint it added and leaves 0001 + 0002 (and the "
        "importance_source column itself) in place",
        check=_check_0003,
    ),
)


async def test_rollback_removes_the_latest_migration() -> None:
    """ADR 0020: a structural migration (not `0001`) ships a real rollback, and
    rolling one back undoes exactly what it did.

    Peeled one at a time from `0026` down (the ones above it have their own
    tests in `test_each_migration.py` and `test_runner.py`); each step of
    `ROLLBACK_STEPS` says what its rollback undoes.
    """
    dsn, dim = database_url(), Settings().embedding_dim
    await start_at_head(dsn, dim)

    for step in ROLLBACK_STEPS:
        if step.seed:
            async with connected(dsn) as conn:
                await step.seed(conn)
        rolled = await rollback(dsn, dim, count=1, **step.confirm)
        assert rolled == [step.rolls_back]
        assert await current_schema_version(dsn) == step.head_after
        if step.check:
            async with connected(dsn) as conn:
                await step.check(conn)
