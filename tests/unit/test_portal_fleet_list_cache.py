"""The portal's fleet flag backlog and near-copy list are cached per reader for a minute (ADR
0204): a reload reuses the answer, ``fresh`` reads past it, a withdrawal, restore, move or "Keep
it" drops it, and one reader's answer never reaches another."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from hivemind.domain.access import TrustLevel
from hivemind.domain.feedback import Feedback, Verdict
from hivemind.ports import Credential
from hivemind.services.metrics import MetricsService
from hivemind.services.ttl_cache import FLEET_LIST_TTL
from tests.builders import CAROL_HEADERS, PAT_HEADERS, add_entry, make_app_with_clock, seed_portal
from tests.fakes import FixedClock, agent_credential, make_client

RED_HEADERS = {"X-API-Key": "key-rob"}
FLAGGED = "/v1/portal/fleet-flagged"


async def _flag(app, entry, verdict: Verdict = Verdict.STALE) -> None:  # type: ignore[no-untyped-def]
    when = datetime(2026, 5, 31, tzinfo=UTC)  # before the seeded store's clock
    await app.store.record_feedback(Feedback(entry.id, "zed", "zed", verdict, None, when))


async def _seeded_with_flags():  # type: ignore[no-untyped-def]
    app, blue, red, _mine, in_blue, by_bob, in_red = await seed_portal()
    app.authenticator.add_key(  # type: ignore[attr-defined]
        "key-rob",
        Credential(
            user_id="rob",
            agent_name="rob",
            access_controlled=True,
            trust_level=TrustLevel.CONTRIBUTOR,
            home_fleet_id=red.id,
        ),
    )
    for entry in (in_blue, by_bob, in_red):
        await _flag(app, entry)
    return app, blue, red, in_blue, by_bob, in_red


def _ids(resp) -> list[str]:  # type: ignore[no-untyped-def]
    assert resp.status_code == 200, resp.text
    return [row["id"] for row in resp.json()]


async def test_a_reload_reuses_the_backlog_until_a_fresh_read() -> None:
    app, blue, _red, in_blue, by_bob, _in_red = await _seeded_with_flags()
    async with make_client(app) as client:
        first = await client.get(FLAGGED, headers=CAROL_HEADERS)
        later = await add_entry(app, "blue fleet helm note", scope="fleet", fleet_id=blue.id)
        await _flag(app, later)
        cached = await client.get(FLAGGED, headers=CAROL_HEADERS)
        fresh = await client.get(FLAGGED, params={"fresh": "true"}, headers=CAROL_HEADERS)
        after_fresh = await client.get(FLAGGED, headers=CAROL_HEADERS)
    assert set(_ids(first)) == {in_blue.id, by_bob.id}
    assert _ids(cached) == _ids(first)
    assert later.id in _ids(fresh)
    assert _ids(after_fresh) == _ids(fresh)


async def test_one_readers_cached_backlog_never_reaches_another_fleet() -> None:
    app, _blue, _red, in_blue, by_bob, in_red = await _seeded_with_flags()
    async with make_client(app) as client:
        blue_rows = await client.get(FLAGGED, headers=CAROL_HEADERS)
        red_rows = await client.get(FLAGGED, headers=RED_HEADERS)
        pat_rows = await client.get(FLAGGED, headers=PAT_HEADERS)
    assert set(_ids(blue_rows)) == {in_blue.id, by_bob.id}
    assert _ids(red_rows) == [in_red.id]
    assert set(_ids(pat_rows)) == {in_blue.id, by_bob.id}  # privileged, but blue is its home


async def test_a_portal_withdrawal_drops_the_cached_backlog() -> None:
    app, _blue, _red, in_blue, by_bob, _in_red = await _seeded_with_flags()
    async with make_client(app) as client:
        before = await client.get(FLAGGED, headers=CAROL_HEADERS)
        withdrawn = await client.post(
            f"/v1/portal/entries/{by_bob.id}/withdraw",
            json={"reason": "duplicate"},
            headers=PAT_HEADERS,
        )
        after = await client.get(FLAGGED, headers=CAROL_HEADERS)
    assert withdrawn.status_code == 200, withdrawn.text
    assert by_bob.id in _ids(before)
    assert _ids(after) == [in_blue.id]


async def test_keeping_a_memory_drops_the_cached_backlog() -> None:
    app, _blue, _red, in_blue, by_bob, _in_red = await _seeded_with_flags()
    async with make_client(app) as client:
        await client.get(FLAGGED, headers=CAROL_HEADERS)
        kept = await client.post(
            f"/v1/portal/entries/{by_bob.id}/dismiss-flags",
            json={"reason": "it still holds"},
            headers=PAT_HEADERS,
        )
        after = await client.get(FLAGGED, headers=CAROL_HEADERS)
    assert kept.status_code == 200, kept.text
    assert _ids(after) == [in_blue.id]


async def test_undoing_a_keep_drops_the_cached_backlog() -> None:
    app, _blue, _red, in_blue, by_bob, _in_red = await _seeded_with_flags()
    async with make_client(app) as client:
        kept = await client.post(
            f"/v1/portal/entries/{by_bob.id}/dismiss-flags",
            json={"reason": "it still holds"},
            headers=PAT_HEADERS,
        )
        before = await client.get(FLAGGED, headers=CAROL_HEADERS)
        undone = await client.post(
            f"/v1/portal/entries/{by_bob.id}/undo-dismiss-flags",
            json={"reason": "kept by mistake", "at": kept.json()["at"]},
            headers=PAT_HEADERS,
        )
        after = await client.get(FLAGGED, headers=CAROL_HEADERS)
    assert undone.status_code == 200, undone.text
    assert _ids(before) == [in_blue.id]
    assert set(_ids(after)) == {in_blue.id, by_bob.id}


DEPLOY = "deploys go through kaniko on the shared runner"
ROLLBACK = "rollbacks restore the previous helm release"


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


async def _near_copy_pool():  # type: ignore[no-untyped-def]
    clock = FixedClock(datetime.now(UTC) - timedelta(days=5))
    app = make_app_with_clock(clock)
    blue = await app.store.create_fleet("blue")
    red = await app.store.create_fleet("red")
    for name, level in (("carol", TrustLevel.CONTRIBUTOR), ("pat", TrustLevel.PRIVILEGED)):
        app.authenticator.add_key(  # type: ignore[attr-defined]
            f"key-{name}", agent_credential(name, blue.id, level)
        )

    async def write(summary: str, **scope):  # type: ignore[no-untyped-def]
        clock.advance_days(1)
        return await add_entry(app, summary, **scope)

    await write(DEPLOY, scope="org", author="ann")
    await write(ROLLBACK, scope="org", author="ann")
    in_blue = await write(DEPLOY, scope="fleet", fleet_id=blue.id, author="bob")
    in_red = await write(ROLLBACK, scope="fleet", fleet_id=red.id, author="eve")
    return app, blue, red, in_blue, in_red, write


async def test_the_near_copy_list_is_cached_per_reader_until_the_ttl_passes() -> None:
    app, blue, red, in_blue, in_red, write = await _near_copy_pool()
    clock = Clock()
    service = MetricsService(app.store, clock=clock)
    blue_reader = agent_credential("carol", blue.id, TrustLevel.CONTRIBUTOR).visibility()
    red_reader = agent_credential("rob", red.id, TrustLevel.CONTRIBUTOR).visibility()

    async def newer_ids(reader) -> list[str]:  # type: ignore[no-untyped-def]
        return [r.newer.id for r in await service.home_fleet_near_copies(reader, limit=10)]

    assert await newer_ids(blue_reader) == [in_blue.id]
    assert await newer_ids(red_reader) == [in_red.id]
    later = await write(ROLLBACK, scope="fleet", fleet_id=blue.id, author="bob")
    assert await newer_ids(blue_reader) == [in_blue.id]
    clock.now = FLEET_LIST_TTL
    assert await newer_ids(blue_reader) == [later.id, in_blue.id]
    assert await newer_ids(red_reader) == [in_red.id]


async def test_a_withdrawal_drops_the_cached_near_copies_and_fresh_reads_past_them() -> None:
    app, blue, _red, in_blue, _in_red, write = await _near_copy_pool()
    async with make_client(app) as client:
        before = await client.get("/v1/portal/near-copies", headers=CAROL_HEADERS)
        later = await write(ROLLBACK, scope="fleet", fleet_id=blue.id, author="bob")
        cached = await client.get("/v1/portal/near-copies", headers=CAROL_HEADERS)
        fresh = await client.get(
            "/v1/portal/near-copies", params={"fresh": "true"}, headers=CAROL_HEADERS
        )
        await client.post(
            f"/v1/portal/entries/{later.id}/withdraw",
            json={"reason": "duplicate"},
            headers=PAT_HEADERS,
        )
        after = await client.get("/v1/portal/near-copies", headers=CAROL_HEADERS)

    def newer(resp) -> list[str]:  # type: ignore[no-untyped-def]
        assert resp.status_code == 200, resp.text
        return [row["newer"]["id"] for row in resp.json()]

    assert newer(before) == newer(cached) == [in_blue.id]
    assert newer(fresh) == [later.id, in_blue.id]
    assert newer(after) == [in_blue.id]


async def test_a_failing_cache_drop_never_fails_the_withdrawal() -> None:
    app, _blue, _red, _in_blue, by_bob, _in_red = await _seeded_with_flags()

    def broken() -> None:
        raise RuntimeError("cache drop failed")

    app.services.governance_service.on_change.append(broken)
    async with make_client(app) as client:
        resp = await client.post(
            f"/v1/portal/entries/{by_bob.id}/withdraw",
            json={"reason": "duplicate"},
            headers=PAT_HEADERS,
        )
    assert resp.status_code == 200, resp.text


async def test_a_withdrawal_and_a_redaction_each_drop_the_cached_lists() -> None:
    app, _blue, _red, in_blue, _by_bob, _in_red = await _seeded_with_flags()
    dropped: list[str] = []
    app.services.governance_service.on_change.append(lambda: dropped.append("x"))
    admin = Credential(user_id="admin", is_admin=True)
    await app.services.governance_service.withdraw(admin, in_blue.id, "leaked")
    await app.services.governance_service.redact(admin, in_blue.id, "leaked", in_blue.id)
    assert dropped == ["x", "x"]
