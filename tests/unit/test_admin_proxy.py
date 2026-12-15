"""The admin panel's Python proxy app (``hivemind-admin``, ADR 0029).

Pins the proxy allowlist, the headers that do and do not cross, the
security headers, and that no key ever reaches a log line, end to end
through the proxy into an in-process ``hivemind-api``.
"""

from __future__ import annotations

import logging
import re

import httpx
import pytest

from hivemind.admin import app as admin_module
from hivemind.admin.app import CONTENT_SECURITY_POLICY, create_admin_app, is_allowed
from hivemind.api.deps import create_app
from hivemind.api.main import create_app_for_config
from hivemind.config import Settings
from hivemind.domain.access import TrustLevel
from hivemind.memstore import MemoryStore
from hivemind.portal import app as portal_module
from tests.fakes import FakeAuthenticator, make_clock, make_embedder, make_search_config

ADMIN = {"X-API-Key": "hm_admin"}


def _api():
    hivemind = create_app_for_config(
        Settings(),
        store=MemoryStore(make_clock()),
        embedder=make_embedder(),
        authenticator=FakeAuthenticator(),
        search_config=make_search_config(),
    )
    return hivemind, create_app(hivemind)


def _panel(transport: httpx.AsyncBaseTransport) -> httpx.AsyncClient:
    app = create_admin_app("http://hivemind-api.test", transport=transport)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://admin.test")


