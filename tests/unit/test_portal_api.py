"""The agent portal's endpoints (ADR 0095): ``/v1/portal/entries``,
``/v1/portal/search``, ``/v1/portal/feedback`` and
``/v1/portal/entries/{id}/withdraw``, ``.../dismiss-flags`` and its undo, for agent keys only."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from hivemind.domain.access import TrustLevel
from hivemind.domain.audit import ActorKind, AuditAction, AuditFilters
from hivemind.domain.entry import EntryState
from hivemind.domain.feedback import Feedback, Verdict
from hivemind.domain.fleet_withdraw import FLEET_WITHDRAW_DAILY_LIMIT
from hivemind.ports import Credential
from tests.builders import (
    ADMIN_HEADERS,
    CAROL_HEADERS,
    PAT_HEADERS,
    add_entry,
    make_app_with_clock,
    make_hivemind_app,
    seed_portal,
)
from tests.fakes import FIXED_NOW, make_client

ORG = {"X-API-Key": "key-org"}
DEV = {"X-API-Key": "key-alice"}  # a dev-mode identity: no agent name
FAKE_ID = "00000000-0000-4000-8000-000000000001"

ROUTES = [
    ("GET", "/v1/portal/entries", None),
    ("POST", "/v1/portal/search", {"query": "kaniko"}),
    ("GET", "/v1/portal/feedback?direction=given", None),
    ("GET", "/v1/portal/fleet-feedback", None),
    ("GET", "/v1/portal/flagged", None),
    ("GET", "/v1/portal/fleet-flagged", None),
    ("GET", "/v1/portal/relied-on", None),
    ("POST", f"/v1/portal/entries/{FAKE_ID}/withdraw", {"reason": "old"}),
    ("POST", f"/v1/portal/entries/{FAKE_ID}/dismiss-flags", {"reason": "it holds"}),
    (
        "POST",
        f"/v1/portal/entries/{FAKE_ID}/undo-dismiss-flags",
        {"reason": "too quick", "at": "2026-12-01T00:00:00Z"},
    ),
    ("GET", f"/v1/portal/entries/{FAKE_ID}/flag-dismissal", None),
    ("POST", f"/v1/portal/entries/{FAKE_ID}/move-to-self", {"reason": "mine"}),
    ("POST", "/v1/portal/cleanup", {"since": "2026-10-01T00:00:00Z", "dry_run": True}),
    ("GET", "/v1/portal/cleanups", None),
    ("GET", "/v1/portal/history", None),
    ("GET", "/v1/portal/fleet-activity", None),
    ("GET", "/v1/portal/near-copies", None),
    ("GET", "/v1/portal/tags", None),
    ("POST", f"/v1/portal/cleanups/{FAKE_ID}/undo", None),
]


@pytest.mark.parametrize(
    "headers", [ADMIN_HEADERS, ORG, DEV], ids=["admin-key", "org-key", "dev-mode"]
)
@pytest.mark.parametrize(("method", "path", "body"), ROUTES)
async def test_every_portal_endpoint_is_403_for_anything_but_an_agent_key(
    method, path, body, headers
) -> None:
    app = make_hivemind_app()
    async with make_client(app) as client:
        resp = await client.request(method, path, json=body, headers=headers)
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "forbidden"
    assert "agent key" in resp.json()["error"]["message"]


async def test_portal_list_reads_what_the_key_reads_and_filters_by_fleet() -> None:
    app, blue, red, mine, in_blue, by_bob, in_red = await seed_portal()
    async with make_client(app) as client:
        carol = await client.get("/v1/portal/entries", headers=CAROL_HEADERS)
        own = await client.get(
            "/v1/portal/entries", params={"author": "carol"}, headers=CAROL_HEADERS
        )
        pat_all = await client.get("/v1/portal/entries", headers=PAT_HEADERS)
        pat_home = await client.get(
            "/v1/portal/entries", params={"fleet_id": blue.id}, headers=PAT_HEADERS
        )
        pat_red = await client.get(
            "/v1/portal/entries", params={"fleet_id": red.id}, headers=PAT_HEADERS
        )
        carol_red = await client.get(
            "/v1/portal/entries", params={"fleet_id": red.id}, headers=CAROL_HEADERS
        )
    assert carol.status_code == 200
    assert {e["id"] for e in carol.json()} == {mine.id, in_blue.id, by_bob.id}
    assert {e["id"] for e in own.json()} == {mine.id, in_blue.id}
    # Pat is privileged: every fleet, but not carol's private note.
    assert {e["id"] for e in pat_all.json()} == {in_blue.id, by_bob.id, in_red.id}
    assert {e["id"] for e in pat_home.json()} == {in_blue.id, by_bob.id}
    assert [e["id"] for e in pat_red.json()] == [in_red.id]
    assert carol_red.json() == []


async def test_portal_list_and_search_take_an_exact_state() -> None:
    app, _blue, _red, _mine, in_blue, _by_bob, _in_red = await seed_portal()
    await app.store.withdraw_entry(in_blue.id, None, by_user="carol")
    async with make_client(app) as client:
        listed = await client.get(
            "/v1/portal/entries", params={"state": "withdrawn"}, headers=CAROL_HEADERS
        )
        searched = await client.post(
            "/v1/portal/search",
            json={"query": "kaniko", "state": "withdrawn"},
            headers=CAROL_HEADERS,
        )
    assert [e["id"] for e in listed.json()] == [in_blue.id]
    assert [(h["entry_id"], h["state"]) for h in searched.json()] == [(in_blue.id, "withdrawn")]


async def test_new_portal_list_filters_stay_inside_the_keys_visibility() -> None:
    app, _blue, red, mine, in_blue, by_bob, in_red = await seed_portal()
    wide = {
        "occurred_from": "2000-01-01T00:00:00Z",
        "occurred_to": "2100-01-01T00:00:00Z",
        "created_from": "2000-01-01T00:00:00Z",
        "created_to": "2100-01-01T00:00:00Z",
    }
    async with make_client(app) as client:
        carol = await client.get("/v1/portal/entries", params=wide, headers=CAROL_HEADERS)
        carol_red = await client.get(
            "/v1/portal/entries", params={**wide, "fleet_id": red.id}, headers=CAROL_HEADERS
        )
        carol_state = await client.get(
            "/v1/portal/entries", params={**wide, "state": "active"}, headers=CAROL_HEADERS
        )
        pat = await client.get("/v1/portal/entries", params=wide, headers=PAT_HEADERS)
        pat_by_carol = await client.get(
            "/v1/portal/entries", params={**wide, "author": "carol"}, headers=PAT_HEADERS
        )
        none = await client.get(
            "/v1/portal/entries",
            params={"entities": "nothing-here", "created_to": "2000-01-01T00:00:00Z"},
            headers=PAT_HEADERS,
        )
    assert {e["id"] for e in carol.json()} == {mine.id, in_blue.id, by_bob.id}
    assert carol_red.json() == []
    assert {e["id"] for e in carol_state.json()} == {mine.id, in_blue.id, by_bob.id}
    assert {e["id"] for e in pat.json()} == {in_blue.id, by_bob.id, in_red.id}
    assert mine.id not in {e["id"] for e in pat_by_carol.json()}
    assert none.json() == []


async def test_portal_list_rows_carry_their_verdict_counts() -> None:
    """The portal's Flags column reads them; a row nobody rated has none, as a search hit."""
    app, _blue, _red, mine, in_blue, _by_bob, _in_red = await seed_portal()
    await app.store.record_feedback(Feedback(in_blue.id, "bob", "bob", Verdict.WRONG, "bad port"))
    async with make_client(app) as client:
        resp = await client.get(
            "/v1/portal/entries", params={"author": "carol"}, headers=CAROL_HEADERS
        )
    rows = {e["id"]: e for e in resp.json()}
    counts = rows[in_blue.id]["feedback"]
    assert (counts["helpful"], counts["stale"], counts["wrong"]) == (0, 0, 1)
    assert rows[mine.id]["feedback"] is None


