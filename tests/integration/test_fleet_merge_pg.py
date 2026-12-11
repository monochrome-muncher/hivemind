"""Fleet merge on real Postgres (ADR 0107): the race with in-flight writes,
undo after post-merge writes, and an agent reading its old fleet's entries
with the same key. Skips when Postgres is down, like the rest of the suite."""

from __future__ import annotations

import asyncio

import asyncpg
import pytest
from tests.pg import fleet_draft, pg_surface, wait_until_blocked

from hivemind.config import Settings
from hivemind.domain.access import FleetBusy, FleetMerged, TrustLevel
from hivemind.domain.audit import AuditFilters
from hivemind.domain.entry import EntryDraft, Kind
from hivemind.domain.fleet_merge import FleetMergeRefused
from hivemind.mcp.app import hive_get, hive_list, hive_whoami, hive_write
from hivemind.services.access import AccessService
from hivemind.services.fleet_merge import FleetMergeService
from hivemind.store.keys import _issue_admin
from hivemind.store.pgstore import fleet_guards
from hivemind.store.pgstore import fleet_merge as fleet_merge_sql


async def _count(dsn: str, fleet_id: str) -> int:
    conn = await asyncpg.connect(dsn)
    try:
        return int(
            await conn.fetchval("SELECT count(*) FROM entries WHERE fleet_id = $1", fleet_id)
        )
    finally:
        await conn.close()


async def test_a_write_that_resolved_the_source_before_the_merge_cannot_land_in_it(pool) -> None:
    dsn, store, _ = pool
    source, target = (await store.create_fleet("a")).id, (await store.create_fleet("b")).id
    stale = fleet_draft(source, "resolved before the merge")  # the draft names the source fleet

    await store.merge_fleets(source, target_fleet_id=target, merged_by="admin:1")

    with pytest.raises(FleetMerged) as refused:
        await store.create_entry(stale, None)
    assert (refused.value.target_id, refused.value.target_name) == (target, "b")
    assert await _count(dsn, source) == 0


async def test_a_write_in_flight_across_the_merge_waits_and_is_then_refused(pool) -> None:
    dsn, store, _ = pool
    source, target = (await store.create_fleet("a")).id, (await store.create_fleet("b")).id
    # Stand in for a merge mid-flight: the source row locked and marked, not yet committed.
    merge = await asyncpg.connect(dsn)
    tx = merge.transaction()
    await tx.start()
    await merge.execute(
        "UPDATE fleets SET merged_into = $2, merged_at = now() WHERE id = $1", source, target
    )
    write = asyncio.create_task(store.create_entry(fleet_draft(source, "in flight"), None))
    pin = asyncio.create_task(store.pin_entry(source, target, "lead", 10))
    await wait_until_blocked(dsn, 2)
    assert not write.done() and not pin.done()  # both wait on the row lock
    await tx.commit()
    await merge.close()
    with pytest.raises(FleetMerged):
        await write
    with pytest.raises(FleetMerged):
        await pin
    assert await _count(dsn, source) == 0


async def test_a_write_gives_up_with_a_retryable_error_when_a_merge_holds_the_fleet_too_long(
    pool, monkeypatch: pytest.MonkeyPatch
) -> None:
    dsn, store, _ = pool
    monkeypatch.setattr(fleet_guards, "WRITE_LOCK_TIMEOUT", "300ms")  # not the shipped 3s
    source, target = (await store.create_fleet("a")).id, (await store.create_fleet("b")).id
    merge = await asyncpg.connect(dsn)
    tx = merge.transaction()
    await tx.start()
    await merge.execute("SELECT 1 FROM fleets WHERE id = $1 FOR UPDATE", source)
    try:
        started = asyncio.get_running_loop().time()
        with pytest.raises(FleetBusy, match="being merged or moved, retry"):
            await store.create_entry(fleet_draft(source, "waits too long"), None)
        # It waited out the lock timeout (not a fast failure), then gave up
        # well before the shipped 3 s.
        assert 0.25 <= asyncio.get_running_loop().time() - started < 2
        with pytest.raises(TimeoutError):  # a 503 on every surface
            await store.pin_entry(source, target, "lead", 10)
    finally:
        await tx.rollback()
        await merge.close()
    assert await _count(dsn, source) == 0


