"""The append-only audit log."""

from __future__ import annotations

from hivemind.domain.audit import AuditEvent, AuditFilters, AuditRecord
from hivemind.memstore.state import MemoryState


class AuditStore(MemoryState):
    async def record_audit(self, event: AuditEvent) -> AuditRecord:
        with self._lock:
            return self._append_audit(event)

    async def list_audit(self, filters: AuditFilters, limit: int) -> list[AuditRecord]:
        """Matching rows, newest first; insertion order breaks ``occurred_at`` ties."""
        with self._lock:
            ordered = [
                r
                for _, r in sorted(
                    enumerate(self._audit),
                    key=lambda pair: (pair[1].occurred_at, pair[0]),
                    reverse=True,
                )
            ]
            if filters.before is not None:
                ids = [r.id for r in ordered]
                if filters.before not in ids:
                    return []
                cursor = ordered[ids.index(filters.before)]
                if filters.subjects and not AuditFilters(subjects=filters.subjects).matches(cursor):
                    return []  # the cursor row must be about the subject too
                ordered = ordered[ids.index(filters.before) + 1 :]
            return [r for r in ordered if filters.matches(r)][:limit]
