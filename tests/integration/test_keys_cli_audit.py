"""Postgres-backed tests for the audit log's two write paths (ADR 0027).

Path 2 — the ``hivemind-keys`` CLI: each mutating command writes exactly
one ``cli`` row **in the same transaction** as its change; ``--actor``
defaults to the OS user; ``list`` writes nothing.

Both paths — the raw-key guarantee: every key-producing action on the
CLI *and* on the app admin surface (``AccessService`` over ``PgStore`` +
``PgAuthenticator``) is performed, and no raw key appears anywhere in
any audit row's serialized content (every column, ``detail`` included).

Skips cleanly when Postgres is unreachable; the access + audit tables
are truncated between tests.
"""

from __future__ import annotations

import asyncio
import getpass
import json
import sys

import asyncpg
import pytest
from tests.pg import database_dsn, ensure_migrated, exec_sql, fetch_rows, reset_tables
from tests.unit.test_key_format import KEY_FORMAT

from hivemind.config import Settings
from hivemind.domain import TrustLevel
from hivemind.services.access import AccessService
from hivemind.store import PgAuthenticator, PgStore, credential_sql
from hivemind.store import keys as keys_cli
from hivemind.store.credential_sql import key_hash
from hivemind.store.keys import (
    AgentAlreadyRevoked,
    AgentNotPending,
    AgentNotRegistered,
    _issue_admin,
    _issue_agent,
    _list,
    _reject,
    _revoke,
    _revoke_admin,
    _rotate_org,
)


async def _prepare(dsn: str) -> None:
    await ensure_migrated(dsn, Settings().embedding_dim)
    await reset_tables(dsn)


async def _register_agent(dsn: str, name: str) -> None:
    """Give a name an agent record: ``_issue_agent`` refuses unregistered
    names (ADR 0012 — keys are bound to registered names), so every test
    that issues an agent key registers the name first."""
    # ``name`` is a test-controlled literal, not user input.
    await exec_sql(
        dsn,
        f"INSERT INTO agents (name, status, trust_level) VALUES ('{name}', 'active', 2)",
    )


async def _audit_rows(dsn: str) -> list[asyncpg.Record]:
    return await fetch_rows(
        dsn,
        "SELECT actor_kind, actor, action, target, detail FROM audit_log ORDER BY occurred_at",
    )


@pytest.fixture
async def dsn():
    dsn = database_dsn()
    await _prepare(dsn)
    yield dsn


# -- one row per CLI command, in the mutation's transaction ------------------


async def test_issue_admin_records_the_fingerprint(dsn: str) -> None:
    raw = await _issue_admin(dsn, actor="john")
    [row] = await _audit_rows(dsn)
    assert (row["actor_kind"], row["actor"], row["action"]) == ("cli", "john", "admin_key.issue")
    assert row["target"] == key_hash(raw)[:12]


async def test_issue_agent_records_the_agent_name(dsn: str) -> None:
    await _register_agent(dsn, "alice")
    await _issue_agent(dsn, "alice", actor="john")
    [row] = await _audit_rows(dsn)
    assert (row["action"], row["target"]) == ("agent_key.issue", "alice")


async def test_rotate_org_records_no_target(dsn: str) -> None:
    await _rotate_org(dsn, actor="john")
    [row] = await _audit_rows(dsn)
    assert (row["action"], row["target"]) == ("org_key.rotate", None)


async def test_revoke_records_the_agent_name(dsn: str) -> None:
    await _register_agent(dsn, "alice")
    await _issue_agent(dsn, "alice", actor="john")
    await _revoke(dsn, "alice", actor="ops")
    rows = await _audit_rows(dsn)
    assert [(r["actor"], r["action"], r["target"]) for r in rows] == [
        ("john", "agent_key.issue", "alice"),
        ("ops", "agent.revoke", "alice"),
    ]


async def test_revoke_of_an_unknown_agent_is_refused_and_records_nothing(dsn: str) -> None:
    with pytest.raises(AgentNotRegistered):
        await _revoke(dsn, "alcie", actor="ops")  # a typo
    assert await _audit_rows(dsn) == []


async def test_revoke_of_an_already_revoked_agent_records_nothing_more(dsn: str) -> None:
    await _register_agent(dsn, "alice")
    await _revoke(dsn, "alice", actor="ops")
    with pytest.raises(AgentAlreadyRevoked):
        await _revoke(dsn, "alice", actor="ops")
    assert [r["action"] for r in await _audit_rows(dsn)] == ["agent.revoke"]


