"""Governance (SPEC.md §4.1, §8): withdrawal, restore, redaction, the move to `self` and the
dismissal of an entry's flags."""

from __future__ import annotations

from hivemind.domain.audit import AuditAction
from hivemind.domain.entry import Entry, EntryState
from hivemind.domain.feedback import FlagDismissal
from hivemind.domain.redaction import RedactOutcome
from hivemind.domain.self_move import SelfMove
from hivemind.domain.validation import MAX_REASON_CHARS, InvalidInput, check_text
from hivemind.ports import Credential, EntryNotActiveConflict, Store, UnknownEntry
from hivemind.services.audit import audit_unpins, record_admin_action
from hivemind.services.chain import get_visible_entry
from hivemind.services.errors import EntryNotActive, EntryNotFound, PermissionDenied
from hivemind.services.pins import PinService


class GovernanceService:
    """Withdrawal (SPEC.md §8.1): the author, a successor (ADR 0113) or an admin. A withdrawal
    unpins the entry through the ``PinService`` it is given."""

    def __init__(self, store: Store, pins: PinService) -> None:
        self._store = store
        self._pins = pins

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

    async def withdraw_own(self, credential: Credential, entry_id: str, reason: str) -> Entry:
        """A portal withdrawal (ADR 0095): the caller's own entry only, even for the admin key,
        with a reason, audited with ``via: "portal"``."""
        check_text(reason, "reason", MAX_REASON_CHARS)
        if not reason.strip():
            raise InvalidInput("reason is required")
        entry = await self._visible(credential, entry_id)
        if not credential.owns(entry.author):
            raise PermissionDenied("only the author may withdraw an entry from the agent portal")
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
        (ADR 0192), admin only. The reports themselves stay; a flag filed later stands."""
        if not credential.is_admin:
            raise PermissionDenied("only an admin may dismiss the flags on an entry")
        check_text(reason, "reason", MAX_REASON_CHARS)
        if not reason.strip():
            raise InvalidInput("reason is required")
        entry = await self._visible(credential, entry_id)
        if entry.state is not EntryState.ACTIVE:
            raise EntryNotActive(
                f"entry {entry.id} is {entry.state.value}; only an active memory has flags to dismiss"
            )
        _, stale, wrong = await self._store.feedback_counts(entry.id)
        try:
            dismissal = await self._store.dismiss_flags(entry.id, reason.strip())
        except UnknownEntry as exc:
            raise EntryNotFound(f"unknown entry: {entry.id}") from exc
        await record_admin_action(
            self._store,
            credential,
            AuditAction.ENTRY_DISMISS_FLAGS,
            entry.id,
            {"author": entry.author, "reason": dismissal.reason, "flags": stale + wrong},
        )
        return dismissal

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

    async def _withdraw(self, credential: Credential, entry: Entry, reason: str | None) -> Entry:
        """Withdraw ``entry`` once the caller's right is checked. Callers then run
        ``unpin_withdrawn`` (ADR 0096) after the audit row: its failure propagates but leaves the
        withdrawal in place."""
        if entry.state.value != "active":
            raise EntryNotActive(
                f"entry {entry.id} is already {entry.state.value}; "
                "only active entries can be withdrawn"
            )
        try:
            return await self._store.withdraw_entry(entry.id, reason, by_user=credential.user_id)
        except UnknownEntry as exc:
            raise EntryNotFound(f"unknown entry: {entry.id}") from exc
        except EntryNotActiveConflict as exc:  # a concurrent withdraw won the race
            raise EntryNotActive(str(exc)) from exc
