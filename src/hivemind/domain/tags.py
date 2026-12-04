"""Tags that describe a memory's state rather than its topic (SPEC §6.2, ADR 0172)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

UNVERIFIED_TAG = "unverified"
ALTERNATIVE_TAG = "alternative"
OPEN_QUESTION_TAG = "open-question"
ANOMALY_TAG = "anomaly"
DEAD_END_TAG = "dead-end"
SECURITY_FINDING_TAG = "security-finding"

STATUS_TAGS = frozenset(
    {
        UNVERIFIED_TAG,
        ALTERNATIVE_TAG,
        OPEN_QUESTION_TAG,
        ANOMALY_TAG,
        DEAD_END_TAG,
        SECURITY_FINDING_TAG,
    }
)


def canonical_tags(tags: Iterable[str]) -> tuple[str, ...]:
    """``tags`` with each status tag in lowercase, whatever case it was given in (ADR 0175).

    A status tag is kept once, at its first position. Topic tags keep their case and are never
    merged or dropped."""
    canonical: list[str] = []
    seen_status: set[str] = set()
    for tag in tags:
        lowered = tag.lower()
        if lowered in STATUS_TAGS:
            if lowered in seen_status:
                continue
            seen_status.add(lowered)
            tag = lowered
        canonical.append(tag)
    return tuple(canonical)


def topic_tags(tags: Iterable[str]) -> list[str]:
    """``tags`` without the status tags: what the keyword index holds."""
    return [tag for tag in tags if tag not in STATUS_TAGS]


DEFAULT_TAG_DIRECTORY_LIMIT = 100
MAX_TAG_DIRECTORY_LIMIT = 500


@dataclass(frozen=True, slots=True)
class TagCount:
    """One row of the tag directory (ADR 0174): what the active memories under a topic tag look
    like. Counts only; nothing about who wrote them or how helpful they were rated."""

    tag: str
    active: int
    newest: datetime
    flagged: int
    open_questions: int
