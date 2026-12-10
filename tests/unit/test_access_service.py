"""Unit tests for the AccessService + write-scope resolution (ADRs 0011-0012).

These pin the access-plane behavior at the service seam (TDD): the
permission gates (which key may do what, ADR 0012), agent
registration/activation (the key is issued **once**), and write-scope
resolution (which scope a trust level may write, ADR 0011).
"""

from __future__ import annotations

import pytest

from hivemind.domain.access import (
    AgentStatus,
    FleetExists,
    InvalidAgentStatus,
    TrustLevel,
    UnknownFleet,
    write_scopes_for,
)
from hivemind.domain.validation import InvalidInput
from hivemind.ports import Credential
from hivemind.services.access import AccessService, resolve_write_scope
from hivemind.services.errors import NameTaken, PermissionDenied
from tests.fakes import FakeAuthenticator, make_store


def org_credential() -> Credential:
    return Credential(user_id="org", is_org=True, access_controlled=True)


def admin_credential() -> Credential:
    return Credential(user_id="admin", is_admin=True)


def agent_credential(
    level: TrustLevel = TrustLevel.CONTRIBUTOR, home_fleet: str | None = "fleet-a"
) -> Credential:
    """An access-controlled agent credential at the given trust level."""
    return Credential(
        user_id="alice",
        agent_name="alice",
        access_controlled=True,
        trust_level=level,
        home_fleet_id=home_fleet,
    )


def legacy_credential() -> Credential:
    """A v1 credential (no access control: full read + any-scope write)."""
    return Credential(user_id="legacy", access_controlled=False)


def make_service() -> tuple[AccessService, FakeAuthenticator, object]:
    store = make_store()
    auth = FakeAuthenticator(store=store)
    return AccessService(store, auth), auth, store


# -- registration (gated: org or admin key, ADR 0012) ----------------------


async def test_register_with_org_key_creates_pending() -> None:
    service, _, store = make_service()
    registration = await service.register("alice", org_credential())
    agent = registration.agent
    assert registration.already_registered is False
    assert agent.status is AgentStatus.PENDING
    assert agent.trust_level is TrustLevel.UNTRUSTED
    # The agent is persisted (pending, level 0, no fleet).
    stored = await store.get_agent("alice")
    assert stored is not None and stored.status is AgentStatus.PENDING


async def test_register_idempotent_for_pending() -> None:
    service, _, _ = make_service()
    first = (await service.register("alice", org_credential())).agent
    registration = await service.register("alice", org_credential())
    again = registration.agent
    assert again.name == first.name
    assert again.status is AgentStatus.PENDING
    assert registration.already_registered is True


async def _activate_alice(service, store) -> None:
    await store.create_fleet("data-eng")
    await service.activate(
        "alice", TrustLevel.LURKER, (await store.list_fleets())[0].id, admin_credential()
    )


# ONB-1 / AUTH-6 / ONB-3 (ADR 0039): re-registering answers with the current
# status for the SAME alias, and never reveals or shares a name with another.


async def test_reregister_same_alias_says_it_is_still_pending() -> None:
    service, _, _ = make_service()
    await service.register("alice", org_credential(), owner_alias="john")
    again = await service.register("alice", org_credential(), owner_alias="John ")
    assert again.already_registered is True
    assert again.agent.status is AgentStatus.PENDING
    assert "pending" in again.message and "do not register again" in again.message.lower()


async def test_reregister_active_same_alias_points_at_the_admin_for_the_key() -> None:
    service, _, store = make_service()
    await service.register("alice", org_credential(), owner_alias="john")
    await _activate_alice(service, store)
    again = await service.register("alice", org_credential(), owner_alias="john")
    assert again.agent.status is AgentStatus.ACTIVE
    assert again.already_registered is True
    assert "ask your admin for the agent key" in again.message


async def test_reregister_revoked_says_to_ask_the_admin_or_rename() -> None:
    service, _, store = make_service()
    await service.register("alice", org_credential(), owner_alias="john")
    await _activate_alice(service, store)
    await service.revoke("alice", admin_credential())
    again = await service.register("alice", org_credential(), owner_alias="john")
    assert "revoked" in again.message and "different name" in again.message