async def test_portal_search_ranks_like_search_but_is_not_counted() -> None:
    app, blue, _red, mine, in_blue, by_bob, _in_red = await seed_portal()
    async with make_client(app) as client:
        hits = await client.post(
            "/v1/portal/search", json={"query": "kaniko"}, headers=CAROL_HEADERS
        )
        home = await client.post(
            "/v1/portal/search",
            json={"query": "kaniko", "fleet_id": blue.id, "author": "bob"},
            headers=PAT_HEADERS,
        )
        assert await app.store.search_counts() == []
        plain = await client.post("/v1/search", json={"query": "kaniko"}, headers=CAROL_HEADERS)
    assert hits.status_code == 200
    assert [h["entry_id"] for h in hits.json()] == [h["entry_id"] for h in plain.json()]
    assert {h["entry_id"] for h in hits.json()} == {mine.id, in_blue.id, by_bob.id}
    assert [h["entry_id"] for h in home.json()] == [by_bob.id]
    assert sum(c.searches for c in await app.store.search_counts()) == 1


async def test_portal_search_explains_its_ranking_only_when_asked() -> None:
    app, *_ = await seed_portal()
    async with make_client(app) as client:
        plain = await client.post(
            "/v1/portal/search", json={"query": "kaniko"}, headers=CAROL_HEADERS
        )
        explained = await client.post(
            "/v1/portal/search", json={"query": "kaniko", "explain": True}, headers=CAROL_HEADERS
        )
    assert all("explain" not in h for h in plain.json())
    stripped = [{k: v for k, v in h.items() if k != "explain"} for h in explained.json()]
    assert stripped == plain.json()
    for hit in explained.json():
        e = hit["explain"]
        product = (
            e["fused"] * e["importance"]["factor"] * e["recency"]["factor"] * e["social"]["factor"]
        )
        assert hit["score"] == pytest.approx(product, rel=1e-3)


