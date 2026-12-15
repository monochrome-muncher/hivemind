"""Withdrawing from the agent portal (ADRs 0095, 0196): the own-memory floor, a privileged agent's
reach into its fleet, and the daily cap on other agents' memories."""

from __future__ import annotations

from datetime import timedelta

import pytest

from hivemind.domain.access import TrustLevel
from hivemind.domain.audit import ActorKind, AuditAction, AuditFilters
from hivemind.domain.entry import EntryState
from hivemind.domain.fleet_withdraw import FLEET_WITHDRAW_DAILY_LIMIT, FLEET_WITHDRAW_WINDOW
from hivemind.memstore import MemoryStore
from hivemind.ports import Credential
from hivemind.services.errors import (
    EntryNotActive,
    EntryNotFound,
    FleetWithdrawLimit,
    PermissionDenied,
)
from hivemind.services.governance import GovernanceService
from hivemind.services.pins import PinService
from tests.builders import make_draft
from tests.fakes import FixedClock, agent_credential, make_clock

FLEET = "fleet-a"
OTHER_FLEET = "fleet-b"
LEAD = agent_credential("lead", FLEET, TrustLevel.PRIVILEGED)
DEV = agent_credential("dev", FLEET, TrustLevel.CONTRIBUTOR)
LURKER = agent_credential("lurker", FLEET, TrustLevel.LURKER)


@pytest.fixture
def clock() -> FixedClock:
    return make_clock()


@pytest.fixture
def store(clock: FixedClock) -> MemoryStore:
    return MemoryStore(clock)


@pytest.fixture
def governance(store: MemoryStore, clock: FixedClock) -> GovernanceService:
    return GovernanceService(store, PinService(store), clock)


async def _memory(
    store: MemoryStore, author: str, scope: str = "fleet", fleet_id: str | None = FLEET
) -> str:
    fleet = fleet_id if scope == "fleet" else None
    return (
        await store.create_entry(make_draft("a memory", author=author, scope=scope, fleet_id=fleet))
    ).id


async def _state(store: MemoryStore, entry_id: str) -> EntryState:
    entry = await store.get_entry(entry_id)
    assert entry is not None
    return entry.state


async def _withdrawals(store: MemoryStore):  # type: ignore[no-untyped-def]
    return await store.list_audit(AuditFilters(action=AuditAction.ENTRY_WITHDRAW), 100)


async def test_a_contributor_withdraws_its_own_memory(
    store: MemoryStore, governance: GovernanceService
) -> None:
    entry_id = await _memory(store, "dev")
    await governance.withdraw_from_portal(DEV, entry_id, "stale")
    assert await _state(store, entry_id) is EntryState.WITHDRAWN
    (row,) = await _withdrawals(store)
    assert (row.actor_kind, row.actor) == (ActorKind.AGENT_KEY, "dev")
    assert row.detail == {"author": "dev", "reason": "stale", "via": "portal"}


async def test_a_lurker_cannot_withdraw_even_its_own_memory(
    store: MemoryStore, governance: GovernanceService
) -> None:
    entry_id = await _memory(store, "lurker", scope="self")
    with pytest.raises(PermissionDenied):
        await governance.withdraw_from_portal(LURKER, entry_id, "stale")
    assert await _state(store, entry_id) is EntryState.ACTIVE


async def test_a_privileged_agent_withdraws_a_fleet_mates_memory_in_its_home_fleet(
    store: MemoryStore, governance: GovernanceService
) -> None:
    entry_id = await _memory(store, "dev")
    await governance.withdraw_from_portal(LEAD, entry_id, "wrong port")
    assert await _state(store, entry_id) is EntryState.WITHDRAWN
    (row,) = await _withdrawals(store)
    assert (row.actor_kind, row.actor, row.target) == (ActorKind.AGENT_KEY, "lead", entry_id)
    assert row.detail == {"author": "dev", "reason": "wrong port", "via": "fleet"}


async def test_a_withdrawn_fleet_memory_is_unpinned(
    store: MemoryStore, governance: GovernanceService
) -> None:
    entry_id = await _memory(store, "dev")
    await PinService(store).pin(LEAD, entry_id)
    await governance.withdraw_from_portal(LEAD, entry_id, "wrong port")
    assert await store.list_pins(FLEET) == []


@pytest.mark.parametrize(
    ("caller", "scope", "fleet_id"),
    [
        pytest.param(DEV, "fleet", FLEET, id="contributor-fleet-mate"),
        pytest.param(LEAD, "org", None, id="privileged-org-scope"),
        pytest.param(LEAD, "fleet", OTHER_FLEET, id="privileged-other-fleet"),
        pytest.param(
            agent_credential("homeless", None, TrustLevel.PRIVILEGED),
            "fleet",
            FLEET,
            id="no-home-fleet",
        ),
    ],
)
async def test_a_fleet_mates_memory_is_refused_outside_the_privileged_home_fleet_rule(
    store: MemoryStore,
    governance: GovernanceService,
    caller: Credential,
    scope: str,
    fleet_id: str | None,
) -> None:
    entry_id = await _memory(store, "bob", scope=scope, fleet_id=fleet_id)
    with pytest.raises(PermissionDenied):
        await governance.withdraw_from_portal(caller, entry_id, "no")
    assert await _state(store, entry_id) is EntryState.ACTIVE
    assert await _withdrawals(store) == []


async def test_a_fleet_mates_private_note_stays_unknown(
    store: MemoryStore, governance: GovernanceService
) -> None:
    entry_id = await _memory(store, "dev", scope="self")
    with pytest.raises(EntryNotFound):
        await governance.withdraw_from_portal(LEAD, entry_id, "no")
    assert await _state(store, entry_id) is EntryState.ACTIVE


