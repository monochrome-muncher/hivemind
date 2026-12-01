"""The gap hint (ADR 0171): a thin ``hive_search`` reply says the hive has a gap, unless a filter
or a later page explains the miss, or the search was keyword-only."""

from __future__ import annotations

import pytest

from hivemind.mcp.app import (
    DEGRADED_NOTE,
    EMPTY_NOTE,
    LOOSE_GAP_NOTE,
    LOOSE_NOTE,
    McpHivemind,
    _search_reply,
    hive_search,
    hive_write,
)
from hivemind.memstore import MemoryStore
from hivemind.services.search import SearchResult
from tests.builders import DEV_MCP, make_mcp_app, mcp_app
from tests.fakes import make_clock, make_search_config

EVERYTHING_IS_LOOSE = 0.999


async def _app_with_billing_entry(*, close_match_similarity: float = 0.65) -> McpHivemind:
    clock = make_clock()
    config = make_search_config(close_match_similarity=close_match_similarity)
    app = mcp_app(MemoryStore(clock), DEV_MCP, clock, config=config)
    await hive_write(app, kind="fact", summary="billing nodes build with node 22", tags=["billing"])
    return app


async def test_an_empty_unfiltered_search_says_it_is_a_gap() -> None:
    reply = await hive_search(make_mcp_app(), query="anything at all")
    assert reply["count"] == 0
    assert reply["note"] == EMPTY_NOTE
    assert "closest" not in reply


async def test_include_inactive_does_not_narrow_the_search() -> None:
    reply = await hive_search(make_mcp_app(), query="anything", include_inactive=True)
    assert reply["note"] == EMPTY_NOTE


@pytest.mark.parametrize(
    "narrowing",
    [
        {"kind": "decision"},
        {"tags": ["nope"]},
        {"entities": ["nobody"]},
        {"scope": "org"},
        {"author": "somebody"},
        {"agent": "someone"},
        {"occurred_from": "2030-01-01T00:00:00Z"},
        {"occurred_to": "2000-01-01T00:00:00Z"},
        {"created_from": "2030-01-01T00:00:00Z"},
        {"created_to": "2000-01-01T00:00:00Z"},
        {"flagged": True},
    ],
)
async def test_an_empty_search_a_filter_narrowed_gets_no_hint(narrowing: dict[str, object]) -> None:
    reply = await hive_search(make_mcp_app(), query="anything", **narrowing)  # type: ignore[arg-type]
    assert reply["count"] == 0
    assert "note" not in reply


async def test_an_empty_later_page_is_not_a_gap() -> None:
    app = await _app_with_billing_entry()
    reply = await hive_search(app, query="billing nodes", offset=40)
    assert reply["count"] == 0
    assert "note" not in reply


async def test_explore_searches_get_the_hint_like_any_other() -> None:
    reply = await hive_search(make_mcp_app(), query="anything", explore=True)
    assert reply["note"] == EMPTY_NOTE


async def test_close_hits_carry_no_note() -> None:
    app = await _app_with_billing_entry()
    reply = await hive_search(app, query="billing nodes build with node 22")
    assert reply["count"] == 1
    assert "note" not in reply


async def test_loose_hits_add_the_gap_advice_when_nothing_narrowed_the_search() -> None:
    app = await _app_with_billing_entry(close_match_similarity=EVERYTHING_IS_LOOSE)
    reply = await hive_search(app, query="billing nodes")
    assert reply["count"] == 1
    assert (reply["closest"], reply["note"]) == ("loose", LOOSE_GAP_NOTE)


async def test_loose_hits_under_a_filter_keep_the_plain_loose_note() -> None:
    app = await _app_with_billing_entry(close_match_similarity=EVERYTHING_IS_LOOSE)
    reply = await hive_search(app, query="billing nodes", tags=["billing"])
    assert reply["note"] == LOOSE_NOTE


async def test_a_degraded_empty_search_keeps_only_its_own_note() -> None:
    reply = _search_reply(make_mcp_app(), SearchResult([], degraded=True), may_mark_gap=True)
    assert reply["note"] == DEGRADED_NOTE
