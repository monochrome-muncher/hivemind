"""A same-origin web app over ``hivemind-api`` (ADR 0029), the base of the admin panel and the agent
portal: static UI, an **allowlisted** ``/v1/*`` proxy (no CORS on the API) and strict security
headers. The key lives in ``sessionStorage``, so the Content-Security-Policy is what keeps an
injected script from using it.

The proxy forwards ``X-API-Key`` and never logs a header or a body: some responses carry a raw key.
It refuses a state-changing call a browser marks as cross-site, and an opt-in Host allowlist
refuses a request addressed to any other name (ADR 0194).
"""

from __future__ import annotations

import logging
import re
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Mapping
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from http.cookiejar import Cookie, CookieJar, DefaultCookiePolicy
from pathlib import Path
from urllib.parse import quote, urlsplit
from urllib.request import Request as UrllibRequest

import httpx
from starlette.applications import Starlette
from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import BaseRoute, Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from hivemind.domain.validation import MAX_REQUEST_BODY_BYTES

logger = logging.getLogger(__name__)

Allowlist = tuple[tuple[str, re.Pattern[str]], ...]

_FORWARDED_REQUEST_HEADERS = ("x-api-key", "content-type", "accept")
# What the API says about an answer beside its body: a degraded or loose search, the recency hint
# applied, and when to retry a 503.
_RELAYED_RESPONSE_HEADERS = (
    "retry-after",
    "x-hivemind-closest",
    "x-hivemind-degraded",
    "x-hivemind-recency",
)
# httpx sends only ASCII header values; a key is visible ASCII, without spaces. The shared
# browser client sends an empty X-API-Key when signed out, which counts as no key.
_API_KEY = re.compile(r"[\x21-\x7e]+")
_TEXT_HEADERS = ("content-type", "accept")
_HEADER_TEXT = re.compile(r"[\x20-\x7e]*")
# The allowlisted calls the API answers without a key (SPEC §5.1, ADR 0188).
_PUBLIC_PATHS = frozenset({"health", "portal/register"})
_STATE_CHANGING_METHODS = frozenset({"POST", "PATCH", "PUT", "DELETE"})
_DEFAULT_PORTS = (":80", ":443")
# One allowed Host entry: ``name``, ``name:port`` or ``name:*`` (``[::1]:8090`` for IPv6).
_HOST_ENTRY = re.compile(r"(\[[0-9a-f:.]+\]|[^\s/@*:\[\]]+)(:(\d+|\*))?")
# The probe kubelet calls with the pod IP as its Host.
_HOST_EXEMPT_PATH = "/healthz"

CONTENT_SECURITY_POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; "
    "connect-src 'self'; img-src 'self' data:; font-src 'self'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
SECURITY_HEADERS = {
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
}


class _NoCookies(DefaultCookiePolicy):
    """Stores no cookie and sends none: one upstream ``Set-Cookie`` must never reach another user."""

    def set_ok(self, cookie: Cookie, request: UrllibRequest) -> bool:
        return False

    def return_ok(self, cookie: Cookie, request: UrllibRequest) -> bool:
        return False


def allowlist(pairs: Iterable[tuple[str, str]]) -> Allowlist:
    """Compile (method, path-regex) pairs; each regex matches the whole path after ``/v1/``."""
    return tuple((method, re.compile(pattern)) for method, pattern in pairs)


def allows(allowed: Allowlist, method: str, path: str) -> bool:
    """Whether ``allowed`` forwards ``method /v1/<path>``."""
    return any(m == method and p.fullmatch(path) for m, p in allowed)


def _error(status: int, code: str, message: str) -> JSONResponse:
    """The API's own error envelope, so the UI handles one shape."""
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def parse_allowed_hosts(value: str, *, setting: str) -> tuple[str, ...]:
    """The lower-cased entries of the comma-separated ``value``; a malformed one is a startup error."""
    entries = tuple(item.strip().lower() for item in value.split(",") if item.strip())
    for entry in entries:
        if not _HOST_ENTRY.fullmatch(entry):
            raise ValueError(f"{setting}: {entry!r} is not a host (use name, name:port or name:*)")
    return entries


def host_is_allowed(allowed_hosts: Iterable[str], host: str) -> bool:
    """Whether ``host`` equals an entry, or starts with ``name:`` for a ``name:*`` entry."""
    host = host.lower()
    return any(
        host == entry or (entry.endswith(":*") and host.startswith(entry[:-1]))
        for entry in allowed_hosts
    )


def _authority(value: str) -> str:
    """``host[:port]`` lower-cased, without a default port."""
    value = value.lower()
    for port in _DEFAULT_PORTS:
        value = value.removesuffix(port)
    return value