async def test_a_merge_waits_for_a_write_in_flight_and_moves_it(pool) -> None:
    dsn, store, _ = pool
    source, target = (await store.create_fleet("a")).id, (await store.create_fleet("b")).id
    # A fleet write holds the share lock until it commits.
    writer = await asyncpg.connect(dsn)
    tx = writer.transaction()
    await tx.start()
    await writer.execute("SELECT 1 FROM fleets WHERE id = $1 FOR SHARE", source)
    await writer.execute(
        "INSERT INTO entries (kind, summary, author, agent, scope, fleet_id, occurred_at) "
        "VALUES ('fact', 'landing', 'amy', 'amy', 'fleet', $1, now())",
        source,
    )
    merge = asyncio.create_task(
        store.merge_fleets(source, target_fleet_id=target, merged_by="admin:1")
    )
    await wait_until_blocked(dsn)
    assert not merge.done()
    await tx.commit()
    await writer.close()
    outcome = await merge
    assert outcome.entries_moved == 1  # the write that won the race moved with the rest
    assert await _count(dsn, source) == 0 and await _count(dsn, target) == 1


async def test_writers_racing_a_merge_never_leave_an_entry_in_the_source(pool) -> None:
    dsn, store, _ = pool
    source, target = (await store.create_fleet("a")).id, (await store.create_fleet("b")).id

    async def write(i: int) -> str | None:
        try:
            await store.create_entry(fleet_draft(source, f"w{i}"), None)
            return "ok"
        except FleetMerged:
            return "merged"

    writers = [asyncio.create_task(write(i)) for i in range(40)]
    await asyncio.sleep(0.02)
    outcome = await store.merge_fleets(source, target_fleet_id=target, merged_by="admin:1")
    results = await asyncio.gather(*writers)
    assert await _count(dsn, source) == 0
    assert await _count(dsn, target) == results.count("ok")  # every success moved with the merge
    assert outcome.entries_moved <= results.count("ok")


async def test_agents_read_their_old_fleet_with_the_same_key_after_the_merge(pool) -> None:
    dsn, store, auth = pool
    admin = await auth.verify(await _issue_admin(dsn, actor="test"))
    assert admin is not None
    access = AccessService(store, auth)
    merges = FleetMergeService(store)
    a, b = await access.create_fleet("alpha", admin), await access.create_fleet("beta", admin)
    keys: dict[str, str] = {}
    for name, fleet in (("amy", a), ("bo", b)):
        await store.register_agent(name, "owner")
        _, keys[name] = await access.activate(name, TrustLevel.CONTRIBUTOR, fleet.id, admin)
    amy = await auth.verify(keys["amy"])
    assert amy is not None and amy.home_fleet_id == a.id
    old = await hive_write(pg_surface(store, amy), kind="fact", summary="alpha knowledge")
    bo = await auth.verify(keys["bo"])
    assert bo is not None
    await hive_write(pg_surface(store, bo), kind="fact", summary="beta knowledge")

    await merges.merge(a.id, admin, target_fleet_id=b.id)

    amy_again = await auth.verify(keys["amy"])  # the same key, no credential cache
    assert amy_again is not None and amy_again.home_fleet_id == b.id
    assert amy_again.trust_level is TrustLevel.CONTRIBUTOR
    surface = pg_surface(store, amy_again)
    assert (await hive_get(surface, entry_id=str(old["id"])))["summary"] == "alpha knowledge"
    listed = await hive_list(surface)
    assert {e["summary"] for e in listed["entries"]} == {"alpha knowledge", "beta knowledge"}  # type: ignore[attr-defined, union-attr]
    assert (await hive_whoami(surface))["home_fleet_name"] == "beta"
    written = await hive_write(surface, kind="fact", summary="after the merge")
    assert (await store.get_entry(str(written["id"]))).fleet_id == b.id  # type: ignore[union-attr]


