"""``hive_whoami`` never claims more or less than the rules the data plane enforces.

What ``whoami`` lists is checked against ``resolve_write_scope`` (writes) and ``entry_is_visible``
(reads) for every kind of credential, so a change to those rules cannot leave ``whoami`` lying.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from hivemind.domain.access import (
    SCOPE_FLEET,
    SCOPE_ORG,
    SCOPE_RANK,
    SCOPE_SELF,
    KeyKind,
    TrustLevel,
    entry_is_visible,
)
from hivemind.domain.entry import Entry, Kind
from hivemind.ports import Credential
from hivemind.services.access import AccessService, resolve_write_scope
from hivemind.services.errors import PermissionDenied
from tests.fakes import FakeAuthenticator, make_store

HOME_FLEET = "f-home"
OTHER_FLEET = "f-other"
ME = "alice"

ADMIN = Credential(user_id="admin", is_admin=True)
ORG = Credential(user_id="org", is_org=True, access_controlled=True)
LEGACY = Credential(user_id="dev")


def agent(level: TrustLevel, fleet: str | None) -> Credential:
    return Credential(
        user_id=ME,
        agent_name=ME,
        access_controlled=True,
        trust_level=level,
        home_fleet_id=fleet,
    )


def _case(kind: KeyKind, credential: Credential) -> object:
    if kind is KeyKind.AGENT:
        fleet = "home-fleet" if credential.home_fleet_id else "no-fleet"
        return pytest.param(
            kind, credential, id=f"agent-{credential.trust_level.name.lower()}-{fleet}"
        )
    return pytest.param(kind, credential, id=kind.value)


CREDENTIALS = pytest.mark.parametrize(
    ("kind", "credential"),
    [
        _case(KeyKind.ADMIN, ADMIN),
        _case(KeyKind.ORG, ORG),
        _case(KeyKind.LEGACY, LEGACY),
        *(
            _case(KeyKind.AGENT, agent(level, fleet))
            for level in TrustLevel
            for fleet in (HOME_FLEET, None)
        ),
    ],
)


async def whoami(credential: Credential):  # type: ignore[no-untyped-def]
    return await AccessService(make_store(), FakeAuthenticator()).whoami(credential)


def _entry(name: str, *, author: str, scope: str, fleet_id: str | None = None) -> tuple[str, Entry]:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    return name, Entry(
        id=name,
        kind=Kind.FACT,
        summary=name,
        author=author,
        agent=author,
        occurred_at=now,
        created_at=now,
        scope=scope,
        fleet_id=fleet_id,
    )


GRID = dict(
    [
        _entry("own_self", author=ME, scope=SCOPE_SELF),
        _entry("own_fleet_elsewhere", author=ME, scope=SCOPE_FLEET, fleet_id=OTHER_FLEET),
        _entry("others_self", author="bob", scope=SCOPE_SELF),
        _entry("home_fleet", author="bob", scope=SCOPE_FLEET, fleet_id=HOME_FLEET),
        _entry("foreign_fleet", author="bob", scope=SCOPE_FLEET, fleet_id=OTHER_FLEET),
        _entry("org", author="bob", scope=SCOPE_ORG),
    ]
)

# The entries each whoami label promises. A label promises nothing about an entry kind that does
# not exist for the credential: with no home fleet there is no home-fleet entry to promise.
LABEL_PROMISES: dict[str, set[str]] = {
    "own": {"own_self", "own_fleet_elsewhere"},
    "home_fleet": {"home_fleet"},
    "all_fleets": {"home_fleet", "foreign_fleet", "own_fleet_elsewhere"},
    "org": {"org"},
    "everything": set(GRID),
}


@CREDENTIALS
async def test_the_key_kind_matches_the_credential(kind: KeyKind, credential: Credential) -> None:
    assert (await whoami(credential)).key_kind is kind


@CREDENTIALS
async def test_every_scope_whoami_lists_is_accepted_and_every_other_is_refused(
    kind: KeyKind, credential: Credential
) -> None:
    listed = (await whoami(credential)).can_write_scopes
    for scope in SCOPE_RANK:
        if scope in listed:
            resolve_write_scope(credential, scope)
        else:
            with pytest.raises(PermissionDenied):
                resolve_write_scope(credential, scope)


@CREDENTIALS
async def test_whoami_lists_write_scopes_narrowest_first(
    kind: KeyKind, credential: Credential
) -> None:
    listed = (await whoami(credential)).can_write_scopes
    assert list(listed) == sorted(listed, key=SCOPE_RANK.__getitem__)


@CREDENTIALS
async def test_whoami_can_read_agrees_with_entry_is_visible(
    kind: KeyKind, credential: Credential
) -> None:
    claimed_labels = (await whoami(credential)).can_read
    claimed: set[str] = set().union(*(LABEL_PROMISES[label] for label in claimed_labels))
    visibility = credential.visibility()
    grid = dict(GRID)
    if credential.home_fleet_id is None:
        del grid["home_fleet"]
    visible = {name for name, entry in grid.items() if entry_is_visible(entry, visibility)}
    assert claimed & set(grid) == visible
