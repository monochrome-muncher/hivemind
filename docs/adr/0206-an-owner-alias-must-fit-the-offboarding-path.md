# An owner alias must fit the offboarding path

Amends [ADR 0122](0122-admin-corrects-an-agents-owner-alias.md) (the owner alias check) and [ADR 0135](0135-offboard-an-owner.md) (offboarding addresses the alias in the URL path). Related: [ADR 0188](0188-request-an-agent-key-from-the-portal-and-rejecting-frees-the-name.md).

Status: Accepted. No migration.

## Context

`POST /v1/admin/owners/{alias}/offboard` carries the alias in the path. The admin panel sends it with `encodeURIComponent`; the proxy refuses any dot segment, the allowlist needs a non-empty first character, and Starlette decodes `%2F` and `%2E` before routing. An alias of `..`, `.`, `/lead` or `a/../b` could therefore be registered but never offboarded from the panel (`404 not_proxied`), and no CLI offboards. Since ADR 0188 the key-less portal register lets anyone pick such an alias.

## Decision

1. `validate_owner_alias` refuses an alias that starts with `/` or has a `.` or `..` segment when split on `/`: 422 `invalid_input`. Every other alias keeps working, including a trailing or inner slash (`ops/`, `ops/jane`, `x//y`) and dots inside a segment (`jane.doe`).
2. Every entry point that sets an alias already runs the check in `AccessService`: `POST /v1/agents` and `hive_register`, `POST /v1/portal/register`, `POST /v1/admin/agents` and `PATCH /v1/admin/agents/{name}`. `hivemind-keys` never sets one.
3. No migration. An existing odd alias is re-aliased with `PATCH /v1/admin/agents/{name}` (the check applies to the new value only) and then offboarded (runbook section 17).