def test_revoke_cli_reports_unknown_and_already_revoked(
    monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    dsn = database_dsn()
    asyncio.run(_prepare(dsn))
    asyncio.run(_register_agent(dsn, "alice"))

    monkeypatch.setattr(sys, "argv", ["hivemind-keys", "revoke", "--name", "alcie"])
    with pytest.raises(SystemExit) as exit_info:
        keys_cli.main()
    assert exit_info.value.code == 1
    assert "no agent registered as 'alcie'" in capsys.readouterr().err

    monkeypatch.setattr(sys, "argv", ["hivemind-keys", "revoke", "--name", "alice"])
    keys_cli.main()
    assert "revoked the key for agent alice" in capsys.readouterr().out
    keys_cli.main()  # again: exit 0, said plainly, no second row
    assert "already revoked" in capsys.readouterr().out
    assert [r["action"] for r in asyncio.run(_audit_rows(dsn))] == ["agent.revoke"]


async def _register_pending(dsn: str, name: str) -> None:
    await exec_sql(
        dsn,
        f"INSERT INTO agents (name, owner_alias, status, trust_level) "
        f"VALUES ('{name}', 'dana', 'pending', 0)",
    )


def test_reject_cli_deletes_a_pending_agent_and_revoke_points_at_it(
    monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    dsn = database_dsn()
    asyncio.run(_prepare(dsn))
    asyncio.run(_register_pending(dsn, "bot"))

    monkeypatch.setattr(sys, "argv", ["hivemind-keys", "revoke", "--name", "bot"])
    with pytest.raises(SystemExit) as exit_info:
        keys_cli.main()
    assert exit_info.value.code == 1
    assert "hivemind-keys reject --name bot" in capsys.readouterr().err

    monkeypatch.setattr(sys, "argv", ["hivemind-keys", "--actor", "ops", "reject", "--name", "bot"])
    keys_cli.main()
    assert "rejected agent bot" in capsys.readouterr().out
    [row] = asyncio.run(_audit_rows(dsn))
    assert (row["actor_kind"], row["actor"], row["action"], row["target"]) == (
        "cli",
        "ops",
        "agent.reject",
        "bot",
    )
    assert json.loads(row["detail"]) == {"owner_alias": "dana"}

    with pytest.raises(SystemExit) as exit_info:
        keys_cli.main()
    assert exit_info.value.code == 1
    assert "no agent registered as 'bot'" in capsys.readouterr().err


async def test_reject_refuses_a_non_pending_agent_and_records_nothing(dsn: str) -> None:
    await _register_agent(dsn, "alice")
    with pytest.raises(AgentNotPending):
        await _reject(dsn, "alice", actor="ops")
    assert await _audit_rows(dsn) == []
    assert len(await fetch_rows(dsn, "SELECT 1 FROM agents")) == 1


def test_issue_agent_on_a_keyed_agent_points_at_rotate_agent(
    monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    dsn = database_dsn()
    asyncio.run(_prepare(dsn))
    asyncio.run(_register_agent(dsn, "alice"))
    asyncio.run(_issue_agent(dsn, "alice", actor="john"))
    monkeypatch.setattr(sys, "argv", ["hivemind-keys", "issue-agent", "--name", "alice"])
    with pytest.raises(SystemExit) as exit_info:
        keys_cli.main()
    assert exit_info.value.code == 1
    err = capsys.readouterr().err
    assert "rotate-agent --name" in err
    assert "revoke" not in err


@pytest.mark.parametrize("by", ["raw_key", "stored_hash"])
async def test_revoke_admin_normalises_to_the_fingerprint(dsn: str, by: str) -> None:
    raw = await _issue_admin(dsn, actor="john")
    ident = {"raw_key": raw} if by == "raw_key" else {"stored_hash": key_hash(raw)}
    assert await _revoke_admin(dsn, actor="ops", **ident) is True
    revoke = (await _audit_rows(dsn))[-1]
    assert revoke["action"] == "admin_key.revoke"
    assert revoke["target"] == key_hash(raw)[:12]


async def test_a_revoke_admin_miss_records_nothing(dsn: str) -> None:
    assert await _revoke_admin(dsn, raw_key="hm_never_issued", actor="ops") is False
    assert await _audit_rows(dsn) == []


async def test_list_records_nothing(dsn: str) -> None:
    await _list(dsn)
    assert await _audit_rows(dsn) == []


async def test_the_audit_row_shares_the_mutations_transaction(
    dsn: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If the audit insert fails, the key issuance rolls back with it."""
    # `$1 || 'x'` turns 'cli' into 'clix', which the named CHECK rejects.
    await _register_agent(dsn, "alice")
    monkeypatch.setattr(
        credential_sql,
        "INSERT_AUDIT",
        "INSERT INTO audit_log (actor_kind, actor, action, target, detail) "
        "VALUES ($1 || 'x', $2, $3, $4, $5::jsonb)",
    )
    for command in (
        lambda: _issue_admin(dsn, actor="john"),
        lambda: _issue_agent(dsn, "alice", actor="john"),
        lambda: _rotate_org(dsn, actor="john"),
    ):
        with pytest.raises(asyncpg.CheckViolationError):
            await command()
    assert await fetch_rows(dsn, "SELECT 1 FROM credentials") == []
    assert await _audit_rows(dsn) == []


def test_actor_defaults_to_the_os_user(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    """Through ``main()`` — the real argparse surface, no ``--actor``."""
    dsn = database_dsn()
    asyncio.run(_prepare(dsn))
    monkeypatch.setattr(sys, "argv", ["hivemind-keys", "rotate-org"])
    keys_cli.main()
    printed = capsys.readouterr()
    # stdout is the bare key (scriptable); the label is on stderr.
    assert printed.out.startswith("hm_") and len(printed.out.splitlines()) == 1
    assert "New org key" in printed.err and "shown once" in printed.err
    [row] = asyncio.run(_audit_rows(dsn))
    assert row["actor"] == getpass.getuser()
    assert row["actor_kind"] == "cli"

    monkeypatch.setattr(sys, "argv", ["hivemind-keys", "--actor", "break-glass", "rotate-org"])
    keys_cli.main()
    assert asyncio.run(_audit_rows(dsn))[-1]["actor"] == "break-glass"


# -- no raw key in any audit row, across BOTH paths ---------------------------


async def test_no_raw_key_appears_in_any_audit_row_on_either_path(dsn: str) -> None:
    raw_keys: list[str] = []

    # Path 2 — the CLI: every key-producing command, plus both revokes.
    admin_key = await _issue_admin(dsn, actor="john")
    spare_admin = await _issue_admin(dsn, actor="john")
    raw_keys += [admin_key, spare_admin]
    await _register_agent(dsn, "bob")
    raw_keys.append(await _issue_agent(dsn, "bob", actor="john"))
    org_key = await _rotate_org(dsn, actor="john")
    raw_keys.append(org_key)
    assert await _revoke_admin(dsn, raw_key=spare_admin, actor="john") is True
    await _revoke(dsn, "bob", actor="john")

    # Path 1 — the app admin surface over the real adapters, acting with
    # the CLI-issued admin key as verified by PgAuthenticator.
    store, auth = PgStore(dsn), PgAuthenticator(dsn)
    try:
        admin = await auth.verify(admin_key)
        assert admin is not None and admin.key_id == key_hash(admin_key)[:12]
        service = AccessService(store, auth)
        await store.register_agent("alice")
        org = await auth.verify(org_key)
        assert org is not None and org.is_org
        await service.register("carol", org, owner_alias="carol@example.com")  # ADR 0046
        fleet = await service.create_fleet("data-eng", admin)
        _agent, agent_key = await service.activate("alice", TrustLevel.CONTRIBUTOR, fleet.id, admin)
        raw_keys.append(agent_key)
        raw_keys.append(await service.rotate_org_key(admin))
        await service.set_trust_level("alice", TrustLevel.PRIVILEGED, admin)
        await service.revoke("alice", admin)
    finally:
        await store.close()
        await auth.close()

    rows = await fetch_rows(dsn, "SELECT row_to_json(a)::text AS doc FROM audit_log a")
    assert len(rows) == 12  # 6 CLI rows + 5 admin-key rows + 1 registration
    docs = [r["doc"] for r in rows]
    for raw in raw_keys:
        assert KEY_FORMAT.fullmatch(raw)  # one format on both paths
        for doc in docs:
            assert raw not in doc
            # Nor the secret part without its prefix.
            assert raw.removeprefix("hm_") not in doc
    kinds = await fetch_rows(dsn, "SELECT actor_kind, count(*) AS n FROM audit_log GROUP BY 1")
    assert {r["actor_kind"]: r["n"] for r in kinds} == {"cli": 6, "admin_key": 5, "org_key": 1}
    [register] = await fetch_rows(
        dsn, "SELECT actor, target, detail FROM audit_log WHERE action = 'agent.register'"
    )
    assert register["actor"] == f"org:{key_hash(org_key)[:12]}"
    assert register["target"] == "carol"
    assert json.loads(register["detail"]) == {"owner_alias": "carol@example.com"}


# -- ADR 0028: the CLI keeps status and key in step --------------------------


async def test_cli_revoke_sets_revoked_and_records_the_prior_status(dsn: str) -> None:
    await exec_sql(
        dsn, "INSERT INTO agents (name, status, trust_level) VALUES ('alice', 'active', 2)"
    )
    await _issue_agent(dsn, "alice", actor="john")
    await _revoke(dsn, "alice", actor="ops")
    [status] = await fetch_rows(dsn, "SELECT status FROM agents WHERE name = 'alice'")
    assert status["status"] == "revoked"
    assert await fetch_rows(dsn, "SELECT 1 FROM credentials WHERE agent_name = 'alice'") == []
    revoke_row = (await _audit_rows(dsn))[-1]
    assert revoke_row["action"] == "agent.revoke"
    assert json.loads(revoke_row["detail"]) == {"from": "active"}