async def test_portal_explain_ranks_count_only_what_the_key_can_read() -> None:
    app, _blue, red, *_ = await seed_portal()
    # Newer memories the key cannot read, which would rank first if the streams counted them.
    for i in range(5):
        await add_entry(
            app, f"kaniko kaniko kaniko red {i}", scope="fleet", fleet_id=red.id, author="bob"
        )
        await add_entry(app, f"kaniko kaniko kaniko bob note {i}", scope="self", author="bob")
    async with make_client(app) as client:
        hits = await client.post(
            "/v1/portal/search",
            json={"query": "kaniko", "explain": True, "limit": 50},
            headers=CAROL_HEADERS,
        )
    readable = len(hits.json())
    assert readable == 3
    for hit in hits.json():
        for rank in (hit["explain"]["keyword_rank"], hit["explain"]["vector_rank"]):
            assert rank is None or 1 <= rank <= readable


async def test_the_data_plane_search_still_ignores_explain() -> None:
    app, *_ = await seed_portal()
    async with make_client(app) as client:
        hits = await client.post(
            "/v1/search", json={"query": "kaniko", "explain": True}, headers=CAROL_HEADERS
        )
    assert hits.status_code == 200 and all("explain" not in h for h in hits.json())


async def test_portal_flagged_lists_the_agents_own_and_inherited_flagged_memories() -> None:
    """ADR 0115: only active entries the caller owns (its name plus the
    agents it inherits from), oldest flag first, bounded by what it reads."""
    app, blue, _red, mine, in_blue, by_bob, in_red = await seed_portal()
    old = await add_entry(
        app, "carol predecessor note", scope="fleet", fleet_id=blue.id, author="old"
    )
    gone = await add_entry(app, "carol withdrawn note", scope="fleet", fleet_id=blue.id)
    await app.store.withdraw_entry(gone.id, None, by_user="carol")
    now = datetime.now(UTC)
    for entry, days, verdict in (
        (in_blue, 2, Verdict.STALE),
        (mine, 9, Verdict.WRONG),
        (by_bob, 30, Verdict.WRONG),
        (in_red, 30, Verdict.WRONG),
        (old, 5, Verdict.STALE),
        (gone, 40, Verdict.WRONG),
    ):
        await app.store.record_feedback(
            Feedback(entry.id, "zed", "zed", verdict, None, now - timedelta(days=days))
        )
    heir = Credential(
        user_id="carol",
        agent_name="carol",
        access_controlled=True,
        trust_level=TrustLevel.CONTRIBUTOR,
        home_fleet_id=blue.id,
        inherits_from=("old",),
    )
    app.authenticator.add_key("key-heir", heir)  # type: ignore[attr-defined]
    async with make_client(app) as client:
        plain = await client.get("/v1/portal/flagged", headers=CAROL_HEADERS)
        inheriting = await client.get("/v1/portal/flagged", headers={"X-API-Key": "key-heir"})
        paged = await client.get("/v1/portal/flagged", params={"limit": 1}, headers=CAROL_HEADERS)
        pat = await client.get("/v1/portal/flagged", headers=PAT_HEADERS)
    assert plain.status_code == 200
    assert [r["id"] for r in plain.json()] == [mine.id, in_blue.id]
    assert [r["id"] for r in inheriting.json()] == [mine.id, old.id, in_blue.id]
    first = plain.json()[0]
    assert (first["stale"], first["wrong"], first["author"]) == (0, 1, "carol")
    assert [r["id"] for r in paged.json()] == [mine.id]
    assert pat.json() == []  # pat owns nothing, though it reads the fleet