@pytest.mark.parametrize("status", ["pending", "active", "revoked"])
@pytest.mark.parametrize("other_alias", ["mallory", None])
async def test_reregister_with_another_alias_is_a_bare_name_taken(status, other_alias) -> None:
    service, _, store = make_service()
    await service.register("alice", org_credential(), owner_alias="john")
    if status == "active":
        await _activate_alice(service, store)
    elif status == "revoked":
        await _activate_alice(service, store)
        await service.revoke("alice", admin_credential())
    with pytest.raises(NameTaken) as excinfo:
        await service.register("alice", org_credential(), owner_alias=other_alias)
    # Nothing about the other agent (its status, its alias) leaks.
    text = str(excinfo.value).lower()
    assert "pick another name" in text
    assert "john" not in text
    for word in ("pending", "active", "revoked"):
        assert word not in text
    stored = await store.get_agent("alice")
    assert stored is not None and stored.owner_alias == "john"


@pytest.mark.parametrize("alias", ["john", "mallory", None])
async def test_a_case_variant_of_a_registered_name_is_taken(alias) -> None:
    """ADR 0045: `Alice` / `alice` cannot both exist, whoever asks (even
    the owner: two agents must not differ only in case)."""
    service, _, store = make_service()
    await service.register("alice", org_credential(), owner_alias="john")
    for variant in ("Alice", "ALICE", "aLiCe"):
        with pytest.raises(NameTaken) as excinfo:
            await service.register(variant, org_credential(), owner_alias=alias)
        assert "john" not in str(excinfo.value).lower()
        assert await store.get_agent(variant) is None
    assert [a.name for a in await store.list_agents()] == ["alice"]


async def test_the_exact_name_still_reregisters_after_a_variant_was_refused() -> None:
    service, _, _ = make_service()
    await service.register("Alice", org_credential(), owner_alias="john")
    with pytest.raises(NameTaken):
        await service.register("alice", org_credential(), owner_alias="john")
    again = await service.register("Alice", org_credential(), owner_alias="john")
    assert again.already_registered and again.agent.name == "Alice"


async def test_issuing_a_key_for_a_non_active_agent_raises() -> None:
    service, auth, _ = make_service()
    await service.register("alice", org_credential())
    with pytest.raises(InvalidAgentStatus):
        await auth.issue_agent_key("alice")
    with pytest.raises(KeyError):
        await auth.issue_agent_key("nobody")


async def test_register_with_agent_key_denied() -> None:
    service, _, _ = make_service()
    with pytest.raises(PermissionDenied):
        await service.register("alice", agent_credential())


async def test_register_org_only_allows_org_key() -> None:
    # The MCP hive_register gate (SPEC §5.2): org key only.
    service, _, _ = make_service()
    agent = (await service.register("alice", org_credential(), org_only=True)).agent
    assert agent.status is AgentStatus.PENDING


async def test_register_org_only_denies_admin_key() -> None:
    # org_only=True rejects the admin key (the REST surface accepts it;
    # the MCP verb does not — SPEC §5.1 vs §5.2).
    service, _, _ = make_service()
    with pytest.raises(PermissionDenied):
        await service.register("alice", admin_credential(), org_only=True)


# -- activation (admin-gated; key issued once, ADR 0012) -------------------


async def test_activate_with_admin_issues_key_once() -> None:
    service, auth, store = make_service()
    await service.register("alice", org_credential())
    await store.create_fleet("data-eng")  # ensure a fleet exists for the FK
    fleet_id = (await store.list_fleets())[0].id
    agent, key = await service.activate(
        "alice", TrustLevel.CONTRIBUTOR, fleet_id, admin_credential()
    )
    assert agent.status is AgentStatus.ACTIVE
    assert agent.trust_level is TrustLevel.CONTRIBUTOR
    credential = await auth.verify(key)
    assert credential is not None and credential.agent_name == "alice"
    # A second activation hands out no second key and leaves the first working.
    with pytest.raises(InvalidAgentStatus):
        await service.activate("alice", TrustLevel.CONTRIBUTOR, fleet_id, admin_credential())
    assert await auth.verify(key) == credential