# -- the allowlist -----------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "health"),
        ("GET", "metrics"),
        ("GET", "admin/agents"),
        ("POST", "admin/agents"),
        ("GET", "admin/fleets"),
        ("POST", "admin/fleets"),
        ("GET", "admin/audit-log"),
        ("POST", "admin/agents/alice/activate"),
        ("POST", "admin/agents/alice/revoke"),
        ("POST", "admin/agents/reject"),  # the bulk rejection; "reject" is also a possible name
        ("POST", "admin/agents/reject/reject"),
        ("POST", "admin/agents/alice/key"),
        ("PATCH", "admin/agents/alice"),
        ("POST", "admin/org-key/rotate"),
        ("GET", "admin/entries"),
        ("GET", "admin/entries/abc123"),
        ("POST", "admin/entries/abc123/withdraw"),
        ("POST", "admin/entries/abc123/restore"),
        ("POST", "admin/entries/abc123/dismiss-flags"),
        ("POST", "admin/search"),
        ("GET", "admin/activity"),
        ("GET", "admin/feedback"),
        ("GET", "admin/fleets/abc/pins"),
        ("GET", "admin/fleets/abc/activity"),
        ("GET", "admin/flagged"),
        ("GET", "admin/near-copies"),
        ("GET", "admin/tags"),
        ("POST", "admin/fleets/abc/merge"),
        ("PATCH", "admin/fleets/abc"),
        ("PUT", "admin/fleets/abc/phase"),
        ("DELETE", "admin/fleets/abc/phase"),
        ("PUT", "admin/agents/alice/role"),
        ("DELETE", "admin/agents/alice/role"),
        ("POST", "admin/agents/alice/rename"),
        ("POST", "admin/fleets/abc/move"),
        ("GET", "admin/fleet-merges"),
        ("POST", "admin/fleet-merges/abc/undo"),
        ("POST", "admin/agents/alice/retire"),
        ("POST", "admin/owners/jane.doe/offboard"),
        ("POST", "admin/owners/ops/jane/offboard"),  # an alias may hold a slash
        ("GET", "admin/successions"),
        ("POST", "admin/successions/alice/undo"),
        ("POST", "admin/agents/bob/cleanup"),
        ("GET", "admin/agent-cleanups"),
        ("POST", "admin/agent-cleanups/abc/undo"),
        ("POST", "admin/entries/abc/redact"),
    ],
)
def test_the_admin_surface_is_forwarded(method: str, path: str) -> None:
    assert is_allowed(method, path)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "entries"),
        ("POST", "entries"),
        ("POST", "search"),
        ("POST", "agents"),  # registration is org-key self-service, not admin
        ("POST", "entries/x/withdraw"),
        ("GET", "admin/agents/alice/activate"),  # right path, wrong method
        ("DELETE", "admin/agents/alice"),
        ("PATCH", "admin/agents/alice/extra"),
        ("GET", "admin/agents/../../entries"),
        ("GET", "admin/audit-logx"),
        ("GET", "portal/history"),  # the portal's own route, never the admin proxy's
        ("GET", "admin/entries/x/withdraw"),  # right path, wrong method
        ("DELETE", "admin/entries/x"),
        ("PATCH", "admin/entries/x"),
        ("POST", "admin/entries"),
        ("PUT", "admin/entries/x/withdraw"),
        ("GET", "admin/entries/x/restore"),  # right path, wrong method
        ("POST", "admin/entries//restore"),
        ("GET", "admin/entries/x/dismiss-flags"),  # right path, wrong method
        ("GET", "admin/search"),
        ("POST", "admin/activity"),
        ("POST", "admin/feedback"),
        ("GET", "admin/feedback/x"),
        ("POST", "admin/fleets/abc/pins"),
        ("GET", "admin/fleets/abc/pins/x"),
        ("GET", "admin/fleets//pins"),
        ("POST", "admin/fleets/abc/activity"),
        ("GET", "admin/fleets/abc/activity/x"),
        ("POST", "admin/flagged"),
        ("POST", "admin/tags"),
        ("GET", "admin/tags/x"),
        ("GET", "portal/tags"),
        ("GET", "admin/flagged/x"),
        ("POST", "admin/near-copies"),
        ("GET", "admin/near-copies/x"),
        ("GET", "admin/entries/x/extra"),
        ("GET", "admin/entries/"),
        ("GET", "admin/fleets/abc/merge"),  # right path, wrong method
        ("POST", "admin/fleets//merge"),
        ("GET", "admin/fleets/abc/move"),  # right path, wrong method
        ("GET", "admin/fleets/abc/phase"),  # right path, wrong method
        ("POST", "admin/fleets/abc/phase"),
        ("PUT", "admin/fleets//phase"),
        ("GET", "admin/agents/alice/role"),  # right path, wrong method
        ("POST", "admin/agents/alice/role"),
        ("PUT", "admin/agents//role"),
        ("GET", "admin/agents/alice/rename"),  # right path, wrong method
        ("PUT", "admin/agents/alice/rename"),
        ("POST", "admin/agents//rename"),
        ("POST", "admin/agents/alice/rename/x"),
        ("POST", "admin/fleets//move"),
        ("POST", "admin/fleets/abc/move/x"),
        ("POST", "admin/fleets/abc/merge/x"),
        ("POST", "admin/fleet-merges"),
        ("GET", "admin/fleet-merges/abc"),
        ("GET", "admin/fleet-merges/abc/undo"),
        ("DELETE", "admin/fleet-merges/abc"),
        ("POST", "admin/fleet-merges//undo"),
        ("GET", "admin/agents/alice/retire"),  # right path, wrong method
        ("POST", "admin/agents//retire"),
        ("POST", "admin/owners//offboard"),
        ("POST", "admin/owners/jane/offboard/x"),
        ("GET", "admin/owners/jane/offboard"),
        ("GET", "admin/owners"),
        ("POST", "admin/agents/alice/retire/x"),
        ("POST", "admin/successions"),
        ("GET", "admin/successions/alice"),
        ("GET", "admin/successions/alice/undo"),
        ("DELETE", "admin/successions/alice"),
        ("POST", "admin/successions//undo"),
        ("GET", "admin/agents/bob/cleanup"),  # right path, wrong method
        ("POST", "admin/agents//cleanup"),
        ("POST", "admin/agents/bob/cleanup/x"),
        ("POST", "admin/agent-cleanups"),
        ("GET", "admin/agent-cleanups/abc"),
        ("GET", "admin/agent-cleanups/abc/undo"),
        ("DELETE", "admin/agent-cleanups/abc"),
        ("POST", "admin/agent-cleanups//undo"),
    ],
)
def test_everything_else_is_refused(method: str, path: str) -> None:
    assert not is_allowed(method, path)


# -- the upstream URL is built from re-quoted segments (ADR 0040, ADMIN-1) ---------