async def test_portal_fleet_flagged_lists_the_home_fleets_fleet_memories_for_any_member() -> None:
    """ADR 0198: every fleet-scope memory of the home fleet with a standing flag, whoever wrote
    it, oldest first; not self or org memories, not another fleet's; a lurker reads it too."""
    app, blue, _red, mine, in_blue, by_bob, in_red = await seed_portal()
    org = await add_entry(app, "org wide kaniko note", scope="org", author="bob")
    now = datetime.now(UTC)
    for entry, days, verdict in (
        (in_blue, 2, Verdict.STALE),
        (by_bob, 9, Verdict.WRONG),
        (mine, 30, Verdict.WRONG),
        (org, 30, Verdict.WRONG),
        (in_red, 30, Verdict.WRONG),
    ):
        await app.store.record_feedback(
            Feedback(entry.id, "zed", "zed", verdict, None, now - timedelta(days=days))
        )
    for key, level, fleet_id in (
        ("key-lurker", TrustLevel.LURKER, blue.id),
        ("key-loner", TrustLevel.CONTRIBUTOR, None),
    ):
        app.authenticator.add_key(  # type: ignore[attr-defined]
            key,
            Credential(
                user_id=key,
                agent_name=key,
                access_controlled=True,
                trust_level=level,
                home_fleet_id=fleet_id,
            ),
        )
    async with make_client(app) as client:
        carol = await client.get("/v1/portal/fleet-flagged", headers=CAROL_HEADERS)
        pat = await client.get("/v1/portal/fleet-flagged", headers=PAT_HEADERS)
        lurker = await client.get("/v1/portal/fleet-flagged", headers={"X-API-Key": "key-lurker"})
        loner = await client.get("/v1/portal/fleet-flagged", headers={"X-API-Key": "key-loner"})
        old = await client.get(
            "/v1/portal/fleet-flagged", params={"older_than_days": 5}, headers=CAROL_HEADERS
        )
        paged = await client.get(
            "/v1/portal/fleet-flagged", params={"limit": 1, "offset": 1}, headers=CAROL_HEADERS
        )
        own = await client.get("/v1/portal/flagged", headers=CAROL_HEADERS)
        await app.store.register_agent("bob")
        await app.store.activate_agent(
            "bob", trust_level=TrustLevel.CONTRIBUTOR, home_fleet_id=blue.id
        )
        await app.store.revoke_agent("bob")
        revoked_author = await client.get(
            "/v1/portal/fleet-flagged", params={"fresh": "true"}, headers=CAROL_HEADERS
        )
        revoked_own = await client.get("/v1/portal/flagged", headers=CAROL_HEADERS)
    assert [r["id"] for r in revoked_author.json()] == [by_bob.id, in_blue.id]
    assert not any(r["orphaned"] for r in revoked_author.json() + revoked_own.json())
    assert [r["id"] for r in carol.json()] == [by_bob.id, in_blue.id]
    assert carol.json()[0]["author"] == "bob"
    assert [r["id"] for r in pat.json()] == [by_bob.id, in_blue.id]
    assert [r["id"] for r in lurker.json()] == [by_bob.id, in_blue.id]
    assert loner.status_code == 200 and loner.json() == []
    assert [r["id"] for r in old.json()] == [by_bob.id]
    assert [r["id"] for r in paged.json()] == [in_blue.id]
    assert [r["id"] for r in own.json()] == [mine.id, in_blue.id]  # the own view is unchanged


async def test_portal_feedback_lists_the_verdicts_given_and_received() -> None:
    app, _blue, _red, mine, in_blue, by_bob, in_red = await seed_portal()
    t0 = datetime(2026, 6, 1, tzinfo=UTC)
    # carol rated bob's entries; bob and pat rated carol's.
    await app.store.record_feedback(Feedback(by_bob.id, "carol", "a", Verdict.HELPFUL, None, t0))
    await app.store.record_feedback(
        Feedback(in_red.id, "carol", "a", Verdict.WRONG, "red port", t0 + timedelta(hours=1))
    )
    await app.store.record_feedback(
        Feedback(in_blue.id, "bob", "b", Verdict.STALE, "moved", t0 + timedelta(hours=2))
    )
    await app.store.record_feedback(
        Feedback(in_blue.id, "pat", "p", Verdict.HELPFUL, None, t0 + timedelta(hours=3))
    )
    async with make_client(app) as client:
        given = await client.get("/v1/portal/feedback?direction=given", headers=CAROL_HEADERS)
        received = await client.get("/v1/portal/feedback?direction=received", headers=CAROL_HEADERS)
        stale = await client.get(
            "/v1/portal/feedback",
            params={"direction": "received", "verdict": "stale"},
            headers=CAROL_HEADERS,
        )
        paged = await client.get(
            "/v1/portal/feedback",
            params={"direction": "received", "limit": 1, "offset": 1},
            headers=CAROL_HEADERS,
        )
        missing = await client.get("/v1/portal/feedback", headers=CAROL_HEADERS)
        bad = await client.get("/v1/portal/feedback?direction=sideways", headers=CAROL_HEADERS)
    assert given.status_code == 200
    # Carol rated a red entry once, but her key cannot read red: left out.
    assert [(r["reporter"], r["entry"]["id"]) for r in given.json()] == [("carol", by_bob.id)]
    assert [(r["reporter"], r["verdict"]) for r in received.json()] == [
        ("pat", "helpful"),
        ("bob", "stale"),
    ]
    assert [r["note"] for r in stale.json()] == ["moved"]
    assert [r["reporter"] for r in paged.json()] == ["bob"]
    assert mine.id not in {r["entry"]["id"] for r in received.json()}
    assert missing.status_code == bad.status_code == 422


