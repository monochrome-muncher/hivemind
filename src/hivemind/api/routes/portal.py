"""The agent portal's routes (ADR 0095): agent keys only."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response

from hivemind.api.deps import api_error
from hivemind.api.routes.params import (
    API_PREFIX,
    ActorQuery,
    AppDep,
    CredentialDep,
    FlagAgeDays,
    FleetActivityDays,
    IdQuery,
    NameParam,
    PrometheusDep,
    require_agent_key,
)
from hivemind.api.routes.shared import (
    check_cleanup_expectations,
    listed_with_counts,
    pin_entry,
    run_search,
    unpin_entry,
)
from hivemind.api.schemas import (
    AgentCleanupPreviewOut,
    AgentCleanupUndoOut,
    DismissFlagsRequest,
    EntryOut,
    ExplainedHitOut,
    FeedbackLogItemOut,
    FlagDismissalOut,
    FlaggedEntryOut,
    HitOut,
    KeyLockedOut,
    MoveToSelfOut,
    MoveToSelfRequest,
    NearCopyOut,
    PinOut,
    PortalCleanupOut,
    PortalCleanupRecordOut,
    PortalCleanupRequest,
    PortalFleetActivityOut,
    PortalHistoryItemOut,
    PortalReliedOnOut,
    PortalSearchRequest,
    PortalWithdrawRequest,
    TagCountOut,
    UndoDismissFlagsRequest,
    UnpinOut,
)
from hivemind.api.schemas.common import to_utc
from hivemind.domain.entry import EntryFilters, EntryState, Kind
from hivemind.domain.feedback import FeedbackLogFilters, FlaggedEntry, Verdict
from hivemind.domain.tags import DEFAULT_TAG_DIRECTORY_LIMIT, MAX_TAG_DIRECTORY_LIMIT
from hivemind.domain.validation import (
    DEFAULT_PAGE_LIMIT,
    MAX_LIMIT,
    MAX_OFFSET,
    utcnow,
)
from hivemind.services import fleet_activity

router = APIRouter(prefix=API_PREFIX, dependencies=[Depends(require_agent_key)])


@router.get("/portal/entries", response_model=list[EntryOut])
async def portal_list_entries(
    credential: CredentialDep,
    app: AppDep,
    kind: Annotated[Kind | None, Query()] = None,
    tags: Annotated[list[str] | None, Query()] = None,
    entities: Annotated[list[str] | None, Query()] = None,
    scope: Annotated[str | None, Query()] = None,
    fleet_id: IdQuery = None,
    author: ActorQuery = None,
    occurred_from: Annotated[datetime | None, Query()] = None,
    occurred_to: Annotated[datetime | None, Query()] = None,
    created_from: Annotated[datetime | None, Query()] = None,
    created_to: Annotated[datetime | None, Query()] = None,
    include_inactive: bool = False,
    state: Annotated[EntryState | None, Query()] = None,
    flagged: bool = False,
    unverified: bool = False,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_PAGE_LIMIT,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
) -> list[EntryOut]:
    """List what the agent's key can read, newest first (ADR 0095):
    the browsing subset of the ``GET /v1/entries`` filters plus
    ``fleet_id``, so the portal can show the home fleet alone even to a
    privileged agent."""
    filters = EntryFilters(
        kind=kind,
        tags=tuple(tags or ()),
        entities=tuple(entities or ()),
        scope=scope,
        fleet_id=fleet_id,
        author=author,
        occurred_from=to_utc(occurred_from),
        occurred_to=to_utc(occurred_to),
        created_from=to_utc(created_from),
        created_to=to_utc(created_to),
        include_inactive=include_inactive,
        state=state,
        flagged=flagged,
        unverified=unverified,
    )
    entries = await app.services.read_service.list(
        filters, limit=limit, offset=offset, visibility=credential.visibility()
    )
    return await listed_with_counts(app, entries, EntryOut)


@router.get("/portal/tags", response_model=list[TagCountOut])
async def portal_tags(
    credential: CredentialDep,
    app: AppDep,
    limit: Annotated[int, Query(ge=1, le=MAX_TAG_DIRECTORY_LIMIT)] = DEFAULT_TAG_DIRECTORY_LIMIT,
) -> list[TagCountOut]:
    """The directory of topic tags over the active memories the agent's key can read (ADR 0174):
    per tag the count, the newest memory date, and the flagged and open-question counts, most
    memories first. Status tags are not listed; nothing says who wrote what."""
    counts = await app.services.tag_directory_service.directory(
        credential.visibility(), limit=limit
    )
    return [TagCountOut.from_count(c) for c in counts]


@router.post("/portal/search", response_model=list[ExplainedHitOut])
async def portal_search(
    request: PortalSearchRequest,
    credential: CredentialDep,
    app: AppDep,
    prometheus: PrometheusDep,
    response: Response,
) -> list[HitOut]:
    """``POST /v1/search`` for a person holding an agent key (ADR 0095),
    with a ``fleet_id`` filter. Not counted in the search counters, so
    a person browsing does not move the agents' search numbers. With
    ``explain`` each hit carries the parts of its score (ADR 0139)."""
    return await run_search(
        app,
        prometheus,
        request,
        credential,
        response,
        fleet_id=request.fleet_id,
        state=request.state,
        count=False,
        explain=request.explain,
        model=ExplainedHitOut,
    )


@router.get("/portal/feedback", response_model=list[FeedbackLogItemOut])
async def portal_feedback(
    credential: CredentialDep,
    app: AppDep,
    direction: Annotated[Literal["given", "received"], Query()],
    verdict: Annotated[Verdict | None, Query()] = None,
    entry_id: IdQuery = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_PAGE_LIMIT,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
) -> list[FeedbackLogItemOut]:
    """The agent's side of the feedback log (ADR 0095): the verdicts it
    ``given``, or the verdicts its own memories ``received``, newest
    first, on entries its key can read."""
    name = credential.agent_name
    filters = FeedbackLogFilters(
        reporter=name if direction == "given" else None,
        author=name if direction == "received" else None,
        verdict=verdict,
        entry_id=entry_id,
    )
    items = await app.services.feedback_service.feedback_log(
        credential, filters, limit=limit, offset=offset
    )
    return [FeedbackLogItemOut.from_item(i) for i in items]


@router.get("/portal/fleet-feedback", response_model=list[FeedbackLogItemOut])
async def portal_fleet_feedback(
    credential: CredentialDep,
    app: AppDep,
    verdict: Annotated[Verdict | None, Query()] = None,
    entry_id: IdQuery = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_PAGE_LIMIT,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
) -> list[FeedbackLogItemOut]:
    """Every rating on the fleet memories of the key's home fleet, whoever rated and whoever wrote
    them, newest first (ADR 0200). 403 ``forbidden`` below a privileged agent (level 3); empty
    without a home fleet. Agent keys only."""
    items = await app.services.feedback_service.fleet_feedback_log(
        credential,
        FeedbackLogFilters(verdict=verdict, entry_id=entry_id),
        limit=limit,
        offset=offset,
    )
    return [FeedbackLogItemOut.from_item(i) for i in items]


@router.post("/portal/entries/{entry_id}/withdraw", response_model=EntryOut)
async def portal_withdraw(
    entry_id: str, request: PortalWithdrawRequest, credential: CredentialDep, app: AppDep
) -> EntryOut:
    """Withdraw an entry from the portal (ADRs 0095, 0196): the agent's own (contributor and up) or,
    for a privileged agent, a fleet memory of its home fleet, at most 20 a day. A reason is
    required; audited as ``entry.withdraw`` with ``via: "portal"`` or ``"fleet"``."""
    return EntryOut.from_entry(
        await app.services.governance_service.withdraw_from_portal(
            credential, entry_id, request.reason
        )
    )


@router.post("/portal/entries/{entry_id}/dismiss-flags", response_model=FlagDismissalOut)
async def portal_dismiss_flags(
    entry_id: str, request: DismissFlagsRequest, credential: CredentialDep, app: AppDep
) -> FlagDismissalOut:
    """Keep a flagged memory from the portal (ADRs 0095, 0197), as the admin route does (ADR 0193):
    the agent's own or inherited memory (contributor and up) or, for a privileged agent, a fleet
    memory of its home fleet. A reason is required; 409 for a memory that is not active; no daily
    cap. Audited as ``entry.dismiss_flags`` with ``via: "portal"`` or ``"fleet"``."""
    return FlagDismissalOut.from_dismissal(
        await app.services.governance_service.dismiss_flags_from_portal(
            credential, entry_id, request.reason
        )
    )


@router.post("/portal/entries/{entry_id}/undo-dismiss-flags", response_model=FlagDismissalOut)
async def portal_undo_dismiss_flags(
    entry_id: str, request: UndoDismissFlagsRequest, credential: CredentialDep, app: AppDep
) -> FlagDismissalOut:
    """Undo keeping a memory from the portal (ADR 0203) under the gate of keeping it, whoever made
    the dismissal. A reason is required; ``at`` is the dismissal's time the reader saw; 409 for a
    memory that is not active or a dismissal from another time. Audited as
    ``entry.undo_dismiss_flags`` with ``via: "portal"`` or ``"fleet"``."""
    return FlagDismissalOut.from_dismissal(
        await app.services.governance_service.undo_flag_dismissal_from_portal(
            credential, entry_id, request.reason, request.at
        )
    )


@router.get("/portal/entries/{entry_id}/flag-dismissal", response_model=FlagDismissalOut | None)
async def portal_flag_dismissal(
    entry_id: str, credential: CredentialDep, app: AppDep
) -> FlagDismissalOut | None:
    """When and why the flags on a memory were dismissed (ADRs 0193, 0203), or ``null``, for a key
    that may keep the memory: 404 for one it cannot read, 403 for one it may not keep. The data
    plane's entry read does not carry it."""
    dismissal = await app.services.governance_service.flag_dismissal_for_portal(
        credential, entry_id
    )
    return FlagDismissalOut.from_dismissal(dismissal) if dismissal else None


