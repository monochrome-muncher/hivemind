"""The admin console's reads and entry actions (ADR 0080): admin key only."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from hivemind.api.deps import api_error
from hivemind.api.routes.params import (
    API_PREFIX,
    ActorQuery,
    AppDep,
    CredentialDep,
    FlagAgeDays,
    IdQuery,
    NameParam,
    PrometheusDep,
    require_admin_key,
)
from hivemind.api.routes.shared import (
    entry_detail,
    listed_with_counts,
    run_search,
)
from hivemind.api.schemas import (
    ActivityOut,
    AdminEntryOut,
    AdminSearchRequest,
    DismissFlagsRequest,
    EntryOut,
    ExplainedHitOut,
    FeedbackLogItemOut,
    FlagDismissalOut,
    FlaggedEntryOut,
    HitOut,
    MoveToSelfOut,
    MoveToSelfRequest,
    NearCopyOut,
    PinnedOut,
    PinsOut,
    RedactOut,
    RedactRequest,
    RestoreRequest,
    TagCountOut,
    UndoDismissFlagsRequest,
    WithdrawRequest,
)
from hivemind.api.schemas.common import to_utc
from hivemind.domain.entry import EntryFilters, EntryState, Kind
from hivemind.domain.feedback import FeedbackLogFilters, Verdict
from hivemind.domain.tags import DEFAULT_TAG_DIRECTORY_LIMIT, MAX_TAG_DIRECTORY_LIMIT
from hivemind.domain.validation import (
    DEFAULT_PAGE_LIMIT,
    MAX_LIMIT,
    MAX_OFFSET,
)
from hivemind.services.activity import DEFAULT_DAYS, MAX_DAYS, MIN_DAYS

router = APIRouter(prefix=API_PREFIX, dependencies=[Depends(require_admin_key)])


@router.get("/admin/entries", response_model=list[AdminEntryOut])
async def admin_list_entries(
    credential: CredentialDep,
    app: AppDep,
    kind: Annotated[Kind | None, Query()] = None,
    tags: Annotated[list[str] | None, Query()] = None,
    entities: Annotated[list[str] | None, Query()] = None,
    scope: Annotated[str | None, Query()] = None,
    fleet_id: Annotated[str | None, Query()] = None,
    author: Annotated[str | None, Query()] = None,
    agent: Annotated[str | None, Query()] = None,
    occurred_from: Annotated[datetime | None, Query()] = None,
    occurred_to: Annotated[datetime | None, Query()] = None,
    created_from: Annotated[datetime | None, Query()] = None,
    created_to: Annotated[datetime | None, Query()] = None,
    include_inactive: bool = False,
    state: Annotated[EntryState | None, Query()] = None,
    flagged: bool = False,
    unverified: bool = False,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_PAGE_LIMIT,
    offset: Annotated[int | None, Query(ge=0, le=MAX_OFFSET)] = 0,
) -> list[EntryOut]:
    """List/filter entries as the admin sees them (ADR 0080): every
    scope of every fleet, newest first, with the ``GET /v1/entries``
    filters plus ``fleet_id``."""
    filters = EntryFilters(
        kind=kind,
        tags=tuple(tags or ()),
        entities=tuple(entities or ()),
        scope=scope,
        fleet_id=fleet_id,
        author=author,
        agent=agent,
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
        filters,
        limit=limit,
        offset=offset if offset is not None else 0,
        visibility=credential.visibility(),
    )
    return await listed_with_counts(app, entries, AdminEntryOut)


@router.get("/admin/tags", response_model=list[TagCountOut])
async def admin_tags(
    credential: CredentialDep,
    app: AppDep,
    fleet_id: IdQuery = None,
    limit: Annotated[int, Query(ge=1, le=MAX_TAG_DIRECTORY_LIMIT)] = DEFAULT_TAG_DIRECTORY_LIMIT,
) -> list[TagCountOut]:
    """The directory of topic tags over every active memory, optionally of one fleet (ADR 0174):
    per tag the count, the newest memory date, and the flagged and open-question counts, most
    memories first. Status tags are not listed."""
    counts = await app.services.tag_directory_service.directory(
        credential.visibility(), fleet_id=fleet_id, limit=limit
    )
    return [TagCountOut.from_count(c) for c in counts]


@router.get("/admin/entries/{entry_id}", response_model=AdminEntryOut)
async def admin_get_entry(entry_id: str, credential: CredentialDep, app: AppDep) -> EntryOut:
    """One entry with its feedback, links and history always filled
    (ADR 0080): ``GET /v1/entries/{id}?history=true`` for the admin."""
    out = await entry_detail(app, entry_id, credential, history=True, model=AdminEntryOut)
    assert isinstance(out, AdminEntryOut)
    dismissal = await app.services.feedback_service.flag_dismissal(out.id)
    out.flags_dismissed = FlagDismissalOut.from_dismissal(dismissal) if dismissal else None
    return out


@router.post("/admin/search", response_model=list[ExplainedHitOut])
async def admin_search(
    request: AdminSearchRequest,
    credential: CredentialDep,
    app: AppDep,
    prometheus: PrometheusDep,
    response: Response,
) -> list[HitOut]:
    """``POST /v1/search`` for the admin, with a ``fleet_id`` filter
    (ADR 0080). With ``as_agent`` it sees what that agent's own search
    sees (ADR 0136). With ``explain`` each hit carries the parts of its
    score (ADR 0137). Not counted in the search counters (ADR 0056); a
    degraded answer still counts for ``GET /metrics``."""
    searcher = credential
    if request.as_agent is not None:
        searcher = await app.services.access_service.credential_for_agent(
            credential, request.as_agent
        )
    return await run_search(
        app,
        prometheus,
        request,
        searcher,
        response,
        fleet_id=request.fleet_id,
        state=request.state,
        count=False,
        explain=request.explain,
        model=ExplainedHitOut,
    )


@router.post("/admin/entries/{entry_id}/withdraw", response_model=EntryOut)
async def admin_withdraw(
    entry_id: str, request: WithdrawRequest, credential: CredentialDep, app: AppDep
) -> EntryOut:
    """Withdraw an entry as the admin (ADR 0080): the same call as
    ``POST /v1/entries/{id}/withdraw``, audited as ``entry.withdraw``."""
    return EntryOut.from_entry(
        await app.services.governance_service.withdraw(credential, entry_id, request.reason)
    )


@router.post("/admin/entries/{entry_id}/restore", response_model=EntryOut)
async def admin_restore(
    entry_id: str, request: RestoreRequest, credential: CredentialDep, app: AppDep
) -> EntryOut:
    """Put a withdrawn memory back to ``active`` (ADR 0124). The reason
    is required; pins are not restored; 409 for a memory that is not
    withdrawn, was withdrawn by a standing agent cleanup, or would leave
    two current versions in a chain. Audited as ``entry.restore``."""
    return EntryOut.from_entry(
        await app.services.governance_service.restore(credential, entry_id, request.reason)
    )


@router.post("/admin/entries/{entry_id}/dismiss-flags", response_model=FlagDismissalOut)
async def admin_dismiss_flags(
    entry_id: str, request: DismissFlagsRequest, credential: CredentialDep, app: AppDep
) -> FlagDismissalOut:
    """Keep an active memory and take its standing flags out of the flag backlog and the health
    counts (ADR 0193). The reason is required; the reports stay and a flag filed later stands;
    a second dismissal replaces the first; 409 for a memory that is not active. Audited as
    ``entry.dismiss_flags``."""
    return FlagDismissalOut.from_dismissal(
        await app.services.governance_service.dismiss_flags(credential, entry_id, request.reason)
    )


@router.post("/admin/entries/{entry_id}/undo-dismiss-flags", response_model=FlagDismissalOut)
async def admin_undo_dismiss_flags(
    entry_id: str, request: UndoDismissFlagsRequest, credential: CredentialDep, app: AppDep
) -> FlagDismissalOut:
    """Put the flags a dismissal covered back on an active memory's flag backlog and health counts
    (ADR 0203), answering the removed dismissal. The reason is required; ``at`` is the dismissal's
    time the reader saw, and 409 means there is none from that time (reload) or the memory is not
    active. Audited as ``entry.undo_dismiss_flags``."""
    return FlagDismissalOut.from_dismissal(
        await app.services.governance_service.undo_flag_dismissal(
            credential, entry_id, request.reason, request.at
        )
    )


@router.post("/admin/entries/{entry_id}/move-to-self", response_model=MoveToSelfOut)
async def admin_move_to_self(
    entry_id: str, request: MoveToSelfRequest, credential: CredentialDep, app: AppDep
) -> MoveToSelfOut:
    """Move an agent's active fleet memory to its `self` scope (ADR 0145). The reason is required;
    its owners' earlier fleet versions (the author's and those it inherited, ADR 0149) move with it
    and their pins are removed; 409 for a memory that is not an active fleet memory or that
    replaced a fleet memory by anyone else. Audited as
    ``entry.move_to_self``."""
    return MoveToSelfOut.from_move(
        await app.services.governance_service.move_to_self(credential, entry_id, request.reason)
    )


@router.post("/admin/entries/{entry_id}/redact", response_model=RedactOut)
async def admin_redact(
    entry_id: str, request: RedactRequest, credential: CredentialDep, app: AppDep
) -> RedactOut:
    """Wipe a withdrawn memory's text for good (ADR 0125): admin only,
    ``confirm`` is the memory id typed back (422 otherwise). 404 unknown,
    409 active (withdraw it first) or already redacted. Audited as ``entry.redact``;
    the answer counts the feedback notes left to review."""
    return RedactOut.from_outcome(
        await app.services.governance_service.redact(
            credential, entry_id, request.reason, request.confirm
        )
    )


@router.get("/admin/activity", response_model=ActivityOut)
async def admin_activity(
    app: AppDep,
    days: Annotated[int, Query(ge=MIN_DAYS, le=MAX_DAYS)] = DEFAULT_DAYS,
) -> ActivityOut:
    """Who wrote and who reported, per agent, fleet and UTC day over
    the last ``days`` days (ADR 0080). Observation only."""
    return ActivityOut(**await app.services.activity_service.report(days))


@router.get("/admin/feedback", response_model=list[FeedbackLogItemOut])
async def admin_feedback(
    credential: CredentialDep,
    app: AppDep,
    reporter: ActorQuery = None,
    verdict: Annotated[Verdict | None, Query()] = None,
    author: ActorQuery = None,
    fleet_id: IdQuery = None,
    entry_id: IdQuery = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_PAGE_LIMIT,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
) -> list[FeedbackLogItemOut]:
    """Who gave which verdict on which entry, newest first: every
    feedback row of every fleet, each with the entry it rates.
    Observation only, like the activity view."""
    filters = FeedbackLogFilters(
        reporter=reporter,
        verdict=verdict,
        author=author,
        fleet_id=fleet_id,
        entry_id=entry_id,
    )
    items = await app.services.feedback_service.feedback_log(
        credential, filters, limit=limit, offset=offset
    )
    return [FeedbackLogItemOut.from_item(i) for i in items]


@router.get("/admin/flagged", response_model=list[FlaggedEntryOut])
async def admin_flagged(
    credential: CredentialDep,
    app: AppDep,
    fleet_id: IdQuery = None,
    older_than_days: FlagAgeDays = 0,
    orphaned: bool = False,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_PAGE_LIMIT,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
) -> list[FlaggedEntryOut]:
    """The flag backlog (ADR 0093): active entries with a standing
    ``stale`` or ``wrong`` verdict, oldest first flag first, with
    whether the author is still around. ``older_than_days`` keeps
    entries first flagged more than that many days ago; ``orphaned`` keeps
    entries with no owner. Observation only, like the health metrics."""
    items = await app.services.feedback_service.flag_backlog(
        credential,
        fleet_id=fleet_id,
        older_than=timedelta(days=older_than_days),
        orphaned=orphaned,
        limit=limit,
        offset=offset,
    )
    return [FlaggedEntryOut.from_flagged(i) for i in items]


@router.get("/admin/near-copies", response_model=list[NearCopyOut])
async def admin_near_copies(
    app: AppDep,
    fleet_id: IdQuery = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_PAGE_LIMIT,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
) -> list[NearCopyOut]:
    """The writes behind the echo rate (ADR 0173): of the newest 200
    writes of 30 days, those still active with an earlier active entry
    at cosine 0.9 or more, newest first, each with that entry and the
    cosine. ``fleet_id`` keeps writes of one fleet. Observation only,
    like the health metrics."""
    items = await app.services.metrics_service.near_copies(
        fleet_id=fleet_id, limit=limit, offset=offset
    )
    return [NearCopyOut.from_near_copy(i) for i in items]


@router.get("/admin/fleets/{fleet_id}/pins", response_model=PinsOut)
async def admin_fleet_pins(fleet_id: NameParam, credential: CredentialDep, app: AppDep) -> PinsOut:
    """One fleet's pinned entries as the admin sees them: ``GET /v1/pins``
    for any fleet, newest pin first, each with why it changed since it
    was pinned. 404 for a fleet that does not exist."""
    if await app.store.get_fleet(fleet_id) is None:
        raise api_error(404, "not_found", f"unknown fleet: {fleet_id}")
    pinned = await app.services.pin_service.pinned(credential, fleet_id)
    return PinsOut(fleet_id=fleet_id, pins=[PinnedOut.from_pinned(p) for p in pinned])