async def test_undo_after_post_merge_writes_and_the_chained_refusal(pool) -> None:
    dsn, store, auth = pool
    admin = await auth.verify(await _issue_admin(dsn, actor="test"))
    assert admin is not None
    access = AccessService(store, auth)
    merges = FleetMergeService(store)
    a, b = await access.create_fleet("alpha", admin), await access.create_fleet("beta", admin)
    await store.register_agent("amy")
    await access.activate("amy", TrustLevel.CONTRIBUTOR, a.id, admin)
    mine = await store.create_entry(fleet_draft(a.id, "from alpha"), None)
    pinned = await store.create_entry(fleet_draft(a.id, "pinned in alpha"), None)
    await store.pin_entry(a.id, pinned.id, "amy", 10)
    theirs = await store.create_entry(fleet_draft(b.id, "from beta", "bo"), None)

    first = await merges.merge(a.id, admin, target_fleet_id=b.id)
    late = await store.create_entry(fleet_draft(b.id, "written after"), None)
    chained = await merges.merge(b.id, admin, new_fleet_name="gamma")
    with pytest.raises(FleetMergeRefused):
        await merges.undo(first.record.id, admin)  # beta is merged since
    await merges.undo(chained.record.id, admin)

    undone = await merges.undo(first.record.id, admin)
    assert undone.entries_restored == 2 and undone.agents_restored == ("amy",)
    homes = {e.id: (await store.get_entry(e.id)).fleet_id for e in (mine, pinned, theirs, late)}  # type: ignore[union-attr]
    assert homes == {mine.id: a.id, pinned.id: a.id, theirs.id: b.id, late.id: b.id}
    assert [p.entry_id for p in await store.list_pins(a.id)] == [pinned.id]
    assert (await store.get_agent("amy")).home_fleet_id == a.id  # type: ignore[union-attr]
    listing = await merges.list_merges(admin)
    assert len(listing) == 2 and not any(v.undoable for v in listing)  # both are undone
    audits = {r.action.value for r in await store.list_audit(AuditFilters(), 100)}
    assert {"fleet.merge", "fleet.unmerge", "fleet.create"} <= audits


async def test_a_duplicate_scan_the_server_cancels_is_reported_incomplete(
    pool, monkeypatch: pytest.MonkeyPatch
) -> None:
    _dsn, store, _auth = pool
    a, b = await store.create_fleet("alpha"), await store.create_fleet("beta")
    vec = [1.0] + [0.0] * (Settings().embedding_dim - 1)
    await store.create_entry(fleet_draft(a.id, "in alpha"), vec)
    await store.create_entry(fleet_draft(b.id, "in beta"), vec)
    whole = await store.duplicate_pairs(a.id, b.id, 0.9, 100)
    assert (len(whole.pairs), whole.looked_up, whole.truncated) == (1, 1, False)

    # A 1 ms timeout against a statement that sleeps 200 ms: the server cancels
    # it every time, so the scan (and its smaller retry) cannot finish.
    monkeypatch.setattr(
        fleet_merge_sql, "DUPLICATE_SCAN_SETTINGS", "SET LOCAL statement_timeout = '1ms';"
    )
    monkeypatch.setattr(
        fleet_merge_sql,
        "COUNT_DUPLICATE_CANDIDATES",
        "SELECT count(*) FROM (SELECT pg_sleep(0.2)) s WHERE $1::text IS NOT NULL",
    )
    scan = await store.duplicate_pairs(a.id, b.id, 0.9, 100)
    assert (scan.pairs, scan.looked_up, scan.truncated) == ((), 0, True)


