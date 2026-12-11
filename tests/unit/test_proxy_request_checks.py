"""The proxy's browser-facing checks (ADR 0192): cross-site state-changing calls are refused, and an
opt-in Host allowlist refuses any other name. Driven through both front ends."""

from __future__ import annotations

from collections.abc import Callable

import httpx
import pytest
from starlette.applications import Starlette

from hivemind.admin.app import create_admin_app
from hivemind.portal.app import create_portal_app
from hivemind.webapp import host_is_allowed, parse_allowed_hosts

Factory = Callable[..., Starlette]
FRONT_ENDS = [
    pytest.param(create_admin_app, "/v1/admin/fleets", id="admin"),
    pytest.param(create_portal_app, "/v1/portal/register", id="portal"),
]
KEY = {"X-API-Key": "hm_any"}


def _client(
    factory: Factory, *, hosts: str = "", base: str = "http://panel.test"
) -> tuple[httpx.AsyncClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    app = factory(
        "http://hivemind-api.test", transport=httpx.MockTransport(handler), allowed_hosts=hosts
    )
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=base), seen


# -- cross-site refusal --------------------------------------------------------


@pytest.mark.parametrize(
    ("factory", "method", "path"),
    [
        (create_admin_app, "POST", "/v1/admin/fleets"),
        (create_admin_app, "PATCH", "/v1/admin/fleets/f"),
        (create_admin_app, "PUT", "/v1/admin/fleets/f/phase"),
        (create_admin_app, "DELETE", "/v1/admin/fleets/f/phase"),
        (create_portal_app, "POST", "/v1/portal/register"),
        (create_portal_app, "PUT", "/v1/portal/entries/e/pin"),
        (create_portal_app, "DELETE", "/v1/portal/entries/e/pin"),
    ],
)
@pytest.mark.parametrize(
    "headers",
    [
        {"Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "same-site"},
        {"Sec-Fetch-Site": "none"},
        {"Origin": "http://evil.test"},
        {"Origin": "http://panel.test:8081"},
        {"Origin": "null"},
        {"Origin": "not a url"},
        {"Origin": "http://[::1"},
        {"Sec-Fetch-Site": "cross-site", "Origin": "http://panel.test"},
        {"Sec-Fetch-Site": "same-site", "Origin": "http://panel.test"},
    ],
)
async def test_a_cross_site_state_change_is_refused_before_anything_is_forwarded(
    factory: Factory, method: str, path: str, headers: dict[str, str]
) -> None:
    client, seen = _client(factory)
    async with client:
        response = await client.request(method, path, headers=headers)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "cross_site_request"
    assert seen == []


@pytest.mark.parametrize(("factory", "path"), FRONT_ENDS)
async def test_the_cross_site_check_comes_before_the_missing_key_refusal(
    factory: Factory, path: str
) -> None:
    client, _ = _client(factory)
    async with client:
        response = await client.post(path, headers={"Origin": "http://evil.test"})
    assert response.status_code == 403


@pytest.mark.parametrize(("factory", "path"), FRONT_ENDS)
@pytest.mark.parametrize(
    "headers",
    [
        {"Sec-Fetch-Site": "same-origin"},
        {"Sec-Fetch-Site": "same-origin", "Origin": "http://elsewhere.test"},
        {"Origin": "http://panel.test"},
        {"Origin": "https://PANEL.test"},
        {},
    ],
)
async def test_a_same_origin_or_header_less_state_change_is_forwarded(
    factory: Factory, path: str, headers: dict[str, str]
) -> None:
    client, seen = _client(factory)
    async with client:
        response = await client.post(path, headers={**KEY, **headers})
    assert response.status_code == 200
    assert len(seen) == 1


@pytest.mark.parametrize(
    ("base", "origin"),
    [
        ("http://panel.test:80", "https://panel.test"),
        ("http://panel.test", "https://panel.test:443"),
        ("http://panel.test:8090", "http://panel.test:8090"),
        ("http://[::1]:8090", "http://[::1]:8090"),
    ],
)
async def test_the_origin_is_compared_with_the_host_ignoring_case_scheme_and_default_ports(
    base: str, origin: str
) -> None:
    client, seen = _client(create_portal_app, base=base)
    async with client:
        response = await client.post("/v1/portal/register", headers={"Origin": origin})
    assert response.status_code == 200
    assert len(seen) == 1


@pytest.mark.parametrize(("factory", "path"), FRONT_ENDS)
async def test_a_get_is_not_checked(factory: Factory, path: str) -> None:
    client, seen = _client(factory)
    async with client:
        response = await client.get(
            "/v1/health", headers={"Sec-Fetch-Site": "cross-site", "Origin": "http://evil.test"}
        )
    assert response.status_code == 200
    assert len(seen) == 1


async def test_an_unproxied_call_is_still_a_404_not_a_cross_site_refusal() -> None:
    client, _ = _client(create_portal_app)
    async with client:
        response = await client.post("/v1/entries", headers={"Origin": "http://evil.test"})
    assert response.status_code == 404


# -- the Host allowlist --------------------------------------------------------


@pytest.mark.parametrize(("factory", "path"), FRONT_ENDS)
async def test_an_unlisted_host_is_misdirected_on_every_route(factory: Factory, path: str) -> None:
    client, seen = _client(factory, hosts="panel.example.com", base="http://evil.test")
    async with client:
        responses = [
            await client.get("/"),
            await client.get("/static/nothing.js"),
            await client.get("/v1/health"),
            await client.post(path, headers=KEY),
        ]
    for response in responses:
        assert response.status_code == 421
        assert response.json()["error"]["code"] == "misdirected_host"
        assert response.headers["x-frame-options"] == "DENY"
    assert seen == []


@pytest.mark.parametrize(("factory", "path"), FRONT_ENDS)
@pytest.mark.parametrize("base", ["http://panel.example.com", "http://PANEL.Example.com"])
async def test_a_listed_host_passes(factory: Factory, path: str, base: str) -> None:
    client, seen = _client(factory, hosts="panel.example.com", base=base)
    async with client:
        response = await client.post(path, headers=KEY)
    assert response.status_code == 200
    assert len(seen) == 1


async def test_a_name_with_a_port_matches_only_that_port() -> None:
    hosts = "panel:8090"
    on_port, _ = _client(create_portal_app, hosts=hosts, base="http://panel:8090")
    other_port, _ = _client(create_portal_app, hosts=hosts, base="http://panel:9000")
    no_port, _ = _client(create_portal_app, hosts=hosts, base="http://panel")
    async with on_port, other_port, no_port:
        assert (await on_port.get("/v1/health")).status_code == 200
        assert (await other_port.get("/v1/health")).status_code == 421
        assert (await no_port.get("/v1/health")).status_code == 421


async def test_a_wildcard_port_matches_any_port_but_not_the_bare_name() -> None:
    wild, _ = _client(create_portal_app, hosts="panel:*", base="http://panel:9000")
    bare, _ = _client(create_portal_app, hosts="panel:*", base="http://panel")
    async with wild, bare:
        assert (await wild.get("/v1/health")).status_code == 200
        assert (await bare.get("/v1/health")).status_code == 421


async def test_an_ipv6_host_is_matched_with_its_brackets() -> None:
    client, _ = _client(create_portal_app, hosts="[::1]:*", base="http://[::1]:8090")
    async with client:
        assert (await client.get("/v1/health")).status_code == 200


@pytest.mark.parametrize(("factory", "path"), FRONT_ENDS)
async def test_healthz_answers_whatever_the_host(factory: Factory, path: str) -> None:
    client, _ = _client(factory, hosts="panel.example.com", base="http://10.1.2.3:8080")
    async with client:
        response = await client.get("/healthz")
    assert response.status_code == 200


async def test_a_missing_host_header_is_misdirected() -> None:
    app = create_portal_app(
        "http://hivemind-api.test",
        transport=httpx.MockTransport(lambda _r: httpx.Response(200)),
        allowed_hosts="panel.example.com",
    )
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/v1/health",
        "headers": [],
        "query_string": b"",
    }
    sent: list[dict] = []

    async def receive() -> dict:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict) -> None:
        sent.append(message)

    await app(scope, receive, send)  # type: ignore[arg-type]
    assert sent[0]["status"] == 421


