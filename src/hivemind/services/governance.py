"""Governance (SPEC.md §4.1, §8): withdrawal, restore, redaction, the move to `self` and the
dismissal of an entry's flags."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime

from hivemind.domain.audit import AuditAction, AuditEvent
from hivemind.domain.entry import Entry, EntryState
from hivemind.domain.feedback import FlagDismissal
from hivemind.domain.fleet_withdraw import (
    FLEET_VIA,
    FLEET_WITHDRAW_DAILY_LIMIT,
    FLEET_WITHDRAW_WINDOW,
    PORTAL_OWN_FLOOR,
    FleetWithdrawCap,
    may_act_on_fleet_memory,
)
from hivemind.domain.redaction import RedactOutcome
from hivemind.domain.self_move import SelfMove
from hivemind.domain.validation import (
    MAX_REASON_CHARS,
    InvalidInput,
    check_datetime,
    check_text,
    utcnow,
)
from hivemind.ports import (
    Credential,
    EntryNotActiveConflict,
    FleetWithdrawCapReached,
    Store,
    UnknownEntry,
)
from hivemind.services.audit import actor_kind_of, audit_unpins, record_admin_action
from hivemind.services.chain import get_visible_entry
from hivemind.services.errors import (
    EntryNotActive,
    EntryNotFound,
    FlagDismissalChanged,
    FleetWithdrawLimit,
    PermissionDenied,
)
from hivemind.services.pins import PinService

logger = logging.getLogger(__name__)


def _required_reason(reason: str) -> str:
    check_text(reason, "reason", MAX_REASON_CHARS)
    if not reason.strip():
        raise InvalidInput("reason is required")
    return reason.strip()


def _gated_fleet(entry: Entry, via: str | None) -> str | None:
    """The fleet the portal's fleet gate checked, for the store to re-check; none otherwise."""
    return entry.fleet_id if via == FLEET_VIA else None


def _required_at(at: datetime | None) -> datetime:
    if at is None:
        raise InvalidInput("at is required: the time of the dismissal being undone")
    check_datetime(at, "at")
    return at


