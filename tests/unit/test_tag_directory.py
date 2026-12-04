"""The tag directory (ADR 0174): ``GET /v1/admin/tags`` and ``GET /v1/portal/tags``."""

from __future__ import annotations

import pytest

from hivemind.domain.access import TrustLevel, Visibility
from hivemind.domain.entry import EntryFilters
from hivemind.domain.feedback import Feedback, Verdict
from hivemind.domain.tags import MAX_TAG_DIRECTORY_LIMIT
from hivemind.domain.validation import InvalidInput
from hivemind.services.tag_directory import TagDirectoryService
from tests.builders import ADMIN_HEADERS, CAROL_HEADERS, PAT_HEADERS, add_entry, seed_portal
from tests.fakes import FIXED_NOW, make_client


async def _seed():  # type: ignore[no-untyped-def]
    app, blue, red, *_ = await seed_portal()
    await add_entry(app, "pg tuning", tags=("postgres", "tuning"))
    await add_entry(app, "pg open", tags=("postgres", "open-question", "unverified"))
    await add_entry(app, "blue deploy", scope="fleet", fleet_id=blue.id, tags=("deploy",))
    await add_entry(
        app, "red deploy", scope="fleet", fleet_id=red.id, author="bob", tags=("deploy", "red-only")
    )
    await add_entry(app, "private", scope="self", author="bob", tags=("bob-secret",))
    return app, blue, red


def _by_tag(response) -> dict[str, dict]:  # type: ignore[no-untyped-def,type-arg]
    assert response.status_code == 200, response.text
    return {row["tag"]: row for row in response.json()}


async def test_the_admin_directory_covers_every_memory_and_filters_by_fleet() -> None:
    app, _, red = await _seed()
    async with make_client(app) as client:
        everything = await client.get("/v1/admin/tags", headers=ADMIN_HEADERS)
        in_red = await client.get(
            "/v1/admin/tags", params={"fleet_id": red.id}, headers=ADMIN_HEADERS
        )
    rows = everything.json()
    assert [r["tag"] for r in rows[:2]] == ["deploy", "postgres"]
    assert {"bob-secret", "red-only", "tuning"} <= {r["tag"] for r in rows}
    assert not {"open-question", "unverified"} & {r["tag"] for r in rows}
    postgres = _by_tag(everything)["postgres"]
    assert postgres["active"] == 2 and postgres["open_questions"] == 1 and postgres["flagged"] == 0
    assert set(postgres) == {"tag", "active", "newest", "flagged", "open_questions"}
    assert {r["tag"] for r in in_red.json()} == {"deploy", "red-only"}


async def test_an_agent_directory_follows_what_its_key_can_read() -> None:
    app, *_ = await _seed()
    async with make_client(app) as client:
        carol = _by_tag(await client.get("/v1/portal/tags", headers=CAROL_HEADERS))
        pat = _by_tag(await client.get("/v1/portal/tags", headers=PAT_HEADERS))
    assert "red-only" not in carol and "bob-secret" not in carol
    assert carol["deploy"]["active"] == 1
    assert pat["deploy"]["active"] == 2 and "red-only" in pat and "bob-secret" not in pat


async def test_flagged_counts_the_memories_the_list_filter_flagged_keeps() -> None:
    app, *_ = await _seed()
    entry = (await app.store.list_entries(EntryFilters(tags=("tuning",))))[0]
    await app.store.record_feedback(Feedback(entry.id, "u", "a", Verdict.STALE, None, FIXED_NOW))
    async with make_client(app) as client:
        rows = _by_tag(await client.get("/v1/portal/tags", headers=CAROL_HEADERS))
    assert rows["tuning"]["flagged"] == 1 and rows["postgres"]["flagged"] == 1


async def test_the_limit_caps_the_rows_and_bad_values_are_refused() -> None:
    app, *_ = await _seed()
    async with make_client(app) as client:
        one = await client.get("/v1/admin/tags", params={"limit": 1}, headers=ADMIN_HEADERS)
        zero = await client.get("/v1/admin/tags", params={"limit": 0}, headers=ADMIN_HEADERS)
        huge = await client.get(
            "/v1/portal/tags",
            params={"limit": MAX_TAG_DIRECTORY_LIMIT + 1},
            headers=CAROL_HEADERS,
        )
        long_fleet = await client.get(
            "/v1/admin/tags", params={"fleet_id": "x" * 65}, headers=ADMIN_HEADERS
        )
        no_fleet = await client.get(
            "/v1/admin/tags", params={"fleet_id": "not-a-fleet"}, headers=ADMIN_HEADERS
        )
    assert [r["tag"] for r in one.json()] == ["deploy"]
    assert (zero.status_code, huge.status_code, long_fleet.status_code) == (422, 422, 422)
    assert no_fleet.json() == []


async def test_the_service_refuses_a_limit_outside_its_bounds() -> None:
    app, *_ = await _seed()
    visibility = Visibility(TrustLevel.CONTRIBUTOR, "carol")
    for limit in (0, MAX_TAG_DIRECTORY_LIMIT + 1):
        with pytest.raises(InvalidInput):
            await app.services.tag_directory_service.directory(visibility, limit=limit)


async def test_the_directory_is_cached_for_a_while_and_dropped_on_invalidate() -> None:
    app, *_ = await _seed()
    service = app.services.tag_directory_service
    visibility = Visibility(TrustLevel.CONTRIBUTOR, "carol")
    before = await service.directory(visibility)
    await add_entry(app, "later", tags=("brand-new",))
    assert await service.directory(visibility) == before
    service.invalidate()
    assert "brand-new" in {r.tag for r in await service.directory(visibility)}


async def test_the_cache_expires_after_its_ttl_and_is_kept_per_reader() -> None:
    app, *_ = await _seed()
    now = [0.0]
    service = TagDirectoryService(app.store, ttl=10.0, clock=lambda: now[0])
    carol = Visibility(TrustLevel.CONTRIBUTOR, "carol")
    admin = Visibility(TrustLevel.PRIVILEGED, "admin", is_admin=True)
    narrow = await service.directory(carol, limit=1)
    wide = await service.directory(carol)
    assert len(narrow) == 1 and len(wide) > 1
    assert {r.tag for r in await service.directory(admin)} > {r.tag for r in wide}
    await add_entry(app, "later", tags=("brand-new",))
    assert await service.directory(carol) == wide
    now[0] = 11.0
    assert "brand-new" in {r.tag for r in await service.directory(carol)}


async def test_a_reader_varying_the_limit_scans_the_store_once() -> None:
    app, *_ = await _seed()
    scans: list[int] = []
    store_directory = app.store.tag_directory

    async def counted(limit: int, **kwargs):  # type: ignore[no-untyped-def]
        scans.append(limit)
        return await store_directory(limit, **kwargs)

    app.store.tag_directory = counted
    service = TagDirectoryService(app.store)
    carol = Visibility(TrustLevel.CONTRIBUTOR, "carol")
    full = await service.directory(carol, limit=MAX_TAG_DIRECTORY_LIMIT)
    for limit in (1, 2, 3, MAX_TAG_DIRECTORY_LIMIT):
        assert await service.directory(carol, limit=limit) == full[:limit]
    assert scans == [MAX_TAG_DIRECTORY_LIMIT]
