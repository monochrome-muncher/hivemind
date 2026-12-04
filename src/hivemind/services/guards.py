"""Checks several services make the same way."""

from __future__ import annotations

from hivemind.domain.access import Agent, TrustLevel, UnknownAgent
from hivemind.ports import AgentPort, Credential
from hivemind.services.errors import PermissionDenied


def require_admin(credential: Credential) -> None:
    if not credential.is_admin:
        raise PermissionDenied("this action requires an admin key (ADR 0012)")


DORMANT_AGENT_REFUSAL = "a dormant (untrusted, level 0) agent can do nothing; ask your admin"


def require_own_agent(credential: Credential, action: str, *, allow_dormant: bool = False) -> str:
    """The signed-in agent's name for ``action``; the admin and org keys have none (ADR 0095).
    A dormant (level 0) agent can do nothing (SPEC §12.2) unless ``allow_dormant``."""
    name = credential.agent_name
    if credential.is_admin or credential.is_org or name is None:
        raise PermissionDenied(f"{action} requires an agent key")
    if not allow_dormant and credential.trust_level is TrustLevel.UNTRUSTED:
        raise PermissionDenied(DORMANT_AGENT_REFUSAL)
    return name


async def require_agent(store: AgentPort, name: str) -> Agent:
    agent = await store.get_agent(name)
    if agent is None:
        raise UnknownAgent(f"unknown agent: {name}")
    return agent
