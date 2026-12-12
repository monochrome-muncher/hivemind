"""The portal's key request and the admin's rejection, on Postgres with real keys (ADR 0188).

A request needs no key and makes a ``pending`` agent with its note; a rejection deletes that
agent and frees its name, and an activation racing it either wins whole or loses whole.
"""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from tests.fakes import FakeEmbedder, make_search_config
from tests.pg import ensure_migrated, exec_sql, fetch_rows, reset_tables

from hivemind.api.deps import create_app
from hivemind.api.main import create_app_for_config
from hivemind.config import Settings
from hivemind.domain.access import InvalidAgentStatus, TrustLevel, UnknownAgent
from hivemind.store import PgAuthenticator, PgStore
from hivemind.store import keys as keys_cli
from hivemind.store.keys import AgentPending, _issue_admin

REQUEST = {"name": "billing-bot", "owner_alias": "Dana", "note": "payments team"}


class World:
    def __init__(self, client: httpx.AsyncClient, dsn: str, admin: dict[str, str]) -> None:
        self.client = client
        self.dsn = dsn
        self.admin = admin
        self.fleet = ""

    async def request(self, **overrides: str) -> httpx.Response:
        return await self.client.post("/v1/portal/register", json={**REQUEST, **overrides})

    async def reject(self, name: str, **body: str) -> httpx.Response:
        return await self.client.post(
            f"/v1/admin/agents/{name}/reject", json=body or None, headers=self.admin
        )

    async def registered_at(self, name: str) -> str:
        listed = await self.client.get("/v1/admin/agents", headers=self.admin)
        return next(a["created_at"] for a in listed.json() if a["name"] == name)

    async def audit(self, action: str) -> list[dict]:
        rows = await fetch_rows(
            self.dsn,
            "SELECT actor_kind, actor, target, detail FROM audit_log WHERE action = $1",
            action,
        )
        return [dict(r) for r in rows]


@pytest.fixture
async def world():
    settings = Settings()
    dsn = settings.database_url
    await ensure_migrated(dsn, settings.embedding_dim)
    await reset_tables(dsn)
    store, auth = PgStore(dsn), PgAuthenticator(dsn)
    app = create_app_for_config(
        settings,
        store=store,
        embedder=FakeEmbedder(dimension=settings.embedding_dim),
        authenticator=auth,
        search_config=make_search_config(),
    )
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app(app)), base_url="http://t"
    )
    admin_key = await _issue_admin(dsn, actor="test")
    w = World(client, dsn, {"X-API-Key": admin_key})
    admin = await auth.verify(admin_key)
    w.fleet = (await app.services.access_service.create_fleet("blue", admin)).id
    w.service = app.services.access_service  # type: ignore[attr-defined]
    try:
        yield w
    finally:
        await client.aclose()
        await store.close()
        await auth.close()


async def test_a_request_without_a_key_is_stored_with_its_note_and_audited(world: World) -> None:
    resp = await world.request()
    assert resp.status_code == 201, resp.text
    assert resp.json() == {"name": "billing-bot", "status": "pending", "already_registered": False}
    listed = await world.client.get("/v1/admin/agents", headers=world.admin)
    assert [(a["name"], a["status"], a["owner_alias"], a["note"]) for a in listed.json()] == [
        ("billing-bot", "pending", "Dana", "payments team")
    ]
    [row] = await world.audit("agent.register")
    assert (row["actor_kind"], row["actor"], row["target"]) == ("portal", "portal", "billing-bot")
    assert '"via": "portal"' in row["detail"] and '"owner_alias": "Dana"' in row["detail"]


async def test_asking_again_and_a_name_held_by_another_owner(world: World) -> None:
    await world.request()
    assert (await world.request()).status_code == 200
    conflict = await world.request(owner_alias="Mallory")
    assert conflict.status_code == 409 and conflict.json()["error"]["code"] == "name_conflict"
    assert (await world.request(name="Billing-Bot")).status_code == 409
    assert len(await world.audit("agent.register")) == 1


async def test_racing_requests_for_one_name_make_one_agent(world: World) -> None:
    answers = await asyncio.gather(*(world.request() for _ in range(8)))
    assert {a.status_code for a in answers} <= {200, 201} and 201 in {
        a.status_code for a in answers
    }
    listed = await world.client.get("/v1/admin/agents", headers=world.admin)
    assert [a["name"] for a in listed.json()] == ["billing-bot"]


