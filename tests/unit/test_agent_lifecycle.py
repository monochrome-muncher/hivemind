"""The agent lifecycle and its guards (ADR 0028, SPEC §12.3).

pending → active (activate), pending → deleted (reject, ADR 0188), active → revoked
(revoke), revoked → active (re-activate, fresh key). Every other
transition is refused, so an agent never holds two keys at once.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from hivemind.domain.access import (
    AgentStatus,
    FleetBusy,
    InvalidAgentStatus,
    RequestReplaced,
    TrustLevel,
)
from hivemind.domain.audit import ActorKind, AuditAction, AuditEvent, AuditFilters
from hivemind.domain.validation import InvalidInput
from hivemind.memstore import MemoryStore
from hivemind.ports import Credential
from hivemind.services.access import AccessService, RejectSkip, SkippedRejection
from hivemind.services.errors import PermissionDenied
from tests.fakes import (
    FakeAuthenticator,
    make_client,
    make_rest_app,
    make_store,
    make_store_client,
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


# -- bulk rejection (ADR 0195) ------------------------------------------------


async def _flood(service: AccessService, count: int) -> list[str]:
    names = [f"junk-{n}" for n in range(count)]
    for name in names:
        await service.register(name, ORG, owner_alias="spammer")
    return names


async def test_reject_many_rejects_every_name_and_audits_each() -> None:
    service, _, _ = await _service()
    names = ["alice", *await _flood(service, 3)]
    result = await service.reject_many(names, ADMIN)
    assert (result.rejected, result.skipped) == (names, [])
    assert await service.list_agents(ADMIN) == []
    rows = await service.list_audit(ADMIN, AuditFilters(action=AuditAction.AGENT_REJECT), 10)
    assert sorted(r.target or "" for r in rows) == sorted(names)


async def test_reject_many_reports_what_it_skipped_and_goes_on() -> None:
    service, _, fleet = await _service()
    await service.register("bob", ORG, owner_alias="john")
    await service.activate("bob", TrustLevel.LURKER, fleet, ADMIN)
    result = await service.reject_many(["nobody", "bob", "alice"], ADMIN)
    assert result.rejected == ["alice"]
    assert result.skipped == [
        SkippedRejection("nobody", RejectSkip.NOT_FOUND),
        SkippedRejection("bob", RejectSkip.INVALID_STATUS),
    ]
    assert [a.name for a in await service.list_agents(ADMIN)] == ["bob"]


async def test_reject_many_reports_a_busy_name_as_retryable_and_goes_on() -> None:
    store = make_store()
    service = AccessService(store, FakeAuthenticator(store=store))
    await _flood(service, 3)
    reject = store.reject_agent

    async def busy_for_the_second(name: str, **kwargs):  # type: ignore[no-untyped-def]
        if name == "junk-1":
            raise FleetBusy("")
        return await reject(name, **kwargs)

    store.reject_agent = busy_for_the_second  # type: ignore[method-assign]
    result = await service.reject_many(["junk-0", "junk-1", "junk-2"], ADMIN)
    assert result.rejected == ["junk-0", "junk-2"]
    assert result.skipped == [SkippedRejection("junk-1", RejectSkip.FLEET_BUSY)]


@pytest.mark.parametrize(
    "names",
    [[], [f"junk-{n}" for n in range(101)], ["junk-0", "junk-1", "junk-0"]],
    ids=["none", "over the limit", "a repeat"],
)
async def test_reject_many_refuses_a_bad_list_before_rejecting_anything(names: list[str]) -> None:
    service, _, _ = await _service()
    with pytest.raises(InvalidInput):
        await service.reject_many(names, ADMIN)
    assert [a.name for a in await service.list_agents(ADMIN)] == ["alice"]


async def test_reject_many_accepts_the_most_it_allows_and_needs_the_admin_key() -> None:
    service, _, _ = await _service()
    names = await _flood(service, 100)
    with pytest.raises(PermissionDenied):
        await service.reject_many(names, ORG)
    assert len((await service.reject_many(names, ADMIN)).rejected) == 100


async def test_http_bulk_reject_answers_rejected_and_skipped_and_audits_each() -> None:
    app = make_rest_app()
    headers = {"X-API-Key": "hm_admin"}
    for name in ("alice", "bob", "carol"):
        await app.store.register_agent(name)
    fleet = await app.store.create_fleet("data-eng")
    body = {"trust_level": 1, "home_fleet_id": fleet.id}
    async with make_client(app) as client:
        await client.post("/v1/admin/agents/carol/activate", json=body, headers=headers)
        done = await client.post(
            "/v1/admin/agents/reject",
            json={"names": ["alice", "carol", "nobody", "bob"]},
            headers=headers,
        )
        audit = await client.get(
            "/v1/admin/audit-log", params={"action": "agent.reject"}, headers=headers
        )
        listing = await client.get("/v1/admin/agents", headers=headers)
    assert done.status_code == 200
    assert done.json() == {
        "rejected": ["alice", "bob"],
        "skipped": [
            {"name": "carol", "code": "invalid_status"},
            {"name": "nobody", "code": "not_found"},
        ],
    }
    assert sorted(row["target"] for row in audit.json()) == ["alice", "bob"]
    assert [a["name"] for a in listing.json()] == ["carol"]


async def test_http_bulk_reject_refuses_a_bad_body_and_a_key_that_is_not_the_admin_key() -> None:
    store = make_store()
    await store.register_agent("alice")
    admin = {"X-API-Key": "hm_admin"}
    async with make_store_client(store, {"hm_agent": Credential(user_id="bob")}) as client:

        async def post(names: object, headers: dict[str, str] = admin) -> int:
            reply = await client.post(
                "/v1/admin/agents/reject", json={"names": names}, headers=headers
            )
            return reply.status_code

        statuses = {
            "empty": await post([]),
            "101 names": await post([f"junk-{n}" for n in range(101)]),
            "a repeat": await post(["alice", "alice"]),
            "a blank name": await post([""]),
            "a NUL": await post(["al\x00ice"]),
            "not a list": await post("alice"),
            "the org key": await post(["alice"], {"X-API-Key": "hm_org"}),
            "no key": await post(["alice"], {}),
            "an agent key": await post(["alice"], {"X-API-Key": "hm_agent"}),
        }
        listing = await client.get("/v1/admin/agents", headers=admin)
    assert statuses == {
        "empty": 422,
        "101 names": 422,
        "a repeat": 422,
        "a blank name": 422,
        "a NUL": 422,
        "not a list": 422,
        "the org key": 403,
        "no key": 401,
        "an agent key": 403,
    }
    assert [a["name"] for a in listing.json()] == ["alice"]


async def test_an_agent_named_reject_keeps_its_own_routes() -> None:
    app = make_rest_app()
    headers = {"X-API-Key": "hm_admin"}
    await app.store.register_agent("reject")
    await app.store.register_agent("other")
    async with make_client(app) as client:
        single = await client.post("/v1/admin/agents/reject/reject", headers=headers)
        bulk = await client.post(
            "/v1/admin/agents/reject", json={"names": ["reject", "other"]}, headers=headers
        )
    assert single.status_code == 200
    assert bulk.json() == {
        "rejected": ["other"],
        "skipped": [{"name": "reject", "code": "not_found"}],
    }


# -- one request, not one name (ADR 0202) -----------------------------------


def _tick_every_call(store: MemoryStore) -> None:
    """Every registration gets its own time, as on Postgres."""
    now = datetime(2026, 1, 1, tzinfo=UTC)

    def tick() -> datetime:
        nonlocal now
        now += timedelta(seconds=1)
        return now

    store._clock = tick


async def _replaced_request(service: AccessService, name: str = "bob") -> datetime:
    """Register ``name``, reject it, register it again; the first registration's time."""
    stale = (await service.register(name, ORG, owner_alias="john")).agent.created_at
    await service.reject(name, ADMIN)
    await service.register(name, ORG, owner_alias="mallory")
    return stale