@pytest.mark.parametrize(
    ("incoming", "upstream_raw_path"),
    [
        ("/v1/admin/agents/bob%23", b"/v1/admin/agents/bob%23"),
        ("/v1/admin/agents/x%3Fy", b"/v1/admin/agents/x%3Fy"),
        ("/v1/admin/agents/a%2541", b"/v1/admin/agents/a%2541"),
        ("/v1/admin/agents/a%20b", b"/v1/admin/agents/a%20b"),
        ("/v1/admin/agents/a.b", b"/v1/admin/agents/a.b"),
    ],
)
async def test_a_name_with_reserved_url_characters_reaches_the_same_resource(
    incoming: str, upstream_raw_path: bytes
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    async with _panel(httpx.MockTransport(handler)) as panel:
        resp = await panel.patch(incoming, json={"trust_level": 1}, headers=ADMIN)
    assert resp.status_code == 200
    [request] = seen
    assert request.url.raw_path == upstream_raw_path
    assert request.url.query == b""


@pytest.mark.parametrize("segment", ["%2e%2e", "%2E%2E", "%2e", "."])
async def test_dot_segments_are_refused_not_collapsed(segment: str) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    async with _panel(httpx.MockTransport(handler)) as panel:
        revoke = await panel.post(f"/v1/admin/agents/{segment}/revoke", headers=ADMIN)
        patch = await panel.patch(f"/v1/admin/agents/{segment}", json={}, headers=ADMIN)
    assert revoke.status_code == patch.status_code == 404
    assert seen == []


async def test_an_alias_the_panel_cannot_offboard_is_refused_and_a_slash_alias_is_not() -> None:
    hivemind, api = _api()
    await hivemind.store.register_agent("alice", "ops/jane")
    async with _panel(httpx.ASGITransport(app=api)) as panel:
        refused = await panel.patch(
            "/v1/admin/agents/alice", json={"owner_alias": ".."}, headers=ADMIN
        )
        preview = await panel.post(
            "/v1/admin/owners/ops%2Fjane/offboard",
            json={"mode": "revoke", "dry_run": True},
            headers=ADMIN,
        )
    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "invalid_input"
    assert preview.status_code == 200
    assert [a["name"] for a in preview.json()["agents"]] == ["alice"]


async def test_patching_bob_hash_through_the_panel_does_not_touch_bob() -> None:
    """The reported bug: PATCH on ``bob%23`` mutated ``bob``."""
    hivemind, api_app = _api()
    fleet = await hivemind.store.create_fleet("f")
    for name in ("bob", "bob#"):  # a legacy name: registration now refuses '#'
        await hivemind.store.register_agent(name, None)
        await hivemind.store.activate_agent(
            name, trust_level=TrustLevel.LURKER, home_fleet_id=fleet.id
        )
    async with _panel(httpx.ASGITransport(app=api_app)) as panel:
        resp = await panel.patch("/v1/admin/agents/bob%23", json={"trust_level": 3}, headers=ADMIN)
    assert resp.status_code == 200
    assert resp.json()["name"] == "bob#"
    assert (await hivemind.store.get_agent("bob")).trust_level is TrustLevel.LURKER
    assert (await hivemind.store.get_agent("bob#")).trust_level is TrustLevel.PRIVILEGED


# -- the allowlists name real API routes ----------------------------------------------


def _api_routes_from(spec: dict) -> set[tuple[str, str]]:
    """The API's (METHOD, path after /v1/) pairs, ``{id}`` as the allowlist's ``[^/]+``."""
    return {
        (method.upper(), re.sub(r"\{[^}]+\}", "[^/]+", path.removeprefix("/v1/")))
        for path, operations in spec["paths"].items()
        if path.startswith("/v1/")
        for method in operations
    }


@pytest.mark.parametrize("front_end", ["admin", "portal"])
async def test_every_allowlisted_call_names_a_real_api_route(front_end: str) -> None:
    """A renamed API route would otherwise turn into a silent 404 at the proxy."""
    allowed = {"admin": admin_module._ALLOWED, "portal": portal_module._ALLOWED}[front_end]
    _, api_app = _api()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=api_app), base_url="http://api.test"
    ) as api:
        routes = _api_routes_from((await api.get("/openapi.json")).json())
    assert allowed
    for method, pattern in allowed:
        # ``[^/].*`` is a ``{name:path}`` parameter, which the OpenAPI document shows as ``{name}``.
        path = pattern.pattern.replace("[^/].*", "[^/]+")
        assert (method, path) in routes, (method, pattern.pattern)


STATIC_TRAVERSALS = [
    "/static/../webapp.py",
    "/static/%2e%2e/webapp.py",
    "/static/%2E%2E/webapp.py",
    "/static/..%2Fwebapp.py",
    "/static/%2e%2e%2fwebapp.py",
    "/static/..%2F..%2Fapi%2Fdeps.py",
    "/static/%2e%2e/admin/app.py",
    "/static//etc/passwd",
]


