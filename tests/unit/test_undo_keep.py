"""Undoing a flag dismissal (ADR 0203): the admin path, the portal gate it shares with keeping a
memory, the `at` the caller saw, and the audit row."""

from __future__ import annotations

from datetime import timedelta

import pytest

from hivemind.domain.access import TrustLevel
from hivemind.domain.audit import ActorKind, AuditAction, AuditFilters
from hivemind.domain.feedback import Feedback, FlagBacklogFilters, Verdict
from hivemind.domain.validation import InvalidInput
from hivemind.memstore import MemoryStore
from hivemind.ports import Credential
from hivemind.services.errors import (
    EntryNotActive,
    EntryNotFound,
    FlagDismissalChanged,
    PermissionDenied,
)
from hivemind.services.governance import GovernanceService
from hivemind.services.pins import PinService
from tests.builders import make_draft
from tests.fakes import FIXED_NOW, FixedClock, agent_credential, make_clock

FLEET = "fleet-a"
OTHER_FLEET = "fleet-b"
ADMIN = Credential(user_id="ops", is_admin=True)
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


async def _kept(
    store: MemoryStore, author: str, scope: str = "fleet", fleet_id: str | None = FLEET
) -> tuple[str, object]:
    fleet = fleet_id if scope == "fleet" else None
    entry = await store.create_entry(
        make_draft("a memory", author=author, scope=scope, fleet_id=fleet)
    )
    await store.record_feedback(Feedback(entry.id, "bob", "bob", Verdict.STALE, "old", FIXED_NOW))
    dismissal = await store.dismiss_flags(entry.id, "it holds", FIXED_NOW + timedelta(minutes=1))
    return entry.id, dismissal.dismissed_at


async def _undos(store: MemoryStore):  # type: ignore[no-untyped-def]
    return await store.list_audit(AuditFilters(action=AuditAction.ENTRY_UNDO_DISMISS_FLAGS), 100)


async def test_an_admin_puts_the_flags_back_on_the_backlog(
    store: MemoryStore, governance: GovernanceService
) -> None:
    entry_id, at = await _kept(store, "dev")
    assert await store.list_flag_backlog(FlagBacklogFilters(), FIXED_NOW, 10) == []

    removed = await governance.undo_flag_dismissal(ADMIN, entry_id, " flag was right ", at)

    assert (removed.dismissed_at, removed.reason) == (at, "it holds")
    assert await store.get_flag_dismissal(entry_id) is None
    rows = await store.list_flag_backlog(FlagBacklogFilters(), FIXED_NOW, 10)
    assert [r.entry_id for r in rows] == [entry_id]
    (row,) = await _undos(store)
    assert (row.actor_kind, row.target) == (ActorKind.ADMIN_KEY, entry_id)
    assert row.detail == {
        "author": "dev",
        "reason": "flag was right",
        "dismissed_at": at.isoformat(),  # type: ignore[attr-defined]
        "dismissed_reason": "it holds",
    }


async def test_the_admin_route_refuses_an_agent_key(
    store: MemoryStore, governance: GovernanceService
) -> None:
    entry_id, at = await _kept(store, "dev")
    with pytest.raises(PermissionDenied):
        await governance.undo_flag_dismissal(LEAD, entry_id, "no", at)
    assert await store.get_flag_dismissal(entry_id) is not None


async def test_a_dismissal_made_since_is_left_alone(
    store: MemoryStore, governance: GovernanceService
) -> None:
    entry_id, seen = await _kept(store, "dev")
    newer = await store.dismiss_flags(entry_id, "checked again", FIXED_NOW + timedelta(hours=1))
    with pytest.raises(FlagDismissalChanged):
        await governance.undo_flag_dismissal(ADMIN, entry_id, "flag was right", seen)
    assert await store.get_flag_dismissal(entry_id) == newer
    assert await _undos(store) == []


async def test_a_second_undo_answers_conflict(
    store: MemoryStore, governance: GovernanceService
) -> None:
    entry_id, at = await _kept(store, "dev")
    await governance.undo_flag_dismissal(ADMIN, entry_id, "flag was right", at)
    with pytest.raises(FlagDismissalChanged):
        await governance.undo_flag_dismissal(ADMIN, entry_id, "again", at)
    assert len(await _undos(store)) == 1