async def test_reject_deletes_the_agent_frees_the_name_and_keeps_the_audit_trail(
    world: World,
) -> None:
    await world.request()
    rejected = await world.reject("billing-bot")
    assert rejected.status_code == 200, rejected.text
    assert (await world.client.get("/v1/admin/agents", headers=world.admin)).json() == []
    [row] = await world.audit("agent.reject")
    assert (row["actor_kind"], row["target"]) == ("admin_key", "billing-bot")
    assert len(await world.audit("agent.register")) == 1  # the earlier rows stay
    again = await world.request(owner_alias="Someone Else", note="")
    assert again.status_code == 201


async def test_reject_frees_the_names_left_in_a_rename(world: World) -> None:
    await world.request()
    renamed = await world.client.post(
        "/v1/admin/agents/billing-bot/rename", json={"name": "pay-bot"}, headers=world.admin
    )
    assert renamed.status_code == 200
    assert (
        await world.request(owner_alias="Mallory")
    ).status_code == 409  # reserved while it lives
    assert (await world.reject("pay-bot")).status_code == 200
    assert await fetch_rows(world.dsn, "SELECT * FROM agent_former_names") == []
    assert (await world.request(owner_alias="Mallory")).status_code == 201


async def test_reject_refuses_an_active_agent_and_an_unknown_one(world: World) -> None:
    await world.request()
    await world.service.activate("billing-bot", TrustLevel.LURKER, world.fleet, await _admin(world))
    active = await world.reject("billing-bot")
    assert active.status_code == 409 and active.json()["error"]["code"] == "invalid_status"
    assert (await world.reject("nobody")).status_code == 404
    assert (
        await world.client.post("/v1/admin/agents/billing-bot/revoke", headers=world.admin)
    ).status_code == 200
    assert (await world.reject("billing-bot")).status_code == 409