class GovernanceService:
    """Withdrawal (SPEC.md §8.1): the author, a successor (ADR 0113) or an admin, and from the
    portal a privileged agent for its fleet's memories (ADR 0196); keeping a flagged memory
    follows the same gate (ADR 0197). A withdrawal unpins the entry
    through the ``PinService`` it is given."""

    def __init__(
        self, store: Store, pins: PinService, clock: Callable[[], datetime] = utcnow
    ) -> None:
        self._store = store
        self._pins = pins
        self._clock = clock
        # Run after a withdrawal, restore, move to self, dismissal, its undo or a redaction; a
        # failing hook never fails the call.
        self.on_change: list[Callable[[], None]] = []

    def _changed(self) -> None:
        for hook in self.on_change:
            try:
                hook()
            except Exception:  # a cache drop must not fail a change that committed
                logger.warning("governance change hook failed", exc_info=True)

    async def withdraw(
        self, credential: Credential, entry_id: str, reason: str | None = None
    ) -> Entry:
        check_text(reason, "reason", MAX_REASON_CHARS)
        entry = await self._visible(credential, entry_id)
        owns = credential.owns(entry.author)
        if not (credential.is_admin or owns):
            raise PermissionDenied("only the author or an admin may withdraw an entry")
        withdrawn = await self._withdraw(credential, entry, reason)
        # Every withdrawal is audited (ADR 0141): by the admin, a successor or the author.
        detail: dict[str, str | None] = {"author": entry.author, "reason": reason}
        if owns:
            own_name = credential.agent_name or credential.user_id
            detail["via"] = "author" if entry.author == own_name else "succession"
        await record_admin_action(
            self._store, credential, AuditAction.ENTRY_WITHDRAW, entry.id, detail
        )
        await self._pins.unpin_withdrawn(credential, entry)
        return withdrawn

    async def withdraw_from_portal(
        self, credential: Credential, entry_id: str, reason: str
    ) -> Entry:
        """A portal withdrawal (ADRs 0095, 0196) by an agent key, with a reason. The
        caller's own or inherited memory needs a contributor (``via: "portal"``); a fleet-mate's
        fleet memory needs a privileged agent in that fleet and counts against a daily cap
        (``via: "fleet"``)."""
        check_text(reason, "reason", MAX_REASON_CHARS)
        if not reason.strip():
            raise InvalidInput("reason is required")
        entry = await self._visible(credential, entry_id)
        if credential.owns(entry.author):
            if credential.trust_level < PORTAL_OWN_FLOOR:
                raise PermissionDenied(
                    "withdrawing from the agent portal needs trust level 2 (contributor) or higher"
                )
        elif may_act_on_fleet_memory(credential.trust_level, credential.home_fleet_id, entry):
            self._require_active(entry)
            withdrawn = await self._withdraw_within_cap(credential, entry, reason)
            await self._pins.unpin_withdrawn(credential, entry)
            return withdrawn
        else:
            raise PermissionDenied(
                "from the agent portal, only the author may withdraw a memory, or a privileged "
                "agent a fleet memory of its home fleet"
            )
        withdrawn = await self._withdraw(credential, entry, reason)
        await record_admin_action(
            self._store,
            credential,
            AuditAction.ENTRY_WITHDRAW,
            entry.id,
            {"author": entry.author, "reason": reason, "via": "portal"},
        )
        await self._pins.unpin_withdrawn(credential, entry)
        return withdrawn

    async def _withdraw_within_cap(
        self, credential: Credential, entry: Entry, reason: str
    ) -> Entry:
        """A fleet withdrawal: the cap check, the withdrawal and its audit row are one atomic
        store step, so a burst of calls cannot pass the cap together. The store also refuses an
        entry that left the fleet since the gate (a move to self or an admin fleet move)."""
        assert entry.fleet_id is not None  # ``may_act_on_fleet_memory`` passed
        audit = AuditEvent(
            actor_kind=actor_kind_of(credential),
            actor=credential.audit_actor(),
            action=AuditAction.ENTRY_WITHDRAW,
            target=entry.id,
            detail={"author": entry.author, "reason": reason, "via": FLEET_VIA},
        )
        cap = FleetWithdrawCap(
            actor=credential.audit_actor(),
            since=self._clock() - FLEET_WITHDRAW_WINDOW,
            limit=FLEET_WITHDRAW_DAILY_LIMIT,
        )
        try:
            withdrawn = await self._store.withdraw_entry_within_cap(
                entry.id, reason, credential.user_id, audit, cap, entry.fleet_id
            )
        except FleetWithdrawCapReached as exc:
            raise FleetWithdrawLimit(
                f"you may withdraw at most {FLEET_WITHDRAW_DAILY_LIMIT} memories of other agents "
                "from the agent portal in 24 hours; try again later"
            ) from exc
        except UnknownEntry as exc:
            raise EntryNotFound(f"unknown entry: {entry.id}") from exc
        except EntryNotActiveConflict as exc:  # a concurrent withdraw won the race
            raise EntryNotActive(str(exc)) from exc
        self._changed()
        return withdrawn

    async def move_to_self(
        self, credential: Credential, entry_id: str, reason: str, via: str | None = None
    ) -> SelfMove:
        """Narrow an active fleet memory to `self` (ADR 0145): the admin, or the author or a
        successor through the portal (``via: "portal"``). A reason is required; the move and the
        pins it removed are audited."""
        check_text(reason, "reason", MAX_REASON_CHARS)
        if not reason.strip():
            raise InvalidInput("reason is required")
        entry = await self._visible(credential, entry_id)
        if not (credential.is_admin or credential.owns(entry.author)):
            raise PermissionDenied("only the author, a successor or an admin may move a memory")
        if entry.state is not EntryState.ACTIVE:
            raise EntryNotActive(
                f"entry {entry.id} is {entry.state.value}; only an active memory can be moved"
            )
        try:
            move = await self._store.move_entry_to_self(entry.id)
        except UnknownEntry as exc:
            raise EntryNotFound(f"unknown entry: {entry.id}") from exc
        self._changed()
        detail: dict[str, object] = {
            "author": entry.author,
            "fleet_id": entry.fleet_id,
            "reason": reason.strip(),
            "earlier_versions": list(move.earlier_versions),
        }
        if via is not None:
            detail["via"] = via
        await record_admin_action(
            self._store, credential, AuditAction.ENTRY_MOVE_TO_SELF, entry.id, detail
        )
        by_fleet: dict[str, list[str]] = {}
        for pin in move.unpinned:
            by_fleet.setdefault(pin.fleet_id, []).append(pin.entry_id)
        for fleet_id, pin_ids in by_fleet.items():
            await audit_unpins(
                self._store,
                credential,
                entry.id,
                fleet_id,
                pin_ids,
                reason="moved_to_self",
                via=via,
            )
        return move

    async def restore(self, credential: Credential, entry_id: str, reason: str) -> Entry:
        """Put a withdrawn memory back, admin only (ADR 0124); the store refuses what the chain or
        a cleanup forbids. Pins are not restored."""
        if not credential.is_admin:
            raise PermissionDenied("only an admin may restore a withdrawn entry")
        check_text(reason, "reason", MAX_REASON_CHARS)
        if not reason.strip():
            raise InvalidInput("reason is required")
        entry = await self._visible(credential, entry_id)
        try:
            restoration = await self._store.restore_entry(entry.id)
        except UnknownEntry as exc:
            raise EntryNotFound(f"unknown entry: {entry.id}") from exc
        self._changed()
        await record_admin_action(
            self._store,
            credential,
            AuditAction.ENTRY_RESTORE,
            entry.id,
            {
                "author": entry.author,
                "previous_reason": restoration.previous_reason,
                "reason": reason.strip(),
            },
        )
        return restoration.entry

    async def dismiss_flags(
        self, credential: Credential, entry_id: str, reason: str
    ) -> FlagDismissal:
        """Take the standing flags on an active memory out of the flag backlog and the health counts
        (ADR 0193), admin only. The reports themselves stay; a flag filed later stands."""
        if not credential.is_admin:
            raise PermissionDenied("only an admin may dismiss the flags on an entry")
        reason = _required_reason(reason)
        entry = await self._visible(credential, entry_id)
        return await self._dismiss_flags(credential, entry, reason, via=None)

    async def dismiss_flags_from_portal(
        self, credential: Credential, entry_id: str, reason: str
    ) -> FlagDismissal:
        """Keep a memory from the portal (ADRs 0095, 0197): the caller's own or inherited memory
        needs a contributor (``via: "portal"``), a fleet-mate's fleet memory a privileged agent in
        that fleet (``via: "fleet"``). A dismissal is cheap to undo, so there is no daily cap."""
        reason = _required_reason(reason)
        entry = await self._visible(credential, entry_id)
        via = self._portal_keep_via(credential, entry)
        return await self._dismiss_flags(credential, entry, reason, via=via)

    def _portal_keep_via(self, credential: Credential, entry: Entry) -> str:
        """The portal's gate for keeping a memory or undoing that: the audit ``via``."""
        if credential.owns(entry.author):
            if credential.trust_level < PORTAL_OWN_FLOOR:
                raise PermissionDenied(
                    "keeping a memory from the agent portal needs trust level 2 (contributor) "
                    "or higher"
                )
            return "portal"
        if may_act_on_fleet_memory(credential.trust_level, credential.home_fleet_id, entry):
            return FLEET_VIA
        raise PermissionDenied(
            "from the agent portal, only the author may keep a memory, or a privileged "
            "agent a fleet memory of its home fleet"
        )

    async def _dismiss_flags(
        self, credential: Credential, entry: Entry, reason: str, via: str | None
    ) -> FlagDismissal:
        if entry.state is not EntryState.ACTIVE:
            raise EntryNotActive(
                f"entry {entry.id} is {entry.state.value}; only an active memory has flags to dismiss"
            )
        _, stale, wrong = await self._store.feedback_counts(entry.id)
        try:
            dismissal = await self._store.dismiss_flags(
                entry.id, reason, fleet_id=_gated_fleet(entry, via)
            )
        except UnknownEntry as exc:
            raise EntryNotFound(f"unknown entry: {entry.id}") from exc
        except EntryNotActiveConflict as exc:  # a withdrawal or move won the race
            raise EntryNotActive(str(exc)) from exc
        self._changed()
        detail: dict[str, str | int] = {
            "author": entry.author,
            "reason": dismissal.reason,
            "flags": stale + wrong,
        }
        if via is not None:
            detail["via"] = via
        await record_admin_action(
            self._store, credential, AuditAction.ENTRY_DISMISS_FLAGS, entry.id, detail
        )
        return dismissal

    async def flag_dismissal_for_portal(
        self, credential: Credential, entry_id: str
    ) -> FlagDismissal | None:
        """The memory's dismissal for a portal key that may keep it (ADR 0203), so the drawer can
        offer Undo; its reason may be another agent's or an admin's words, so nobody else reads it."""
        entry = await self._visible(credential, entry_id)
        self._portal_keep_via(credential, entry)
        return await self._store.get_flag_dismissal(entry.id)

    async def undo_flag_dismissal(
        self, credential: Credential, entry_id: str, reason: str, at: datetime | None
    ) -> FlagDismissal:
        """Put the flags a dismissal covered back on an active memory (ADR 0203), admin only.
        ``at`` is the dismissal the caller saw; a newer one is left alone (``FlagDismissalChanged``)."""
        if not credential.is_admin:
            raise PermissionDenied("only an admin may undo the dismissal of a memory's flags")
        reason = _required_reason(reason)
        at = _required_at(at)
        entry = await self._visible(credential, entry_id)
        return await self._undo_flag_dismissal(credential, entry, reason, at, via=None)

    async def undo_flag_dismissal_from_portal(
        self, credential: Credential, entry_id: str, reason: str, at: datetime | None
    ) -> FlagDismissal:
        """Undo a dismissal from the portal (ADR 0203) under the gate of keeping the memory
        (``dismiss_flags_from_portal``), whoever made it: undoing only puts flags back in view."""
        reason = _required_reason(reason)
        at = _required_at(at)
        entry = await self._visible(credential, entry_id)
        via = self._portal_keep_via(credential, entry)
        return await self._undo_flag_dismissal(credential, entry, reason, at, via=via)

    async def _undo_flag_dismissal(
        self, credential: Credential, entry: Entry, reason: str, at: datetime, via: str | None
    ) -> FlagDismissal:
        if entry.state is not EntryState.ACTIVE:
            raise EntryNotActive(
                f"entry {entry.id} is {entry.state.value}; only an active memory has flags to put back"
            )
        try:
            removed = await self._store.undo_flag_dismissal(
                entry.id, at, fleet_id=_gated_fleet(entry, via)
            )
        except EntryNotActiveConflict as exc:  # a withdrawal or move won the race
            raise EntryNotActive(str(exc)) from exc
        if removed is None:
            raise FlagDismissalChanged("the memory has no dismissal from that time; reload it")
        self._changed()
        detail: dict[str, str | int] = {
            "author": entry.author,
            "reason": reason,
            "dismissed_at": removed.dismissed_at.isoformat(),
            "dismissed_reason": removed.reason,
        }
        if via is not None:
            detail["via"] = via
        await record_admin_action(
            self._store, credential, AuditAction.ENTRY_UNDO_DISMISS_FLAGS, entry.id, detail
        )
        return removed

    async def redact(
        self, credential: Credential, entry_id: str, reason: str, confirm: str
    ) -> RedactOutcome:
        """Wipe a withdrawn memory's text for good (ADR 0125), admin only; ``confirm`` is the id
        typed back. The audit row never holds the old text. An active or already redacted memory is
        a 409 (``RedactRefused``)."""
        if not credential.is_admin:
            raise PermissionDenied("only an admin may redact a memory")
        check_text(reason, "reason", MAX_REASON_CHARS)
        if not reason.strip():
            raise InvalidInput("reason is required")
        entry = await self._visible(credential, entry_id)
        if confirm.strip().lower() != entry.id:
            raise InvalidInput("confirm must be the id of the memory being redacted")
        try:
            outcome = await self._store.redact_entry(entry.id)
        except UnknownEntry as exc:
            raise EntryNotFound(f"unknown entry: {entry.id}") from exc
        self._changed()
        await record_admin_action(
            self._store,
            credential,
            AuditAction.ENTRY_REDACT,
            entry.id,
            {
                "author": entry.author,
                "reason": reason.strip(),
                "feedback_notes": outcome.feedback_notes,
                "withdraw_reasons": outcome.withdraw_reasons,
            },
        )
        return outcome

    async def _visible(self, credential: Credential, entry_id: str) -> Entry:
        entry = await get_visible_entry(self._store, entry_id, credential.visibility())
        if entry is None:  # unknown, or not visible (ADR 0033)
            raise EntryNotFound(f"unknown entry: {entry_id}")
        return entry

    @staticmethod
    def _require_active(entry: Entry) -> None:
        if entry.state is not EntryState.ACTIVE:
            raise EntryNotActive(
                f"entry {entry.id} is already {entry.state.value}; "
                "only active entries can be withdrawn"
            )

    async def _withdraw(self, credential: Credential, entry: Entry, reason: str | None) -> Entry:
        """Withdraw ``entry`` once the caller's right is checked. Callers then run
        ``unpin_withdrawn`` (ADR 0096) after the audit row: its failure propagates but leaves the
        withdrawal in place."""
        self._require_active(entry)
        try:
            withdrawn = await self._store.withdraw_entry(
                entry.id, reason, by_user=credential.user_id
            )
        except UnknownEntry as exc:
            raise EntryNotFound(f"unknown entry: {entry.id}") from exc
        except EntryNotActiveConflict as exc:  # a concurrent withdraw won the race
            raise EntryNotActive(str(exc)) from exc
        self._changed()
        return withdrawn
