"""The agent portal ASGI app (ADR 0095): ``hivemind.webapp`` with the portal UI, the admin panel's
shared modules (ADR 0091) and the portal allowlist.

Reachable: what an agent key may read, the portal's own routes, the key lock (ADR 0117) and the key
request, which needs no key (ADR 0188). No data-plane write, no feedback, nothing of the admin
surface.
"""

from __future__ import annotations

from pathlib import Path

import httpx
from starlette.applications import Starlette

from hivemind.admin.app import STATIC_DIR as ADMIN_STATIC_DIR
from hivemind.webapp import allowlist, allows, create_proxy_app

__all__ = ["SHARED_MODULES", "STATIC_DIR", "create_portal_app", "is_allowed"]

STATIC_DIR = Path(__file__).parent / "static"

# Admin panel files served as they are (generic modules, ADR 0091, plus stylesheet, icon, font);
# nothing else of that folder.
SHARED_MODULES = (
    "ui.js",
    "client.js",
    "lists.js",
    "memfilters.js",
    "csv.js",
    "drawer.js",
    "cleanupblocks.js",
    "charts.js",
    "fleetchart.js",
    "explain.js",
    "since.js",
    "tagdir.js",
    "nearcopyrows.js",
    "admin.css",
    "favicon.svg",
    "icons.svg",
    "outfit.woff2",
)

# (method, path-regex) pairs forwarded; everything else is 404. Matched whole, after `/v1/`.
_ALLOWED = allowlist(
    (
        ("GET", r"health"),
        ("GET", r"whoami"),
        # The sign-in screen's key request: the one call that needs no key (ADR 0188).
        ("POST", r"portal/register"),
        # The data plane's own reads (one entry with ?history, the fleet's pins), bounded by the
        # key's visibility.
        ("GET", r"entries/[^/]+"),
        ("GET", r"pins"),
        # The portal's own routes.
        ("GET", r"portal/entries"),
        ("POST", r"portal/search"),
        ("GET", r"portal/tags"),
        ("GET", r"portal/feedback"),
        ("GET", r"portal/fleet-feedback"),
        ("GET", r"portal/flagged"),
        ("GET", r"portal/fleet-flagged"),
        ("GET", r"portal/relied-on"),
        ("POST", r"portal/entries/[^/]+/withdraw"),
        ("POST", r"portal/entries/[^/]+/dismiss-flags"),
        ("POST", r"portal/entries/[^/]+/undo-dismiss-flags"),
        ("GET", r"portal/entries/[^/]+/flag-dismissal"),
        ("POST", r"portal/entries/[^/]+/move-to-self"),
        ("PUT", r"portal/entries/[^/]+/pin"),
        ("DELETE", r"portal/entries/[^/]+/pin"),
        # Agent self-service cleanup.
        ("POST", r"portal/cleanup"),
        ("GET", r"portal/cleanups"),
        ("POST", r"portal/cleanups/[^/]+/undo"),
        # History page.
        ("GET", r"portal/history"),
        # The home page's fleet activity chart (ADR 0165).
        ("GET", r"portal/fleet-activity"),
        ("GET", r"portal/near-copies"),
        # Locks the signed-in key, nothing else.
        ("POST", r"portal/key/lock"),
    )
)


def is_allowed(method: str, path: str) -> bool:
    """Whether the proxy forwards ``method /v1/<path>`` (ADR 0095)."""
    return allows(_ALLOWED, method, path)


def create_portal_app(
    api_url: str,
    *,
    verify: bool | str = True,
    transport: httpx.AsyncBaseTransport | None = None,
    timeout: float = 30.0,
    allowed_hosts: str = "",
) -> Starlette:
    return create_proxy_app(
        api_url,
        allowed=_ALLOWED,
        static_dir=STATIC_DIR,
        shared_static=(ADMIN_STATIC_DIR, SHARED_MODULES),
        name="the agent portal",
        api_url_setting="HIVEMIND_PORTAL_API_URL",
        verify=verify,
        transport=transport,
        timeout=timeout,
        allowed_hosts=allowed_hosts,
        allowed_hosts_setting="HIVEMIND_PORTAL_ALLOWED_HOSTS",
    )