@router.post("/portal/entries/{entry_id}/move-to-self", response_model=MoveToSelfOut)
async def portal_move_to_self(
    entry_id: str, request: MoveToSelfRequest, credential: CredentialDep, app: AppDep
) -> MoveToSelfOut:
    """Move one of the agent's own or inherited fleet memories to `self` from the portal (ADR
    0145), as the admin route does; audited with ``via: "portal"``."""
    return MoveToSelfOut.from_move(
        await app.services.governance_service.move_to_self(
            credential, entry_id, request.reason, via="portal"
        )
    )


def _portal_flagged_row(item: FlaggedEntry) -> FlaggedEntryOut:
    """The shared row with ``orphaned`` off: whether an author is revoked or idle is the admin's
    to see, not a fleet-mate's."""
    return FlaggedEntryOut.from_flagged(replace(item, orphaned=False))


@router.get("/portal/flagged", response_model=list[FlaggedEntryOut])
async def portal_flagged(
    credential: CredentialDep,
    app: AppDep,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_PAGE_LIMIT,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
) -> list[FlaggedEntryOut]:
    """The agent's own and inherited active memories that carry a
    standing ``stale`` or ``wrong`` verdict, oldest flag first (ADR
    0115): ``GET /v1/admin/flagged`` narrowed to what the agent owns,
    on entries its key can read."""
    items = await app.services.feedback_service.flag_backlog(
        credential, own=True, limit=limit, offset=offset
    )
    return [_portal_flagged_row(i) for i in items]