@pytest.mark.parametrize("reason", ["", "   "])
async def test_a_blank_reason_is_refused(
    store: MemoryStore, governance: GovernanceService, reason: str
) -> None:
    entry_id, at = await _kept(store, "dev")
    with pytest.raises(InvalidInput):
        await governance.undo_flag_dismissal(ADMIN, entry_id, reason, at)
    with pytest.raises(InvalidInput):
        await governance.undo_flag_dismissal_from_portal(DEV, entry_id, reason, at)
    assert await store.get_flag_dismissal(entry_id) is not None


async def test_a_memory_that_is_not_active_answers_conflict(
    store: MemoryStore, governance: GovernanceService
) -> None:
    entry_id, at = await _kept(store, "dev")
    await store.withdraw_entry(entry_id, "gone", by_user="dev")
    with pytest.raises(EntryNotActive):
        await governance.undo_flag_dismissal(ADMIN, entry_id, "flag was right", at)
    assert await store.get_flag_dismissal(entry_id) is not None


async def test_a_contributor_undoes_keeping_its_own_memory(
    store: MemoryStore, governance: GovernanceService
) -> None:
    entry_id, at = await _kept(store, "dev")
    await governance.undo_flag_dismissal_from_portal(DEV, entry_id, "too quick", at)
    (row,) = await _undos(store)
    assert (row.actor_kind, row.actor) == (ActorKind.AGENT_KEY, "dev")
    assert row.detail["via"] == "portal"


async def test_a_privileged_agent_undoes_an_admins_dismissal_in_its_home_fleet(
    store: MemoryStore, governance: GovernanceService
) -> None:
    entry_id, _ = await _kept(store, "dev")
    by_admin = await governance.dismiss_flags(ADMIN, entry_id, "checked")
    await governance.undo_flag_dismissal_from_portal(
        LEAD, entry_id, "the flag is right", by_admin.dismissed_at
    )
    (row,) = await _undos(store)
    assert (row.actor, row.detail["via"], row.detail["dismissed_reason"]) == (
        "lead",
        "fleet",
        "checked",
    )


@pytest.mark.parametrize(
    ("caller", "author", "scope", "fleet_id"),
    [
        pytest.param(LURKER, "lurker", "self", None, id="lurker-own"),
        pytest.param(DEV, "bob", "fleet", FLEET, id="contributor-fleet-mate"),
        pytest.param(LEAD, "bob", "org", None, id="privileged-org-scope"),
        pytest.param(LEAD, "bob", "fleet", OTHER_FLEET, id="privileged-other-fleet"),
    ],
)
async def test_the_portal_refuses_whoever_may_not_keep_the_memory(
    store: MemoryStore,
    governance: GovernanceService,
    caller: Credential,
    author: str,
    scope: str,
    fleet_id: str | None,
) -> None:
    entry_id, at = await _kept(store, author, scope=scope, fleet_id=fleet_id)
    with pytest.raises(PermissionDenied):
        await governance.undo_flag_dismissal_from_portal(caller, entry_id, "no", at)
    assert await store.get_flag_dismissal(entry_id) is not None
    assert await _undos(store) == []


async def test_a_fleet_mates_private_note_stays_unknown(
    store: MemoryStore, governance: GovernanceService
) -> None:
    entry_id, at = await _kept(store, "dev", scope="self", fleet_id=None)
    with pytest.raises(EntryNotFound):
        await governance.undo_flag_dismissal_from_portal(LEAD, entry_id, "no", at)


class _MovesToSelfBeforeTheUndo(MemoryStore):
    """The author narrows the memory between the service's check and the store step."""

    async def undo_flag_dismissal(self, entry_id, *args, **kwargs):  # type: ignore[no-untyped-def]
        await self.move_entry_to_self(entry_id)
        return await super().undo_flag_dismissal(entry_id, *args, **kwargs)


async def test_a_memory_moved_to_self_during_a_fleet_undo_keeps_its_dismissal_and_audits_nothing(
    clock: FixedClock,
) -> None:
    racing = _MovesToSelfBeforeTheUndo(clock)
    governance = GovernanceService(racing, PinService(racing), clock)
    entry_id, at = await _kept(racing, "dev")
    with pytest.raises(EntryNotActive):
        await governance.undo_flag_dismissal_from_portal(LEAD, entry_id, "flag was right", at)
    assert await racing.get_flag_dismissal(entry_id) is not None
    assert await _undos(racing) == []
