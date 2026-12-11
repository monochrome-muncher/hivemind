"""What the portal lets an agent do to memories (ADRs 0196, 0197): the contributor floor for its
own memories, and for a fleet-mate's memory the privileged level and the home fleet; a withdrawal
also has a daily cap. No I/O."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from hivemind.domain.access import TrustLevel
from hivemind.domain.entry import Entry

PORTAL_OWN_FLOOR = TrustLevel.CONTRIBUTOR
FLEET_FLOOR = TrustLevel.PRIVILEGED
FLEET_WITHDRAW_DAILY_LIMIT = 20
FLEET_WITHDRAW_WINDOW = timedelta(hours=24)
FLEET_VIA = "fleet"


@dataclass(frozen=True, slots=True)
class FleetWithdrawCap:
    """How many fleet withdrawals ``actor`` (its audit name) may make: at most ``limit`` since
    ``since``."""

    actor: str
    since: datetime
    limit: int


def may_act_on_fleet_memory(
    trust_level: TrustLevel, home_fleet_id: str | None, entry: Entry
) -> bool:
    """A privileged agent may withdraw or keep a fleet memory of its home fleet (visibility is
    checked before)."""
    return (
        trust_level >= FLEET_FLOOR
        and home_fleet_id is not None
        and entry.scope == "fleet"
        and entry.fleet_id == home_fleet_id
    )