async def test_a_blank_reason_is_refused(store: MemoryStore, governance: GovernanceService) -> None:
    from hivemind.domain.validation import InvalidInput

    entry_id = await _memory(store, "dev")
    with pytest.raises(InvalidInput):
        await governance.withdraw_from_portal(DEV, entry_id, "  ")


async def _withdraw_fleet_memories(
    store: MemoryStore, governance: GovernanceService, count: int
) -> None:
    for _ in range(count):
        await governance.withdraw_from_portal(LEAD, await _memory(store, "dev"), "tidy")


async def test_the_21st_fleet_withdrawal_in_a_day_is_refused(
    store: MemoryStore, governance: GovernanceService
) -> None:
    await _withdraw_fleet_memories(store, governance, FLEET_WITHDRAW_DAILY_LIMIT)
    twenty_first = await _memory(store, "dev")
    with pytest.raises(FleetWithdrawLimit):
        await governance.withdraw_from_portal(LEAD, twenty_first, "tidy")
    assert await _state(store, twenty_first) is EntryState.ACTIVE


async def test_own_withdrawals_do_not_count_against_the_cap(
    store: MemoryStore, governance: GovernanceService
) -> None:
    lead_own = [await _memory(store, "lead") for _ in range(3)]
    for entry_id in lead_own:
        await governance.withdraw_from_portal(LEAD, entry_id, "mine")
    await _withdraw_fleet_memories(store, governance, FLEET_WITHDRAW_DAILY_LIMIT)


async def test_many_own_withdrawals_do_not_hide_the_fleet_ones(
    store: MemoryStore, governance: GovernanceService
) -> None:
    await _withdraw_fleet_memories(store, governance, FLEET_WITHDRAW_DAILY_LIMIT)
    for _ in range(FLEET_WITHDRAW_DAILY_LIMIT * 3):
        await governance.withdraw_from_portal(LEAD, await _memory(store, "lead"), "mine")
    with pytest.raises(FleetWithdrawLimit):
        await governance.withdraw_from_portal(LEAD, await _memory(store, "dev"), "tidy")


async def test_a_withdrawn_fleet_memory_answers_conflict_before_the_cap(
    store: MemoryStore, governance: GovernanceService
) -> None:
    entry_id = await _memory(store, "dev")
    await governance.withdraw_from_portal(LEAD, entry_id, "tidy")
    await _withdraw_fleet_memories(store, governance, FLEET_WITHDRAW_DAILY_LIMIT - 1)
    with pytest.raises(EntryNotActive):
        await governance.withdraw_from_portal(LEAD, entry_id, "again")


async def test_a_successor_withdraws_inherited_memory_in_another_fleet(
    store: MemoryStore, governance: GovernanceService
) -> None:
    heir = Credential(
        user_id="heir",
        agent_id="heir",
        agent_name="heir",
        access_controlled=True,
        trust_level=TrustLevel.CONTRIBUTOR,
        home_fleet_id=FLEET,
        inherits_from=("old",),
    )
    entry_id = await _memory(store, "old", fleet_id=OTHER_FLEET)
    await governance.withdraw_from_portal(heir, entry_id, "stale")
    assert await _state(store, entry_id) is EntryState.WITHDRAWN
    (row,) = await _withdrawals(store)
    assert row.detail == {"author": "old", "reason": "stale", "via": "portal"}


async def test_the_cap_is_per_agent(store: MemoryStore, governance: GovernanceService) -> None:
    await _withdraw_fleet_memories(store, governance, FLEET_WITHDRAW_DAILY_LIMIT)
    other_lead = agent_credential("lead-two", FLEET, TrustLevel.PRIVILEGED)
    await governance.withdraw_from_portal(other_lead, await _memory(store, "dev"), "tidy")


async def test_the_cap_frees_up_as_the_window_rolls(
    store: MemoryStore, governance: GovernanceService, clock: FixedClock
) -> None:
    await _withdraw_fleet_memories(store, governance, FLEET_WITHDRAW_DAILY_LIMIT)
    clock.set(clock() + FLEET_WITHDRAW_WINDOW + timedelta(seconds=1))
    await governance.withdraw_from_portal(LEAD, await _memory(store, "dev"), "tidy")


async def test_the_admin_path_is_unchanged(
    store: MemoryStore, governance: GovernanceService
) -> None:
    entry_id = await _memory(store, "dev")
    admin = Credential(user_id="ops", is_admin=True)
    await governance.withdraw(admin, entry_id, "cleanup")
    assert await _state(store, entry_id) is EntryState.WITHDRAWN
    with pytest.raises(PermissionDenied):
        await governance.withdraw(LEAD, await _memory(store, "dev"), "not an admin")


class _MovesToSelfBeforeTheWithdrawal(MemoryStore):
    """The author narrows the memory between the service's check and the store step."""

    async def withdraw_entry_within_cap(  # type: ignore[no-untyped-def]
        self, entry_id, *args, **kwargs
    ):
        await self.move_entry_to_self(entry_id)
        return await super().withdraw_entry_within_cap(entry_id, *args, **kwargs)


async def test_a_memory_moved_to_self_during_the_withdrawal_stays_active_and_unaudited(
    clock: FixedClock,
) -> None:
    racing = _MovesToSelfBeforeTheWithdrawal(clock)
    governance = GovernanceService(racing, PinService(racing), clock)
    entry_id = await _memory(racing, "dev")
    with pytest.raises(EntryNotActive):
        await governance.withdraw_from_portal(LEAD, entry_id, "stale")
    assert await _state(racing, entry_id) is EntryState.ACTIVE
    assert await _withdrawals(racing) == []
