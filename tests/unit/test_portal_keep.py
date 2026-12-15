"""Keeping a flagged memory from the agent portal (ADRs 0095, 0197): the own-memory floor, a
privileged agent's reach into its fleet, and the admin path left as it was."""

from __future__ import annotations

import pytest

from hivemind.domain.access import TrustLevel
from hivemind.domain.audit import ActorKind, AuditAction, AuditFilters
from hivemind.domain.entry import EntryState
from hivemind.domain.feedback import Feedback, Verdict
from hivemind.domain.validation import InvalidInput
from hivemind.memstore import MemoryStore
from hivemind.ports import Credential
from hivemind.services.errors import EntryNotActive, EntryNotFound, PermissionDenied
from hivemind.services.governance import GovernanceService
from hivemind.services.pins import PinService
from tests.builders import make_draft
from tests.fakes import FIXED_NOW, FixedClock, agent_credential, make_clock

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


async def _flagged(
    store: MemoryStore, author: str, scope: str = "fleet", fleet_id: str | None = FLEET
) -> str:
    fleet = fleet_id if scope == "fleet" else None
    entry = await store.create_entry(
        make_draft("a memory", author=author, scope=scope, fleet_id=fleet)
    )
    await store.record_feedback(Feedback(entry.id, "bob", "bob", Verdict.STALE, "old", FIXED_NOW))
    return entry.id


async def _dismissals(store: MemoryStore):  # type: ignore[no-untyped-def]
    return await store.list_audit(AuditFilters(action=AuditAction.ENTRY_DISMISS_FLAGS), 100)


async def test_a_contributor_keeps_its_own_flagged_memory(
    store: MemoryStore, governance: GovernanceService
) -> None:
    entry_id = await _flagged(store, "dev")
    dismissal = await governance.dismiss_flags_from_portal(DEV, entry_id, " it holds ")
    assert dismissal.reason == "it holds"
    (row,) = await _dismissals(store)
    assert (row.actor_kind, row.actor, row.target) == (ActorKind.AGENT_KEY, "dev", entry_id)
    assert row.detail == {"author": "dev", "reason": "it holds", "flags": 1, "via": "portal"}


async def test_a_contributor_successor_keeps_an_inherited_memory(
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
    entry_id = await _flagged(store, "old", fleet_id=OTHER_FLEET)
    dismissal = await governance.dismiss_flags_from_portal(heir, entry_id, "it holds")
    assert dismissal.reason == "it holds"
    (row,) = await _dismissals(store)
    assert (row.actor, row.target) == ("heir", entry_id)
    assert row.detail == {"author": "old", "reason": "it holds", "flags": 1, "via": "portal"}


async def test_a_lurker_cannot_keep_even_its_own_memory(
    store: MemoryStore, governance: GovernanceService
) -> None:
    entry_id = await _flagged(store, "lurker", scope="self")
    with pytest.raises(PermissionDenied):
        await governance.dismiss_flags_from_portal(LURKER, entry_id, "it holds")
    assert await _dismissals(store) == []


async def test_a_privileged_agent_keeps_a_fleet_mates_memory_in_its_home_fleet(
    store: MemoryStore, governance: GovernanceService
) -> None:
    entry_id = await _flagged(store, "dev")
    await governance.dismiss_flags_from_portal(LEAD, entry_id, "it holds")
    (row,) = await _dismissals(store)
    assert (row.actor_kind, row.actor) == (ActorKind.AGENT_KEY, "lead")
    assert row.detail == {"author": "dev", "reason": "it holds", "flags": 1, "via": "fleet"}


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
    entry_id = await _flagged(store, "bob", scope=scope, fleet_id=fleet_id)
    with pytest.raises(PermissionDenied):
        await governance.dismiss_flags_from_portal(caller, entry_id, "it holds")
    assert await _dismissals(store) == []
    assert await store.get_flag_dismissal(entry_id) is None


async def test_a_fleet_mates_private_note_stays_unknown(
    store: MemoryStore, governance: GovernanceService
) -> None:
    entry_id = await _flagged(store, "dev", scope="self")
    with pytest.raises(EntryNotFound):
        await governance.dismiss_flags_from_portal(LEAD, entry_id, "it holds")


@pytest.mark.parametrize("reason", ["", "   "])
async def test_a_blank_reason_is_refused(
    store: MemoryStore, governance: GovernanceService, reason: str
) -> None:
    entry_id = await _flagged(store, "dev")
    with pytest.raises(InvalidInput):
        await governance.dismiss_flags_from_portal(DEV, entry_id, reason)
    assert await _dismissals(store) == []


async def test_a_memory_that_is_not_active_answers_conflict(
    store: MemoryStore, governance: GovernanceService
) -> None:
    entry_id = await _flagged(store, "dev")
    await store.withdraw_entry(entry_id, "gone", by_user="dev")
    with pytest.raises(EntryNotActive):
        await governance.dismiss_flags_from_portal(DEV, entry_id, "it holds")
    assert (await store.get_entry(entry_id)).state is EntryState.WITHDRAWN  # type: ignore[union-attr]


async def test_there_is_no_daily_cap(store: MemoryStore, governance: GovernanceService) -> None:
    for _ in range(25):
        await governance.dismiss_flags_from_portal(LEAD, await _flagged(store, "dev"), "it holds")
    assert len(await _dismissals(store)) == 25


async def test_the_admin_path_is_unchanged(
    store: MemoryStore, governance: GovernanceService
) -> None:
    entry_id = await _flagged(store, "dev")
    admin = Credential(user_id="ops", is_admin=True)
    await governance.dismiss_flags(admin, entry_id, "checked")
    (row,) = await _dismissals(store)
    assert row.detail == {"author": "dev", "reason": "checked", "flags": 1}
    with pytest.raises(PermissionDenied):
        await governance.dismiss_flags(LEAD, await _flagged(store, "dev"), "not an admin")


class _MovesToSelfBeforeTheDismissal(MemoryStore):
    """The author narrows the memory between the service's check and the store step."""

    async def dismiss_flags(self, entry_id, *args, **kwargs):  # type: ignore[no-untyped-def]
        await self.move_entry_to_self(entry_id)
        return await super().dismiss_flags(entry_id, *args, **kwargs)


async def test_a_memory_moved_to_self_during_a_fleet_keep_gets_no_dismissal_or_audit(
    clock: FixedClock,
) -> None:
    racing = _MovesToSelfBeforeTheDismissal(clock)
    governance = GovernanceService(racing, PinService(racing), clock)
    entry_id = await _flagged(racing, "dev")
    with pytest.raises(EntryNotActive):
        await governance.dismiss_flags_from_portal(LEAD, entry_id, "it holds")
    assert await racing.get_flag_dismissal(entry_id) is None
    assert await _dismissals(racing) == []