async def test_reject_and_activate_refuse_a_request_a_newer_one_replaced() -> None:
    store = make_store()
    _tick_every_call(store)
    service = AccessService(store, FakeAuthenticator(store=store))
    fleet = (await service.create_fleet("data-eng", ADMIN)).id
    stale = await _replaced_request(service)
    with pytest.raises(RequestReplaced, match="newer one"):
        await service.reject("bob", ADMIN, created_at=stale)
    with pytest.raises(RequestReplaced):
        await service.activate("bob", TrustLevel.LURKER, fleet, ADMIN, created_at=stale)
    [bob] = [a for a in await service.list_agents(ADMIN) if a.name == "bob"]
    assert (bob.status, bob.owner_alias) == (AgentStatus.PENDING, "mallory")


async def test_reject_many_skips_a_replaced_request_and_rejects_the_rest() -> None:
    store = make_store()
    _tick_every_call(store)
    service = AccessService(store, FakeAuthenticator(store=store))
    stale = await _replaced_request(service)
    carol = (await service.register("carol", ORG, owner_alias="john")).agent.created_at
    result = await service.reject_many(
        ["bob", "carol"], ADMIN, created_at={"bob": stale, "carol": carol}
    )
    assert result.rejected == ["carol"]
    assert result.skipped == [SkippedRejection("bob", RejectSkip.REPLACED)]