async def test_activate_with_non_admin_denied() -> None:
    service, _, _ = make_service()
    with pytest.raises(PermissionDenied):
        await service.activate("alice", TrustLevel.LURKER, "f", org_credential())


# -- fleet / level / fleet-move (admin-gated, ADR 0011) --------------------


async def test_create_fleet_admin_only() -> None:
    service, _, _ = make_service()
    fleet = await service.create_fleet("data-eng", admin_credential())
    assert fleet.name == "data-eng"
    with pytest.raises(PermissionDenied):
        await service.create_fleet("ml", org_credential())


async def test_rename_fleet_admin_only_and_validated() -> None:
    service, _, _ = make_service()
    fleet = await service.create_fleet("data-eng", admin_credential())
    renamed = await service.rename_fleet(fleet.id, "data-platform", admin_credential())
    assert (renamed.id, renamed.name) == (fleet.id, "data-platform")
    assert await service.list_fleets(admin_credential()) == [renamed]
    with pytest.raises(PermissionDenied):
        await service.rename_fleet(fleet.id, "ml", org_credential())
    with pytest.raises(PermissionDenied):  # refused before it learns whether the id exists
        await service.rename_fleet("no-such-fleet", "ml", org_credential())
    with pytest.raises(InvalidInput):
        await service.rename_fleet(fleet.id, "   ", admin_credential())
    with pytest.raises(InvalidInput):
        await service.rename_fleet(fleet.id, "x" * 1000, admin_credential())
    with pytest.raises(UnknownFleet):
        await service.rename_fleet("no-such-fleet", "ml", admin_credential())
    other = await service.create_fleet("ml", admin_credential())
    with pytest.raises(FleetExists):
        await service.rename_fleet(other.id, "data-platform", admin_credential())
    assert [f.name for f in await service.list_fleets(admin_credential())] == [
        "data-platform",
        "ml",
    ]


async def test_set_trust_level_demotes_dormant() -> None:
    service, _, _ = make_service()
    await service.register("alice", org_credential())
    fleet = await service.create_fleet("data-eng", admin_credential())
    await service.activate("alice", TrustLevel.PRIVILEGED, fleet.id, admin_credential())
    demoted = await service.set_trust_level("alice", TrustLevel.UNTRUSTED, admin_credential())
    # Demotion to level 0 is *dormant* (still active, no access) — not
    # revocation (ADR 0012: demotion != revocation).
    assert demoted.trust_level is TrustLevel.UNTRUSTED
    assert demoted.status is AgentStatus.ACTIVE


async def test_set_home_fleet_moves_agent() -> None:
    service, _, _ = make_service()
    await service.register("alice", org_credential())
    fa = await service.create_fleet("data-eng", admin_credential())
    fb = await service.create_fleet("ml", admin_credential())
    await service.activate("alice", TrustLevel.LURKER, fa.id, admin_credential())
    moved = await service.set_home_fleet("alice", fb.id, admin_credential())
    assert moved.home_fleet_id == fb.id


# -- revocation + org-key rotation (admin-gated, ADR 0012) -----------------


async def test_revoke_admin_only() -> None:
    service, auth, store = make_service()
    await service.register("alice", org_credential())
    fleet = await service.create_fleet("data-eng", admin_credential())
    _, key = await service.activate("alice", TrustLevel.LURKER, fleet.id, admin_credential())
    with pytest.raises(PermissionDenied):
        await service.revoke("alice", org_credential())
    # The refused revoke changed nothing.
    assert (await store.get_agent("alice")).status is AgentStatus.ACTIVE
    assert await auth.verify(key) is not None
    await service.revoke("alice", admin_credential())
    assert (await store.get_agent("alice")).status is AgentStatus.REVOKED
    assert await auth.verify(key) is None


async def test_rotate_org_key_admin_only() -> None:
    service, auth, _ = make_service()
    with pytest.raises(PermissionDenied):
        await service.rotate_org_key(org_credential())
    # The refused rotation left the org key as it was.
    assert (await auth.verify("hm_org")) is not None
    new_key = await service.rotate_org_key(admin_credential())
    assert new_key != "hm_org"
    assert await auth.verify("hm_org") is None
    new_credential = await auth.verify(new_key)
    assert new_credential is not None and new_credential.is_org


# -- write-scope resolution (ADR 0011) --------------------------------------


