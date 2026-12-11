"""The daily cap on a privileged agent's fleet withdrawals holds under a burst, on Postgres (ADR 0201).

The cap is checked, the memory withdrawn and the audit row written in one locked step, so 40
parallel withdrawals by one key never pass the limit of 20.
"""

from __future__ import annotations

import asyncio

import asyncpg
import httpx
import pytest
from tests.fakes import FakeEmbedder, make_search_config
from tests.pg import ensure_migrated, fetch_rows, reset_tables

from hivemind.api.deps import create_app
from hivemind.api.main import create_app_for_config
from hivemind.config import Settings
from hivemind.domain.access import TrustLevel
from hivemind.domain.fleet_withdraw import FLEET_WITHDRAW_DAILY_LIMIT
from hivemind.store import PgAuthenticator, PgStore
from hivemind.store.keys import _issue_admin

BURST = 2 * FLEET_WITHDRAW_DAILY_LIMIT


class World:
    def __init__(self, client: httpx.AsyncClient, dsn: str, admin: dict[str, str]) -> None:
        self.client = client
        self.dsn = dsn
        self.admin = admin

    async def agent(self, name: str, fleet_id: str, trust: TrustLevel) -> dict[str, str]:
        response = await self.client.post(
            "/v1/admin/agents",
            headers=self.admin,
            json={
                "name": name,
                "owner_alias": "Dana",
                "trust_level": int(trust),
                "home_fleet_id": fleet_id,
            },
        )
        assert response.status_code == 201, response.text
        return {"X-API-Key": response.json()["key"]}

    async def fleet(self, name: str) -> str:
        response = await self.client.post(
            "/v1/admin/fleets", headers=self.admin, json={"name": name}
        )
        assert response.status_code == 201, response.text
        return response.json()["id"]

    async def remember(self, key: dict[str, str], summary: str) -> str:
        response = await self.client.post(
            "/v1/entries",
            headers=key,
            json={"kind": "fact", "summary": summary, "content": summary, "scope": "fleet"},
        )
        assert response.status_code == 201, response.text
        return response.json()["id"]

    async def withdraw(self, key: dict[str, str], entry_id: str) -> httpx.Response:
        return await self.client.post(
            f"/v1/portal/entries/{entry_id}/withdraw", headers=key, json={"reason": "stale"}
        )


@pytest.fixture
async def world():
    settings = Settings()
    dsn = settings.database_url
    await ensure_migrated(dsn, settings.embedding_dim)
    await reset_tables(dsn)
    store, auth = PgStore(dsn), PgAuthenticator(dsn)
    app = create_app_for_config(
        settings,
        store=store,
        embedder=FakeEmbedder(dimension=settings.embedding_dim),
        authenticator=auth,
        search_config=make_search_config(),
    )
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app(app)), base_url="http://t"
    )
    admin = {"X-API-Key": await _issue_admin(dsn, actor="test")}
    try:
        yield World(client, dsn, admin)
    finally:
        await client.aclose()
        await store.close()
        await auth.close()


async def test_a_burst_of_fleet_withdrawals_stops_at_the_daily_cap(world: World) -> None:
    fleet = await world.fleet("blue")
    lead = await world.agent("lead", fleet, TrustLevel.PRIVILEGED)
    dev = await world.agent("scout", fleet, TrustLevel.CONTRIBUTOR)
    ids = [await world.remember(dev, f"fleet memory {n}") for n in range(BURST)]

    responses = await asyncio.gather(*(world.withdraw(lead, entry_id) for entry_id in ids))

    statuses = sorted(r.status_code for r in responses)
    assert statuses == [200] * FLEET_WITHDRAW_DAILY_LIMIT + [429] * FLEET_WITHDRAW_DAILY_LIMIT
    assert {r.json()["error"]["code"] for r in responses if r.status_code == 429} == {
        "fleet_withdraw_limit"
    }
    (withdrawn,) = await fetch_rows(
        world.dsn, "SELECT count(*) AS n FROM entries WHERE state = 'withdrawn'"
    )
    (audited,) = await fetch_rows(
        world.dsn,
        "SELECT count(*) AS n FROM audit_log"
        " WHERE action = 'entry.withdraw' AND detail->>'via' = 'fleet'",
    )
    assert withdrawn["n"] == audited["n"] == FLEET_WITHDRAW_DAILY_LIMIT


async def test_a_stuck_actor_lock_ends_as_fleet_busy(world: World) -> None:
    fleet = await world.fleet("green")
    lead = await world.agent("lead", fleet, TrustLevel.PRIVILEGED)
    dev = await world.agent("scout", fleet, TrustLevel.CONTRIBUTOR)
    entry_id = await world.remember(dev, "fleet memory")

    holder = await asyncpg.connect(world.dsn)
    try:
        async with holder.transaction():
            await holder.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended('hivemind.fleet-withdraw:' || $1, 0))",
                "lead",
            )
            response = await world.withdraw(lead, entry_id)
    finally:
        await holder.close()

    assert response.status_code == 503, response.text
    assert response.json()["error"]["code"] == "fleet_busy"
    (withdrawn,) = await fetch_rows(
        world.dsn, "SELECT count(*) AS n FROM entries WHERE state = 'withdrawn'"
    )
    assert withdrawn["n"] == 0
