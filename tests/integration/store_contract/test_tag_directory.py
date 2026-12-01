"""The tag directory on both adapters (ADR 0174): counts, status tags, visibility, fleets."""

from __future__ import annotations

import uuid
from datetime import timedelta

from tests.integration.store_contract.helpers import (
    T0,
    Adapter,
    _clean,
    _rate,
    _vis,
    draft,
    write,
)

from hivemind.domain.access import TrustLevel, Visibility
from hivemind.domain.feedback import Feedback, Verdict
from hivemind.domain.tags import TagCount

ADMIN = Visibility(TrustLevel.PRIVILEGED, "admin", is_admin=True)


async def _rows(adapter: Adapter, **kwargs: object) -> dict[str, TagCount]:
    limit = kwargs.pop("limit", 100)
    rows = await adapter.store.tag_directory(limit, **kwargs)  # type: ignore[arg-type]
    return {row.tag: row for row in rows}


async def test_counts_newest_flagged_and_open_questions(adapter: Adapter) -> None:
    older = await write(adapter, "old pg note", tags=("postgres", "tuning"), occurred_at=T0)
    await write(
        adapter,
        "new pg note",
        tags=("postgres", "open-question", "postgres"),
        occurred_at=T0 + timedelta(days=3),
    )
    await write(adapter, "tuning note", tags=("tuning",), occurred_at=T0 + timedelta(days=1))
    await adapter.store.record_feedback(Feedback(older.id, "u", "a", Verdict.STALE, None, T0))
    await adapter.store.record_feedback(Feedback(older.id, "v", "a", Verdict.WRONG, None, T0))

    rows = await _rows(adapter)

    assert rows["postgres"] == TagCount("postgres", 2, T0 + timedelta(days=3), 1, 1)
    assert rows["tuning"] == TagCount("tuning", 2, T0 + timedelta(days=1), 1, 0)


async def test_status_tags_are_not_rows(adapter: Adapter) -> None:
    await write(adapter, "a", tags=("unverified", "alternative", "open-question", "cache"))
    await write(adapter, "b", tags=("anomaly", "dead-end", "security-finding", "cache"))

    assert list(await _rows(adapter)) == ["cache"]


async def test_order_is_active_count_then_tag_and_limit_applies(adapter: Adapter) -> None:
    await write(adapter, "a", tags=("zeta", "beta"))
    await write(adapter, "b", tags=("zeta", "alpha"))
    await write(adapter, "c", tags=("zeta",))

    rows = await adapter.store.tag_directory(100)
    assert [r.tag for r in rows] == ["zeta", "alpha", "beta"]
    assert [r.tag for r in await adapter.store.tag_directory(2)] == ["zeta", "alpha"]


async def test_only_active_memories_count(adapter: Adapter) -> None:
    await write(adapter, "kept", tags=("cache",))
    gone = await write(adapter, "withdrawn", tags=("cache", "gone"))
    old = await write(adapter, "superseded", tags=("cache", "old"))
    await adapter.store.withdraw_entry(gone.id, "wrong", by_user="alice")
    await adapter.store.create_entry(
        draft("replacement", tags=("cache", "new"), supersedes=(old.id,)),
        adapter.vec(1),
        "test-model",
    )

    rows = await _rows(adapter)

    assert set(rows) == {"cache", "new"}
    assert rows["cache"].active == 2


async def test_a_redacted_memory_contributes_nothing(adapter: Adapter) -> None:
    await write(adapter, "ordinary", tags=("cache",))
    secret = await write(adapter, "secret", tags=("hunter2canary",))
    await adapter.store.withdraw_entry(secret.id, None, by_user="alice")
    await adapter.store.redact_entry(secret.id)

    assert list(await _rows(adapter)) == ["cache"]