async def test_http_request_replaced_is_a_409_and_no_body_still_rejects() -> None:
    app = make_rest_app()
    _tick_every_call(app.store)  # type: ignore[arg-type]
    headers = {"X-API-Key": "hm_admin"}
    stale = (await app.store.register_agent("bob")).created_at
    await app.store.reject_agent("bob")
    await app.store.register_agent("bob")
    await app.store.register_agent("carol")
    fleet = await app.store.create_fleet("data-eng")
    async with make_client(app) as client:
        reject = await client.post(
            "/v1/admin/agents/bob/reject", json={"created_at": stale.isoformat()}, headers=headers
        )
        activate = await client.post(
            "/v1/admin/agents/bob/activate",
            json={"home_fleet_id": fleet.id, "created_at": stale.isoformat()},
            headers=headers,
        )
        plain = await client.post("/v1/admin/agents/carol/reject", headers=headers)
    for refused in (reject, activate):
        assert refused.status_code == 409
        assert refused.json()["error"]["code"] == "request_replaced"
    assert plain.status_code == 200
    assert (await app.store.get_agent("bob")) is not None


async def test_http_bulk_reject_takes_requests_and_reports_replaced() -> None:
    app = make_rest_app()
    _tick_every_call(app.store)  # type: ignore[arg-type]
    headers = {"X-API-Key": "hm_admin"}
    stale = (await app.store.register_agent("bob")).created_at
    await app.store.reject_agent("bob")
    await app.store.register_agent("bob")
    carol = (await app.store.register_agent("carol")).created_at
    requests = [
        {"name": "bob", "created_at": stale.isoformat()},
        {"name": "carol", "created_at": carol.isoformat()},
    ]
    async with make_client(app) as client:
        done = await client.post(
            "/v1/admin/agents/reject", json={"requests": requests}, headers=headers
        )
    assert done.status_code == 200
    assert done.json() == {
        "rejected": ["carol"],
        "skipped": [{"name": "bob", "code": "replaced"}],
    }


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"names": ["bob"], "requests": [{"name": "bob", "created_at": "2026-01-01T00:00:00Z"}]},
        {"requests": []},
        {"requests": [{"name": "bob"}]},
        {"requests": [{"name": "bob", "created_at": "2026-01-01T00:00:00"}]},
    ],
    ids=["neither", "both", "no requests", "no created_at", "no time zone"],
)
async def test_http_bulk_reject_needs_exactly_one_well_formed_list(body: dict) -> None:
    app = make_rest_app()
    async with make_client(app) as client:
        resp = await client.post(
            "/v1/admin/agents/reject", json=body, headers={"X-API-Key": "hm_admin"}
        )
    assert resp.status_code == 422


async def test_reject_many_refuses_a_repeated_name_with_its_registration_times() -> None:
    service, _, _ = await _service()
    seen = (await service.register("bob", ORG, owner_alias="john")).agent.created_at
    with pytest.raises(InvalidInput):
        await service.reject_many(["bob", "bob"], ADMIN, created_at={"bob": seen})
