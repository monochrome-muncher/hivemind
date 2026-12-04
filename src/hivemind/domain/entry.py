"""Hivemind domain entities (SPEC §4): pure data, no I/O. Identity is a UUID string."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

from hivemind.domain.tags import canonical_tags
from hivemind.domain.validation import (
    MAX_BODY_CHARS,
    MAX_FILTER_VALUE_CHARS,
    MAX_ID_CHARS,
    MAX_SEE_ALSO,
    MAX_SOURCE_REF_CHARS,
    MAX_SOURCES,
    MAX_SUPERSEDES,
    InvalidInput,
    as_utc,
    check_datetime,
    check_filter_values,
    check_id,
    check_no_nul,
    check_payload,
    check_tags,
    check_text,
    utcnow,
)


def new_entry_id() -> str:
    """A fresh entry ID (uuid4, stored as a plain string in the domain)."""
    return str(uuid.uuid4())


# SPEC §4.1: the summary is a short blurb, not a body.
SUMMARY_MAX_CHARS = 280

# Extracted entity names are bounded display strings (ADR 0016).
_ENTITY_NAME_MAX_CHARS = 128

# Embedded-text body budget in whitespace-delimited words, not tokenizer tokens (ADR 0021);
# the one default for ``Settings``, the embedder and the extractor.
DEFAULT_PREFIX_TOKENS = 2000

# A "prefix token" is one run of non-whitespace characters.
_WORD_RE = re.compile(r"\S+")

# Character ceiling beside the word budget (ADR 0040): a body with no whitespace is one "word".
EMBED_BODY_MAX_CHARS = 20_000
# Scales with a raised word budget so the knob is not silently capped.
EMBED_CHARS_PER_PREFIX_TOKEN = 10


def embed_body_char_ceiling(prefix_tokens: int) -> int:
    return max(EMBED_BODY_MAX_CHARS, prefix_tokens * EMBED_CHARS_PER_PREFIX_TOKEN)


class Kind(StrEnum):
    """The category of an entry (SPEC.md §4.1)."""

    FACT = "fact"
    INSIGHT = "insight"
    DECISION = "decision"


class EntryState(StrEnum):
    """Lifecycle state of an entry (SPEC.md §4.1)."""

    ACTIVE = "active"
    SUPERSEDED = "superseded"
    WITHDRAWN = "withdrawn"


class ImportanceSource(StrEnum):
    """How an entry's ``importance`` was set (ROADMAP §4.5), recorded
    server-side so operators can see whether agents set it at all."""

    CALLER = "caller"
    DEFAULT = "default"


class EntityKind(StrEnum):
    """The closed kind vocabulary of an extracted entity (ADR 0016, SPEC
    §13); names are open vocabulary."""

    PERSON = "person"
    ORGANIZATION = "organization"
    SYSTEM = "system"
    SERVICE = "service"
    ARTIFACT = "artifact"
    CONCEPT = "concept"


class SourceType(StrEnum):
    """What a source reference points at."""

    PATH = "path"
    URL = "url"
    SESSION = "session"
    OTHER = "other"


@dataclass(frozen=True, slots=True)
class Source:
    """A provenance pointer to where an entry came from (file, URL, session)."""

    type: SourceType
    ref: str


@dataclass(frozen=True, slots=True)
class ExtractedEntity:
    """A machine-extracted entity facet (ADR 0016); ``name`` is trimmed, non-empty and bounded."""

    name: str
    kind: EntityKind

    def __post_init__(self) -> None:
        name = self.name.strip()
        if not name:
            raise ValueError("entity name must be non-empty")
        if len(name) > _ENTITY_NAME_MAX_CHARS:
            raise ValueError(
                f"entity name must be at most {_ENTITY_NAME_MAX_CHARS} characters (got {len(name)})"
            )
        object.__setattr__(self, "name", name)


@dataclass(frozen=True, slots=True)
class EntryDraft:
    """A write request. ``occurred_at`` (the memory date) is backdatable; the store assigns
    ``created_at``."""

    kind: Kind
    summary: str
    author: str
    agent: str
    body: str | None = None
    payload: dict[str, Any] | None = None
    sources: tuple[Source, ...] = ()
    tags: tuple[str, ...] = ()
    occurred_at: datetime | None = None
    importance: int = 3
    importance_source: ImportanceSource = ImportanceSource.DEFAULT
    scope: str = "org"
    fleet_id: str | None = None
    supersedes: tuple[str, ...] = ()
    # Links to other entries (ADR 0057): stored beside the entry, readable from both ends.
    see_also: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        # Raw strings become enum members: ``matches`` compares by identity.
        object.__setattr__(self, "kind", Kind(self.kind))
        object.__setattr__(self, "importance_source", ImportanceSource(self.importance_source))
        object.__setattr__(self, "tags", canonical_tags(self.tags))
        if not 1 <= self.importance <= 5:
            raise ValueError(f"importance must be 1..5, got {self.importance}")
        if self.importance_source is ImportanceSource.DEFAULT and self.importance != 3:
            raise ValueError(
                "importance_source=default requires the default importance (3), "
                f"got importance={self.importance}"
            )
        if not self.summary.strip():
            raise ValueError("summary must be non-empty")
        if len(self.summary) > SUMMARY_MAX_CHARS:
            raise ValueError(
                f"summary must be at most {SUMMARY_MAX_CHARS} characters (got {len(self.summary)}): "
                "keep one headline and move the details into body"
            )
        if not self.author.strip():
            raise ValueError("author must be non-empty")
        if not self.agent.strip():
            raise ValueError("agent must be non-empty")
        self._validate_bounds()

    def _validate_bounds(self) -> None:
        """NUL and size bounds (ADR 0040), checked before the embedder is called."""
        check_no_nul(self.summary, "summary")
        # author/agent may be a legacy name unbounded before ADR 0040: refuse only NUL.
        check_no_nul(self.author, "author")
        check_no_nul(self.agent, "agent")
        check_datetime(self.occurred_at, "occurred_at")
        check_text(self.body, "body", MAX_BODY_CHARS)
        check_tags(self.tags)
        check_payload(self.payload)
        if len(self.sources) > MAX_SOURCES:
            raise InvalidInput(f"at most {MAX_SOURCES} sources (got {len(self.sources)})")
        for source in self.sources:
            if not source.ref.strip():
                raise InvalidInput("source 'ref' must be a non-blank string")
            check_text(source.ref, "source ref", MAX_SOURCE_REF_CHARS)
        if len(self.supersedes) > MAX_SUPERSEDES:
            raise InvalidInput(f"at most {MAX_SUPERSEDES} supersedes targets")
        for target in self.supersedes:
            check_id(target, "supersedes id")
        if len(self.see_also) > MAX_SEE_ALSO:
            raise InvalidInput(f"at most {MAX_SEE_ALSO} see_also entries")
        for target in self.see_also:
            check_id(target, "see_also id")
        check_text(self.scope, "scope", MAX_ID_CHARS)
        if self.fleet_id is not None:
            check_text(self.fleet_id, "fleet_id", MAX_ID_CHARS)

    def resolved_occurred_at(self) -> datetime:
        """The memory date: the supplied value (naive means UTC) or now, always aware."""
        value = self.occurred_at
        if value is None:
            return utcnow()
        return as_utc(value)


@dataclass(frozen=True, slots=True)
class Entry:
    """A stored unit of memory (SPEC §4.1), immutable (ADR 0001): corrected by supersession or
    withdrawal."""

    id: str
    kind: Kind
    summary: str
    author: str
    agent: str
    occurred_at: datetime
    created_at: datetime
    body: str | None = None
    payload: dict[str, Any] | None = None
    sources: tuple[Source, ...] = ()
    tags: tuple[str, ...] = ()
    importance: int = 3
    importance_source: ImportanceSource = ImportanceSource.DEFAULT
    scope: str = "org"
    fleet_id: str | None = None
    # Set only on what ``create_entry`` returns; ``PgStore`` reads leave it ``None``.
    embedding: tuple[float, ...] | None = None
    embedding_model: str | None = None
    state: EntryState = EntryState.ACTIVE
    superseded_by: str | None = None
    withdrawn_reason: str | None = None
    # Set when an admin wiped the text of this withdrawn memory (ADR 0125).
    redacted_at: datetime | None = None
    # ADR 0098: ``None`` while not withdrawn, or for a withdrawal that predates the column.
    withdrawn_at: datetime | None = None
    # Extracted at write time (ADR 0016, SPEC §13).
    entities: tuple[ExtractedEntity, ...] = ()
    entities_model: str | None = None


@dataclass(frozen=True, slots=True)
class UsageCount:
    """One usage-counter row (ROADMAP §3.3): entries sharing these keys; ``active`` is False for any
    other state."""

    scope: str
    kind: Kind
    importance_source: ImportanceSource
    author: str
    fleet_id: str | None
    active: bool
    count: int


@dataclass(frozen=True, slots=True)
class SearchCount:
    """First-page searches from one home fleet and how many found nothing (ADR 0056);
    ``fleet_id`` is ``None`` for callers without one."""

    fleet_id: str | None
    searches: int
    empty: int
    # Of ``searches``, the explore ones (ADR 0078).
    explore: int = 0


@dataclass(frozen=True, slots=True)
class EntryFilters:
    """Filter set shared by search and list (SPEC §5.3). ``tags`` and ``entities``
    (case-insensitive names) are AND; only active entries match unless ``include_inactive`` or ``state``."""

    kind: Kind | None = None
    tags: tuple[str, ...] = ()
    entities: tuple[str, ...] = ()
    # Internal-only (MetricsService): not a SPEC §5.3 filter; do not expose it without updating
    # SPEC.
    importance_source: ImportanceSource | None = None
    scope: str | None = None
    fleet_id: str | None = None
    author: str | None = None
    # ADR 0113: any of these authors. Set by services for what the caller owns, never from input.
    authors: tuple[str, ...] = ()
    agent: str | None = None
    occurred_from: datetime | None = None
    occurred_to: datetime | None = None
    created_from: datetime | None = None
    created_to: datetime | None = None
    include_inactive: bool = False
    # Exactly this state, whatever ``include_inactive`` says (ADR 0140).
    state: EntryState | None = None
    # At least one stale/wrong report (ADR 0054). ``matches`` ignores it; each store applies it.
    flagged: bool = False
    # Active entries tagged ``unverified`` with no standing confirmation; ``matches`` ignores it
    # (it reads feedback), each store applies it.
    unverified: bool = False
    # Entries the ``reporter`` rated helpful that changed since (ADR 0098); implies inactive
    # entries are listed. ``reporter`` is the (user, agent) feedback key, filled from the
    # credential. ``matches`` only relaxes the state check; each store applies the rest.
    relied_on_changed: bool = False
    reporter: tuple[str, str] | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "tags", canonical_tags(self.tags))

    def validate(self) -> None:
        """Bounds for filters from caller input (ADR 0040). The read and search services validate
        the caller's filters; filters they build themselves skip it, so a legacy stored value never
        fails an internal query."""
        check_filter_values(self.tags, "tags")
        check_filter_values(self.entities, "entities")
        for field, value in (
            ("scope", self.scope),
            ("fleet_id", self.fleet_id),
            ("author", self.author),
            ("agent", self.agent),
        ):
            check_text(value, field, MAX_FILTER_VALUE_CHARS)
        for field, moment in (
            ("occurred_from", self.occurred_from),
            ("occurred_to", self.occurred_to),
            ("created_from", self.created_from),
            ("created_to", self.created_to),
        ):
            check_datetime(moment, field)

    @property
    def required_state(self) -> EntryState | None:
        """The one state entries must be in, or ``None`` when any state is admitted."""
        if self.state is not None:
            return self.state
        if self.include_inactive or self.relied_on_changed:
            return None
        return EntryState.ACTIVE

    @property
    def shows_state(self) -> bool:
        """Whether hits carry their ``state``: the filter can admit inactive entries."""
        return self.state is not None or self.include_inactive

    def admits_state(self, state: EntryState) -> bool:
        required = self.required_state
        return required is None or state is required

    def matches(self, entry: Entry) -> bool:
        """Pure filter evaluation shared by every store adapter."""
        if not self.admits_state(entry.state):
            return False
        if self.kind is not None and entry.kind is not self.kind:
            return False
        if (
            self.importance_source is not None
            and entry.importance_source is not self.importance_source
        ):
            return False
        if self.scope is not None and entry.scope != self.scope:
            return False
        if self.fleet_id is not None and entry.fleet_id != self.fleet_id:
            return False
        if self.author is not None and entry.author != self.author:
            return False
        if self.authors and entry.author not in self.authors:
            return False
        if self.agent is not None and entry.agent != self.agent:
            return False
        if self.occurred_from is not None and entry.occurred_at < self.occurred_from:
            return False
        if self.occurred_to is not None and entry.occurred_at > self.occurred_to:
            return False
        if self.created_from is not None and entry.created_at < self.created_from:
            return False
        if self.created_to is not None and entry.created_at > self.created_to:
            return False
        entry_tags = set(entry.tags)
        if any(tag not in entry_tags for tag in self.tags):
            return False
        if self.entities:
            have = {e.name.lower() for e in entry.entities}
            if any(name.lower() not in have for name in self.entities):
                return False
        return True


def _body_prefix(body: str, prefix_tokens: int) -> str:
    """The first ``prefix_tokens`` words of ``body`` with spacing preserved, cut at a word end (ADR
    0021)."""
    if prefix_tokens < 0:
        raise ValueError(f"prefix_tokens must be non-negative, got {prefix_tokens}")
    cut = 0
    for words, match in enumerate(_WORD_RE.finditer(body), start=1):
        if words > prefix_tokens:
            return body[:cut]
        cut = match.end()
    return body


def embeddable_text(
    summary: str,
    body: str | None,
    prefix_tokens: int = DEFAULT_PREFIX_TOKENS,
) -> str:
    """The text an entry is embedded from (SPEC §7): the summary plus a bounded body prefix
    (ADR 0021). The extractor reads the same text (SPEC §13.1)."""
    text = summary
    if body:
        prefix = _body_prefix(body, prefix_tokens)[: embed_body_char_ceiling(prefix_tokens)]
        text = f"{text}\n{prefix}"
    return text


__all__ = [
    "DEFAULT_PREFIX_TOKENS",
    "EntityKind",
    "Entry",
    "EntryDraft",
    "EntryFilters",
    "EntryState",
    "ExtractedEntity",
    "ImportanceSource",
    "Kind",
    "Source",
    "SourceType",
    "embeddable_text",
    "new_entry_id",
]
