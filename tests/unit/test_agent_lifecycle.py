"""The agent lifecycle and its guards (ADR 0028, SPEC §12.3).

pending → active (activate), pending → deleted (reject, ADR 0188), active → revoked
(revoke), revoked → active (re-activate, fresh key). Every other
transition is refused, so an agent never holds two keys at once.
"""

from __future__ import annotations

import pytest

from hivemind.domain.access import AgentStatus, InvalidAgentStatus, TrustLevel
from hivemind.domain.audit import ActorKind, AuditAction, AuditEvent, AuditFilters
from hivemind.ports import Credential
from hivemind.services.access import AccessService
from hivemind.services.errors import PermissionDenied
from tests.fakes import (
    FakeAuthenticator,
    make_client,
    make_rest_app,
    make_store,
)

ADMIN = Credential(user_id="admin", is_admin=True)
ORG = Credential(user_id="org", is_org=True, access_controlled=True)


async def _service() -> tuple[AccessService, FakeAuthenticator, str]:
    store = make_store()
    auth = FakeAuthenticator(store=store)
    service = AccessService(store, auth)
    fleet = await service.create_fleet("data-eng", ADMIN)
    await service.register("alice", ORG, owner_alias="john")
    return service, auth, fleet.id


async def test_activate_an_active_agent_is_refused_and_issues_no_second_key() -> None:
    service, auth, fleet = await _service()
    _, first = await service.activate("alice", TrustLevel.LURKER, fleet, ADMIN)
    with pytest.raises(InvalidAgentStatus):
        await service.activate("alice", TrustLevel.PRIVILEGED, fleet, ADMIN)
    # The refused call issued nothing: the one key is still the live one.
    credential = await auth.verify(first)
    assert credential is not None and credential.agent_name == "alice"


async def test_revoke_refuses_a_pending_agent_and_points_to_reject() -> None:
    service, _, _ = await _service()
    with pytest.raises(InvalidAgentStatus, match="reject it instead"):
        await service.revoke("alice", ADMIN)
    agents = {a.name: a for a in await service.list_agents(ADMIN)}
    assert agents["alice"].status is AgentStatus.PENDING


async def test_reject_deletes_the_pending_agent_and_frees_the_name() -> None:
    service, _, _ = await _service()
    await service.reject("alice", ADMIN)
    assert await service.list_agents(ADMIN) == []
    again = await service.register("alice", ORG, owner_alias="someone-else")
    assert again.already_registered is False
    assert again.agent.status is AgentStatus.PENDING


async def test_reject_audits_with_the_owner_alias_and_leaves_the_registration_row() -> None:
    service, _, _ = await _service()
    await service.reject("alice", ADMIN)
    rows = await service.list_audit(ADMIN, AuditFilters(subjects=("alice",)), 10)
    assert [(r.action, r.target, dict(r.detail)) for r in rows] == [
        (AuditAction.AGENT_REJECT, "alice", {"owner_alias": "john"}),
        (AuditAction.AGENT_REGISTER, "alice", {"owner_alias": "john"}),
    ]


async def test_reject_refuses_an_active_or_revoked_agent_and_an_unknown_name() -> None:
    service, _, fleet = await _service()
    await service.activate("alice", TrustLevel.LURKER, fleet, ADMIN)
    with pytest.raises(InvalidAgentStatus):
        await service.reject("alice", ADMIN)
    await service.revoke("alice", ADMIN)
    with pytest.raises(InvalidAgentStatus):
        await service.reject("alice", ADMIN)
    with pytest.raises(KeyError):
        await service.reject("nobody", ADMIN)
    assert [
        r.action
        for r in await service.list_audit(ADMIN, AuditFilters(action=AuditAction.AGENT_REJECT), 10)
    ] == []


async def test_reject_frees_the_names_the_agent_left_in_a_rename() -> None:
    service, _, _ = await _service()
    await service.rename_agent("alice", "alice-2", ADMIN)
    with pytest.raises(ValueError, match="taken"):
        await service.register("alice", ORG, owner_alias="mallory")
    await service.reject("alice-2", ADMIN)
    taken_again = await service.register("alice", ORG, owner_alias="mallory")
    assert taken_again.already_registered is False


async def test_reject_needs_the_admin_key() -> None:
    service, _, _ = await _service()
    with pytest.raises(PermissionDenied):
        await service.reject("alice", ORG)


