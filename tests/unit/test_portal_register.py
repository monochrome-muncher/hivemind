"""The portal's key request (ADR 0188): ``POST /v1/portal/register`` takes no key and creates the
``pending`` agent an org-key registration creates, with the requester's note."""

from __future__ import annotations

import httpx
import pytest

from hivemind.api.deps import HivemindApp
from hivemind.domain.access import AgentStatus, TrustLevel
from hivemind.domain.audit import ActorKind, AuditAction, AuditFilters
from hivemind.domain.validation import (
    MAX_AGENT_REQUEST_NOTE_CHARS,
    InvalidInput,
    validate_agent_request_note,
)
from tests.fakes import make_client, make_rest_app

ADMIN = {"X-API-Key": "hm_admin"}
REQUEST = {"name": "billing-bot", "owner_alias": "Dana", "note": "Reviews payments pull requests"}


async def _post(
    app: HivemindApp, body: object, headers: dict[str, str] | None = None
) -> httpx.Response:
    async with make_client(app) as client:
        return await client.post("/v1/portal/register", json=body, headers=headers)


async def test_a_request_without_a_key_creates_a_pending_agent_with_its_note() -> None:
    app = make_rest_app()
    response = await _post(app, REQUEST)
    assert response.status_code == 201
    assert response.json() == {
        "name": "billing-bot",
        "status": "pending",
        "already_registered": False,
    }
    agent = await app.store.get_agent("billing-bot")
    assert agent is not None
    assert (agent.status, agent.trust_level, agent.home_fleet_id) == (
        AgentStatus.PENDING,
        TrustLevel.UNTRUSTED,
        None,
    )
    assert (agent.owner_alias, agent.note) == ("Dana", "Reviews payments pull requests")


async def test_a_key_sent_along_is_ignored_even_when_it_is_wrong() -> None:
    app = make_rest_app()
    response = await _post(app, REQUEST, headers={"X-API-Key": "not-a-key"})
    assert response.status_code == 201


async def test_the_same_owner_asking_again_gets_the_status_and_changes_nothing() -> None:
    app = make_rest_app()
    await _post(app, REQUEST)
    again = await _post(app, {**REQUEST, "owner_alias": " dana ", "note": "something else"})
    assert again.status_code == 200
    assert again.json() == {"name": "billing-bot", "status": "pending", "already_registered": True}
    agent = await app.store.get_agent("billing-bot")
    assert agent is not None and agent.note == REQUEST["note"]
    audited = await app.store.list_audit(AuditFilters(action=AuditAction.AGENT_REGISTER), 10)
    assert len(audited) == 1


async def test_another_owner_or_a_case_variant_gets_the_same_bare_conflict() -> None:
    app = make_rest_app()
    await _post(app, REQUEST)
    other_owner = await _post(app, {**REQUEST, "owner_alias": "Mallory"})
    case_variant = await _post(app, {**REQUEST, "name": "Billing-Bot"})
    assert other_owner.status_code == case_variant.status_code == 409
    assert other_owner.json() == case_variant.json()
    assert other_owner.json()["error"]["code"] == "name_conflict"
    text = other_owner.text.lower()
    assert "dana" not in text and "pending" not in text


@pytest.mark.parametrize(
    "body",
    [
        {"name": "", "owner_alias": "Dana"},
        {"name": "has space", "owner_alias": "Dana"},
        {"name": "bücher", "owner_alias": "Dana"},
        {"name": "x" * 64, "owner_alias": "Dana"},
        {"name": "admin", "owner_alias": "Dana"},
        {"name": "ORG", "owner_alias": "Dana"},
        {"name": "dev", "owner_alias": "Dana"},
        {"name": "shared", "owner_alias": "Dana"},
        {"name": "bot", "owner_alias": ""},
        {"name": "bot", "owner_alias": "   "},
        {"name": "bot"},
        {"name": "bot", "owner_alias": "Da\u200bna"},
        {"name": "bot", "owner_alias": "x" * 129},
        {"name": "bot", "owner_alias": ".."},
        {"name": "bot", "owner_alias": "/lead"},
        {"name": "bot", "owner_alias": "a/../b"},
        {"name": "bot", "owner_alias": "Dana", "note": "n" * (MAX_AGENT_REQUEST_NOTE_CHARS + 1)},
        {"name": "bot", "owner_alias": "Dana", "note": "zero\u200bwidth"},
        {"name": "bot", "owner_alias": "Dana", "note": "bell\x07"},
        {"name": "bot", "owner_alias": "Dana", "note": "nul\x00"},
    ],
)
async def test_an_invalid_request_is_a_422_and_creates_nothing(body: dict[str, str]) -> None:
    app = make_rest_app()
    response = await _post(app, body)
    assert response.status_code == 422
    assert await app.store.list_agents() == []


