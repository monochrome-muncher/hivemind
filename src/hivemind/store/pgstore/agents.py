"""Agent registration, activation, revocation and settings."""

from __future__ import annotations

from contextlib import AbstractContextManager
from datetime import datetime
from functools import partial

import asyncpg

from hivemind.domain.access import (
    Agent,
    AgentStatus,
    FleetBusy,
    InvalidAgentStatus,
    RequestReplaced,
    TrustLevel,
    UnknownAgent,
)
from hivemind.domain.agent_role import AgentRole
from hivemind.domain.succession import AgentRetired
from hivemind.store.credential_sql import DELETE_AGENT_KEYS
from hivemind.store.pgstore.connection import PgConnections, refuse_on_contention
from hivemind.store.pgstore.fleet_guards import refuse_merged
from hivemind.store.pgstore.rows import row_to_agent
from hivemind.store.pgstore.successions import GET_SUCCESSION, LOCK_AGENT_ROWS

GET_AGENT = "SELECT * FROM agents WHERE name = $1"

# Never held across a change of name, so a write that key-share-locks the row (ADR 0159) does not
# wait for it; the rename itself takes FOR UPDATE.
GET_AGENT_FOR_UPDATE = "SELECT * FROM agents WHERE name = $1 FOR NO KEY UPDATE"

# Agent names are ASCII (ADR 0040), so lower() is their case fold. The oldest
# holder wins when legacy case variants already coexist (ADR 0045).
GET_AGENT_FOLDED = "SELECT * FROM agents WHERE lower(name) = lower($1) ORDER BY created_at LIMIT 1"

# Names an agent has left stay reserved (ADR 0159): the agent that holds the name now, whatever the
# case, read in one statement so a rename committing between two reads cannot free the name.
FORMER_NAME_HOLDER = (
    "SELECT a.* FROM agent_former_names f JOIN agents a ON a.name = f.agent "
    "WHERE lower(f.name) = lower($1)"
)

# Serialises registrations of one case-folded name (`Bob` and `bob` cannot both pass the check).
AGENT_NAME_LOCK = "SELECT pg_advisory_xact_lock(hashtext('hivemind:agent-name:' || lower($1)))"

# Never inserts a name an agent has left (ADR 0159), whatever the reads before it saw.
INSERT_AGENT = (
    "INSERT INTO agents (name, owner_alias, status, trust_level, note) "
    "SELECT $1::text, $2::text, 'pending', 0, $3::text WHERE NOT EXISTS "
    "(SELECT 1 FROM agent_former_names WHERE lower(name) = lower($1::text)) "
    "ON CONFLICT (name) DO NOTHING RETURNING *"
)

# Key use (ADR 0110) rides along; one key per agent (ADR 0039), so the join adds no rows.
LIST_AGENTS = (
    "SELECT a.*, c.last_used_at, c.created_at AS key_created_at, "
    "c.locked_at AS key_locked_at FROM agents a "
    "LEFT JOIN credentials c ON c.kind = 'agent' AND c.agent_name = a.name "
    'ORDER BY a.name COLLATE "C"'
)

AGENT_KEY_LAST_USED = (
    "SELECT last_used_at FROM credentials WHERE kind = 'agent' AND agent_name = $1"
)

# ADR 0028: the status guard is in the WHERE, so check-and-flip is one atomic statement. So is the
# registration time the admin saw ($4, ADR 0202): a newer request of the same name is not it.
ACTIVATE_AGENT = (
    "UPDATE agents SET status = 'active', trust_level = $2, home_fleet_id = $3, "
    "activated_at = now() WHERE name = $1 AND status IN ('pending', 'revoked') "
    "AND ($4::timestamptz IS NULL OR created_at = $4) RETURNING *"
)

REVOKE_AGENT = (
    "UPDATE agents SET status = 'revoked' WHERE name = $1 AND status = 'active' RETURNING *"
)

# ADR 0188: the status guard is in the WHERE, so a racing activation wins cleanly. A pending agent
# has no key, no memories and no succession; `reject_pending` clears what else names it.
# ADR 0202: ``$2`` is the registration time the admin saw, when it knows it.
REJECT_AGENT = (
    "DELETE FROM agents WHERE name = $1 AND status = 'pending' "
    "AND ($2::timestamptz IS NULL OR created_at = $2) RETURNING *"
)

FORGET_FORMER_NAMES_OF = "DELETE FROM agent_former_names WHERE agent = $1"

# A merge or move record names the agents it moved, and its undo moves them back by name.
FORGET_MOVED_AGENT = (
    "UPDATE fleet_merges SET moved_agents = array_remove(moved_agents, $1) "
    "WHERE $1 = ANY(moved_agents)"
)