@pytest.mark.parametrize(
    ("level", "scopes"),
    [
        (TrustLevel.UNTRUSTED, ()),
        (TrustLevel.LURKER, ("self",)),
        (TrustLevel.CONTRIBUTOR, ("self", "fleet")),
        (TrustLevel.PRIVILEGED, ("self", "fleet")),
    ],
)
def test_write_scopes_for_the_ladder(level: TrustLevel, scopes: tuple[str, ...]) -> None:
    # ADR 0011: level 0 writes nothing; 1 -> self; 2/3 -> self + fleet.
    assert write_scopes_for(level) == scopes


def test_write_scopes_for_keeps_org_off_the_ladder() -> None:
    # org is reached only by admin / legacy / dev-mode credentials
    # (Credential.max_write_scope), never by a trust level.
    assert all("org" not in write_scopes_for(level) for level in TrustLevel)


def test_resolve_default_scope_by_level() -> None:
    # L1 (lurker): default is 'self'.
    assert resolve_write_scope(agent_credential(TrustLevel.LURKER)).scope == "self"
    # L2/L3: default is 'fleet'.
    assert resolve_write_scope(agent_credential(TrustLevel.CONTRIBUTOR)).scope == "fleet"
    assert resolve_write_scope(agent_credential(TrustLevel.PRIVILEGED)).scope == "fleet"


def test_resolve_lurker_cannot_write_fleet() -> None:
    with pytest.raises(PermissionDenied):
        resolve_write_scope(agent_credential(TrustLevel.LURKER), requested_scope="fleet")


def test_resolve_l3_can_write_self_or_fleet() -> None:
    res = resolve_write_scope(agent_credential(TrustLevel.PRIVILEGED), requested_scope="self")
    assert res.scope == "self" and res.fleet_id is None
    res = resolve_write_scope(agent_credential(TrustLevel.PRIVILEGED), requested_scope="fleet")
    assert res.scope == "fleet" and res.fleet_id == "fleet-a"


def test_resolve_l3_cannot_write_org() -> None:
    # 'org' is a legacy read-only scope; agents write self/fleet only (ADR 0011).
    with pytest.raises(PermissionDenied):
        resolve_write_scope(agent_credential(TrustLevel.PRIVILEGED), requested_scope="org")


def test_resolve_admin_writes_self_or_org_but_not_fleet() -> None:
    # The admin key has no fleet, so a fleet entry would reach none (ADR 0060).
    assert resolve_write_scope(admin_credential()).scope == "org"
    assert resolve_write_scope(admin_credential(), requested_scope="self").scope == "self"
    with pytest.raises(PermissionDenied):
        resolve_write_scope(admin_credential(), requested_scope="fleet")


def test_resolve_untrusted_cannot_write() -> None:
    with pytest.raises(PermissionDenied):
        resolve_write_scope(agent_credential(TrustLevel.UNTRUSTED))


def test_resolve_fleet_scope_requires_home_fleet() -> None:
    # An L2 agent with no home fleet cannot write 'fleet' scope.
    with pytest.raises(PermissionDenied):
        resolve_write_scope(
            agent_credential(TrustLevel.CONTRIBUTOR, home_fleet=None), requested_scope="fleet"
        )


def test_resolve_legacy_writes_any_scope() -> None:
    # Legacy (v1) credentials keep the flat-pool behavior: any scope, org default.
    assert resolve_write_scope(legacy_credential()).scope == "org"
    assert resolve_write_scope(legacy_credential(), requested_scope="self").scope == "self"
    assert resolve_write_scope(legacy_credential(), requested_scope="fleet").scope == "fleet"


def test_resolve_unknown_scope_is_invalid_input_before_any_permission_check() -> None:
    for credential in (agent_credential(TrustLevel.UNTRUSTED), agent_credential(TrustLevel.LURKER)):
        with pytest.raises(
            InvalidInput, match="scope must be 'self', 'fleet' or 'org', got 'team'"
        ):
            resolve_write_scope(credential, requested_scope="team")


def test_resolve_scope_is_normalised() -> None:
    res = resolve_write_scope(legacy_credential(), requested_scope=" Fleet ")
    assert res.scope == "fleet"
