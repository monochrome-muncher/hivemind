"""Tags that describe a memory's state rather than its topic (SPEC §6.2, ADR 0172)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

STATUS_TAGS = frozenset(
    {"unverified", "alternative", "open-question", "anomaly", "dead-end", "security-finding"}
)


def topic_tags(tags: Iterable[str]) -> list[str]:
    """``tags`` without the status tags: what the keyword index holds."""
    return [tag for tag in tags if tag not in STATUS_TAGS]


DEFAULT_TAG_DIRECTORY_LIMIT = 100
MAX_TAG_DIRECTORY_LIMIT = 500
OPEN_QUESTION_TAG = "open-question"


@dataclass(frozen=True, slots=True)
class TagCount:
    """One row of the tag directory (ADR 0174): what the active memories under a topic tag look
    like. Counts only; nothing about who wrote them or how helpful they were rated."""

    tag: str
    active: int
    newest: datetime
    flagged: int
    open_questions: int
