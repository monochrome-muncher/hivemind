# The proxy refuses cross-site calls, and the front ends can limit the Host

Amends [ADR 0188](0188-request-an-agent-key-from-the-portal-and-rejecting-frees-the-name.md) (the key-less route gets a browser-side guard) and [ADR 0029](0029-admin-panel-runner-with-a-browser-held-key.md) and [ADR 0095](0095-agent-portal.md) (what the same-origin proxy refuses). Follows the opt-in of [ADR 0042](0042-mcp-credential-is-reverified-per-call-and-fails-closed.md) decision 4.

Status: Accepted.

## Context

The admin panel and the agent portal are the same app (`webapp.py`): static files plus an allowlisted proxy to the REST API. Every call but two carries an `X-API-Key` header, which a page on another site cannot add without a CORS preflight the app never answers. `POST /v1/portal/register` (ADR 0188) is the exception: it takes no key, so a form or a `fetch` from any page the person visits can create pending agents through a portal the browser can reach. The security review of 2026-12-10 ("No Origin check in the proxy") found it.

An Origin check does not close the whole hole. In DNS rebinding the attacker's page runs under the attacker's name, which then resolves to the portal's IP. The browser sends `Origin` and `Host` both set to that name, so they agree, and the request is "same-origin" from the browser's side. A list of the Host names the app expects stops it. Many deployments already have that list in front of the app: an Ingress that routes by host refuses a Host it has no rule for. The exposure is where nothing does: a default backend or a host-less Ingress rule, a Service or pod IP or a NodePort the browser can reach directly, and compose.

## Decision

1. **A cross-site check on every state-changing call, always on.** For `POST`, `PATCH`, `PUT` and `DELETE` on an allowlisted `/v1/*` path, the proxy answers 403 `cross_site_request` in the API's error envelope when:
   - `Sec-Fetch-Site` is present and is not `same-origin`; or
   - it is absent, `Origin` is present, and it is `null` or its `host[:port]` differs from the request's `Host` (compared case-insensitively, a default port 80 or 443 dropped on both sides, the scheme ignored because TLS usually ends at the ingress).

   A request with neither header is not from a browser (curl, scripts, the plugin) and passes; the key checks still apply to it. `GET` is not checked. The check runs after the allowlist's 404 and before the missing-key 401 and the body read. The admin and portal pages call the proxy with `fetch` from their own origin, so their browsers send `Sec-Fetch-Site: same-origin`. Browsers send that header only in a secure context (HTTPS or localhost); on plain HTTP to another name, the same-origin `Origin` fallback is what lets the pages through.
2. **An opt-in Host allowlist for each front end.** `HIVEMIND_ADMIN_ALLOWED_HOSTS` and `HIVEMIND_PORTAL_ALLOWED_HOSTS` are comma-separated lists of `name`, `name:port` or `name:*` (IPv6 as `[::1]:8090`). They match as `HIVEMIND_MCP_ALLOWED_HOSTS` does, except that case is ignored: the Host must equal an entry, or, for a `name:*` entry, start with `name:`. A bare `name` matches only a Host with no port. Any HTTP request whose Host matches no entry, or that has none, gets 421 `misdirected_host` in the error envelope, `/healthz` excepted because kubelet probes it with the pod IP. The list is parsed once at startup and a malformed entry (a scheme, a path, a space, a wildcard other than the port, an empty port) stops the app with the setting's name. It is a pure-ASGI middleware inside the security-headers one, so the 421 carries the same headers.
3. **The Host list is empty by default**, which is today's behaviour. As in ADR 0042, a strict default would answer 421 to every ingress-fronted deployment, whose Host is the public name the app cannot guess. The operator sets it; the Kubernetes Deployments, `config/.env.example`, DEPLOY.md and the runbook say so, and say that the portal's value should be its internal ingress name. Anyone who reaches the app with `kubectl port-forward` must add `localhost:*` and `127.0.0.1:*` to the list. That is safe: a rebinding page always sends its own name as Host, never `localhost`, so those entries admit nobody the list is meant to stop. The compose files set exactly these two entries, because they publish on loopback only.

## Consequences

- A page on another site can no longer post to the portal's key request, or to anything else the proxy forwards, from a browser that sends `Sec-Fetch-Site` or `Origin` (every current one does for these methods).
- A portal left on the default is open to DNS rebinding wherever something other than a host-routed Ingress can deliver the request (see Context), until its operator sets `HIVEMIND_PORTAL_ALLOWED_HOSTS`. The internal ingress, the source-range allowlist and the NetworkPolicy remain the first line.
- A reverse proxy that rewrites `Host` (an upstream name instead of the public one) makes `Origin` disagree with it, and its users get 403. Such a proxy must pass the public Host through, as the same-origin UI needs anyway; browsers send `Sec-Fetch-Site: same-origin` and are not affected.
- The Host list uses the exact Host value the client sent, port included: behind an ingress on a non-default port, list it as `name:port` or `name:*`.
- Scripts and agents that call the proxy without browser headers are unchanged.

## Considered and not done

- **Origin against a configured list.** It needs an operator setting for what the Host list already says, and does not add protection under rebinding.
- **A strict Host default.** It breaks every existing ingress deployment on upgrade (see ADR 0042).
- **A CSRF token.** The only key-less call is `register`, and a token the page fetches first would add a round trip and state to a stateless app for what `Sec-Fetch-Site` already settles.
