"""The status tags, which the keyword index leaves out (ADR 0172)."""

from __future__ import annotations

import re
from pathlib import Path

from hivemind.domain.tags import STATUS_TAGS, topic_tags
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


def test_topic_tags_drop_the_status_tags_and_keep_the_rest_in_order() -> None:
    tags = ["pgbouncer", "unverified", "k8s-upgrade", "dead-end", "security-finding"]
    assert topic_tags(tags) == ["pgbouncer", "k8s-upgrade"]
    assert topic_tags([]) == []
    assert topic_tags(sorted(STATUS_TAGS)) == []
