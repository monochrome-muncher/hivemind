"""The credential and audit-insert SQL shared by the authenticator (``auth.py``), the
``hivemind-keys`` CLI (``keys.py``) and the migration runner, with ``key_hash`` and the key steps the
authenticator and the CLI both run. A module of its own, importing nothing heavy, so ``migrate.py``
stays importable at container start."""

from __future__ import annotations

import getpass
import hashlib
import json
import os
import secrets
from collections.abc import Mapping

import asyncpg

from hivemind.domain.audit import ActorKind, AuditAction, key_fingerprint

# Rows ``verify`` can never resolve (ADR 0039): inert, but live again on a rollback to a release
# that does not join ``agents``.
DEAD_CREDENTIAL_PREDICATE = (
    "(c.kind = 'user' OR (c.kind = 'agent' AND (c.agent_name IS NULL OR NOT EXISTS "
    "(SELECT 1 FROM agents a WHERE a.name = c.agent_name AND a.status = 'active'))))"
)
COUNT_DEAD_CREDENTIALS = f"SELECT count(*) FROM credentials c WHERE {DEAD_CREDENTIAL_PREDICATE}"

# Serialises org-key rotation (API and CLI): the second waits, then deletes the first's row.
ORG_KEY_LOCK = "SELECT pg_advisory_xact_lock(hashtext('hivemind:org-key'))"
LOCK_AGENT_STATUS = "SELECT status FROM agents WHERE name = $1 FOR NO KEY UPDATE"

# Key management (ADR 0012).
ISSUE_ADMIN_KEY = "INSERT INTO credentials (key_hash, kind, user_id) VALUES ($1, 'admin', $2)"
ISSUE_ORG_KEY = "INSERT INTO credentials (key_hash, kind, user_id) VALUES ($1, 'org', $2)"
ISSUE_AGENT_KEY = (
    "INSERT INTO credentials (key_hash, kind, user_id, agent_id, agent_name) "
    "VALUES ($1, 'agent', $2, $2, $2)"
)
DELETE_ORG_KEYS = "DELETE FROM credentials WHERE kind = 'org'"
DELETE_AGENT_KEYS = "DELETE FROM credentials WHERE kind = 'agent' AND agent_name = $1"
DELETE_AGENT_KEYS_RETURNING = DELETE_AGENT_KEYS + " RETURNING key_hash"

INSERT_AUDIT = (
    "INSERT INTO audit_log (actor_kind, actor, action, target, detail) "
    "VALUES ($1, $2, $3, $4, $5::jsonb)"
)


def audit_params(
    actor_kind: ActorKind,
    actor: str,
    action: AuditAction,
    target: str | None,
    detail: Mapping[str, object] | None,
) -> tuple[str, str, str, str | None, str]:
    """The parameters of ``INSERT_AUDIT``."""
    return actor_kind.value, actor, action.value, target, json.dumps(detail or {})


async def insert_audit(
    conn: asyncpg.Connection,
    actor_kind: ActorKind,
    actor: str,
    action: AuditAction,
    target: str | None,
    detail: Mapping[str, object] | None = None,
) -> None:
    """Append an audit row on ``conn``, inside the caller's transaction (ADR 0027)."""
    await conn.execute(INSERT_AUDIT, *audit_params(actor_kind, actor, action, target, detail))


def default_actor() -> str:
    """The CLI actor of an audit row: the OS user, unverified; the numeric uid when there is no
    passwd entry, since the break-glass tools must still work in such containers."""
    try:
        return getpass.getuser()
    except OSError, KeyError:
        return f"uid:{os.getuid()}"


def new_raw_key() -> str:
    """A fresh API key of every kind, from the API and the CLI alike: ``hm_`` and 32 random bytes,
    URL-safe base64. Returned to the caller once; only its hash is persisted."""
    return "hm_" + secrets.token_urlsafe(32)


def key_hash(key: str) -> str:
    """The SHA-256 hex digest of a raw API key: the stored identifier."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


async def swap_agent_key(
    conn: asyncpg.Connection, agent_name: str, raw_key: str
) -> tuple[str, str | None]:
    """Replace the agent's key with ``raw_key`` on ``conn``'s open transaction, after the caller
    locked the agent row and checked it is active. Returns the new and the old key's fingerprint
    (``None`` if it had none), for the caller's audit row."""
    new_hash = key_hash(raw_key)
    old = await conn.fetch(DELETE_AGENT_KEYS_RETURNING, agent_name)
    await conn.execute(ISSUE_AGENT_KEY, new_hash, agent_name)
    return key_fingerprint(new_hash), key_fingerprint(old[0]["key_hash"]) if old else None


async def replace_org_key(conn: asyncpg.Connection, raw_key: str) -> None:
    """Make ``raw_key`` the only org key, on ``conn``'s open transaction."""
    await conn.execute(ORG_KEY_LOCK)
    await conn.execute(DELETE_ORG_KEYS)
    await conn.execute(ISSUE_ORG_KEY, key_hash(raw_key), "org")


async def insert_admin_key(conn: asyncpg.Connection, raw_key: str) -> str:
    """Store ``raw_key`` as an admin key; returns its fingerprint, for the caller's audit row."""
    stored_hash = key_hash(raw_key)
    await conn.execute(ISSUE_ADMIN_KEY, stored_hash, "admin")
    return key_fingerprint(stored_hash)