SET_AGENT_LEVEL = "UPDATE agents SET trust_level = $2 WHERE name = $1 RETURNING *"

SET_AGENT_OWNER = "UPDATE agents SET owner_alias = $2 WHERE name = $1"

SET_AGENT_ROLE = "UPDATE agents SET role = $2 WHERE name = $1"

SET_AGENT_FLEET = "UPDATE agents SET home_fleet_id = $2 WHERE name = $1 RETURNING *"


def _reject_contention() -> AbstractContextManager[None]:
    """A lock timeout or a deadlock with a rename, another rejection or an offboarding (all update
    merge records) is the retryable ``FleetBusy`` (ADR 0189)."""
    return refuse_on_contention(
        partial(FleetBusy, ""),
        "the rejection waited too long for a lock; retry in a few seconds",
        "the rejection deadlocked with a concurrent change; retry in a few seconds",
    )


async def reject_pending(
    conn: asyncpg.Connection, name: str, created_at: datetime | None = None
) -> asyncpg.Record | None:
    """Delete a pending agent with any stale key row, the names it left and its place in fleet
    merge records (ADRs 0188, 0189), so a freed name never inherits a credential or a merge's undo.
    ``None`` when ``name`` is not pending, or not the registration made at ``created_at``;
    ``FleetBusy`` on lock contention. The caller holds the agent's row or its name lock."""
    with _reject_contention():
        row = await conn.fetchrow(REJECT_AGENT, name, created_at)
        if row is not None:
            await conn.execute(DELETE_AGENT_KEYS, name)
            await conn.execute(FORGET_FORMER_NAMES_OF, name)
            await conn.execute(FORGET_MOVED_AGENT, name)
    return row


