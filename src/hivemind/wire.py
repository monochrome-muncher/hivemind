"""Canonical wire mappers (ADR 0084): domain objects to JSON-ready dicts, no FastAPI or MCP.

``tests/unit/test_wire_contract.py`` pins them field-for-field against the REST models in
``api/schemas/``.
"""

from __future__ import annotations

from hivemind.domain.access import Standing
from hivemind.domain.agent_role import role_hint
from hivemind.domain.entry import Entry
from hivemind.domain.feedback import FeedbackCounts, FeedbackSummary
from hivemind.domain.fleet_phase import FleetPhase
from hivemind.domain.pin import Pin, PinnedEntry
from hivemind.services.chain import EntryLinks
from hivemind.services.search import Hit
from hivemind.services.write import RelatedEntry
from hivemind.services.write_warnings import WriteWarning


def entry_dict(entry: Entry) -> dict[str, object]:
    """``entities_model`` is null when extraction was off or failed."""
    return {
        "id": entry.id,
        "kind": entry.kind.value,
        "summary": entry.summary,
        "author": entry.author,
        "agent": entry.agent,
        "body": entry.body,
        "payload": entry.payload,
        "sources": [{"type": s.type.value, "ref": s.ref} for s in entry.sources],
        "tags": list(entry.tags),
        "importance": entry.importance,
        "importance_source": entry.importance_source.value,
        "scope": entry.scope,
        "fleet_id": entry.fleet_id,
        "state": entry.state.value,
        "superseded_by": entry.superseded_by,
        "withdrawn_reason": entry.withdrawn_reason,
        "withdrawn_at": entry.withdrawn_at.isoformat() if entry.withdrawn_at else None,
        "entities": [{"name": e.name, "kind": e.kind.value} for e in entry.entities],
        "entities_model": entry.entities_model,
        "occurred_at": entry.occurred_at.isoformat(),
        "created_at": entry.created_at.isoformat(),
    }


def list_item_dict(entry: Entry) -> dict[str, object]:
    """A compact ``hive_list`` item: no body, payload, sources or feedback counts (ADR 0098 adds
    them)."""
    return {
        "id": entry.id,
        "kind": entry.kind.value,
        "summary": entry.summary,
        "tags": list(entry.tags),
        "author": entry.author,
        "agent": entry.agent,
        "occurred_at": entry.occurred_at.isoformat(),
        "created_at": entry.created_at.isoformat(),
        "scope": entry.scope,
        "fleet_id": entry.fleet_id,
        "state": entry.state.value,
        "superseded_by": entry.superseded_by,
    }


def round_score(score: float) -> float:
    """A hit's score as shown, 4 significant figures (SPEC §6.1); ranking uses the unrounded
    value."""
    return float(f"{score:.4g}")


def hit_dict(hit: Hit) -> dict[str, object]:
    """A compact search hit, no body (SPEC §6.1); ``feedback`` is left out when all counts are
    zero."""
    out: dict[str, object] = {
        "id": hit.entry_id,
        "kind": hit.kind.value,
        "summary": hit.summary,
        "tags": list(hit.tags),
        "author": hit.author,
        "agent": hit.agent,
        "occurred_at": hit.occurred_at.isoformat(),
        "score": round_score(hit.score),
        "match": hit.match,
        "scope": hit.scope,
        "fleet_id": hit.fleet_id,
    }
    if hit.similarity is not None:  # only when the vector stream found it (SPEC §6.1)
        out["similarity"] = hit.similarity
    if any(hit.feedback):
        out["feedback"] = counts_dict(hit.feedback)
    if hit.last_confirmed_at is not None:  # omitted when there is none (SPEC §4.2)
        out["last_confirmed_at"] = hit.last_confirmed_at.isoformat()
    if hit.contested:  # the evidence fields are omitted when empty (SPEC §6.1)
        out["contested"] = True
    if hit.correction is not None:
        out["correction"] = {
            "verdict": hit.correction.verdict.value,
            "note": hit.correction.note,
            "reporter": hit.correction.reporter,
            "updated_at": hit.correction.updated_at.isoformat(),
        }
    if hit.supersedes:
        out["supersedes"] = hit.supersedes
    if hit.state is not None:
        out["state"] = hit.state.value
    if hit.similar:
        out["similar"] = [
            {"id": m.entry_id, "occurred_at": m.occurred_at.isoformat()} for m in hit.similar
        ]
    if hit.upstream_changed:
        out["upstream_changed"] = [
            {"id": c.id, "change": c.change.value} for c in hit.upstream_changed
        ]
    return out


