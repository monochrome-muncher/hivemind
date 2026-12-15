"""The REST surface over a real ``PgStore``: the largest body the cap allows is
still storable, because Postgres refuses a tsvector over 1 MB (ADR 0040).

The 422s for U+0000, lone surrogates, int64 overflow and out-of-range dates
come from validation before the store, so ``tests/unit/test_input_hardening*.py``
pins them.

Skips cleanly when Postgres is unreachable.
"""

from __future__ import annotations

import json

import httpx
import pytest
from tests.builders import KeyedAuthenticator
from tests.fakes import FakeEmbedder, make_search_config
from tests.pg import ensure_migrated, reset_tables

from hivemind.api.deps import create_app
from hivemind.api.main import create_app_for_config
from hivemind.config import Settings
from hivemind.domain.validation import MAX_BODY_CHARS
from hivemind.ports import Credential
from hivemind.store import PgStore

KEY = {"X-API-Key": "key-alice"}


@pytest.fixture
async def client():
    settings = Settings()
    dsn = settings.database_url
    await ensure_migrated(dsn, settings.embedding_dim)
    await reset_tables(dsn)
    store = PgStore(dsn)
    authenticator = KeyedAuthenticator(
        {
            "key-alice": Credential(user_id="alice", agent_id="agent-alice"),
            "key-admin": Credential(user_id="ops", agent_id="admin-agent", is_admin=True),
            "key-org": Credential(user_id="org", is_org=True, access_controlled=True),
        }
    )
    hivemind = create_app_for_config(
        settings,
        store=store,
        embedder=FakeEmbedder(dimension=settings.embedding_dim),
        authenticator=authenticator,  # type: ignore[arg-type]
        search_config=make_search_config(),
    )
    transport = httpx.ASGITransport(app=create_app(hivemind))
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://hivemind.test") as c:
            yield c
    finally:
        await store.close()


async def test_the_largest_allowed_body_of_distinct_words_is_stored(
    client: httpx.AsyncClient,
) -> None:
    """The body cap keeps the tsvector (1 MB limit) writable (SP-3)."""
    words, size, i = [], 0, 0
    while size < MAX_BODY_CHARS - 10:
        word = f"w{i:x}"
        words.append(word)
        size += len(word) + 1
        i += 1
    body = " ".join(words)[:MAX_BODY_CHARS].ljust(MAX_BODY_CHARS, " ")
    resp = await client.post(
        "/v1/entries", json={"kind": "fact", "summary": "big", "body": body}, headers=KEY
    )
    assert resp.status_code == 201, resp.text
    stored = await client.get(f"/v1/entries/{resp.json()['id']}", headers=KEY)
    assert stored.status_code == 200, stored.text
    assert stored.json()["body"] == body  # every character, not a truncation
    over = await client.post(
        "/v1/entries",
        json={"kind": "fact", "summary": "big", "body": body + "x"},
        headers=KEY,
    )
    assert over.status_code == 422
    error = over.json()["error"]
    assert error["code"] == "invalid_entry"
    assert f"body must be at most {MAX_BODY_CHARS} characters" in error["message"]


ADMIN = {"X-API-Key": "key-admin"}


@pytest.mark.parametrize("moment", ["0001-01-01T00:00:00+14:00", "9999-12-31T23:59:59-14:00"])
async def test_a_caller_timestamp_beyond_postgres_range_is_a_422_not_a_500(
    client: httpx.AsyncClient, moment: str
) -> None:
    written = await client.post("/v1/entries", json={"kind": "fact", "summary": "s"}, headers=KEY)
    entry_id = written.json()["id"]
    await client.post(
        f"/v1/admin/entries/{entry_id}/dismiss-flags", json={"reason": "checked"}, headers=ADMIN
    )
    undo = await client.post(
        f"/v1/admin/entries/{entry_id}/undo-dismiss-flags",
        json={"reason": "r", "at": moment},
        headers=ADMIN,
    )
    rejected = await client.post(
        "/v1/admin/agents/nobody/reject", json={"created_at": moment}, headers=ADMIN
    )
    bulk = await client.post(
        "/v1/admin/agents/reject",
        json={"requests": [{"name": "nobody", "created_at": moment}]},
        headers=ADMIN,
    )
    assert [r.status_code for r in (undo, rejected, bulk)] == [422, 422, 422]
    assert {r.json()["error"]["code"] for r in (undo, rejected, bulk)} == {"invalid_input"}


async def test_searching_as_an_agent_with_a_nul_in_its_name_is_a_422_not_a_500(
    client: httpx.AsyncClient,
) -> None:
    resp = await client.post(
        "/v1/admin/search",
        content=json.dumps({"query": "x", "as_agent": "a\x00b"}),
        headers={**ADMIN, "content-type": "application/json"},
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["code"] == "invalid_input"
