"""The tag measurement (``tests/eval/tags.py``, ADR 0172) runs.

On the hash embedder and the in-memory store its numbers mean nothing (the keyword
index is measured on Postgres: ``make measure-tags``), so this pins the machinery: the
variants, the tag stripping, the report and the vocabulary slice's shape.
"""

from __future__ import annotations

import json

import pytest

from hivemind.domain.tags import STATUS_TAGS
from tests.eval.tag_vocabulary import DOMAINS, STATUS_PROBES, fixtures
from tests.eval.tags import (
    NO_TAGS,
    TOPIC_TAGS,
    VARIANTS,
    entries_for,
    measure,
    memory_store,
    report,
    selected_sets,
    to_json,
)
from tests.fakes import make_embedder


def test_without_tags_strips_every_tag_and_with_keeps_them() -> None:
    entries = [("fact", "s", ("a", "unverified"), None)]
    assert entries_for(NO_TAGS, entries) == [("fact", "s", (), None)]
    assert entries_for(TOPIC_TAGS, entries) == entries


def test_the_vocabulary_slice_is_small_and_its_probes_point_at_status_tagged_entries() -> None:
    pooled = fixtures()[0]
    assert 20 <= len(pooled.entries) <= 30 and 10 <= len(pooled.answerable) <= 20
    for probe in STATUS_PROBES:
        _kind, summary, tags, body = pooled.entries[probe.entry]
        assert set(tags) & STATUS_TAGS
        assert not set(probe.query.split()) & set(f"{summary} {body}".lower().split())
    assert [f.name for f in fixtures()[1:]] == [d.name for d in DOMAINS]


async def test_the_pooled_slice_is_measured_both_ways_and_the_report_reads() -> None:
    pooled = fixtures()[0]
    result = await measure(make_embedder(), pooled, memory_store, STATUS_PROBES)
    assert [(r.stream, r.variant) for r in result.rows] == [
        (stream, variant) for variant in VARIANTS for stream in ("hybrid", "keyword")
    ]
    assert all(0.0 <= r.mrr <= 1.0 and r.hit_at_5 <= 1.0 for r in result.rows)
    assert [x.variant for x in result.leaks] == list(VARIANTS)
    text = report(result.rows, result.leaks, "hash")
    assert "topic tags" in text and "Status probes" in text
    assert len(json.loads(to_json(result.rows, result.leaks))["rows"]) == len(result.rows)


def test_the_sets_come_from_a_comma_list() -> None:
    assert selected_sets(None) == ["corpus", "vocabulary"]
    assert selected_sets("vocabulary") == ["vocabulary"]
    with pytest.raises(ValueError, match="corpus and/or vocabulary"):
        selected_sets("all")
