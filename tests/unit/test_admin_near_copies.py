"""The near-copy list behind the echo rate (ADR 0173): the service and ``GET /v1/admin/near-copies``."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from hivemind.domain.entry import EntryDraft, Kind
from hivemind.services.metrics import MetricsService
from tests.builders import make_app_with_clock
from tests.fakes import FixedClock, make_client, make_embedder

ADMIN = {"X-API-Key": "key-admin"}
ORG = {"X-API-Key": "key-org"}

DEPLOY = "deploys go through kaniko on the shared runner"
ROLLBACK = "rollbacks restore the previous helm release"


async def _write(app, summary: str, *, author: str = "alice", **scope):  # type: ignore[no-untyped-def]
    draft = EntryDraft(kind=Kind.FACT, summary=summary, author=author, agent="a", **scope)
    return await app.store.create_entry(draft, await make_embedder().embed_text(summary))


async def _seeded():  # type: ignore[no-untyped-def]
    clock = FixedClock(datetime.now(UTC) - timedelta(days=3))
    app = make_app_with_clock(clock)
    blue = await app.store.create_fleet("blue")
    first = await _write(app, DEPLOY, author="ann")
    clock.advance_days(1)
    await _write(app, ROLLBACK, author="bob")
    clock.advance_days(1)
    copy = await _write(app, DEPLOY, author="cy", scope="fleet", fleet_id=blue.id)
    clock.advance_days(1)
    return app, clock, blue, first, copy


async def test_the_service_lists_the_near_copies_newest_first() -> None:
    app, clock, _blue, first, copy = await _seeded()
    service = MetricsService(app.store, wall_clock=clock)
    [found] = await service.near_copies(limit=10)
    assert (found.newer.id, found.earlier.id) == (copy.id, first.id)
    assert found.cosine > 0.99
    assert await service.near_copies(limit=10, offset=1) == []


async def test_the_route_answers_each_near_copy_with_both_memories_and_the_cosine() -> None:
    app, _clock, blue, first, copy = await _seeded()
    async with make_client(app) as client:
        resp = await client.get("/v1/admin/near-copies", headers=ADMIN)
    assert resp.status_code == 200
    [row] = resp.json()
    assert set(row) == {"newer", "earlier", "cosine"}
    assert row["cosine"] > 0.99
    assert row["newer"] == {
        "id": copy.id,
        "summary": DEPLOY,
        "author": "cy",
        "scope": "fleet",
        "fleet_id": blue.id,
        "created_at": copy.created_at.isoformat().replace("+00:00", "Z"),
    }
    assert (row["earlier"]["id"], row["earlier"]["author"], row["earlier"]["fleet_id"]) == (
        first.id,
        "ann",
        None,
    )


async def test_the_route_filters_by_the_fleet_of_the_newer_memory() -> None:
    app, _clock, blue, _first, copy = await _seeded()
    red = await app.store.create_fleet("red")
    async with make_client(app) as client:
        mine = await client.get(
            "/v1/admin/near-copies", params={"fleet_id": blue.id}, headers=ADMIN
        )
        other = await client.get(
            "/v1/admin/near-copies", params={"fleet_id": red.id}, headers=ADMIN
        )
        malformed = await client.get(
            "/v1/admin/near-copies", params={"fleet_id": "not-a-fleet"}, headers=ADMIN
        )
    assert [r["newer"]["id"] for r in mine.json()] == [copy.id]
    assert other.json() == [] and malformed.json() == []


async def test_a_withdrawn_memory_is_no_longer_listed() -> None:
    app, _clock, _blue, _first, copy = await _seeded()
    await app.store.withdraw_entry(copy.id, None, by_user="admin")
    async with make_client(app) as client:
        resp = await client.get("/v1/admin/near-copies", headers=ADMIN)
    assert resp.json() == []


async def test_the_route_bounds_its_page_and_refuses_an_agent_key() -> None:
    app, *_ = await _seeded()
    async with make_client(app) as client:
        none = await client.get("/v1/admin/near-copies", params={"limit": 0}, headers=ADMIN)
        paged = await client.get(
            "/v1/admin/near-copies", params={"limit": 1, "offset": 1}, headers=ADMIN
        )
        denied = await client.get("/v1/admin/near-copies", headers=ORG)
    assert none.status_code == 422
    assert paged.json() == []
    assert denied.status_code == 403