async def test_visibility_decides_which_tags_a_reader_sees(adapter: Adapter) -> None:
    home, other = str(uuid.uuid4()), str(uuid.uuid4())
    await write(adapter, "org", tags=("org-tag",), scope="org", author="w")
    await write(adapter, "mine", tags=("mine-tag",), scope="self", author="reader")
    await write(adapter, "theirs", tags=("their-tag",), scope="self", author="w")
    await write(adapter, "home", tags=("home-tag",), scope="fleet", fleet_id=home, author="w")
    await write(adapter, "other", tags=("other-tag",), scope="fleet", fleet_id=other, author="w")

    async def tags(visibility: Visibility | None) -> set[str]:
        return set(await _rows(adapter, visibility=visibility))

    member = {"org-tag", "mine-tag", "home-tag"}
    assert await tags(None) == member | {"their-tag", "other-tag"}
    assert await tags(ADMIN) == member | {"their-tag", "other-tag"}
    assert await tags(_vis(TrustLevel.UNTRUSTED, fleet=home)) == set()
    assert await tags(_vis(TrustLevel.LURKER, fleet=home)) == member
    assert await tags(_vis(TrustLevel.CONTRIBUTOR, fleet=home)) == member
    assert await tags(_vis(TrustLevel.PRIVILEGED, fleet=home)) == member | {"other-tag"}


async def test_counts_cover_only_what_the_reader_may_read(adapter: Adapter) -> None:
    home, other = str(uuid.uuid4()), str(uuid.uuid4())
    await write(adapter, "in home", tags=("cache",), scope="fleet", fleet_id=home)
    hidden = await write(adapter, "elsewhere", tags=("cache",), scope="fleet", fleet_id=other)
    await adapter.store.record_feedback(Feedback(hidden.id, "u", "a", Verdict.WRONG, None, T0))

    rows = await _rows(adapter, visibility=_vis(TrustLevel.CONTRIBUTOR, fleet=home))

    assert rows["cache"].active == 1
    assert rows["cache"].flagged == 0


async def test_a_fleet_filter_keeps_that_fleets_memories(adapter: Adapter) -> None:
    red, blue = str(uuid.uuid4()), str(uuid.uuid4())
    await write(adapter, "r", tags=("cache", "red-only"), scope="fleet", fleet_id=red)
    await write(adapter, "b", tags=("cache",), scope="fleet", fleet_id=blue)
    await write(adapter, "o", tags=("org-only",))

    in_red = await _rows(adapter, fleet_id=red, visibility=ADMIN)

    assert {t: r.active for t, r in in_red.items()} == {"cache": 1, "red-only": 1}
    assert await _rows(adapter, fleet_id=str(uuid.uuid4()), visibility=ADMIN) == {}
    assert await _rows(adapter, fleet_id="not-a-uuid", visibility=ADMIN) == {}


async def test_reports_of_a_revoked_reporter_do_not_flag_until_reactivated(
    adapter: Adapter,
) -> None:
    store = adapter.store
    fleet = (await store.create_fleet("alpha")).id
    await store.register_agent("scout")
    await store.activate_agent("scout", trust_level=TrustLevel.LURKER, home_fleet_id=fleet)
    entry = await write(adapter, "doubted", tags=("cache",))
    await store.record_feedback(Feedback(entry.id, "scout", "a", Verdict.WRONG, None, T0))
    await store.record_feedback(Feedback(entry.id, "dev", "a", Verdict.HELPFUL, None, T0))

    assert (await _rows(adapter))["cache"].flagged == 1
    await store.revoke_agent("scout")
    assert (await _rows(adapter))["cache"].flagged == 0
    await store.activate_agent("scout", trust_level=TrustLevel.LURKER, home_fleet_id=fleet)
    assert (await _rows(adapter))["cache"].flagged == 1


async def test_ratings_set_aside_by_a_cleanup_do_not_flag(adapter: Adapter) -> None:
    good = await write(adapter, "good fact", author="good", tags=("cache",))
    await _rate(adapter, good.id, "bad", Verdict.WRONG)
    assert (await _rows(adapter))["cache"].flagged == 1

    await _clean(adapter)

    assert (await _rows(adapter))["cache"].flagged == 0


async def test_an_heir_reads_the_tags_of_what_its_predecessor_kept_to_itself(
    adapter: Adapter,
) -> None:
    home = str(uuid.uuid4())
    await write(adapter, "old note", author="old", scope="self", tags=("inherited-tag",))
    await write(adapter, "stranger note", author="zed", scope="self", tags=("stranger-tag",))
    heir = Visibility(TrustLevel.CONTRIBUTOR, "heir", home, inherited=("old",))
    plain = Visibility(TrustLevel.CONTRIBUTOR, "heir", home)

    assert set(await _rows(adapter, visibility=heir)) == {"inherited-tag"}
    assert await _rows(adapter, visibility=plain) == {}