@pytest.mark.parametrize("front_end", ["admin", "portal"])
@pytest.mark.parametrize("path", STATIC_TRAVERSALS)
async def test_static_never_serves_a_file_outside_its_folder(front_end: str, path: str) -> None:
    create = {"admin": create_admin_app, "portal": portal_module.create_portal_app}[front_end]
    app = create("http://hivemind-api.test")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://panel.test"
    ) as panel:
        resp = await panel.get(path)
    assert resp.status_code in (400, 404)
    assert "import " not in resp.text and "root:" not in resp.text


# -- what crosses the proxy ----------------------------------------------------


async def test_only_the_key_and_content_headers_cross() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=[])

    async with _panel(httpx.MockTransport(handler)) as panel:
        await panel.get(
            "/v1/admin/audit-log?action=agent.revoke&limit=5",
            headers={**ADMIN, "Cookie": "session=abc", "Authorization": "Bearer x", "X-Other": "y"},
        )
    [request] = seen
    assert request.url.path == "/v1/admin/audit-log"
    assert dict(request.url.params) == {"action": "agent.revoke", "limit": "5"}
    assert request.headers["x-api-key"] == "hm_admin"
    for dropped in ("cookie", "authorization", "x-other"):
        assert dropped not in request.headers


@pytest.mark.parametrize(("front_end", "path"), [("admin", "admin"), ("portal", "portal")])
async def test_the_search_notices_cross_back_and_nothing_else(front_end: str, path: str) -> None:
    """The memory browser and the portal show the keyword-only notice from these headers."""
    notices = {
        "X-Hivemind-Degraded": "keyword-only",
        "X-Hivemind-Closest": "loose",
        "X-Hivemind-Recency": "ignore_age",
        "Retry-After": "2",
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json=[], headers={**notices, "Set-Cookie": "s=1", "X-Other": "y"}
        )

    create = {"admin": create_admin_app, "portal": portal_module.create_portal_app}[front_end]
    app = create("http://hivemind-api.test", transport=httpx.MockTransport(handler))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://panel.test"
    ) as panel:
        resp = await panel.post(f"/v1/{path}/search", json={"query": "q"}, headers=ADMIN)
    assert {name: resp.headers.get(name) for name in notices} == notices
    assert "set-cookie" not in resp.headers and "x-other" not in resp.headers
    assert resp.headers["cache-control"] == "no-store"


async def test_an_unreachable_api_is_a_502_in_the_api_error_shape(caplog) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom hm_admin", request=request)

    caplog.set_level(logging.DEBUG)
    async with _panel(httpx.MockTransport(handler)) as panel:
        resp = await panel.get("/v1/admin/agents", headers=ADMIN)
    assert resp.status_code == 502
    assert resp.json()["error"]["code"] == "api_unreachable"
    assert "hivemind-api unreachable: ConnectError" in caplog.text  # something was logged
    assert "hm_admin" not in caplog.text


# -- end to end into a real API app ----------------------------------------------


async def test_activation_through_the_proxy_returns_the_key_uncached_and_unlogged(
    caplog,
) -> None:
    hivemind, api_app = _api()
    await hivemind.store.register_agent("alice", "john")
    fleet = await hivemind.store.create_fleet("data-eng")
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.INFO, logger="httpx")  # other tests may have quieted it
    async with _panel(httpx.ASGITransport(app=api_app)) as panel:
        pending = await panel.get("/v1/admin/agents", headers=ADMIN)
        activated = await panel.post(
            "/v1/admin/agents/alice/activate",
            json={"trust_level": 2, "home_fleet_id": fleet.id},
            headers=ADMIN,
        )
        denied = await panel.get("/v1/admin/agents", headers={"X-API-Key": "hm_org"})
    assert [a["status"] for a in pending.json()] == ["pending"]
    assert activated.status_code == 200
    raw_key = activated.json()["key"]
    assert activated.headers["cache-control"] == "no-store"
    assert denied.status_code == 403  # the API still does the authorization
    assert "/v1/admin/agents/alice/activate" in caplog.text  # the proxied call was logged
    assert raw_key not in caplog.text
    assert "hm_admin" not in caplog.text


# -- the static bundle and its headers ----------------------------------------------


def test_the_csp_allows_only_same_origin_scripts_and_connections() -> None:
    directives = dict(d.strip().split(" ", 1) for d in CONTENT_SECURITY_POLICY.split(";"))
    assert directives["script-src"] == "'self'"
    assert directives["connect-src"] == "'self'"
    assert directives["default-src"] == "'none'"
    assert "unsafe" not in CONTENT_SECURITY_POLICY


