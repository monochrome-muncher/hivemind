"""Agent registration and attributes."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol, runtime_checkable

from hivemind.domain.access import (
    Agent,
    TrustLevel,
)
from hivemind.domain.agent_role import AgentRole


@runtime_checkable
class AgentPort(Protocol):
    """Agent registration and attributes."""

    async def register_agent(
        self, name: str, owner_alias: str | None = None, note: str | None = None
    ) -> Agent:
        """Register idempotently: an existing agent comes back unchanged, a new one is ``pending``
        (level 0, no fleet) and keeps the requester's ``note`` (ADR 0188). A case-only variant of a name returns that agent (ADR 0045), and so
        does a name an agent left in a rename (ADR 0159): ``name`` differs from the one asked for."""
        ...

    async def get_agent(self, name: str) -> Agent | None: ...

    async def list_agents(self) -> list[Agent]: ...

    async def agent_key_last_used(self, name: str) -> datetime | None:
        """When the agent's key last authenticated, to the hour (ADR 0110);
        ``None`` if it never has, or the agent has no key (ADR 0114)."""
        ...

    async def activate_agent(
        self,
        name: str,
        *,
        trust_level: TrustLevel,
        home_fleet_id: str,
        created_at: datetime | None = None,
    ) -> Agent:
        """Atomically flip a pending or revoked agent to ``active`` (ADR 0012, 0028).

        ``created_at``, when given, is the registration time the caller saw: another one is a
        newer request of the same name, and nothing changes (``RequestReplaced``, ADR 0202).
        ``UnknownAgent``; ``InvalidAgentStatus`` if already ``active``; ``FleetMerged`` (ADR
        0107)."""
        ...

    async def revoke_agent(self, name: str) -> Agent:
        """Flip an active agent to ``revoked``; the credential is the ``Authenticator``'s.

        ``UnknownAgent``; ``InvalidAgentStatus`` unless ``active`` (a pending one is rejected, ADR
        0188)."""
        ...

    async def reject_agent(self, name: str, *, created_at: datetime | None = None) -> Agent:
        """Delete a pending agent, returning its record (ADR 0188). It has no key, memories or
        succession; the names it left in a rename are freed with it, so the name can be registered
        again. Nothing else changes: the audit log keeps its rows. ``created_at``, when given, must be
        the registration time the caller saw (ADR 0202). ``UnknownAgent``; ``RequestReplaced``;
        ``InvalidAgentStatus`` unless ``pending``, so an activation that won the race stands."""
        ...

    async def set_agent_trust_level(self, name: str, level: TrustLevel) -> Agent:
        """Change an agent's trust level (ADR 0011). Level 0 is dormant (key valid, no access), not
        revoked (ADR 0012). ``UnknownAgent``."""
        ...

    async def set_agent_home_fleet(self, name: str, fleet_id: str) -> Agent:
        """Re-parent an agent; its earlier ``fleet``-scoped entries stay where written.

        ``UnknownAgent``; ``FleetMerged`` (ADR 0107)."""
        ...

    async def set_agent_owner_alias(self, name: str, owner_alias: str) -> tuple[Agent, Agent]:
        """Set an agent's owner alias, any status (ADR 0122).

        Returns the agent before and after, read under one row lock so the audit ``from`` is the
        value replaced; an equal alias changes nothing. The alias lives only on the agent row.
        ``UnknownAgent``."""
        ...

    async def set_agent_role(self, name: str, role: AgentRole | None) -> tuple[Agent, Agent]:
        """Set an agent's role, or clear it with ``None``, any status (ADR 0144).

        Returns the agent before and after, read under one row lock, so a caller can tell whether
        anything changed; the same role changes nothing. A role is not set on a revoked agent:
        ``InvalidAgentStatus``. ``UnknownAgent``."""
        ...

    async def rename_agent(self, name: str, new_name: str) -> tuple[Agent, Agent]:
        """Rename an agent, any status (ADR 0159); returns the agent before and after.

        One transaction under the agent row's lock rewrites every stored copy of the name (the
        agent, its key, the entries it wrote, its ratings, pins, successions and cleanups) and
        keeps the old name as a former name. The new name is checked as registration checks a name:
        ``AgentNameTaken`` when another agent holds it, in any case, or left it in a rename; its
        own earlier names and a case-only change are allowed, and the same name changes nothing.
        ``UnknownAgent``. An entry or a pin written under the old name after the commit is
        refused as ``FleetBusy`` (retry with the new name)."""
        ...

    async def former_agent_names(self, names: Sequence[str]) -> dict[str, tuple[str, ...]]:
        """The names each of these agents left in a rename (ADR 0159), oldest first, by the agent's
        current name (every asked name is a key); the history follows them (ADR 0123). A
        case-only change leaves none."""
        ...
