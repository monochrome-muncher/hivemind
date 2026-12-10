"""The agent portal's key request (ADR 0188): the one ``/v1/portal`` route that takes no key.

It sits in its own module because every other portal route requires an agent key. The route stays
reachable only where the portal is, behind the internal ingress (ADR 0095).
"""

from __future__ import annotations

from fastapi import APIRouter, Response

from hivemind.api.routes.params import API_PREFIX, AppDep
from hivemind.api.schemas import PortalRegisteredOut, PortalRegisterRequest

router = APIRouter(prefix=API_PREFIX)


@router.post("/portal/register", response_model=PortalRegisteredOut, status_code=201)
async def request_agent_key(
    payload: PortalRegisterRequest, app: AppDep, response: Response
) -> PortalRegisteredOut:
    """Ask for an agent key (ADR 0188). Needs no key and answers none: it creates the ``pending``
    agent an org-key registration creates, audited ``agent.register`` with ``via: portal``, and the
    admin activates it and hands the key over. The same name by the same ``owner_alias`` answers
    200 with the current status; a name held by another alias is a 409 ``name_conflict`` that says
    nothing more."""
    registration = await app.services.access_service.request_key(
        payload.name, payload.owner_alias, payload.note
    )
    if registration.already_registered:
        response.status_code = 200
    agent = registration.agent
    return PortalRegisteredOut(
        name=agent.name,
        status=agent.status.value,
        already_registered=registration.already_registered,
    )
