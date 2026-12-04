"""The status tags, which the keyword index leaves out (ADR 0172)."""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path

from hivemind.domain.entry import EntryDraft, EntryFilters, Kind
from hivemind.domain.tags import STATUS_TAGS, canonical_tags, topic_tags
from hivemind.memstore import MemoryStore
from hivemind.store import migrate as migrate_module

MIGRATION = migrate_module._MIGRATIONS_DIR / "0037.tags-in-keyword-index.sql"


def test_the_migration_excludes_exactly_the_status_tags() -> None:
    """The migration is frozen once shipped, so the Python constant cannot drift from it
    unnoticed: a change to ``STATUS_TAGS`` needs a new migration that replaces the function."""
    sql = Path(MIGRATION).read_text()
    lists = re.findall(r"<> ALL \(ARRAY\[([^\]]*)\]\)", sql)
    assert len(lists) == 2  # the trigger function and the backfill
    for names in lists:
        assert set(re.findall(r"'([^']+)'", names)) == STATUS_TAGS


def test_the_lowercase_migration_lists_exactly_the_status_tags() -> None:
    sql = (migrate_module._MIGRATIONS_DIR / "0038.status-tags-lowercase.sql").read_text()
    lists = re.findall(r"ARRAY\[([^\]]*)\]", sql)
    assert len(lists) == 2  # the trigger function and the backfill
    for names in lists:
        assert set(re.findall(r"'([^']+)'", names)) == STATUS_TAGS


def test_canonical_tags_lowercase_status_tags_only() -> None:
    assert canonical_tags(["Open-Question", "Postgres", "UNVERIFIED", "K8s"]) == (
        "open-question",
        "Postgres",
        "unverified",
        "K8s",
    )


def test_canonical_tags_keep_a_status_tag_once_at_its_first_position() -> None:
    assert canonical_tags(["UNVERIFIED", "pgbouncer", "unverified", "Unverified"]) == (
        "unverified",
        "pgbouncer",
    )


def test_canonical_tags_handle_a_large_list() -> None:
    tags = [
        ("Unverified" if i % 4 == 1 else "unverified") if i % 2 else f"t{i}" for i in range(50_000)
    ]
    result = canonical_tags(tags)
    assert result == ("t0", "unverified", *(f"t{i}" for i in range(2, 50_000, 2)))


def test_canonical_tags_leave_repeated_topic_tags_alone() -> None:
    assert canonical_tags(["Postgres", "Postgres", "postgres"]) == (
        "Postgres",
        "Postgres",
        "postgres",
    )
    assert canonical_tags([]) == ()


def _draft(*tags: str) -> EntryDraft:
    return EntryDraft(kind=Kind.FACT, summary="s", author="a", agent="x", tags=tags)


def test_a_draft_stores_its_status_tags_in_lowercase() -> None:
    assert _draft("Open-Question", "Postgres").tags == ("open-question", "Postgres")


async def test_the_memory_store_keeps_lowercase_status_tags_and_filters_by_any_case() -> None:
    store = MemoryStore()
    entry = await store.create_entry(_draft("Unverified", "Postgres"))
    assert entry.tags == ("unverified", "Postgres")
    found = await store.list_entries(EntryFilters(tags=("UNVERIFIED", "Postgres")))
    assert [e.id for e in found] == [entry.id]
    assert await store.list_entries(EntryFilters(tags=("postgres",))) == []


def test_topic_tags_drop_the_status_tags_and_keep_the_rest_in_order() -> None:
    tags = ["pgbouncer", "unverified", "k8s-upgrade", "dead-end", "security-finding"]
    assert topic_tags(tags) == ["pgbouncer", "k8s-upgrade"]
    assert topic_tags([]) == []
    assert topic_tags(sorted(STATUS_TAGS)) == []


def test_empty_filters_are_equal_and_replace_keeps_canonical_tags() -> None:
    assert EntryFilters() == EntryFilters(tags=())
    filters = dataclasses.replace(EntryFilters(tags=("Unverified",)), kind=Kind.FACT)
    assert filters.tags == ("unverified",)
