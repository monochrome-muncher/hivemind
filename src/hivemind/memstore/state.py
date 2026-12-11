"""The shared base of the in-memory store: its collections, locks and cross-area helpers."""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import datetime

from hivemind.domain.access import (
    Agent,
    AgentStatus,
    Fleet,
    FleetBusy,
    FleetMerged,
    Visibility,
    entry_is_visible,
)
from hivemind.domain.agent_cleanup import AgentCleanupRecord
from hivemind.domain.audit import AuditEvent, AuditRecord
from hivemind.domain.entry import Entry, EntryFilters, EntryState
from hivemind.domain.feedback import (
    Feedback,
    FlagDismissal,
    ReliedOnChange,
    Verdict,
    still_unverified,
)
from hivemind.domain.fleet_merge import DroppedPin, FleetMergeRecord, plan_pin_restore
from hivemind.domain.pin import Pin
from hivemind.domain.succession import Succession
from hivemind.domain.tags import UNVERIFIED_TAG
from hivemind.domain.validation import utcnow
from hivemind.memstore.helpers import copy_entry, count_for, last_confirmed_at


class MemoryState:
    """The in-memory collections and the private helpers the areas share."""

    def __init__(self, clock: Callable[[], datetime] | None = None) -> None:
        self._clock: Callable[[], datetime] = clock or utcnow
        self._lock = threading.RLock()
        self._entries: dict[str, Entry] = {}
        self._feedback: dict[tuple[str, str, str], Feedback] = {}
        # Ratings an admin cleanup set aside -> its id (ADR 0111);
        # Postgres: feedbacks.set_aside_by
        self._set_aside: dict[tuple[str, str, str], str] = {}
        # Entry id -> the latest flag dismissal (ADR 0193); Postgres: flag_dismissals
        self._flag_dismissals: dict[str, FlagDismissal] = {}
        self._withdrawn_at: dict[str, datetime] = {}  # ADR 0098; Postgres: entries.withdrawn_at
        self._fleets: dict[str, Fleet] = {}
        self._agents: dict[str, Agent] = {}
        # The agent's key facts (ADR 0110), kept apart from the agent record
        # and merged only into ``list_agents``, as the real adapter joins them.
        self._key_last_used: dict[str, datetime] = {}
        self._key_locked: dict[str, datetime] = {}
        self._key_created: dict[str, datetime] = {}
        # Names agents left in a rename (ADR 0159) -> the agent's current name, oldest first;
        # Postgres: agent_former_names
        self._former_names: dict[str, str] = {}
        self._audit: list[AuditRecord] = []  # append-only (ADR 0027)
        self._pins: dict[tuple[str, str], Pin] = {}  # (fleet, entry), ADR 0058
        self._successions: dict[str, Succession] = {}  # retired agent, ADR 0113
        self._searches: dict[str | None, tuple[int, int, int]] = {}
        # (from, to) -> when the link was made, insertion-ordered
        self._links: dict[tuple[str, str], datetime] = {}
        # Fleet merges, oldest first, and the entry ids each moved
        self._merges: list[FleetMergeRecord] = []
        self._merge_entries: dict[str, list[str]] = {}
        # Agent cleanups, oldest first
        self._cleanups: list[AgentCleanupRecord] = []

    def _append_audit(self, event: AuditEvent) -> AuditRecord:
        """Append one audit row; the caller holds ``self._lock``."""
        record = AuditRecord(
            id=str(uuid.uuid4()),
            occurred_at=self._clock(),
            actor_kind=event.actor_kind,
            actor=event.actor,
            action=event.action,
            target=event.target,
            detail=dict(event.detail),
        )
        self._audit.append(record)
        return record

    def _drop_key_facts(self, name: str) -> None:
        self._key_last_used.pop(name, None)
        self._key_created.pop(name, None)
        self._key_locked.pop(name, None)

    def _delete_pending(self, name: str) -> Agent:
        """Rejection (ADRs 0188, 0189): the pending record goes, with its key facts, the names it
        left in a rename and its place in fleet merge records."""
        self._drop_key_facts(name)
        self._merges = [
            replace(m, moved_agents=tuple(a for a in m.moved_agents if a != name))
            if name in m.moved_agents
            else m
            for m in self._merges
        ]
        self._former_names = {n: h for n, h in self._former_names.items() if h != name}
        return self._agents.pop(name)

    def _visible(self, entry: Entry, visibility: Visibility | None) -> bool:
        return visibility is None or entry_is_visible(entry, visibility)

    def _live_feedback(self) -> dict[tuple[str, str, str], Feedback]:
        """Feedback rows of non-revoked reporters (ADR 0067) not set aside (ADR 0111). Callers hold
        the lock."""
        revoked = {n for n, a in self._agents.items() if a.status is AgentStatus.REVOKED}
        if not revoked and not self._set_aside:
            return self._feedback
        return {
            k: fb
            for k, fb in self._feedback.items()
            if fb.user not in revoked and k not in self._set_aside
        }

    def _matches(self, entry: Entry, filters: EntryFilters) -> bool:
        """``filters.matches`` plus ``flagged`` (ADR 0054), ``unverified`` and
        ``relied_on_changed`` (ADR 0098), which read feedback rows. Callers hold the lock."""
        if not filters.matches(copy_entry(entry)):
            return False
        if filters.flagged:
            _, stale, wrong = count_for(self._live_feedback(), entry.id)
            if stale + wrong == 0:
                return False
        if filters.unverified and not self._still_unverified(entry):
            return False
        return not filters.relied_on_changed or self._relied_on_changed(entry, filters.reporter)

    def _still_unverified(self, entry: Entry) -> bool:
        """An active entry with the ``unverified`` tag and no confirmation. Callers hold the lock."""
        if entry.state is not EntryState.ACTIVE or UNVERIFIED_TAG not in entry.tags:
            return False
        return still_unverified(entry.tags, last_confirmed_at(self._live_feedback(), entry.id))

    def _relied_on_changed(self, entry: Entry, reporter: tuple[str, str] | None) -> bool:
        """ADR 0098, as PgStore's clause: something changed since the reporter's helpful row.
        Callers hold the lock."""
        if reporter is None:
            return False
        change = self._relied_on_change(entry.id, reporter, count_flags=False)
        return change is not None and (
            change.withdrawn or change.superseded or change.stale + change.wrong > 0
        )

    def _relied_on_change(
        self, entry_id: str, reporter: tuple[str, str], *, count_flags: bool = True
    ) -> ReliedOnChange | None:
        """What changed on ``entry_id`` since the reporter's helpful row: a withdrawal (undated
        counts), another user's successor, another user's newer live stale/wrong reports; ``None``
        without that row. ``count_flags=False`` skips the feedback scan once a withdrawal or
        supersession already qualifies (the filter's yes/no). Callers hold the lock."""
        entry = self._entries.get(entry_id)
        key = (entry_id, *reporter)
        own = self._feedback.get(key)
        if (
            entry is None
            or own is None
            or key in self._set_aside
            or own.verdict is not Verdict.HELPFUL
            or own.updated_at is None
        ):
            return None
        since = own.updated_at
        withdrawn_at = self._withdrawn_at.get(entry_id)
        successor = self._entries.get(entry.superseded_by or "")
        superseded = (
            entry.state is EntryState.SUPERSEDED
            and successor is not None
            and successor.author != reporter[0]
            and successor.created_at > since
        )
        withdrawn = entry.state is EntryState.WITHDRAWN and (
            withdrawn_at is None or withdrawn_at > since
        )
        newer = (
            self._newer_flags(entry_id, reporter[0], since)
            if count_flags or not (superseded or withdrawn)
            else []
        )
        return ReliedOnChange(
            rated_helpful_at=since,
            superseded=superseded,
            withdrawn=withdrawn,
            stale=newer.count(Verdict.STALE),
            wrong=newer.count(Verdict.WRONG),
        )

    def _newer_flags(self, entry_id: str, own_user: str, since: datetime) -> list[Verdict]:
        """The live stale/wrong verdicts other users filed after ``since``. Callers hold the lock."""
        return [
            fb.verdict
            for fb in self._live_feedback().values()
            if fb.entry_id == entry_id
            and fb.verdict is not Verdict.HELPFUL
            and fb.user != own_user
            and fb.updated_at is not None
            and fb.updated_at > since
        ]

    def _inherited(self, name: str) -> tuple[str, ...]:
        """The agents handing down to ``name``, transitively. Callers hold the lock."""
        found: set[str] = set()
        frontier = [name]
        while frontier:
            current = frontier.pop()
            for s in self._successions.values():
                if s.successor == current and s.retired_agent not in found:
                    found.add(s.retired_agent)
                    frontier.append(s.retired_agent)
        return tuple(sorted(found))

    def _refuse_merged(self, fleet_id: str | None) -> None:
        """``FleetMerged`` for a merged fleet (ADR 0107); an unknown id passes, as on Postgres.
        Caller holds the lock."""
        fleet = self._fleets.get(fleet_id) if fleet_id is not None else None
        if fleet is not None and fleet.merged_into is not None:
            target = self._fleets.get(fleet.merged_into)
            raise FleetMerged(fleet.id, fleet.merged_into, target.name if target else None)

    def _refuse_stale_author(self, fleet_id: str | None, author: str) -> None:
        """``FleetBusy`` when a rename (ADR 0159) or a move (ADR 0112) changed the author mid-write.
        Caller holds the lock."""
        agent = self._agents.get(author)
        if agent is None:
            if self._was_renamed(author):
                raise FleetBusy(fleet_id or "", "the agent was renamed during this write; retry")
            return
        if fleet_id is not None and agent.home_fleet_id not in (None, fleet_id):
            raise FleetBusy(
                fleet_id,
                f"the home fleet of {author} changed during this write, retry in a few seconds",
            )

    def _was_renamed(self, author: str) -> bool:
        folded = author.lower()
        return any(n.lower() == folded for n in (*self._agents, *self._former_names))

    def _restore_pins(
        self, fleet_id: str, pins: Sequence[DroppedPin], may_pin: Callable[[Entry], bool]
    ) -> tuple[list[DroppedPin], list[DroppedPin]]:
        """Put ``pins`` back on ``fleet_id`` where the entry is still in the fleet,
        ``may_pin`` accepts it, it is not pinned, and the fleet's cap has room.
        Returns ``(restored, skipped)``. Call with ``self._lock`` held."""
        fits = [
            d
            for d in pins
            if (e := self._entries.get(d.entry_id)) is not None
            and e.fleet_id == fleet_id
            and may_pin(e)
            and (fleet_id, d.entry_id) not in self._pins
        ]
        skipped = [d for d in pins if d not in fits]
        held = [p.pinned_by for (f, _), p in self._pins.items() if f == fleet_id]
        put, over = plan_pin_restore(fits, held)
        skipped.extend(over)
        for d in put:
            self._pins[(fleet_id, d.entry_id)] = Pin(fleet_id, d.entry_id, d.pinned_by, d.pinned_at)
        return list(put), skipped

    async def health_check(self) -> bool:
        """In-memory pool: always healthy (ADR 0019)."""
        return True