def related_dict(related: RelatedEntry) -> dict[str, object]:
    """A nearby existing entry in a write's reply (ADR 0052)."""
    entry = related.entry
    return {
        "id": entry.id,
        "kind": entry.kind.value,
        "summary": entry.summary,
        "author": entry.author,
        "scope": entry.scope,
        "fleet_id": entry.fleet_id,
        "occurred_at": entry.occurred_at.isoformat(),
        "similarity": round(related.similarity, 3),
        "tags": list(entry.tags),
        "feedback": counts_dict(related.feedback),
        "same_author": related.same_author,
    }


def warning_dict(warning: WriteWarning) -> dict[str, str]:
    return {"code": warning.code, "message": warning.message}


def link_dict(entry: Entry) -> dict[str, object]:
    """A linked entry on a read (ADR 0057): compact, with its state."""
    return {
        "id": entry.id,
        "kind": entry.kind.value,
        "summary": entry.summary,
        "author": entry.author,
        "state": entry.state.value,
        "fleet_id": entry.fleet_id,
    }


def links_dict(links: EntryLinks) -> dict[str, object]:
    return {
        "see_also": [link_dict(e) for e in links.see_also],
        "linked_from": [link_dict(e) for e in links.linked_from],
    }


def counts_dict(counts: FeedbackCounts) -> dict[str, int]:
    helpful, stale, wrong = counts
    return {"helpful": helpful, "stale": stale, "wrong": wrong}


def feedback_dict(summary: FeedbackSummary) -> dict[str, object]:
    out: dict[str, object] = {
        **counts_dict((summary.helpful, summary.stale, summary.wrong)),
        "recent": [
            {
                "verdict": fb.verdict.value,
                "note": fb.note,
                "reporter": fb.user,
                "updated_at": fb.updated_at.isoformat() if fb.updated_at else None,
            }
            for fb in summary.recent
        ],
    }
    if summary.last_confirmed_at is not None:  # omitted when there is none (SPEC §4.2)
        out["last_confirmed_at"] = summary.last_confirmed_at.isoformat()
    return out


def pin_dict(pin: Pin) -> dict[str, object]:
    return {
        "entry_id": pin.entry_id,
        "fleet_id": pin.fleet_id,
        "pinned_by": pin.pinned_by,
        "pinned_at": pin.pinned_at.isoformat(),
    }


def pinned_dict(pinned: PinnedEntry) -> dict[str, object]:
    return {
        "id": pinned.entry.id,
        "pinned_id": pinned.pin.entry_id,
        "kind": pinned.entry.kind.value,
        "summary": pinned.entry.summary,
        "author": pinned.entry.author,
        "state": pinned.entry.state.value,
        "pinned_by": pinned.pin.pinned_by,
        "pinned_at": pinned.pin.pinned_at.isoformat(),
        "changed_since_pin": pinned.changed_since_pin,
        "change_reason": pinned.change_reason,
    }


def fleet_phase_dict(phase: FleetPhase) -> dict[str, object]:
    """``fleet_phase`` in ``hive_whoami`` and ``hive_pinned``."""
    return {"phase": phase.name.value, "until": phase.until.isoformat(), "hint": phase.hint}


def standing_dict(standing: Standing) -> dict[str, object]:
    """The calling key's standing, as ``hive_whoami`` and ``GET /v1/whoami`` return it (ADR 0030)."""
    out: dict[str, object] = {
        "key_kind": standing.key_kind,
        "name": standing.name,
        "status": standing.status.value if standing.status is not None else None,
        "trust_level": standing.trust_level.value,
        "trust_level_name": standing.trust_level.label,
        "home_fleet_id": standing.home_fleet_id,
        "home_fleet_name": standing.home_fleet_name,
        "can_read": list(standing.can_read),
        "can_write_scopes": list(standing.can_write_scopes),
        "inherits_from": list(standing.inherits_from),
        "key_last_used_at": standing.key_last_used_at.isoformat()
        if standing.key_last_used_at
        else None,
    }
    if standing.fleet_phase is not None:
        out["fleet_phase"] = fleet_phase_dict(standing.fleet_phase)
    if standing.role is not None:
        out["role"] = standing.role.value
        out["role_hint"] = role_hint(standing.role, standing.home_fleet_name)
    return out