async def test_the_note_is_optional_trimmed_and_may_have_line_breaks() -> None:
    app = make_rest_app()
    await _post(app, {"name": "no-note", "owner_alias": "Dana"})
    await _post(app, {"name": "blank-note", "owner_alias": "Dana", "note": "  \n "})
    await _post(app, {"name": "two-lines", "owner_alias": "Dana", "note": " first\nsecond\tend "})
    notes = {a.name: a.note for a in await app.store.list_agents()}
    assert notes == {"no-note": None, "blank-note": None, "two-lines": "first\nsecond\tend"}


async def test_the_note_may_be_exactly_the_limit() -> None:
    app = make_rest_app()
    note = "n" * MAX_AGENT_REQUEST_NOTE_CHARS
    assert (await _post(app, {**REQUEST, "note": note})).status_code == 201


async def test_a_new_request_is_audited_as_a_portal_registration() -> None:
    app = make_rest_app()
    await _post(app, REQUEST)
    [row] = await app.store.list_audit(AuditFilters(action=AuditAction.AGENT_REGISTER), 10)
    assert (row.actor_kind, row.actor, row.target) == (ActorKind.PORTAL, "portal", "billing-bot")
    assert dict(row.detail) == {"via": "portal", "owner_alias": "Dana"}
    assert "note" not in row.detail


async def test_a_refused_request_is_not_audited() -> None:
    app = make_rest_app()
    await _post(app, {**REQUEST, "name": "admin"})
    assert await app.store.list_audit(AuditFilters(), 10) == []


async def test_the_other_portal_routes_still_refuse_a_missing_or_non_agent_key() -> None:
    app = make_rest_app()
    async with make_client(app) as client:
        missing = await client.get("/v1/portal/entries")
        admin = await client.get("/v1/portal/entries", headers=ADMIN)
    assert missing.status_code == 401
    assert admin.status_code == 403


async def test_the_note_reaches_the_admin_list_and_no_other_view() -> None:
    app = make_rest_app()
    await _post(app, REQUEST)
    async with make_client(app) as client:
        listed = await client.get("/v1/admin/agents", headers=ADMIN)
        patched = await client.patch(
            "/v1/admin/agents/billing-bot", json={"owner_alias": "Dana K"}, headers=ADMIN
        )
    assert listed.json()[0]["note"] == REQUEST["note"]
    assert "note" not in patched.json()


async def test_an_org_key_registration_has_no_note() -> None:
    app = make_rest_app()
    async with make_client(app) as client:
        await client.post(
            "/v1/agents",
            json={"name": "alice", "owner_alias": "john"},
            headers={"X-API-Key": "hm_org"},
        )
        listed = await client.get("/v1/admin/agents", headers=ADMIN)
    assert listed.json()[0]["note"] is None


@pytest.mark.parametrize(
    ("raw", "stored"),
    [(None, None), ("", None), ("  ", None), (" a ", "a"), ("a\r\nb", "a\r\nb")],
)
def test_the_note_validator(raw: str | None, stored: str | None) -> None:
    assert validate_agent_request_note(raw) == stored


def test_the_note_validator_refuses_hidden_characters() -> None:
    with pytest.raises(InvalidInput, match="control or zero-width"):
        validate_agent_request_note("a\u200bb")


@pytest.mark.parametrize(
    ("method", "path", "allowed"),
    [
        ("POST", "/v1/portal/register/", {307, 401, 404}),
        ("GET", "/v1/portal/register", {405}),
        ("PUT", "/v1/portal/register", {405}),
        ("DELETE", "/v1/portal/register", {405}),
        ("POST", "/v1/portal/Register", {401, 404}),
        ("POST", "/v1/portal/register/extra", {401, 404}),
    ],
)
async def test_only_a_plain_post_opens_the_keyless_route(
    method: str, path: str, allowed: set[int]
) -> None:
    app = make_rest_app()
    async with make_client(app) as client:
        response = await client.request(method, path, json=REQUEST)
    assert response.status_code in allowed, response.status_code
    assert await app.store.list_agents() == []