async def test_bulk_reject_deletes_each_pending_agent_and_reports_the_rest(world: World) -> None:
    flood = [f"junk-{n}" for n in range(100)]
    for name in flood:
        await world.request(name=name)
    await world.request(name="keeper")
    await world.service.activate("keeper", TrustLevel.LURKER, world.fleet, await _admin(world))
    resp = await world.client.post(
        "/v1/admin/agents/reject",
        json={"names": ["nobody", *flood[:98], "keeper"]},
        headers=world.admin,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {
        "rejected": flood[:98],
        "skipped": [
            {"name": "nobody", "code": "not_found"},
            {"name": "keeper", "code": "invalid_status"},
        ],
    }
    listed = await world.client.get("/v1/admin/agents", headers=world.admin)
    assert sorted(a["name"] for a in listed.json()) == ["junk-98", "junk-99", "keeper"]
    rows = await world.audit("agent.reject")
    assert sorted(r["target"] for r in rows) == sorted(flood[:98])
    assert all('"owner_alias": "Dana"' in r["detail"] for r in rows)
    assert (await world.request(name="junk-0", owner_alias="Mallory")).status_code == 201


async def test_revoke_refuses_a_pending_agent_and_points_to_reject(world: World) -> None:
    await world.request()
    resp = await world.client.post("/v1/admin/agents/billing-bot/revoke", headers=world.admin)
    assert resp.status_code == 409
    assert "reject it instead" in resp.json()["error"]["message"]
    assert (await world.client.get("/v1/admin/agents", headers=world.admin)).json()[0][
        "status"
    ] == "pending"


async def test_an_activation_racing_a_rejection_wins_whole_or_loses_whole(world: World) -> None:
    admin = await _admin(world)
    for n in range(10):
        name = f"racer-{n}"
        await world.request(name=name)
        activate = world.service.activate(name, TrustLevel.LURKER, world.fleet, admin)
        reject = world.service.reject(name, admin)
        results = await asyncio.gather(activate, reject, return_exceptions=True)
        agent = await PgStore(world.dsn).get_agent(name)
        activated, rejected = (not isinstance(r, Exception) for r in results)
        assert activated != rejected, results  # exactly one of the two went through
        if activated:
            assert agent is not None and agent.status.value == "active"
            assert isinstance(results[1], InvalidAgentStatus)
        else:
            assert agent is None
            assert isinstance(results[0], UnknownAgent)
    assert len(await world.audit("agent.reject")) + len(await world.audit("agent.activate")) == 10


@pytest.mark.parametrize("how", ["admin route", "keys cli"])
async def test_a_rejected_agent_is_not_moved_by_a_merge_undo_once_its_name_is_taken_again(
    world: World, how: str
) -> None:
    await world.request()
    second = await _post(world, "/v1/admin/fleets", {"name": "green"})
    patched = await world.client.patch(
        "/v1/admin/agents/billing-bot", json={"home_fleet_id": world.fleet}, headers=world.admin
    )
    assert patched.status_code == 200, patched.text
    merged = await _post(
        world,
        f"/v1/admin/fleets/{world.fleet}/merge",
        {"target_fleet_id": second["id"], "dry_run": False, "expected_pin_ids": []},
    )
    assert merged["agents_moved"] == ["billing-bot"]

    if how == "keys cli":
        await keys_cli._reject(world.dsn, "billing-bot", actor="ops")
    else:
        assert (await world.reject("billing-bot")).status_code == 200
    rows = await fetch_rows(world.dsn, "SELECT moved_agents FROM fleet_merges")
    assert [list(r["moved_agents"]) for r in rows] == [[]]

    assert (await world.request(owner_alias="Mallory")).status_code == 201
    activate = {"trust_level": 1, "home_fleet_id": second["id"]}
    await _post(world, "/v1/admin/agents/billing-bot/activate", activate)
    undone = await _post(world, f"/v1/admin/fleet-merges/{merged['merge_id']}/undo", {})
    assert undone["agents_restored"] == []
    [agent] = await fetch_rows(world.dsn, "SELECT home_fleet_id FROM agents")
    assert str(agent["home_fleet_id"]) == second["id"]


async def test_the_keys_cli_refuses_to_revoke_a_pending_agent(world: World) -> None:
    await world.request()
    with pytest.raises(AgentPending):
        await keys_cli._revoke(world.dsn, "billing-bot", actor="test")
    assert len(await fetch_rows(world.dsn, "SELECT 1 FROM agents WHERE status = 'pending'")) == 1
    assert (
        await fetch_rows(world.dsn, "SELECT 1 FROM audit_log WHERE action = 'agent.revoke'") == []
    )


async def _post(world: World, path: str, body: dict) -> dict:
    resp = await world.client.post(path, json=body, headers=world.admin)
    assert resp.status_code in (200, 201), resp.text
    return resp.json()


async def _admin(world: World):
    auth = PgAuthenticator(world.dsn)
    try:
        credential = await auth.verify(world.admin["X-API-Key"])
    finally:
        await auth.close()
    assert credential is not None
    return credential


async def test_a_pending_agent_has_no_rows_elsewhere_to_leave_behind(world: World) -> None:
    """The tables that carry an agent's name hold nothing for a pending agent, so a rejection leaves
    no orphan in any of them. Fleet merge records are the exception: they can list a pending agent
    that was given a home fleet, and the merge-undo test in this file covers them."""
    await world.request()
    await world.reject("billing-bot")
    for table, column in (
        ("credentials", "agent_name"),
        ("entries", "author"),
        ("pins", "pinned_by"),
        ("successions", "retired_agent"),
        ("agent_cleanups", "agent"),
        ("feedbacks", '"user"'),
    ):
        count = await fetch_rows(world.dsn, f"SELECT 1 FROM {table} WHERE {column} = 'billing-bot'")
        assert count == [], table
    await exec_sql(world.dsn, "SELECT 1")


async def _stale_key_row(world: World, name: str) -> None:
    await exec_sql(
        world.dsn,
        "INSERT INTO credentials (key_hash, kind, user_id, agent_name) "
        f"VALUES ('{'ab' * 32}', 'agent', '{name}', '{name}')",
    )


async def _key_rows(world: World) -> list:
    return await fetch_rows(world.dsn, "SELECT 1 FROM credentials WHERE kind = 'agent'")


async def test_reject_deletes_a_stale_key_row_so_a_freed_name_inherits_none(world: World) -> None:
    await world.request()
    await _stale_key_row(world, "billing-bot")
    assert (await world.reject("billing-bot")).status_code == 200
    assert await _key_rows(world) == []


async def test_offboarding_reject_deletes_the_names_and_key_rows_it_frees(world: World) -> None:
    await world.request()
    await world.client.post(
        "/v1/admin/agents/billing-bot/rename", json={"name": "pay-bot"}, headers=world.admin
    )
    await _stale_key_row(world, "pay-bot")
    body = {
        "mode": "revoke",
        "dry_run": False,
        "expected_agents": [{"name": "pay-bot", "action": "reject"}],
    }
    resp = await world.client.post("/v1/admin/owners/Dana/offboard", json=body, headers=world.admin)
    assert resp.status_code == 200, resp.text
    assert await fetch_rows(world.dsn, "SELECT * FROM agent_former_names") == []
    assert await _key_rows(world) == []
    assert (await world.request(owner_alias="Mallory")).status_code == 201
    [row] = await world.audit("agent.reject")
    assert json.loads(row["detail"]) == {"owner_alias": "Dana", "offboarded_owner": "Dana"}


async def test_the_keys_cli_rejects_a_pending_agent_and_audits_it_as_cli(world: World) -> None:
    await world.request()
    await world.client.post(
        "/v1/admin/agents/billing-bot/rename", json={"name": "pay-bot"}, headers=world.admin
    )
    await _stale_key_row(world, "pay-bot")
    await keys_cli._reject(world.dsn, "pay-bot", actor="ops")
    assert await fetch_rows(world.dsn, "SELECT 1 FROM agents") == []
    assert await fetch_rows(world.dsn, "SELECT * FROM agent_former_names") == []
    assert await _key_rows(world) == []
    [row] = await world.audit("agent.reject")
    assert (row["actor_kind"], row["actor"], row["target"]) == ("cli", "ops", "pay-bot")
    assert json.loads(row["detail"]) == {"owner_alias": "Dana"}
    assert (await world.request(owner_alias="Mallory")).status_code == 201


async def test_the_keys_cli_refuses_to_reject_an_active_agent_or_an_unknown_one(
    world: World,
) -> None:
    await world.request()
    await world.service.activate("billing-bot", TrustLevel.LURKER, world.fleet, await _admin(world))
    with pytest.raises(keys_cli.AgentNotPending):
        await keys_cli._reject(world.dsn, "billing-bot", actor="ops")
    with pytest.raises(keys_cli.AgentNotRegistered):
        await keys_cli._reject(world.dsn, "nobody", actor="ops")
    assert len(await fetch_rows(world.dsn, "SELECT 1 FROM agents")) == 1
    assert await world.audit("agent.reject") == []


async def test_an_admin_action_on_a_replaced_request_never_touches_the_new_one(
    world: World,
) -> None:
    """ADR 0202: a stale list names the old request; the same name asked again is a new one."""
    await world.request()
    seen = await world.registered_at("billing-bot")
    assert (await world.reject("billing-bot", created_at=seen)).status_code == 200
    await world.request(owner_alias="Mallory")
    assert await world.registered_at("billing-bot") != seen

    rejected = await world.reject("billing-bot", created_at=seen)
    activated = await world.client.post(
        "/v1/admin/agents/billing-bot/activate",
        json={"home_fleet_id": world.fleet, "created_at": seen},
        headers=world.admin,
    )
    bulk = await world.client.post(
        "/v1/admin/agents/reject",
        json={"requests": [{"name": "billing-bot", "created_at": seen}]},
        headers=world.admin,
    )

    for refused in (rejected, activated):
        assert refused.status_code == 409
        assert refused.json()["error"]["code"] == "request_replaced"
    assert bulk.json() == {
        "rejected": [],
        "skipped": [{"name": "billing-bot", "code": "replaced"}],
    }
    listed = await world.client.get("/v1/admin/agents", headers=world.admin)
    assert [(a["name"], a["status"], a["owner_alias"]) for a in listed.json()] == [
        ("billing-bot", "pending", "Mallory")
    ]
    assert len(await world.audit("agent.reject")) == 1


async def test_the_registration_time_seen_rejects_and_activates_that_request(
    world: World,
) -> None:
    await world.request()
    await world.request(name="pay-bot")
    pay_seen = await world.registered_at("pay-bot")
    activated = await world.client.post(
        "/v1/admin/agents/pay-bot/activate",
        json={"home_fleet_id": world.fleet, "created_at": pay_seen},
        headers=world.admin,
    )
    assert activated.status_code == 200, activated.text
    seen = await world.registered_at("billing-bot")
    bulk = await world.client.post(
        "/v1/admin/agents/reject",
        json={"requests": [{"name": "billing-bot", "created_at": seen}]},
        headers=world.admin,
    )
    assert bulk.json() == {"rejected": ["billing-bot"], "skipped": []}
