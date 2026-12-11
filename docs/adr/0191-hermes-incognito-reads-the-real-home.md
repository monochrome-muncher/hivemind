# Hermes incognito judges HERMES_HOME by its real path

Amends [ADR 0186](0186-hermes-incognito-default-profile-only.md).

Status: Accepted.

## Context

ADR 0186 refuses an incognito Hermes session on a named profile and counts a `HERMES_HOME` under `profiles/` as that profile. The launcher compared the folder's literal parent name with `profiles`. Hermes does more: since v1.0.0 it applies `..` before it looks for `profiles/<name>` (`profile_layout_name` in `hermes_constants.py`), `pathlib` drops a `.` segment, and the host gateway follows links when it picks the profile it serves.

Live on v1.0.2 with no gateway running, each of these `HERMES_HOME` values started a session that connected with the `home` profile's key and ran `hive_whoami`: `~/.hermes/profiles/home/.`, `~/.hermes/profiles/x/../home`, `~/.hermes/profiles/home/skills/..`, `~/.hermes/profiles/../profiles/home`, a link to `~/.hermes/profiles/home` and `<link to profiles>/home`. The launcher let all of them through as the default profile, so `hivemind-incognito hermes` ran with Hivemind on. ADR 0186 had left links out on purpose; the other forms were not known.

## Decision

The launcher judges `HERMES_HOME` and `~/.hermes` by their real paths, `cd -P` then `pwd -P`, which applies `.`, `..` and links as the gateway does; a folder that does not exist yet is judged by its parent's real path. Then, as Hermes does:

- a folder inside `~/.hermes/profiles/` (at any depth), or a `<root>/profiles/<name>` elsewhere, is a named profile unless `-p` is given;
- any other folder inside `~/.hermes` means `~/.hermes`, so its saved `active_profile` applies (`get_default_hermes_root` returns the native home for anything under it).

Unclear values fail closed, as `~` and `$` already do: a missing folder with a `.` or `..` segment or no existing parent, white space at either end (Hermes strips it, the launcher would not), and `HERMES_DATA_DIR_SUFFIX` (which moves the root). The rest of ADR 0186 is unchanged.

## Considered and not done

- **Copying Hermes's own rules** (`..` applied without following links, marker files that prove a `profiles` folder). They change between releases; a real path covers what the gateway does and fails closed on the rest.
- **Following `HERMES_DATA_DIR_SUFFIX`.** Rare; refusing is simpler than finding the root it names.

## Consequences

- A `HERMES_HOME` that reaches a named profile in any spelling, or through a link, gets the same refusal as `-p <name>`.
- A link to the Hermes root itself still runs incognito; the launcher's messages name the real path.