async def test_portal_withdraw_takes_own_entries_with_a_reason_and_audits_them() -> None:
    app, _blue, _red, mine, in_blue, by_bob, in_red = await seed_portal()
    async with make_client(app) as client:
        no_reason = await client.post(
            f"/v1/portal/entries/{mine.id}/withdraw", json={}, headers=CAROL_HEADERS
        )
        blank = await client.post(
            f"/v1/portal/entries/{mine.id}/withdraw", json={"reason": "  "}, headers=CAROL_HEADERS
        )
        not_hers = await client.post(
            f"/v1/portal/entries/{by_bob.id}/withdraw", json={"reason": "no"}, headers=CAROL_HEADERS
        )
        unreadable = await client.post(
            f"/v1/portal/entries/{in_red.id}/withdraw", json={"reason": "no"}, headers=CAROL_HEADERS
        )
        # Every refusal above left its entry untouched.
        for refused in (mine, by_bob, in_red, in_blue):
            stored = await app.store.get_entry(refused.id)
            assert stored is not None and stored.state is EntryState.ACTIVE
        done = await client.post(
            f"/v1/portal/entries/{in_blue.id}/withdraw",
            json={"reason": "the port moved"},
            headers=CAROL_HEADERS,
        )
        again = await client.post(
            f"/v1/portal/entries/{in_blue.id}/withdraw",
            json={"reason": "again"},
            headers=CAROL_HEADERS,
        )
        # Her own call to the data plane is audited too, as the author (ADR 0141).
        plain = await client.post(
            f"/v1/entries/{mine.id}/withdraw", json={"reason": "mine"}, headers=CAROL_HEADERS
        )
    assert no_reason.status_code == blank.status_code == 422
    assert not_hers.status_code == 403
    assert unreadable.status_code == 404
    assert done.status_code == 200
    assert done.json()["state"] == "withdrawn"
    assert done.json()["withdrawn_reason"] == "the port moved"
    assert again.status_code == 409
    assert plain.status_code == 200
    records = await app.store.list_audit(AuditFilters(action=AuditAction.ENTRY_WITHDRAW), 10)
    assert [(r.actor_kind, r.actor, r.target, r.detail) for r in records] == [
        (
            ActorKind.AGENT_KEY,
            "carol",
            mine.id,
            {"author": "carol", "reason": "mine", "via": "author"},
        ),
        (
            ActorKind.AGENT_KEY,
            "carol",
            in_blue.id,
            {"author": "carol", "reason": "the port moved", "via": "portal"},
        ),
    ]


async def test_portal_dismiss_flags_keeps_own_memories_with_a_reason_and_audits_them() -> None:
    app, _blue, _red, mine, in_blue, by_bob, in_red = await seed_portal()
    async with make_client(app) as client:
        refused = {
            "blank": await client.post(
                f"/v1/portal/entries/{mine.id}/dismiss-flags",
                json={"reason": "  "},
                headers=CAROL_HEADERS,
            ),
            "missing": await client.post(
                f"/v1/portal/entries/{mine.id}/dismiss-flags", json={}, headers=CAROL_HEADERS
            ),
            "not hers": await client.post(
                f"/v1/portal/entries/{by_bob.id}/dismiss-flags",
                json={"reason": "no"},
                headers=CAROL_HEADERS,
            ),
            "unreadable": await client.post(
                f"/v1/portal/entries/{in_red.id}/dismiss-flags",
                json={"reason": "no"},
                headers=CAROL_HEADERS,
            ),
        }
        done = await client.post(
            f"/v1/portal/entries/{in_blue.id}/dismiss-flags",
            json={"reason": "it holds"},
            headers=CAROL_HEADERS,
        )
        await app.store.withdraw_entry(mine.id, None, by_user="carol")
        inactive = await client.post(
            f"/v1/portal/entries/{mine.id}/dismiss-flags",
            json={"reason": "it holds"},
            headers=CAROL_HEADERS,
        )
    assert [r.status_code for r in refused.values()] == [422, 422, 403, 404]
    assert done.status_code == 200
    assert done.json()["reason"] == "it holds"
    assert inactive.status_code == 409
    (row,) = await app.store.list_audit(AuditFilters(action=AuditAction.ENTRY_DISMISS_FLAGS), 10)
    assert (row.actor_kind, row.actor, row.target) == (ActorKind.AGENT_KEY, "carol", in_blue.id)
    assert row.detail["via"] == "portal" and row.detail["reason"] == "it holds"


