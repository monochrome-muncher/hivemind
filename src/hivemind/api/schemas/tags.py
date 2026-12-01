"""The tag directory (ADR 0174): one row per topic tag, counts only."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from hivemind.domain.tags import TagCount


class TagCountOut(BaseModel):
    """A topic tag over the active memories the caller may read: how many, the newest memory date,
    how many carry a stale or wrong report and how many are open questions."""

    tag: str
    active: int
    newest: datetime
    flagged: int
    open_questions: int

    @classmethod
    def from_count(cls, count: TagCount) -> TagCountOut:
        return cls.model_validate(count, from_attributes=True)