@pytest.mark.parametrize(("factory", "path"), FRONT_ENDS)
async def test_an_empty_setting_checks_no_host(factory: Factory, path: str) -> None:
    client, _ = _client(factory, hosts=" , ", base="http://anything.test")
    async with client:
        assert (await client.post(path, headers=KEY)).status_code == 200


# -- parsing -------------------------------------------------------------------


def test_the_entries_are_trimmed_and_lower_cased() -> None:
    parsed = parse_allowed_hosts(" Panel.Example.com , panel:*,[::1]:8090,", setting="S")
    assert parsed == ("panel.example.com", "panel:*", "[::1]:8090")


@pytest.mark.parametrize(
    "entry", ["https://panel.example.com", "panel/path", "pan el", "*.example.com", "panel:", "a@b"]
)
def test_a_malformed_entry_is_a_startup_error_naming_the_setting(entry: str) -> None:
    with pytest.raises(ValueError, match="HIVEMIND_PORTAL_ALLOWED_HOSTS"):
        parse_allowed_hosts(f"ok.example.com,{entry}", setting="HIVEMIND_PORTAL_ALLOWED_HOSTS")


def test_the_apps_refuse_a_malformed_setting_at_startup() -> None:
    with pytest.raises(ValueError, match="HIVEMIND_ADMIN_ALLOWED_HOSTS"):
        create_admin_app("http://api.test", allowed_hosts="https://x")
    with pytest.raises(ValueError, match="HIVEMIND_PORTAL_ALLOWED_HOSTS"):
        create_portal_app("http://api.test", allowed_hosts="https://x")


@pytest.mark.parametrize(
    ("allowed", "host", "expected"),
    [
        (("a",), "a", True),
        (("a",), "a:80", False),
        (("a:*",), "a:80", True),
        (("a:*",), "ab:80", False),
        (("a:*",), "a", False),
        (("a:1",), "A:1", True),
        ((), "a", False),
    ],
)
def test_host_matching_mirrors_the_mcp_setting(
    allowed: tuple[str, ...], host: str, expected: bool
) -> None:
    assert host_is_allowed(allowed, host) is expected


# -- the settings reach the apps -----------------------------------------------


@pytest.mark.parametrize(
    ("module", "api_var", "hosts_var"),
    [
        ("hivemind.admin.main", "HIVEMIND_ADMIN_API_URL", "HIVEMIND_ADMIN_ALLOWED_HOSTS"),
        ("hivemind.portal.main", "HIVEMIND_PORTAL_API_URL", "HIVEMIND_PORTAL_ALLOWED_HOSTS"),
    ],
)
async def test_main_builds_the_app_with_the_configured_hosts(
    monkeypatch: pytest.MonkeyPatch, module: str, api_var: str, hosts_var: str
) -> None:
    import importlib

    main = importlib.import_module(module)
    served: list[Starlette] = []
    monkeypatch.setattr(main.uvicorn, "run", lambda app, **_kw: served.append(app))
    monkeypatch.setenv(api_var, "http://hivemind-api.test")
    monkeypatch.setenv(hosts_var, "panel.example.com")
    main.run()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=served[0]), base_url="http://evil.test"
    ) as client:
        assert (await client.get("/")).status_code == 421