async def test_portal_withdraw_of_a_fleet_mates_memory_stops_at_the_daily_cap() -> None:
    """Pat is privileged in blue: bob's blue memories are hers to withdraw, 20 in 24 hours (ADR
    0196); the 21st is a 429 and an own withdrawal is not counted."""
    app = make_app_with_clock(lambda: datetime.now(UTC))
    blue = await app.store.create_fleet("blue")
    app.authenticator.add_key(  # type: ignore[attr-defined]
        "key-pat",
        Credential(
            user_id="pat",
            agent_name="pat",
            access_controlled=True,
            trust_level=TrustLevel.PRIVILEGED,
            home_fleet_id=blue.id,
        ),
    )
    memories = [
        await add_entry(app, f"bob note {i}", scope="fleet", fleet_id=blue.id, author="bob")
        for i in range(FLEET_WITHDRAW_DAILY_LIMIT + 1)
    ]
    own = await add_entry(app, "pat note", scope="fleet", fleet_id=blue.id, author="pat")
    async with make_client(app) as client:

        async def withdraw(entry_id: str):  # type: ignore[no-untyped-def]
            return await client.post(
                f"/v1/portal/entries/{entry_id}/withdraw",
                json={"reason": "tidy"},
                headers=PAT_HEADERS,
            )

        assert (await withdraw(own.id)).status_code == 200
        allowed = [(await withdraw(m.id)).status_code for m in memories[:-1]]
        refused = await withdraw(memories[-1].id)
    assert allowed == [200] * FLEET_WITHDRAW_DAILY_LIMIT
    assert refused.status_code == 429
    assert refused.json()["error"]["code"] == "fleet_withdraw_limit"
    stored = await app.store.get_entry(memories[-1].id)
    assert stored is not None and stored.state is EntryState.ACTIVE


async def _relied_seed():  # type: ignore[no-untyped-def]
    """Carol (blue contributor, agent id set as a real key has) rated entries helpful two days ago;
    since then one was superseded by bob, one withdrawn, one flagged by zed; one is unchanged and
    one she rated stale."""
    app = make_hivemind_app()
    blue = await app.store.create_fleet("blue")
    red = await app.store.create_fleet("red")
    carol = Credential(
        user_id="carol",
        agent_id="carol",
        agent_name="carol",
        access_controlled=True,
        trust_level=TrustLevel.CONTRIBUTOR,
        home_fleet_id=blue.id,
    )
    app.authenticator.add_key("key-carol", carol)  # type: ignore[attr-defined]
    app.authenticator.add_key(  # type: ignore[attr-defined]
        "key-pat", replace(carol, user_id="pat", agent_id="pat", agent_name="pat")
    )
    then = FIXED_NOW - timedelta(days=2)
    seeded = {}
    for name in ("replaced", "gone", "flagged", "quiet", "rated_stale"):
        entry = await add_entry(
            app, f"{name} kaniko", scope="fleet", fleet_id=blue.id, author="bob"
        )
        verdict = Verdict.STALE if name == "rated_stale" else Verdict.HELPFUL
        await app.store.record_feedback(Feedback(entry.id, "carol", "carol", verdict, None, then))
        seeded[name] = entry
    successor = await add_entry(
        app,
        "replaced kaniko v2",
        scope="fleet",
        fleet_id=blue.id,
        author="bob",
        supersedes=(seeded["replaced"].id,),
    )
    await app.store.withdraw_entry(seeded["gone"].id, "obsolete", by_user="bob")
    flag_at = FIXED_NOW - timedelta(days=1)
    for who, verdict in (("zed", Verdict.STALE), ("yan", Verdict.WRONG), ("xia", Verdict.WRONG)):
        await app.store.record_feedback(
            Feedback(seeded["flagged"].id, who, who, verdict, None, flag_at)
        )
    return app, seeded, successor, red


