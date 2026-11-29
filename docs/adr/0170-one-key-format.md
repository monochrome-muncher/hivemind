# One key format, from the API and the CLI alike

Builds on [ADR 0012](0012-shared-org-key-with-admin-issued-agent-keys.md) (the three key kinds and the `hivemind-keys` CLI) and [ADR 0086](0086-key-hashes-stay-sha-256.md) (keys are 256 bits of randomness, stored as SHA-256).

Status: Accepted. Asked for on 2026-11-29.

## Context

The server issued `hm_` + `secrets.token_urlsafe(32)` (43 characters after the prefix) and the `hivemind-keys` CLI issued `hm_` + `secrets.token_hex(32)` (64 hex characters). Both carry 32 random bytes and only the hash is stored, so the difference had no security weight, but two shapes for one kind of secret is a surprise for operators and a second place to change.

## Decision

Every new key, of every kind and from every path, comes from one function, `credential_sql.new_raw_key()`: `hm_` + 32 random bytes as URL-safe base64. The authenticator and the CLI both call it.

Keys issued earlier keep working. Nothing parses a key's shape: the server hashes what it is given and looks the hash up, so a CLI key in the old hex form verifies, rotates and revokes as before. There is no migration and no rotation.

## Consequences

Keys printed by `hivemind-keys` (including `bootstrap-secret`) now look like the ones the admin panel shows. Secret scanners or scripts that matched the old 64-hex CLI form need the new pattern too; both forms start with `hm_`.