def _is_cross_site(method: str, headers: Mapping[str, str]) -> bool:
    """Whether a browser marked this state-changing call as coming from another site.

    ``Sec-Fetch-Site`` decides when present. Otherwise ``Origin`` must name the ``Host`` the request
    was sent to (the scheme is ignored: TLS usually ends at the ingress). A call with neither header
    is not from a browser.
    """
    if method not in _STATE_CHANGING_METHODS:
        return False
    fetch_site = headers.get("sec-fetch-site")
    if fetch_site is not None:
        return fetch_site != "same-origin"
    origin = headers.get("origin")
    if origin is None:
        return False
    try:
        origin_authority = urlsplit(origin).netloc
    except ValueError:
        return True
    # An opaque origin (``null``) has no authority and matches no Host.
    return not origin_authority or _authority(origin_authority) != _authority(
        headers.get("host", "")
    )


def create_proxy_app(
    api_url: str,
    *,
    allowed: Allowlist,
    static_dir: Path,
    shared_static: tuple[Path, Iterable[str]] | None = None,
    name: str,
    api_url_setting: str,
    verify: bool | str = True,
    transport: httpx.AsyncBaseTransport | None = None,
    timeout: float = 30.0,
    allowed_hosts: str = "",
    allowed_hosts_setting: str,
) -> Starlette:
    """Build a web app serving ``static_dir`` and proxying ``allowed`` calls to ``api_url``.

    ``shared_static`` also serves the named files of another folder (ADR 0091). ``name`` appears in
    refusals, ``api_url_setting`` in the startup error. ``verify`` and ``transport`` go to httpx
    (a CA bundle path; tests route straight into an API app). ``allowed_hosts`` is a comma-separated
    Host allowlist (empty: any Host); ``allowed_hosts_setting`` names it in the startup error.
    """
    base = api_url.rstrip("/")
    if not base:
        raise ValueError(f"{api_url_setting} is required")
    client = httpx.AsyncClient(
        base_url=base,
        verify=verify,
        transport=transport,
        timeout=timeout,
        cookies=CookieJar(policy=_NoCookies()),
    )
    hosts = parse_allowed_hosts(allowed_hosts, setting=allowed_hosts_setting)
    proxy = _ApiProxy(client, allowed, refusal=f"{name} does not forward this call")
    middleware = [Middleware(SecurityHeaders), Middleware(StaticCacheHeaders)]
    if hosts:
        middleware.append(Middleware(HostAllowlist, allowed_hosts=hosts))
    return Starlette(
        routes=_routes(proxy, static_dir, shared_static),
        middleware=middleware,
        lifespan=_closing(client),
    )


def _closing(client: httpx.AsyncClient) -> Callable[[Starlette], AbstractAsyncContextManager[None]]:
    """A lifespan that closes ``client`` on shutdown."""

    @asynccontextmanager
    async def lifespan(_app: Starlette) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await client.aclose()

    return lifespan


def _routes(
    proxy: _ApiProxy, static_dir: Path, shared_static: tuple[Path, Iterable[str]] | None
) -> list[BaseRoute]:
    routes: list[BaseRoute] = [
        Route("/", _index(static_dir), name="index"),
        Route("/healthz", _healthz, name="healthz"),
        Route(
            "/v1/{path:path}",
            proxy.forward,
            methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
            name="proxy",
        ),
    ]
    if shared_static is not None:
        shared_dir, names = shared_static
        for file_name in names:
            # Exact names only: nothing else of the other folder is served.
            routes.append(Route(f"/static/{file_name}", _file(shared_dir / file_name)))
    routes.append(Mount("/static", StaticFiles(directory=static_dir), name="static"))
    return routes


def _index(static_dir: Path) -> Callable[[Request], Awaitable[Response]]:
    """The route endpoint serving the UI's ``index.html``."""

    async def index(_request: Request) -> Response:
        return FileResponse(static_dir / "index.html", headers={"Cache-Control": "no-cache"})

    return index


async def _healthz(_request: Request) -> Response:
    """The app's own probe — does not depend on the API being up."""
    return JSONResponse({"status": "ok"})