class AgentStore(PgConnections):
    async def register_agent(
        self, name: str, owner_alias: str | None = None, note: str | None = None
    ) -> Agent:
        """Register an agent idempotently (SPEC §12.3): an existing record, a racing duplicate
        or a case-only variant comes back unchanged (ADRs 0039, 0045), as does the agent that
        left the name behind in a rename (ADR 0159); a new one is ``pending``."""
        async with self._connection() as conn:
            row = await conn.fetchrow(GET_AGENT, name)
            if row is None:
                async with conn.transaction():
                    await conn.execute(AGENT_NAME_LOCK, name)
                    row = await conn.fetchrow(GET_AGENT_FOLDED, name)
                    if row is None:
                        row = await conn.fetchrow(FORMER_NAME_HOLDER, name)
                    if row is None:
                        row = await conn.fetchrow(INSERT_AGENT, name, owner_alias, note)
                    if row is None:
                        # A concurrent registration won: return its record.
                        row = await conn.fetchrow(GET_AGENT, name)
        if row is None:
            raise RuntimeError(f"agent {name!r} vanished between insert and read")
        return row_to_agent(row)

    async def get_agent(self, name: str) -> Agent | None:
        async with self._connection() as conn:
            row = await conn.fetchrow(GET_AGENT, name)
        return row_to_agent(row) if row is not None else None

    async def list_agents(self) -> list[Agent]:
        async with self._connection() as conn:
            rows = await conn.fetch(LIST_AGENTS)
        return [row_to_agent(r) for r in rows]

    async def agent_key_last_used(self, name: str) -> datetime | None:
        async with self._connection() as conn:
            last_used: datetime | None = await conn.fetchval(AGENT_KEY_LAST_USED, name)
        return last_used

    async def activate_agent(
        self,
        name: str,
        *,
        trust_level: TrustLevel,
        home_fleet_id: str,
        created_at: datetime | None = None,
    ) -> Agent:
        """Activate a pending or revoked agent (ADRs 0012, 0028); ``InvalidAgentStatus`` if
        active. ``RequestReplaced`` when ``created_at`` is not the agent's (ADR 0202)."""
        async with self._write_transaction(home_fleet_id) as conn:
            await refuse_merged(conn, home_fleet_id)
            # Under the row lock a retirement holds, so a retired agent cannot reactivate (ADR
            # 0113).
            await conn.fetchrow(LOCK_AGENT_ROWS, [name])
            retired = await conn.fetchrow(GET_SUCCESSION, name)
            if retired is not None:
                raise AgentRetired(name, retired["successor"])
            row = await conn.fetchrow(
                ACTIVATE_AGENT, name, trust_level.value, home_fleet_id, created_at
            )
            if row is None:
                await self._raise_for_status(conn, name, "activate", created_at)
        if row is None:
            raise RuntimeError(f"agent {name!r} vanished between flip and read")
        return row_to_agent(row)

    async def revoke_agent(self, name: str) -> Agent:
        """Flip an active agent to ``revoked``; ``InvalidAgentStatus`` if it is pending (rejected
        instead, ADR 0188) or already revoked."""
        async with self._connection() as conn:
            row = await conn.fetchrow(REVOKE_AGENT, name)
            if row is None:
                await self._raise_for_status(conn, name, "revoke")
        if row is None:
            raise RuntimeError(f"agent {name!r} vanished between flip and read")
        return row_to_agent(row)

    async def reject_agent(self, name: str, *, created_at: datetime | None = None) -> Agent:
        """Delete a pending agent and the names it left, freeing them (ADR 0188);
        ``InvalidAgentStatus`` if it is not pending, ``RequestReplaced`` when ``created_at`` is
        not the agent's (ADR 0202)."""
        async with self._transaction() as conn:
            await conn.execute(AGENT_NAME_LOCK, name)
            row = await reject_pending(conn, name, created_at)
            if row is None:
                await self._raise_for_status(conn, name, "reject", created_at)
        if row is None:
            raise RuntimeError(f"agent {name!r} vanished between delete and read")
        return row_to_agent(row)

    @staticmethod
    async def _raise_for_status(
        conn: asyncpg.Connection, name: str, verb: str, created_at: datetime | None = None
    ) -> None:
        """A guarded lifecycle UPDATE matched nothing: say why (unknown, replaced, then status)."""
        existing = await conn.fetchrow(GET_AGENT, name)
        if existing is None:
            raise UnknownAgent(f"unknown agent: {name}")
        if created_at is not None and existing["created_at"] != created_at:
            raise RequestReplaced(name)
        raise InvalidAgentStatus(name, AgentStatus(existing["status"]), verb)

    async def set_agent_trust_level(self, name: str, level: TrustLevel) -> Agent:
        """Level 0 is *dormant* (active, no access), distinct from revocation (ADR 0012)."""
        async with self._connection() as conn:
            existing = await conn.fetchrow(GET_AGENT, name)
            if existing is None:
                raise UnknownAgent(f"unknown agent: {name}")
            row = await conn.fetchrow(SET_AGENT_LEVEL, name, level.value)
        if row is None:
            raise RuntimeError(f"agent {name!r} vanished between check and update")
        return row_to_agent(row)

    async def set_agent_home_fleet(self, name: str, fleet_id: str) -> Agent:
        """Re-parent an agent; its earlier ``fleet``-scoped entries stay where they were written."""
        async with self._write_transaction(fleet_id) as conn:
            await refuse_merged(conn, fleet_id)
            existing = await conn.fetchrow(GET_AGENT, name)
            if existing is None:
                raise UnknownAgent(f"unknown agent: {name}")
            row = await conn.fetchrow(SET_AGENT_FLEET, name, fleet_id)
        if row is None:
            raise RuntimeError(f"agent {name!r} vanished between check and update")
        return row_to_agent(row)

    async def set_agent_owner_alias(self, name: str, owner_alias: str) -> tuple[Agent, Agent]:
        """Set an agent's owner alias (ADR 0122); returns (before, after)."""
        async with self._transaction() as conn:
            existing = await conn.fetchrow(GET_AGENT_FOR_UPDATE, name)
            if existing is None:
                raise UnknownAgent(f"unknown agent: {name}")
            await conn.execute(SET_AGENT_OWNER, name, owner_alias)
            row = await conn.fetchrow(GET_AGENT, name)
        if row is None:
            raise RuntimeError(f"agent {name!r} vanished between check and update")
        return row_to_agent(existing), row_to_agent(row)

    async def set_agent_role(self, name: str, role: AgentRole | None) -> tuple[Agent, Agent]:
        """Set or clear an agent's role (ADR 0144); returns (before, after)."""
        async with self._transaction() as conn:
            existing = await conn.fetchrow(GET_AGENT_FOR_UPDATE, name)
            if existing is None:
                raise UnknownAgent(f"unknown agent: {name}")
            before = row_to_agent(existing)
            if role is not None and before.status is AgentStatus.REVOKED:
                raise InvalidAgentStatus(name, before.status, "set a role on")
            await conn.execute(SET_AGENT_ROLE, name, role.value if role is not None else None)
            row = await conn.fetchrow(GET_AGENT, name)
        if row is None:
            raise RuntimeError(f"agent {name!r} vanished between check and update")
        return before, row_to_agent(row)
