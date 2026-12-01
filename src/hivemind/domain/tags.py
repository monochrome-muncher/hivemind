"""Tags that describe a memory's state rather than its topic (SPEC §6.2, ADR 0172)."""

from __future__ import annotations

from collections.abc import Iterable

STATUS_TAGS = frozenset(
    {"unverified", "alternative", "open-question", "anomaly", "dead-end", "security-finding"}
)


def topic_tags(tags: Iterable[str]) -> list[str]:
    """``tags`` without the status tags: what the keyword index holds."""
    return [tag for tag in tags if tag not in STATUS_TAGS]