class _ApiProxy:
    """Forwards the allowlisted ``/v1/*`` calls to ``hivemind-api`` through
    ``client``, refusing the rest with the API's own error envelope."""

    def __init__(self, client: httpx.AsyncClient, allowed: Allowlist, *, refusal: str) -> None:
        self._client = client
        self._allowed = allowed
        self._refusal = refusal

    async def forward(self, request: Request) -> Response:
        path = request.path_params["path"]
        if not allows(self._allowed, request.method, path):
            return _error(404, "not_proxied", self._refusal)
        upstream_path = _upstream_path(path)
        if upstream_path is None:
            return _error(404, "not_proxied", self._refusal)
        if _is_cross_site(request.method, request.headers):
            return _error(403, "cross_site_request", "cross-site requests are not accepted")
        # The API's pre-auth guard (ADR 0040) applies here too: otherwise any body would be
        # buffered, with no key at all, before the API could refuse it.
        api_key = request.headers.get("x-api-key") or None
        if (api_key is None and path not in _PUBLIC_PATHS) or (
            api_key is not None and not _API_KEY.fullmatch(api_key)
        ):
            return _error(401, "missing_api_key", "the X-API-Key header is required")
        if not all(_HEADER_TEXT.fullmatch(request.headers.get(name, "")) for name in _TEXT_HEADERS):
            return _error(400, "invalid_header", "a Content-Type or Accept header is not ASCII")
        body = await _read_body(request, MAX_REQUEST_BODY_BYTES)
        if body is None:
            return _error(
                413, "payload_too_large", f"request body exceeds {MAX_REQUEST_BODY_BYTES} bytes"
            )
        try:
            upstream = await self._client.request(
                request.method,
                upstream_path,
                params=str(request.query_params),
                headers=_picked(request.headers, _FORWARDED_REQUEST_HEADERS),
                content=body,
            )
        except httpx.HTTPError as exc:
            # Type only: the message can echo the request.
            logger.warning("hivemind-api unreachable: %s", type(exc).__name__)
            return _error(502, "api_unreachable", "hivemind-api could not be reached")
        return _relay(upstream)


def _upstream_path(path: str) -> str | None:
    """The API path for the decoded proxied ``path``, or ``None`` for one with a dot segment."""
    # Starlette percent-DECODES ``path`` (ADR 0040). Re-quote every segment so a name holding ``?``,
    # ``#``, ``%`` or ``/`` reaches the resource the allowlist matched, and refuse dot segments
    # (httpx would collapse them onto a different route).
    segments = path.split("/")
    if any(segment in (".", "..") for segment in segments):
        return None
    return "/v1/" + "/".join(quote(segment, safe="") for segment in segments)


def _picked(headers: Mapping[str, str], names: Iterable[str]) -> dict[str, str]:
    return {name: headers[name] for name in names if headers.get(name)}


def _relay(upstream: httpx.Response) -> Response:
    """The API's answer with its ``_RELAYED_RESPONSE_HEADERS``, marked uncacheable."""
    response = Response(
        content=upstream.content,
        status_code=upstream.status_code,
        headers=_picked(upstream.headers, _RELAYED_RESPONSE_HEADERS),
        media_type=upstream.headers.get("content-type"),
    )
    # Some bodies are raw keys (agent create or activate, key replace, org-key rotate).
    response.headers["Cache-Control"] = "no-store"
    return response


def _file(path: Path) -> Callable[[Request], Awaitable[Response]]:
    """A route endpoint serving one fixed file."""

    async def serve(_request: Request) -> Response:
        return FileResponse(path)

    return serve


async def _read_body(request: Request, limit: int) -> bytes | None:
    """The request body, or ``None`` once it exceeds ``limit`` bytes (declared, then streamed)."""
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > limit:
        return None
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


class SecurityHeaders:
    """Pure-ASGI middleware: add ``SECURITY_HEADERS`` to every HTTP response."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS.items():
                    headers.setdefault(name, value)
            await send(message)

        await self.app(scope, receive, send_with_headers)


class HostAllowlist:
    """Pure-ASGI middleware: answer 421 to an HTTP request whose ``Host`` matches none of
    ``allowed_hosts`` (a DNS-rebinding page reaches the app under its own name). ``/healthz`` is
    exempt."""

    def __init__(self, app: ASGIApp, allowed_hosts: tuple[str, ...]) -> None:
        self.app = app
        self.allowed_hosts = allowed_hosts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"] != _HOST_EXEMPT_PATH:
            host = Headers(scope=scope).get("host", "")
            if not host_is_allowed(self.allowed_hosts, host):
                refusal = _error(421, "misdirected_host", "this host name is not served here")
                await refusal(scope, receive, send)
                return
        await self.app(scope, receive, send)


class StaticCacheHeaders:
    """Pure-ASGI middleware: ``Cache-Control: no-cache`` on every ``/static/`` response. The bundle
    is unversioned, and a browser caching a module across a redeploy runs old code unnoticed;
    ``no-cache`` revalidates against the ETag ``StaticFiles`` sends (a 304 when unchanged)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/static/"):
            await self.app(scope, receive, send)
            return

        async def send_with_cache(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Cache-Control"] = "no-cache"
            await send(message)

        await self.app(scope, receive, send_with_cache)
