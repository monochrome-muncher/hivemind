"""Usage, health and activity aggregates."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol, runtime_checkable

from hivemind.domain.access import Visibility
from hivemind.domain.activity import Activity, FleetActivity
from hivemind.domain.entry import (
    UsageCount,
)
from hivemind.domain.health import Convergence, FleetHealth, NearCopy


@runtime_checkable
class MetricsPort(Protocol):
    """Usage, health and activity aggregates."""

    async def usage_counts(self) -> list[UsageCount]:
        """Entry counts per (scope, kind, importance_source, author, fleet_id, active), every state
        included (ROADMAP §3.3)."""
        ...

    async def fleet_health(self, now: datetime) -> FleetHealth:
        """Fleet health aggregates as of ``now``. Revoked reporters (ADR 0067) and set-aside
        verdicts (ADR 0111) are left out; a flag is a standing ``stale``/``wrong`` row, aged by
        ``updated_at``; one a flag dismissal covers (ADR 0193) is not counted in the flag backlog
        or the orphaned count.

        Observation only, no ranking input. Both adapters must agree."""
        ...

    async def activity(self, since: datetime) -> Activity:
        """Admin activity: per (author, fleet) entry counts, per reporter verdict counts, verdicts
        received per author, and per UTC day the writes (``created_at``) and verdicts
        (``updated_at``) from ``since`` on (quiet days have no row). ``recent`` is ``>= since``.

        Revoked reporters (ADR 0067) and set-aside verdicts (ADR 0111) are left out. Observation
        only. Both adapters must agree."""
        ...

    async def fleet_activity(
        self, fleet_id: str, since: datetime, until: datetime, visibility: Visibility
    ) -> FleetActivity:
        """The portal's fleet chart (ADR 0165): per member of ``fleet_id`` (any status) and UTC day
        from ``since`` up to (not including) ``until``, the memories it wrote (any state, ``created_at``) and the verdicts it gave
        (its latest day, ``updated_at``), both only on entries ``visibility`` can read, in any
        order; quiet days have no row. Ratings follow the rules of the activity view: revoked
        raters (ADR 0067) and set-aside verdicts (ADR 0111) are left out. ``quiet`` counts the
        active members with no row. Observation only. Both adapters must agree."""
        ...

    async def fleet_convergence(self, now: datetime) -> Convergence:
        """Convergence figures as of ``now``: echo rate over a sample of the newest writes,
        dispersion of the busiest tags.

        Bounded work (``ECHO_SAMPLE`` lookups, ``DISPERSION_CAP`` entries per tag and window);
        whole pool; observation only."""
        ...

    async def near_copies(
        self,
        now: datetime,
        fleet_id: str | None,
        limit: int,
        offset: int = 0,
        visibility: Visibility | None = None,
    ) -> list[NearCopy]:
        """The hits behind the echo rate (ADR 0173): of the same newest ``ECHO_SAMPLE`` writes of
        30 days, those still active whose nearest earlier active entry is at cosine >=
        ``ECHO_THRESHOLD``, newest first, then id, each with that entry. A write since withdrawn
        is in the rate's sample but not listed. ``fleet_id`` keeps writes of that fleet (a
        malformed id matches nothing); the earlier entry may be anyone's. Whole pool without
        ``visibility``; with it (ADR 0199) only the rows whose newer AND earlier entry it can
        read, dropped before the paging. Observation only. Both adapters must agree."""
        ...
