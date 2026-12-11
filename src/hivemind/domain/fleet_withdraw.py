"""What a portal withdrawal may reach (ADR 0196): the contributor floor for an agent's own
memories, and for a fleet-mate's memory the privileged level, the home fleet and a daily cap. No I/O."""

from __future__ import annotations

from datetime import timedelta

from hivemind.domain.access import TrustLevel
from hivemind.domain.entry import Entry

PORTAL_OWN_WITHDRAW_FLOOR = TrustLevel.CONTRIBUTOR
FLEET_WITHDRAW_FLOOR = TrustLevel.PRIVILEGED
FLEET_WITHDRAW_DAILY_LIMIT = 20
FLEET_WITHDRAW_WINDOW = timedelta(hours=24)
FLEET_WITHDRAW_VIA = "fleet"


def may_withdraw_fleet_memory(
    trust_level: TrustLevel, home_fleet_id: str | None, entry: Entry
) -> bool:
    """A privileged agent may withdraw a fleet memory of its home fleet (visibility is checked
    before)."""
    return (
        trust_level >= FLEET_WITHDRAW_FLOOR
        and home_fleet_id is not None
        and entry.scope == "fleet"
        and entry.fleet_id == home_fleet_id
    )