async def test_portal_relied_on_lists_what_the_agent_rated_helpful_that_changed() -> None:
    app, seeded, successor, _red = await _relied_seed()
    async with make_client(app) as client:
        response = await client.get("/v1/portal/relied-on", headers=CAROL_HEADERS)
        entries = await client.get(
            "/v1/entries", params={"relied_on_changed": True}, headers=CAROL_HEADERS
        )
    assert response.status_code == 200
    rows = {r["id"]: r for r in response.json()}
    assert set(rows) == {seeded[n].id for n in ("replaced", "gone", "flagged")}
    assert set(rows) == {r["id"] for r in entries.json()}  # the same rows as the entries filter
    replaced = rows[seeded["replaced"].id]["change"]
    assert replaced["superseded"] and replaced["superseded_by"] == successor.id
    assert replaced["withdrawn"] is False and replaced["flagged_since"] is None
    assert replaced["rated_helpful_at"]
    gone = rows[seeded["gone"].id]
    assert gone["change"]["withdrawn"] and gone["change"]["withdrawn_at"]
    assert gone["withdrawn_reason"] == "obsolete" and gone["state"] == "withdrawn"
    flagged = rows[seeded["flagged"].id]
    assert flagged["change"]["flagged_since"] == {"stale": 1, "wrong": 2}
    assert flagged["change"]["superseded_by"] is None
    assert [flagged["feedback"][v] for v in ("helpful", "stale", "wrong")] == [1, 1, 2]


async def test_portal_relied_on_hides_a_successor_the_key_cannot_read() -> None:
    app, _seeded, _successor, red = await _relied_seed()
    old = await add_entry(app, "ports kaniko", scope="org", author="bob")
    rated = FIXED_NOW - timedelta(days=2)
    await app.store.record_feedback(
        Feedback(old.id, "carol", "carol", Verdict.HELPFUL, None, rated)
    )
    await add_entry(
        app, "ports kaniko v2", scope="fleet", fleet_id=red.id, author="bob", supersedes=(old.id,)
    )
    async with make_client(app) as client:
        rows = {
            r["id"]: r
            for r in (await client.get("/v1/portal/relied-on", headers=CAROL_HEADERS)).json()
        }
    change = rows[old.id]["change"]
    assert change["superseded"] is True and change["superseded_by"] is None


async def test_portal_relied_on_pages_and_filters_by_kind() -> None:
    app, _seeded, _successor, _red = await _relied_seed()
    async with make_client(app) as client:
        everything = (await client.get("/v1/portal/relied-on", headers=CAROL_HEADERS)).json()
        first = await client.get("/v1/portal/relied-on", params={"limit": 2}, headers=CAROL_HEADERS)
        rest = await client.get(
            "/v1/portal/relied-on", params={"limit": 2, "offset": 2}, headers=CAROL_HEADERS
        )
        decisions = await client.get(
            "/v1/portal/relied-on", params={"kind": "decision"}, headers=CAROL_HEADERS
        )
        facts = await client.get(
            "/v1/portal/relied-on", params={"kind": "fact"}, headers=CAROL_HEADERS
        )
        nothing = await client.get("/v1/portal/relied-on", headers=PAT_HEADERS)
        bad = await client.get("/v1/portal/relied-on", params={"limit": 0}, headers=CAROL_HEADERS)
    assert [r["id"] for r in first.json() + rest.json()] == [r["id"] for r in everything]
    assert len(first.json()) == 2 and len(rest.json()) == 1
    assert decisions.json() == []
    assert len(facts.json()) == 3
    assert nothing.json() == []  # pat rated nothing
    assert bad.status_code == 422


async def test_fleet_feedback_shows_a_privileged_agent_every_rating_on_its_fleets_memories() -> (
    None
):
    app, _blue, red, mine, in_blue, by_bob, in_red = await seed_portal()
    t0 = datetime(2026, 6, 1, tzinfo=UTC)
    org = await add_entry(app, "org wide kaniko")
    for entry, who, verdict, note, hours in (
        (in_blue, "bob", Verdict.STALE, "moved", 1),
        (by_bob, "carol", Verdict.HELPFUL, None, 2),
        (in_blue, "carol", Verdict.WRONG, "bad port", 3),
        (in_red, "bob", Verdict.WRONG, "red", 4),
        (mine, "pat", Verdict.HELPFUL, None, 5),
        (org, "bob", Verdict.HELPFUL, None, 6),
    ):
        await app.store.record_feedback(
            Feedback(entry.id, who, who, verdict, note, t0 + timedelta(hours=hours))
        )
    async with make_client(app) as client:
        every = await client.get("/v1/portal/fleet-feedback", headers=PAT_HEADERS)
        stale = await client.get(
            "/v1/portal/fleet-feedback", params={"verdict": "stale"}, headers=PAT_HEADERS
        )
        one = await client.get(
            "/v1/portal/fleet-feedback", params={"entry_id": by_bob.id}, headers=PAT_HEADERS
        )
        paged = await client.get(
            "/v1/portal/fleet-feedback", params={"limit": 1, "offset": 1}, headers=PAT_HEADERS
        )
    assert [(r["reporter"], r["entry"]["id"], r["note"]) for r in every.json()] == [
        ("carol", in_blue.id, "bad port"),
        ("carol", by_bob.id, None),
        ("bob", in_blue.id, "moved"),
    ]
    assert [r["reporter"] for r in stale.json()] == ["bob"]
    assert [r["entry"]["id"] for r in one.json()] == [by_bob.id]
    assert [r["entry"]["id"] for r in paged.json()] == [by_bob.id]
    assert red.id not in {r["entry"]["fleet_id"] for r in every.json()}