async def test_revoke_kills_the_key_and_reactivation_issues_a_fresh_one() -> None:
    service, auth, fleet = await _service()
    _, old = await service.activate("alice", TrustLevel.CONTRIBUTOR, fleet, ADMIN)
    await service.revoke("alice", ADMIN)
    assert await auth.verify(old) is None
    agent, new = await service.activate("alice", TrustLevel.LURKER, fleet, ADMIN)
    assert agent.status is AgentStatus.ACTIVE
    # (The fake derives keys from the name; key freshness is pinned
    # against the real authenticator in tests/integration.)
    assert await auth.verify(new) is not None


async def test_revoke_twice_and_revoke_unknown_are_refused() -> None:
    service, _, fleet = await _service()
    await service.activate("alice", TrustLevel.LURKER, fleet, ADMIN)
    await service.revoke("alice", ADMIN)
    with pytest.raises(InvalidAgentStatus):
        await service.revoke("alice", ADMIN)
    with pytest.raises(KeyError):
        await service.revoke("nobody", ADMIN)


async def test_revoke_records_the_status_it_came_from() -> None:
    service, _, fleet = await _service()
    await service.activate("alice", TrustLevel.LURKER, fleet, ADMIN)
    await service.revoke("alice", ADMIN)
    rows = await service.list_audit(ADMIN, AuditFilters(action=AuditAction.AGENT_REVOKE), 10)
    assert [(r.target, dict(r.detail)) for r in rows] == [("alice", {"from": "active"})]


# -- over HTTP: status codes -------------------------------------------------


async def test_http_status_codes_for_refused_transitions() -> None:
    app = make_rest_app()
    headers = {"X-API-Key": "hm_admin"}
    await app.store.register_agent("alice")
    await app.store.register_agent("bob")
    fleet = await app.store.create_fleet("data-eng")
    body = {"trust_level": 1, "home_fleet_id": fleet.id}
    async with make_client(app) as client:
        ok = await client.post("/v1/admin/agents/alice/activate", json=body, headers=headers)
        again = await client.post("/v1/admin/agents/alice/activate", json=body, headers=headers)
        revoked = await client.post("/v1/admin/agents/alice/revoke", headers=headers)
        twice = await client.post("/v1/admin/agents/alice/revoke", headers=headers)
        unknown = await client.post("/v1/admin/agents/nobody/revoke", headers=headers)
        revoke_pending = await client.post("/v1/admin/agents/bob/revoke", headers=headers)
        rejected = await client.post("/v1/admin/agents/bob/reject", headers=headers)
        reject_active = await client.post("/v1/admin/agents/alice/reject", headers=headers)
        reject_unknown = await client.post("/v1/admin/agents/nobody/reject", headers=headers)
        listing = await client.get("/v1/admin/agents", headers=headers)
        metrics = await client.get("/v1/metrics", headers=headers)
    assert ok.status_code == 200
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "invalid_status"
    assert revoked.status_code == 200
    assert twice.status_code == 409
    assert unknown.status_code == 404
    assert revoke_pending.status_code == 409
    assert revoke_pending.json()["error"]["code"] == "invalid_status"
    assert rejected.status_code == 200
    assert reject_active.status_code == 409
    assert reject_active.json()["error"]["code"] == "invalid_status"
    assert reject_unknown.status_code == 404
    assert [a["status"] for a in listing.json()] == ["revoked"]
    assert metrics.json()["agents"]["revoked"] == 1


async def test_http_audit_log_pages_back_with_before() -> None:
    app = make_rest_app()
    headers = {"X-API-Key": "hm_admin"}
    for n in range(5):
        await app.store.record_audit(
            AuditEvent(ActorKind.CLI, "john", AuditAction.FLEET_CREATE, f"f{n}")
        )
    async with make_client(app) as client:
        first = (
            await client.get("/v1/admin/audit-log", params={"limit": 2}, headers=headers)
        ).json()
        second = (
            await client.get(
                "/v1/admin/audit-log",
                params={"limit": 2, "before": first[-1]["id"]},
                headers=headers,
            )
        ).json()
        rest = (
            await client.get(
                "/v1/admin/audit-log",
                params={"limit": 10, "before": second[-1]["id"]},
                headers=headers,
            )
        ).json()
        unknown = await client.get(
            "/v1/admin/audit-log",
            params={"before": "00000000-0000-0000-0000-000000000000"},
            headers=headers,
        )
        malformed = await client.get(
            "/v1/admin/audit-log", params={"before": "nope"}, headers=headers
        )
    assert [r["target"] for r in first + second + rest] == ["f4", "f3", "f2", "f1", "f0"]
    assert unknown.json() == []
    assert malformed.status_code == 422
