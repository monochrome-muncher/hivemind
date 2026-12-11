"""The near-copy list in the portal (ADRs 0173, 0199): the home fleet's echoes, where the key
reads both memories of a row, for any trust level."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from hivemind.domain.access import TrustLevel
from hivemind.domain.entry import EntryDraft, Kind
from hivemind.ports import Credential
from hivemind.services.metrics import MetricsService
from tests.builders import make_app_with_clock
from tests.fakes import FixedClock, agent_credential, make_client, make_embedder

DEPLOY = "deploys go through kaniko on the shared runner"
ROLLBACK = "rollbacks restore the previous helm release"
SECRET = "the staging database password rotates monthly through vault"


async def _write(app, summary: str, *, author: str, **scope):  # type: ignore[no-untyped-def]
    draft = EntryDraft(kind=Kind.FACT, summary=summary, author=author, agent="a", **scope)
    return await app.store.create_entry(draft, await make_embedder().embed_text(summary))


async def _seeded():  # type: ignore[no-untyped-def]
    clock = FixedClock(datetime.now(UTC) - timedelta(days=5))
    app = make_app_with_clock(clock)
    blue = await app.store.create_fleet("blue")
    red = await app.store.create_fleet("red")
    org = await _write(app, DEPLOY, author="ann")
    clock.advance_days(1)
    await _write(app, ROLLBACK, author="ann")
    clock.advance_days(1)
    visible = await _write(app, DEPLOY, author="cy", scope="fleet", fleet_id=blue.id)
    clock.advance_days(1)
    await _write(app, SECRET, author="bob", scope="self")
    clock.advance_days(1)
    echoes_private = await _write(app, SECRET, author="dee", scope="fleet", fleet_id=blue.id)
    clock.advance_days(1)
    elsewhere = await _write(app, ROLLBACK, author="eve", scope="fleet", fleet_id=red.id)
    return app, clock, blue, red, org, visible, echoes_private, elsewhere


def _reader(blue_id: str | None, level: TrustLevel = TrustLevel.CONTRIBUTOR):  # type: ignore[no-untyped-def]
    return agent_credential("carol", blue_id, level).visibility()


async def test_a_home_fleet_member_reads_the_echoes_written_in_its_home_fleet() -> None:
    app, clock, blue, _red, org, visible, _private, _elsewhere = await _seeded()
    service = MetricsService(app.store, wall_clock=clock)
    rows = await service.home_fleet_near_copies(_reader(blue.id), limit=10)
    assert [(r.newer.id, r.earlier.id) for r in rows] == [(visible.id, org.id)]


async def test_another_fleets_echoes_are_left_out() -> None:
    app, clock, blue, red, _org, _visible, _private, elsewhere = await _seeded()
    service = MetricsService(app.store, wall_clock=clock)
    assert elsewhere.id not in {
        r.newer.id for r in await service.home_fleet_near_copies(_reader(blue.id), limit=10)
    }
    [row] = await service.home_fleet_near_copies(_reader(red.id), limit=10)
    assert row.newer.id == elsewhere.id


@pytest.mark.parametrize("level", [TrustLevel.LURKER, TrustLevel.PRIVILEGED])
async def test_a_row_whose_earlier_entry_the_key_cannot_read_is_left_out(
    level: TrustLevel,
) -> None:
    app, clock, blue, _red, _org, visible, private, _elsewhere = await _seeded()
    service = MetricsService(app.store, wall_clock=clock)
    rows = await service.home_fleet_near_copies(_reader(blue.id, level), limit=10)
    assert [r.newer.id for r in rows] == [visible.id]
    # The admin's list still counts it: only the portal narrows.
    everything = await service.near_copies(fleet_id=blue.id, limit=10)
    assert private.id in {r.newer.id for r in everything}


async def test_paging_counts_only_the_rows_the_key_can_read() -> None:
    app, clock, blue, _red, _org, visible, _private, _elsewhere = await _seeded()
    service = MetricsService(app.store, wall_clock=clock)
    first = await service.home_fleet_near_copies(_reader(blue.id), limit=1)
    assert [r.newer.id for r in first] == [visible.id]
    assert await service.home_fleet_near_copies(_reader(blue.id), limit=1, offset=1) == []


async def test_a_key_without_a_home_fleet_or_a_dormant_one_reads_nothing() -> None:
    app, clock, blue, _red, *_ = await _seeded()
    service = MetricsService(app.store, wall_clock=clock)
    assert (
        await service.home_fleet_near_copies(_reader(None, TrustLevel.PRIVILEGED), limit=10) == []
    )
    assert (
        await service.home_fleet_near_copies(_reader(blue.id, TrustLevel.UNTRUSTED), limit=10) == []
    )


async def test_the_route_answers_a_lurker_with_the_home_fleets_rows_only() -> None:
    app, _clock, blue, _red, org, visible, _private, _elsewhere = await _seeded()
    app.authenticator.add_key(  # type: ignore[attr-defined]
        "key-lurk",
        Credential(
            user_id="lurk",
            agent_name="lurk",
            access_controlled=True,
            trust_level=TrustLevel.LURKER,
            home_fleet_id=blue.id,
        ),
    )
    async with make_client(app) as client:
        resp = await client.get("/v1/portal/near-copies", headers={"X-API-Key": "key-lurk"})
    assert resp.status_code == 200
    [row] = resp.json()
    assert (row["newer"]["id"], row["earlier"]["id"]) == (visible.id, org.id)
    assert row["cosine"] > 0.99