# -- the pre-auth guard (ADR 0040), as on the API --------------------------------


async def test_a_keyless_call_is_refused_before_its_body_is_read() -> None:
    seen: list[httpx.Request] = []
    pulled: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    async def body():  # type: ignore[no-untyped-def]
        for _ in range(4):
            pulled.append(1)  # the app asked for another chunk
            yield b"x" * 1024

    async with _panel(httpx.MockTransport(handler)) as panel:
        resp = await panel.post("/v1/admin/fleets", content=body())
        health = await panel.get("/v1/health")
    assert resp.status_code == 401
    assert pulled == []
    assert resp.json()["error"]["code"] == "missing_api_key"
    # The public probe still needs no key.
    assert health.status_code == 200
    assert [r.url.path for r in seen] == ["/v1/health"]


@pytest.mark.parametrize("chunked", [False, True])
async def test_an_oversized_body_is_refused_and_never_forwarded(chunked: bool) -> None:
    from hivemind.domain.validation import MAX_REQUEST_BODY_BYTES

    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201, json={})

    big = b"x" * (MAX_REQUEST_BODY_BYTES + 1)

    async def stream():
        for i in range(0, len(big), 65536):
            yield big[i : i + 65536]

    async with _panel(httpx.MockTransport(handler)) as panel:
        resp = await panel.post(
            "/v1/admin/fleets", content=stream() if chunked else big, headers=ADMIN
        )
        ok = await panel.post("/v1/admin/fleets", json={"name": "f"}, headers=ADMIN)
    assert resp.status_code == 413
    assert resp.json()["error"]["code"] == "payload_too_large"
    assert ok.status_code == 201
    assert len(seen) == 1


# -- what the proxy never lets through to the upstream ---------------------------


@pytest.mark.parametrize("front_end", ["admin", "portal"])
async def test_an_upstream_cookie_never_reaches_a_later_upstream_request(front_end: str) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=[], headers={"Set-Cookie": "gateway=alice; Path=/"})

    create = {"admin": create_admin_app, "portal": portal_module.create_portal_app}[front_end]
    app = create("http://hivemind-api.test", transport=httpx.MockTransport(handler))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://panel.test"
    ) as panel:
        await panel.get("/v1/health")
        await panel.get("/v1/health")
    assert len(seen) == 2
    assert all("cookie" not in request.headers for request in seen)


@pytest.mark.parametrize("key", [b"hm_\xe9", b"hm key"])
async def test_a_key_httpx_cannot_send_is_the_missing_key_401_with_security_headers(
    key: bytes,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("nothing may be forwarded")

    app = create_admin_app("http://hivemind-api.test", transport=httpx.MockTransport(handler))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://admin.test"
    ) as panel:
        resp = await panel.get("/v1/admin/agents", headers=[(b"x-api-key", key)])
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "missing_api_key"
    assert resp.headers["x-frame-options"] == "DENY"


async def test_a_non_ascii_content_type_is_a_400_with_security_headers() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("nothing may be forwarded")

    app = create_admin_app("http://hivemind-api.test", transport=httpx.MockTransport(handler))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://admin.test"
    ) as panel:
        resp = await panel.post(
            "/v1/admin/fleets", headers=[(b"x-api-key", b"hm_admin"), (b"content-type", b"a\xe9")]
        )
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "invalid_header"
    assert resp.headers["x-frame-options"] == "DENY"


@pytest.mark.parametrize(
    ("method", "path"), [("POST", "/v1/portal/register"), ("GET", "/v1/health")]
)
async def test_a_public_call_with_an_empty_key_header_is_forwarded_without_it(
    method: str, path: str
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    app = portal_module.create_portal_app(
        "http://hivemind-api.test", transport=httpx.MockTransport(handler)
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://portal.test"
    ) as panel:
        resp = await panel.request(method, path, headers={"X-API-Key": ""}, json={})
    assert resp.status_code == 200
    assert len(seen) == 1
    assert "x-api-key" not in seen[0].headers


async def test_an_empty_key_header_is_the_missing_key_401_on_a_keyed_call() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("nothing may be forwarded")

    app = create_admin_app("http://hivemind-api.test", transport=httpx.MockTransport(handler))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://admin.test"
    ) as panel:
        resp = await panel.get("/v1/admin/agents", headers={"X-API-Key": ""})
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "missing_api_key"