@router.get("/portal/fleet-flagged", response_model=list[FlaggedEntryOut])
async def portal_fleet_flagged(
    credential: CredentialDep,
    app: AppDep,
    older_than_days: FlagAgeDays = 0,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_PAGE_LIMIT,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
    fresh: bool = False,
) -> list[FlaggedEntryOut]:
    """The flag backlog of the key's home fleet's ``fleet`` memories, whoever wrote them (ADR
    0198), oldest flag first; ``older_than_days`` keeps entries first flagged more than that many
    days ago. Any trust level may read it; acting stays with the memory's own rules. Empty when
    the key has no home fleet or reads nothing (level 0). Cached for a minute; ``fresh`` reads
    past the cache (ADR 0204)."""
    items = await app.services.feedback_service.fleet_flag_backlog(
        credential,
        older_than=timedelta(days=older_than_days),
        limit=limit,
        offset=offset,
        fresh=fresh,
    )
    return [_portal_flagged_row(i) for i in items]


@router.get("/portal/relied-on", response_model=list[PortalReliedOnOut])
async def portal_relied_on(
    credential: CredentialDep,
    app: AppDep,
    kind: Annotated[Kind | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_PAGE_LIMIT,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
) -> list[PortalReliedOnOut]:
    """The memories the agent rated helpful that were superseded, withdrawn or flagged since (ADR
    0138): the rows ``GET /v1/entries?relied_on_changed=true`` gives this key (ADR 0098), newest
    memory first, each with its verdict counts and what changed. The successor's id shows only
    if the key can read it. Agent keys only."""
    items = await app.services.read_service.relied_on_changed(
        credential, kind=kind, limit=limit, offset=offset
    )
    rows = await listed_with_counts(app, [i.entry for i in items], EntryOut)
    return [PortalReliedOnOut.from_item(i, r) for i, r in zip(items, rows, strict=True)]


@router.put("/portal/entries/{entry_id}/pin", response_model=PinOut)
async def portal_pin(entry_id: str, credential: CredentialDep, app: AppDep) -> PinOut:
    """Pin an entry from the portal with ``PUT /v1/entries/{id}/pin``'s
    rights, caps and errors (ADR 0116); the audit row says ``via: "portal"``."""
    return await pin_entry(app, credential, entry_id, via="portal")


@router.delete("/portal/entries/{entry_id}/pin", response_model=UnpinOut)
async def portal_unpin(entry_id: str, credential: CredentialDep, app: AppDep) -> UnpinOut:
    """Unpin an entry from the portal (ADR 0116), audited ``via: "portal"``."""
    return await unpin_entry(app, credential, entry_id, via="portal")


@router.post(
    "/portal/cleanup",
    response_model=AgentCleanupPreviewOut | PortalCleanupOut,
)
async def portal_cleanup(
    payload: PortalCleanupRequest, credential: CredentialDep, app: AppDep
) -> AgentCleanupPreviewOut | PortalCleanupOut:
    """The admin agent cleanup for the signed-in agent's own work (ADR
    0118; ``POST /v1/admin/agents/{name}/cleanup`` with the agent fixed to
    the key and no revoke). Withdraws the active memories of every author
    the agent owns written in the window, sets aside its own ratings,
    restores the ``restore_ids`` it superseded; ``dry_run`` first, the
    ``expected_*`` totals on the apply. Audited ``agent.cleanup`` with
    ``via: "portal"``. 403 ``forbidden`` for a dormant (level 0) agent
    (SPEC §12.2)."""
    cleanups = app.services.cleanup_service
    if payload.dry_run:
        preview = await cleanups.preview_own(credential, since=payload.since, until=payload.until)
        return AgentCleanupPreviewOut.from_preview(preview)
    check_cleanup_expectations(payload)
    until = payload.until if payload.until is not None else utcnow()
    outcome = await cleanups.cleanup_own(
        credential,
        since=payload.since,
        until=until,
        restore_ids=payload.restore_ids,
        expected_withdraw=payload.expected_withdraw,
        expected_ratings=payload.expected_ratings,
    )
    return PortalCleanupOut.from_outcome(outcome, since=payload.since, until=until)


@router.get("/portal/cleanups", response_model=list[PortalCleanupRecordOut])
async def portal_cleanups(credential: CredentialDep, app: AppDep) -> list[PortalCleanupRecordOut]:
    """The signed-in agent's cleanups, newest first, the admin's too (ADR
    0118), each with whether the agent can undo it now. 403 ``forbidden``
    for a dormant (level 0) agent (SPEC §12.2)."""
    views = await app.services.cleanup_service.list_own(credential)
    return [PortalCleanupRecordOut.from_view(v) for v in views]


@router.get("/portal/fleet-activity", response_model=PortalFleetActivityOut)
async def portal_fleet_activity(
    credential: CredentialDep,
    app: AppDep,
    days: FleetActivityDays = fleet_activity.DEFAULT_DAYS,
) -> PortalFleetActivityOut:
    """Per agent of the key's home fleet and UTC day, the memories it wrote and the verdicts it
    gave, on entries this key can read (ADR 0165). Activity only: agents by name, never ranked.
    No agents when the key has no home fleet (``fleet_id`` is ``null``) or can read nothing
    (level 0). Agent keys only."""
    report = await app.services.fleet_activity_service.report(credential.visibility(), days)
    return PortalFleetActivityOut(**report)


@router.get("/portal/near-copies", response_model=list[NearCopyOut])
async def portal_near_copies(
    credential: CredentialDep,
    app: AppDep,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_PAGE_LIMIT,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
    fresh: bool = False,
) -> list[NearCopyOut]:
    """The near copies behind the echo rate (ADR 0173) written in the key's
    home fleet, newest first (ADR 0199). A row is listed only when the key
    can read both the new write and the earlier entry it echoes; the rest
    are left out, not masked. Any trust level above dormant may read; none
    without a home fleet. Agent keys only. Cached for a minute; ``fresh``
    reads past the cache (ADR 0204)."""
    items = await app.services.metrics_service.home_fleet_near_copies(
        credential.visibility(), limit=limit, offset=offset, fresh=fresh
    )
    return [NearCopyOut.from_near_copy(i) for i in items]


@router.get("/portal/history", response_model=list[PortalHistoryItemOut])
async def portal_history(
    credential: CredentialDep,
    app: AppDep,
    before: Annotated[UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_PAGE_LIMIT,
) -> list[PortalHistoryItemOut]:
    """What happened to the signed-in agent and to the agents it inherits
    from (ADR 0113), newest first, from the audit log (ADR 0123): its own
    actions and the admin's, the admin as "an admin" with no identity, only
    allowlisted detail, a fleet named only if the key can read it, an entry
    id only if it can still read the entry. ``before`` is the last row's
    ``id`` for the next page. 403 ``forbidden`` for a dormant (level 0)
    agent (SPEC §12.2). Agent keys only."""
    items = await app.services.history_service.list_own(
        credential, before=str(before) if before is not None else None, limit=limit
    )
    return [PortalHistoryItemOut.from_item(i) for i in items]


@router.post("/portal/cleanups/{cleanup_id}/undo", response_model=AgentCleanupUndoOut)
async def portal_undo_cleanup(
    cleanup_id: NameParam, credential: CredentialDep, app: AppDep
) -> AgentCleanupUndoOut:
    """Undo one of the agent's own cleanups (ADR 0118): only the newest
    standing cleanup of the agent, and only one the agent ran itself (403
    for an admin's, 404 for any other agent's, 409 ``cleanup_refused``
    when a newer one stands; also 403 for a dormant, level 0 agent, SPEC
    §12.2). Audited ``agent.cleanup_undo`` with ``via: "portal"``."""
    outcome = await app.services.cleanup_service.undo_own(cleanup_id, credential)
    return AgentCleanupUndoOut.from_outcome(outcome, note=None)


@router.post("/portal/key/lock", response_model=KeyLockedOut)
async def portal_lock_key(credential: CredentialDep, app: AppDep) -> KeyLockedOut:
    """Lock the calling agent's own key ("this key leaked", ADR 0117):
    it fails every request from the next one on, with 401 ``key_locked``,
    until an admin replaces it. The agent stays active; memories, pins,
    ratings, trust and fleet are untouched. 409 ``key_not_locked`` if the key
    was replaced or locked in the meantime. Audited ``agent_key.lock``
    with ``via: "portal"``. Agent keys only."""
    locked = await app.services.access_service.lock_own_key(credential)
    if not locked:  # replaced or locked between the key check and the lock
        raise api_error(
            409, "key_not_locked", "this key was already replaced or locked; nothing changed"
        )
    return KeyLockedOut(key_id=str(credential.key_id))