async def test_a_small_fleet_is_scanned_exactly_and_agrees_with_the_index_path(
    pool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fleet ``fleet_id`` has no index (ADR 0126), so a small fleet looked
    into is read exactly. Both statements must return the same pairs."""
    _dsn, store, _auth = pool
    a, b = await store.create_fleet("alpha"), await store.create_fleet("beta")
    dim = Settings().embedding_dim

    def vec(hot: int) -> list[float]:
        v = [0.0] * dim
        v[hot] = 1.0
        return v

    for i in range(3):
        await store.create_entry(fleet_draft(a.id, f"mine {i}"), vec(i))
        await store.create_entry(fleet_draft(b.id, f"theirs {i}"), vec(i))
    await store.create_entry(fleet_draft(a.id, "unmatched"), vec(7))

    # Break the statement the other path would use, so each run proves its own.
    with monkeypatch.context() as m:
        m.setattr(fleet_merge_sql, "DUPLICATE_PAIRS", "SELECT broken")
        exact = await store.duplicate_pairs(a.id, b.id, 0.9, 100)
    with monkeypatch.context() as m:
        m.setattr(fleet_merge_sql, "EXACT_DUPLICATE_LOOKUP_MAX", 0)
        m.setattr(fleet_merge_sql, "DUPLICATE_PAIRS_EXACT", "SELECT broken")
        indexed = await store.duplicate_pairs(a.id, b.id, 0.9, 100)
    assert len(exact.pairs) == 3
    assert [(p.entry_id, p.match_id) for p in exact.pairs] == [
        (p.entry_id, p.match_id) for p in indexed.pairs
    ]
    assert [round(p.similarity, 4) for p in exact.pairs] == [
        round(p.similarity, 4) for p in indexed.pairs
    ]
    assert (
        (exact.looked_up, exact.truncated) == (indexed.looked_up, indexed.truncated) == (4, False)
    )


async def test_a_lock_wait_after_the_fleet_guard_is_fleet_busy_too(
    pool, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The guard's lock_timeout stays set for the rest of the transaction, so a
    # later wait (the pin lock, a supersede target's row) must be as retryable.
    dsn, store, _ = pool
    monkeypatch.setattr(fleet_guards, "WRITE_LOCK_TIMEOUT", "300ms")
    fleet = (await store.create_fleet("a")).id
    old = await store.create_entry(fleet_draft(fleet, "old"), None)
    holder = await asyncpg.connect(dsn)
    tx = holder.transaction()
    await tx.start()
    try:
        await holder.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended('hivemind.pins:' || $1, 0))", fleet
        )
        with pytest.raises(FleetBusy):
            await store.pin_entry(fleet, old.id, "lead", 10)
    finally:
        await tx.rollback()
    tx = holder.transaction()
    await tx.start()
    try:
        await holder.execute("SELECT 1 FROM entries WHERE id = $1 FOR UPDATE", old.id)
        successor = EntryDraft(
            kind=Kind.FACT,
            summary="new",
            author="lead",
            agent="lead",
            scope="fleet",
            fleet_id=fleet,
            supersedes=(old.id,),
        )
        with pytest.raises(FleetBusy):
            await store.create_entry(successor, None)
    finally:
        await tx.rollback()
        await holder.close()
    assert (await store.get_entry(old.id)).state.value == "active"  # type: ignore[union-attr]


async def test_an_undo_reads_the_moved_agents_after_a_rejection_and_rename_that_commit_meanwhile(
    pool,
) -> None:
    dsn, store, _ = pool
    blue, green = (await store.create_fleet("blue")).id, (await store.create_fleet("green")).id
    for name in ("writer", "zed"):
        await store.register_agent(name)
        await store.activate_agent(
            name,
            trust_level=TrustLevel.CONTRIBUTOR,
            home_fleet_id=blue if name == "writer" else green,
        )
    entry = await store.create_entry(fleet_draft(blue, "s", author="writer"), None)
    await store.register_agent("ci-bot")
    await store.set_agent_home_fleet("ci-bot", blue)
    merge = (await store.merge_fleets(blue, target_fleet_id=green, merged_by="admin:1")).record
    assert merge.moved_agents == ("ci-bot", "writer")

    holder = await asyncpg.connect(dsn)
    tx = holder.transaction()
    await tx.start()
    await holder.execute("SELECT 1 FROM entries WHERE id = $1 FOR UPDATE", entry.id)
    undo = asyncio.create_task(store.unmerge_fleet(merge.id))
    await wait_until_blocked(dsn, 1)  # the undo has loaded its record and waits to move entries
    await store.reject_agent("ci-bot")
    await store.rename_agent("zed", "ci-bot")
    await tx.rollback()
    await holder.close()
    outcome = await undo

    assert outcome.agents_restored == ("writer",)
    renamed = await store.get_agent("ci-bot")
    assert renamed is not None and renamed.home_fleet_id == green