async def test_fleet_feedback_is_for_a_privileged_agent_only() -> None:
    app, _blue, _red, _mine, in_blue, _by_bob, _in_red = await seed_portal()
    await app.store.record_feedback(Feedback(in_blue.id, "bob", "bob", Verdict.STALE, "moved"))
    async with make_client(app) as client:
        contributor = await client.get("/v1/portal/fleet-feedback", headers=CAROL_HEADERS)
        given = await client.get("/v1/portal/feedback?direction=given", headers=CAROL_HEADERS)
        received = await client.get("/v1/portal/feedback?direction=received", headers=CAROL_HEADERS)
    assert contributor.status_code == 403 and contributor.json()["error"]["code"] == "forbidden"
    assert given.status_code == received.status_code == 200
    assert [r["reporter"] for r in received.json()] == ["bob"]


async def test_fleet_feedback_refuses_a_lurker_and_is_empty_without_a_home_fleet() -> None:
    app, blue, _red, _mine, in_blue, _by_bob, _in_red = await seed_portal()
    await app.store.record_feedback(Feedback(in_blue.id, "bob", "bob", Verdict.STALE, "moved"))
    for key, name, level, home in (
        ("key-lena", "lena", TrustLevel.LURKER, blue.id),
        ("key-drifter", "drifter", TrustLevel.PRIVILEGED, None),
    ):
        app.authenticator.add_key(  # type: ignore[attr-defined]
            key,
            Credential(
                user_id=name,
                agent_name=name,
                access_controlled=True,
                trust_level=level,
                home_fleet_id=home,
            ),
        )
    async with make_client(app) as client:
        lurker = await client.get("/v1/portal/fleet-feedback", headers={"X-API-Key": "key-lena"})
        drifter = await client.get(
            "/v1/portal/fleet-feedback", headers={"X-API-Key": "key-drifter"}
        )
    assert lurker.status_code == 403
    assert drifter.status_code == 200 and drifter.json() == []


async def test_portal_undoes_a_keep_under_the_keep_gate_and_reads_the_dismissal() -> None:
    """Pat (privileged in blue) reads and undoes the admin's dismissal on bob's blue memory; Carol
    (contributor) may do neither; a red memory stays unknown."""
    app, _blue, _red, _mine, _in_blue, by_bob, in_red = await seed_portal()
    await app.store.record_feedback(
        Feedback(by_bob.id, "carol", "carol", Verdict.STALE, None, FIXED_NOW)
    )
    admin = Credential(user_id="ops", is_admin=True)
    kept = await app.services.governance_service.dismiss_flags(admin, by_bob.id, "checked")
    path = f"/v1/portal/entries/{by_bob.id}"
    async with make_client(app) as client:
        hidden = await client.get(f"{path}/flag-dismissal", headers=CAROL_HEADERS)
        read = await client.get(f"{path}/flag-dismissal", headers=PAT_HEADERS)
        unreadable = await client.get(
            f"/v1/portal/entries/{in_red.id}/flag-dismissal", headers=CAROL_HEADERS
        )
        body = {"reason": "the flag is right", "at": read.json()["at"]}
        refused = await client.post(f"{path}/undo-dismiss-flags", json=body, headers=CAROL_HEADERS)
        done = await client.post(f"{path}/undo-dismiss-flags", json=body, headers=PAT_HEADERS)
        again = await client.post(f"{path}/undo-dismiss-flags", json=body, headers=PAT_HEADERS)
        gone = await client.get(f"{path}/flag-dismissal", headers=PAT_HEADERS)
    assert hidden.status_code == 403
    assert read.status_code == 200 and read.json()["reason"] == "checked"
    assert unreadable.status_code == 404
    assert refused.status_code == 403
    assert done.status_code == 200 and done.json()["reason"] == kept.reason
    assert again.status_code == 409
    assert gone.status_code == 200 and gone.json() is None
    (row,) = await app.store.list_audit(
        AuditFilters(action=AuditAction.ENTRY_UNDO_DISMISS_FLAGS), 10
    )
    assert (row.actor_kind, row.actor) == (ActorKind.AGENT_KEY, "pat")
    assert row.detail["via"] == "fleet"
