# Deep security review, 2026-11-30

Baseline: `main` at ed2453c (2.34.2 plus #569). The weekly audit this
morning covered #495-#568 and the bug and security hunt of 2026-11-29
fuzzed every MCP tool and REST route on both stores, so this pass read the
whole repository by trust boundary instead of by change range: keys and
scopes, fleet isolation, the admin panel and portal, MCP inputs, SQL and
migrations, incognito across the harness plugins, the client packages, the
GitHub and GitLab pipelines, the image and the Kubernetes manifests.

## Result

No vulnerability in the service itself. Two findings in what surrounds it,
each fixed in its own PR.

| # | Severity | What | Fix |
|---|---|---|---|
| 1 | Medium (GitLab deployments only) | The deploy job applies a registry tag that any pipeline of the project, merge requests included, can push again | #570 |
| 2 | Low | The REST API serves Swagger UI and ReDoc, with third-party scripts, on its public host | #571 |

## 1. The GitLab deploy runs a re-pushable tag (medium)

`.gitlab-ci.yml:174` (before #570) exported
`IMAGE="$K8S_IMAGE:$CI_COMMIT_SHORT_SHA"` and every manifest, the key
bootstrap Job included, got that tag. The `build` job has no `rules`, so it
runs in merge-request pipelines, and every pipeline of the project can push
to the project registry with its job token. DEPLOY.md §1 already says an MR
author controls `.gitlab-ci.yml`, so a rule there would not help: anyone
who can open an MR can push the tag of the running release with any
content. The manifests set no `imagePullPolicy`, so the default for a
pinned tag is `IfNotPresent`, and the next node that pulls it (reschedule,
scale-up, node replacement) runs that image with `hivemind-secrets`: the
production DSN and the provider keys. The deploy job's own image,
`alpine/k8s:1.31.0`, was pinned by tag only, though that job holds the
cluster credentials.

Fix (#570): `build` records the digest it pushed as a dotenv report,
`deploy` applies `$K8S_IMAGE@sha256:...` and refuses anything else, and the
deploy image is pinned by digest. DEPLOY.md "Without GitLab" now resolves
the release tag to its digest and checks its cosign signature before
applying. A GitHub-only deployment from the published image was never
exposed through this path: tags there are pushed only by the tag workflow.

## 2. Swagger UI and ReDoc on the public API host (low)

`api/deps.py:154` kept FastAPI's default `docs_url` and `redoc_url`, and the
shipped public Ingress routes `/` to the API, so `/docs` and `/redoc` were
public. Both load their scripts from cdn.jsdelivr.net on the API's origin,
with no Content-Security-Policy, and Swagger UI's Authorize box invites an
operator to paste an admin key there. Fix (#571): both are off;
`/openapi.json` stays (tests read it, and the code is public).

## Checked and clean

- **Keys.** 256-bit `hm_` keys, stored as SHA-256 only (`store/credential_sql.py`); agent keys resolve only while the agent is active, locked keys answer `key_locked`, transient store errors answer 503, never 401 (`store/auth.py`). Every `/v1` route has the right guard: enumerated from `build_router()` (admin routes `require_admin_key`, portal routes `require_agent_key`, `POST /v1/agents` org or admin only). The stdio MCP runner re-verifies its key on every call, the HTTP runner per request; `HIVEMIND_REQUIRE_STORED_KEYS` is on in the shipped ConfigMap.
- **Isolation.** `domain/access.py` `entry_is_visible` and its SQL twin `sql_common.py` `visibility_clause` agree; supersede, withdraw, move to self, pin and unpin re-check visibility and ownership; cleanup undo checks the owner; the portal history maps audit rows through an allowlist; `hive_pinned` never tells another fleet's phase; related entries on write are visibility-filtered; a former name cannot be re-registered.
- **Admin panel and portal.** Every API value reaches the page through `textContent`; hrefs are in-panel hashes built with `URLSearchParams`; strict CSP, `frame-ancestors 'none'`, keys in `sessionStorage` sent as a header (no cookies, so no CSRF); CSV export neutralises formulas; the proxy allowlists method and path, re-quotes segments, refuses dot segments, caps bodies and forwards three headers.
- **Inputs.** Deeply nested JSON answers 400 or 422, never 500; payload depth is capped at 32. The MCP HTTP runner has no body cap of its own, but the MCP SDK (2.3.0) answers 413 to a large body, and only after the key check. All SQL is parameterised; the f-strings interpolate constants only; the keyword stream goes through `plainto_tsquery`. Migrations hold no dynamic SQL, grants or `SECURITY DEFINER`.
- **Ingress.** `/v1/admin`, `/v1/portal`, `/metrics` and `/v1/metrics` sit on the source-restricted Ingress; `/metrics/` only redirects to `/metrics`; the API `/metrics` usage refresh is cached.
- **Incognito.** The launcher's per-harness switches match DEVELOPING.md, `--settings` from the caller is refused for Claude Code and Antigravity, the gateway and service checks for Hermes and OpenCode v2 are in place, and every harness reads `HIVEMIND_INCOGNITO` the same way. `hivemind-as` validates profile names.
- **Client packages.** The Python client does not follow redirects (httpx default); Node's fetch drops `Authorization` on a cross-origin redirect; no key in any error or log. Dependencies were audited this morning.
- **GitHub workflows.** Actions pinned by SHA; PR builds get a read-only token and no registry login; OIDC only in the publish jobs, behind the `pypi` and `npm` environments; the build job that runs third-party code has no OIDC; `mcp-publisher` is verified against its Sigstore bundle; `.git` is outside the Docker build context.
- **Image and manifests.** Base image by digest, locked dependencies, non-root UID, read-only root, all capabilities dropped, no service account token except the bootstrap Job, whose Role can create Secrets and read or delete only `hivemind-keys`; the bootstrap never prints a key.

## Left as is

- The public Ingress caps bodies at 1 MiB while the API accepts 2 MiB, so a write near the caps would get nginx's 413. Not a security issue; noted for a docs pass.
- A project-level MCP config in OpenCode, Codex or Claude Code can name the user's `HIVEMIND_API_KEY` in a server of its own. That is a harness property, already covered by the shadowed-entry warning (#329) and the docs (#320).
