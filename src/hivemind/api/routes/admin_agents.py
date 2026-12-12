"""Admin agent management: create, activate, reject, rekey, update, rename, set the role, revoke,
retire."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends

from hivemind.api.deps import api_error
from hivemind.api.routes.params import (
    API_PREFIX,
    AppDep,
    CredentialDep,
    NameParam,
    require_admin_key,
)
from hivemind.api.schemas import (
    ActivateAgentRequest,
    AdminAgentOut,
    AgentWithRoleOut,
    CreateAgentRequest,
    CreatedAgentOut,
    KeyIssuedOut,
    OffboardingOut,
    OffboardRequest,
    RejectAgentRequest,
    RejectAgentsRequest,
    RejectedAgentsOut,
    RenameAgentRequest,
    RetiredOut,
    RetirePreviewOut,
    RetireRequest,
    SetAgentRoleRequest,
    SuccessionOut,
    UpdateAgentRequest,
)
from hivemind.domain.access import TrustLevel
from hivemind.domain.offboarding import OffboardMode

router = APIRouter(prefix=API_PREFIX, dependencies=[Depends(require_admin_key)])


@router.get("/admin/agents", response_model=list[AdminAgentOut])
async def list_agents(credential: CredentialDep, app: AppDep) -> list[AdminAgentOut]:
    """List registered agents with their key's last use and whether
    they are idle (admin-gated, ADRs 0012, 0110)."""
    agents = await app.services.access_service.list_agents(credential)
    now = datetime.now(UTC)
    return [
        AdminAgentOut.from_admin_agent(a, now=now, idle_days=app.idle_agent_days) for a in agents
    ]


@router.post("/admin/agents", response_model=CreatedAgentOut, status_code=201)
async def create_agent(
    payload: CreateAgentRequest, credential: CredentialDep, app: AppDep
) -> CreatedAgentOut:
    """Register and activate an agent for its owner in one call
    (admin-gated, ADR 0120): the same registration and activation as
    ``POST /v1/agents`` followed by ``activate``, audited the same way.
    The key is returned **once**. An existing name is a 409
    ``name_conflict``; an unknown fleet a 404."""
    agent, key = await app.services.access_service.create_agent(
        payload.name,
        payload.owner_alias,
        TrustLevel(payload.trust_level),
        payload.home_fleet_id,
        credential,
    )
    return CreatedAgentOut(**AgentWithRoleOut.from_agent(agent).model_dump(), key=key)


@router.post("/admin/agents/{name}/activate", response_model=KeyIssuedOut)
async def activate_agent(
    name: NameParam, payload: ActivateAgentRequest, credential: CredentialDep, app: AppDep
) -> KeyIssuedOut:
    """Activate a pending agent (admin-gated, ADR 0012): set trust
    level + home fleet, flip to ``active``, and issue the agent key
    **once** (returned here, never stored again). With ``created_at``, the
    registration time the admin saw, a newer request of the same name is a
    409 ``request_replaced`` (ADR 0202).
    """
    _agent, key = await app.services.access_service.activate(
        name,
        TrustLevel(payload.trust_level),
        payload.home_fleet_id,
        credential,
        created_at=payload.created_at,
    )
    return KeyIssuedOut(key=key)


@router.post("/admin/agents/{name}/key", response_model=KeyIssuedOut)
async def replace_agent_key(
    name: NameParam, credential: CredentialDep, app: AppDep
) -> KeyIssuedOut:
    """Replace an active agent's key (admin-gated, ADR 0108): the old
    key stops working at once and the new one is returned **once**.
    Status, trust level, fleet and memories are untouched. 404 for an
    unknown name, 409 ``invalid_status`` unless the agent is active."""
    key = await app.services.access_service.replace_agent_key(name, credential)
    return KeyIssuedOut(key=key)


@router.patch("/admin/agents/{name}", response_model=AgentWithRoleOut)
async def update_agent(
    name: NameParam, payload: UpdateAgentRequest, credential: CredentialDep, app: AppDep
) -> AgentWithRoleOut:
    """Change an agent's trust level, home fleet and/or owner alias
    (admin-gated, ADRs 0011, 0122 — SPEC §5.1 ``PATCH /v1/admin/agents/{name}``).
    Demotion to ``untrusted`` (level 0) is *dormant* (key still
    valid, no access) — distinct from revocation (ADR 0012).
    Re-parenting never moves the agent's earlier ``fleet``-scoped
    entries (they stay in the fleet they were written into; a fleet
    move, ADR 0112, takes them along).
    """
    if (
        payload.trust_level is None
        and payload.home_fleet_id is None
        and payload.owner_alias is None
    ):
        raise api_error(
            422, "update_required", "supply trust_level, home_fleet_id and/or owner_alias"
        )
    agent = await app.services.access_service.update_agent(
        name,
        credential,
        trust_level=(TrustLevel(payload.trust_level) if payload.trust_level is not None else None),
        home_fleet_id=payload.home_fleet_id,
        owner_alias=payload.owner_alias,
    )
    return AgentWithRoleOut.from_agent(agent)


@router.post("/admin/agents/{name}/rename", response_model=AgentWithRoleOut)
async def rename_agent(
    name: NameParam, payload: RenameAgentRequest, credential: CredentialDep, app: AppDep
) -> AgentWithRoleOut:
    """Give an agent a new name (admin-gated, audited ``agent.rename``,
    ADR 0159): the name is rewritten everywhere it is stored, in one
    transaction, and the agent's key keeps working. Any status. The new
    name is checked as a registration's: 422 ``invalid_input`` when it is
    malformed or reserved, 409 ``name_conflict`` when another agent holds
    it in any case or left it in a rename (the name it leaves is reserved
    too); an agent's own earlier names and a case-only change are allowed.
    The name it already has answers 200 and writes no audit row. 404
    unknown agent."""
    agent = await app.services.access_service.rename_agent(name, payload.name, credential)
    return AgentWithRoleOut.from_agent(agent)


@router.put("/admin/agents/{name}/role", response_model=AgentWithRoleOut)
async def set_agent_role(
    name: NameParam, payload: SetAgentRoleRequest, credential: CredentialDep, app: AppDep
) -> AgentWithRoleOut:
    """Mark an agent as a scout (admin-gated, audited ``agent.role_set``,
    ADR 0144): its ``hive_whoami`` carries a one-line hint to explore. What
    it may read and write is unchanged. A role it already has changes and
    audits nothing. Any status but revoked (pending agents may be marked).
    404 unknown agent, 409 ``invalid_status`` for a revoked agent, 422 an
    unknown role."""
    agent = await app.services.access_service.set_agent_role(name, payload.role, credential)
    return AgentWithRoleOut.from_agent(agent)


@router.delete("/admin/agents/{name}/role", response_model=AgentWithRoleOut)
async def clear_agent_role(
    name: NameParam, credential: CredentialDep, app: AppDep
) -> AgentWithRoleOut:
    """Take an agent's role away (admin-gated, audited ``agent.role_clear``,
    ADR 0144); an agent with no role answers 200 and writes no audit row.
    404 unknown agent."""
    agent = await app.services.access_service.clear_agent_role(name, credential)
    return AgentWithRoleOut.from_agent(agent)


@router.post("/admin/agents/{name}/revoke")
async def revoke_agent(name: NameParam, credential: CredentialDep, app: AppDep) -> None:
    """Revoke an active agent (admin-gated, ADRs 0012, 0028 — SPEC §5.1
    ``POST /v1/admin/agents/{name}/revoke``): the key is dead and the
    status is ``revoked``. The record + name stay reserved. 404 for an
    unknown name, 409 ``invalid_status`` if the agent is already revoked
    or still pending (reject it instead, ADR 0188)."""
    await app.services.access_service.revoke(name, credential)


@router.post("/admin/agents/{name}/reject")
async def reject_agent(
    name: NameParam,
    credential: CredentialDep,
    app: AppDep,
    payload: RejectAgentRequest | None = None,
) -> None:
    """Reject a pending registration (admin-gated, audited ``agent.reject``,
    ADR 0188): the record is deleted, so the name can be registered
    again. 404 for an unknown name, 409 ``request_replaced`` when the optional
    body's ``created_at`` is not the agent's (ADR 0202), 409 ``invalid_status``
    unless the agent is pending (an activation that won the race stands)."""
    created_at = payload.created_at if payload is not None else None
    await app.services.access_service.reject(name, credential, created_at=created_at)


@router.post("/admin/agents/reject", response_model=RejectedAgentsOut)
async def reject_agents(
    payload: RejectAgentsRequest, credential: CredentialDep, app: AppDep
) -> RejectedAgentsOut:
    """Reject up to 100 pending registrations in one call (admin-gated, ADR 0195), each exactly as
    ``POST /v1/admin/agents/{name}/reject`` does, with its own ``agent.reject`` audit row. Answers
    200 with ``rejected`` and ``skipped`` (``not_found``, ``replaced``, ``invalid_status``, or the
    retryable ``fleet_busy``); one name failing does not stop the others. Give ``names``, or
    ``requests`` of name and ``created_at`` to reject only the registrations the admin saw (ADR
    0202). 422 for neither or both, no names, more than 100 or a repeated name."""
    result = await app.services.access_service.reject_many(
        payload.target_names(), credential, created_at=payload.seen_created_at()
    )
    return RejectedAgentsOut.from_result(result)


@router.post(
    "/admin/agents/{name}/retire",
    response_model=RetirePreviewOut | RetiredOut,
)
async def retire_agent(
    name: NameParam, payload: RetireRequest, credential: CredentialDep, app: AppDep
) -> RetirePreviewOut | RetiredOut:
    """Retire an agent in favour of a successor (admin-gated, audited
    ``agent.retire``, ADR 0113): the successor owns every memory the agent
    wrote (reads, supersedes and withdraws them, cannot rate them) and the
    agent is revoked in the same step. ``author`` on the memories stays
    the retired agent. ``dry_run: true`` changes nothing and answers the
    preview (counts that pass over, what the successor would own).
    404 unknown agent, 409 ``invalid_status`` (the successor is not
    active, the agent is pending) / ``succession_refused`` (already
    retired, or a cycle), 422 the same agent twice."""
    successions = app.services.succession_service
    if payload.dry_run:
        preview = await successions.preview(name, payload.successor, credential)
        return RetirePreviewOut.from_preview(preview)
    succession = await successions.retire(name, payload.successor, credential)
    return RetiredOut.model_validate(SuccessionOut.from_succession(succession).model_dump())


@router.get("/admin/successions", response_model=list[SuccessionOut])
async def list_successions(credential: CredentialDep, app: AppDep) -> list[SuccessionOut]:
    """Standing successions, newest first (admin-gated, ADR 0113)."""
    rows = await app.services.succession_service.list_successions(credential)
    return [SuccessionOut.from_succession(s) for s in rows]


@router.post("/admin/successions/{retired}/undo", response_model=SuccessionOut)
async def undo_succession(
    retired: NameParam, credential: CredentialDep, app: AppDep
) -> SuccessionOut:
    """Undo a retirement (admin-gated, audited ``agent.retire_undo``, ADR
    0113): the successor stops owning the memories. The retired agent
    stays revoked; activating it again issues a new key. 404 when no
    succession retires that agent."""
    succession = await app.services.succession_service.undo(retired, credential)
    return SuccessionOut.from_succession(succession)


@router.post("/admin/owners/{alias:path}/offboard", response_model=OffboardingOut)
async def offboard_owner(
    alias: NameParam, payload: OffboardRequest, credential: CredentialDep, app: AppDep
) -> OffboardingOut:
    """Offboard an owner (admin-gated, ADR 0135): ``retire`` hands every one of their agents'
    memories to ``successor`` as ``POST /v1/admin/agents/{name}/retire`` does, ``revoke`` revokes
    them all; pending agents are rejected, revoked and retired ones skipped. The alias matches
    exactly as stored. ``dry_run: true`` answers the plan per agent and changes nothing; otherwise
    everything is applied in one transaction, audited per agent as ``agent.retire`` and
    ``agent.revoke`` with ``offboarded_owner``. 404 ``unknown_owner`` / unknown successor, 409
    ``invalid_status`` (the successor is not active) / ``succession_refused`` (the successor
    belongs to the same owner, or a cycle), 409 ``offboard_changed`` when the agents are no longer planned as the
    request's ``expected_agents`` (required when applying), 422 ``retire`` without or ``revoke`` with a
    successor."""
    offboarding = app.services.offboarding_service
    mode = OffboardMode(payload.mode)
    if payload.dry_run:
        result = await offboarding.preview(alias, mode, payload.successor, credential)
    else:
        result = await offboarding.offboard(
            alias, mode, payload.successor, payload.expected(), credential
        )
    return OffboardingOut.from_offboarding(result)
