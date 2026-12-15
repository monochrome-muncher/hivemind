"""Access-control service (ADRs 0011-0012, SPEC §12): permission gates, registration, activation,
write scope.

Admin mutations are audited **after** they succeed (ADR 0027). The two writes share no transaction,
so an audit failure is raised, never swallowed. ``_audit`` takes no key, so a raw key cannot reach
an audit column.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from typing import Any

from hivemind.domain.access import (
    REJECTABLE,
    REVOCABLE,
    SCOPE_FLEET,
    SCOPE_RANK,
    Agent,
    AgentNameTaken,
    AgentNotActive,
    AgentStatus,
    Fleet,
    FleetBusy,
    FleetMerged,
    InvalidAgentStatus,
    KeyKind,
    RequestReplaced,
    Standing,
    TrustLevel,
    UnknownAgent,
    UnknownFleet,
    UnknownSearchAgent,
    readable_scopes,
    writable_scopes,
)
from hivemind.domain.agent_role import AgentRole
from hivemind.domain.audit import ActorKind, AuditAction, AuditEvent, AuditFilters, AuditRecord
from hivemind.domain.fleet_phase import FleetPhase, PhaseName
from hivemind.domain.validation import (
    MAX_BULK_REJECT_NAMES,
    RESERVED_AGENT_NAMES,  # noqa: F401  (re-exported: ADR 0033 names, ADR 0040 rules)
    InvalidInput,
    canonical_uuid,
    check_datetime,
    check_no_nul,
    utcnow,
    validate_agent_name,
    validate_agent_request_note,
    validate_fleet_name,
    validate_owner_alias,
    validate_owner_alias_path,
)
from hivemind.ports import Authenticator, Credential, Store
from hivemind.services.audit import actor_kind_of, record_admin_action, with_former_names
from hivemind.services.errors import NameTaken, PermissionDenied
from hivemind.services.guards import require_admin, require_own_agent

_NAME_TAKEN = (
    "agent name is already taken (a name an agent holds or has left stays reserved; "
    "pick another name)"
)


def _require_owner_alias(owner_alias: str) -> None:
    if not owner_alias.strip():
        raise InvalidInput("owner_alias is required")


@dataclass(frozen=True, slots=True)
class Registration:
    """The answer to a registration (ADR 0039), with a plain-language ``message`` for the caller."""

    agent: Agent
    already_registered: bool
    message: str


class RejectSkip(StrEnum):
    """Why one name of a bulk rejection was left alone; the values are the single route's codes.
    ``FLEET_BUSY`` is the retryable one."""

    NOT_FOUND = "not_found"
    REPLACED = "replaced"
    INVALID_STATUS = "invalid_status"
    FLEET_BUSY = "fleet_busy"


@dataclass(frozen=True, slots=True)
class SkippedRejection:
    name: str
    code: RejectSkip


@dataclass(frozen=True, slots=True)
class BulkRejection:
    """What a bulk rejection did: every name asked for is in exactly one list."""

    rejected: list[str]
    skipped: list[SkippedRejection]


def _refuse_to_revoke_pending(agent: Agent) -> None:
    """A pending agent never had a key: it is rejected, not revoked (ADR 0188)."""
    if agent.status in REJECTABLE:
        raise InvalidAgentStatus(agent.name, agent.status, "revoke", "reject it instead")


def _same_owner(stored: str | None, given: str | None) -> bool:
    """Alias equality: trimmed, case-insensitive; a missing alias equals only a missing alias."""

    def norm(alias: str | None) -> str | None:
        alias = alias.strip().casefold() if alias is not None else None
        return alias or None

    return norm(stored) == norm(given)


def _status_message(status: AgentStatus, *, new: bool = False) -> str:
    if status is AgentStatus.PENDING:
        if new:
            return (
                "registered: pending admin activation. The agent key is issued once, "
                "at activation, and delivered to you by your admin - not by this call."
            )
        return (
            "already registered and still pending admin activation. Do not register again; "
            "wait for your admin to activate it and hand you the agent key."
        )
    if status is AgentStatus.ACTIVE:
        return (
            "already registered and active: ask your admin for the agent key "
            "(it is issued once, at activation). Registering again does nothing."
        )
    return (
        "this agent was revoked by an admin. The name stays reserved: "
        "ask your admin, or register under a different name."
    )


class AccessService:
    """Registration, fleets and trust levels (ADRs 0011-0012). Registration needs the org or admin
    key; everything else the admin key."""

    def __init__(
        self,
        store: Store,
        authenticator: Authenticator | None = None,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._store = store
        self._authenticator = authenticator
        self._clock = clock
        # Called after an owner alias changes, to drop cached owner-level figures (ADR 0122).
        self.on_owner_change: list[Callable[[], None]] = []
        # Called after an agent is renamed, to drop cached figures keyed by its name (ADR 0159).
        self.on_agent_rename: list[Callable[[], None]] = []

    def require_authenticator(self) -> Authenticator:
        """The authenticator for key management (absent in dev mode)."""
        if self._authenticator is None:
            raise PermissionDenied(
                "key management requires an authenticator (not configured in dev mode)"
            )
        return self._authenticator

    async def register(
        self,
        name: str,
        credential: Credential,
        owner_alias: str | None = None,
        *,
        org_only: bool = False,
    ) -> Registration:
        """Register (or re-register) an agent (ADRs 0012, 0039); ``org_only`` for MCP (SPEC §5.2).

        A new name is ``pending``. The same alias gets the current status; a different one raises
        ``NameTaken``, worded the same for every status so nothing leaks, so a key cannot reach a
        squatter.
        """
        if org_only:
            self._require_org(credential)
        else:
            self._require_org_or_admin(credential)
        registration = await self._register(name, owner_alias, note=None)
        if not registration.already_registered:
            # Only new registrations are audited (ADR 0046); the alias is a claim, not a verified
            # identity.
            await self._audit(
                credential,
                AuditAction.AGENT_REGISTER,
                name,
                {"owner_alias": owner_alias} if owner_alias is not None else None,
            )
        return registration

    async def request_key(self, name: str, owner_alias: str, note: str | None) -> Registration:
        """A key request from the agent portal (ADR 0188): the registration an org key makes, from a
        caller with no key. The owner alias is required, the note says which part of the
        organization the agent is for. It is a claim like any alias: the admin decides at
        activation, and the key is handed over outside this call."""
        _require_owner_alias(owner_alias)
        registration = await self._register(name, owner_alias, validate_agent_request_note(note))
        if not registration.already_registered:
            detail = {"via": "portal", "owner_alias": owner_alias}
            await self._store.record_audit(
                AuditEvent(ActorKind.PORTAL, "portal", AuditAction.AGENT_REGISTER, name, detail)
            )
        return registration

    async def _register(self, name: str, owner_alias: str | None, note: str | None) -> Registration:
        validate_agent_name(name)  # ADR 0040: format + reserved names
        validate_owner_alias(owner_alias)
        existing = await self._store.get_agent(name)
        if existing is not None:
            if not _same_owner(existing.owner_alias, owner_alias):
                raise NameTaken(_NAME_TAKEN)
            return Registration(existing, True, _status_message(existing.status))
        if owner_alias is not None:
            validate_owner_alias_path(owner_alias)
        agent = await self._store.register_agent(name, owner_alias, note)
        # A racing registrant won, or ``name`` is a case variant of an existing one (ADR 0045).
        if agent.name != name or not _same_owner(agent.owner_alias, owner_alias):
            raise NameTaken(_NAME_TAKEN)
        return Registration(agent, False, _status_message(agent.status, new=True))

    async def _require_fleet(self, fleet_id: str) -> None:
        """A home-fleet reference must name a real fleet (SPEC §12.1), checked before any mutation.
        A merged fleet takes no members (ADR 0107): ``FleetMerged``."""
        fleet = await self._store.get_fleet(fleet_id)
        if fleet is None:
            raise UnknownFleet(f"unknown fleet: {fleet_id}")
        if fleet.merged_into is not None:
            target = await self._store.get_fleet(fleet.merged_into)
            raise FleetMerged(fleet.id, fleet.merged_into, target.name if target else None)

    async def activate(
        self,
        name: str,
        trust_level: TrustLevel,
        home_fleet_id: str,
        credential: Credential,
        *,
        created_at: datetime | None = None,
    ) -> tuple[Agent, str]:
        """Activate a pending or revoked agent and issue its key **once**: (agent, raw_key).

        The status flips first and the key is issued last, so a race or failure leaves the agent
        less privileged, never more (ADRs 0028, 0039). ``InvalidAgentStatus`` if already active.
        ``created_at`` is the registration time the admin saw; another one is ``RequestReplaced``
        (ADR 0202).
        """
        require_admin(credential)
        check_datetime(created_at, "created_at")
        await self._require_fleet(home_fleet_id)
        agent = await self._store.activate_agent(
            name, trust_level=trust_level, home_fleet_id=home_fleet_id, created_at=created_at
        )
        key = await self.require_authenticator().issue_agent_key(name)
        await self._audit(
            credential,
            AuditAction.AGENT_ACTIVATE,
            name,
            {"trust_level": trust_level.value, "home_fleet_id": home_fleet_id},
        )
        return agent, key

    async def create_agent(
        self,
        name: str,
        owner_alias: str,
        trust_level: TrustLevel,
        home_fleet_id: str,
        credential: Credential,
    ) -> tuple[Agent, str]:
        """Register and activate in one admin call (ADR 0120): (agent, raw_key), key shown **once**.

        Same two steps and audit rows as self-registration plus activation. Everything is checked
        before the record is created; an existing name (any status, any case) is ``NameTaken``. If
        activation fails, the agent stays ``pending``.
        """
        require_admin(credential)
        validate_agent_name(name)
        validate_owner_alias(owner_alias)
        _require_owner_alias(owner_alias)
        validate_owner_alias_path(owner_alias)
        self.require_authenticator()  # dev mode has no keys to issue: fail before any write
        await self._require_fleet(home_fleet_id)
        existing = await self._store.get_agent(name)
        if existing is not None:
            raise NameTaken(
                f"an agent named {existing.name!r} already exists ({existing.status.value}); "
                "activate it, re-activate it or replace its key instead, or pick another name"
            )
        registration = await self.register(name, credential, owner_alias)
        if registration.already_registered:
            # Registered by someone else between the check and the insert.
            raise NameTaken(_NAME_TAKEN)
        return await self.activate(name, trust_level, home_fleet_id, credential)

    async def replace_agent_key(self, name: str, credential: Credential) -> str:
        """Replace an active agent's key (ADR 0108): the new raw key, **once**. The old key stops
        at once; ``InvalidAgentStatus`` unless ``active``. The audit row has both fingerprints."""
        require_admin(credential)
        # The authenticator audits in the swap's transaction: no window with a new key and no row.
        replacement = await self.require_authenticator().replace_agent_key(
            name,
            audit_actor_kind=actor_kind_of(credential),
            audit_actor=credential.audit_actor(),
        )
        return replacement.raw_key

    async def lock_own_key(self, credential: Credential) -> bool:
        """Lock the calling agent's own key (the portal's "this key leaked"); the agent stays
        ``active``. An admin's key replacement (ADR 0108) clears the lock. Agent keys only; the
        audit row is written with the lock. ``False``, nothing changed, if the key was replaced
        or locked meanwhile."""
        name = require_own_agent(credential, "locking a key", allow_dormant=True)
        if credential.key_id is None:
            raise PermissionDenied("locking a key requires an agent key")
        return await self.require_authenticator().lock_agent_key(name, key_id=credential.key_id)

    async def create_fleet(self, name: str, credential: Credential) -> Fleet:
        require_admin(credential)
        validate_fleet_name(name)
        fleet = await self._store.create_fleet(name)
        await self._audit(credential, AuditAction.FLEET_CREATE, fleet.id, {"name": name})
        return fleet

    async def rename_fleet(self, fleet_id: str, name: str, credential: Credential) -> Fleet:
        """Rename a fleet, merged ones included (ADR 0109). The current name writes no audit row."""
        require_admin(credential)
        validate_fleet_name(name)
        before, after = await self._store.rename_fleet(fleet_id, name)
        if before.name != after.name:
            await self._audit(
                credential,
                AuditAction.FLEET_RENAME,
                after.id,
                {"from": before.name, "to": after.name},
            )
        return after

    def now(self) -> datetime:
        return self._clock()

    async def set_fleet_phase(
        self, fleet_id: str, name: PhaseName, until: datetime, credential: Credential
    ) -> Fleet:
        """Put a fleet in a phase until ``until``, replacing any phase it has (ADR 0143)."""
        require_admin(credential)
        phase = FleetPhase.starting(name, until, self._clock())
        _, fleet = await self._store.set_fleet_phase(fleet_id, phase)
        await self._audit(
            credential,
            AuditAction.FLEET_PHASE_SET,
            fleet.id,
            {"phase": phase.name.value, "until": phase.until.isoformat()},
        )
        return fleet

    async def clear_fleet_phase(self, fleet_id: str, credential: Credential) -> Fleet:
        """End a fleet's phase now (ADR 0143), audited with the phase it ended; a fleet with no
        phase in force changes nothing and writes no row."""
        require_admin(credential)
        before, fleet = await self._store.set_fleet_phase(fleet_id, None)
        ended = before.phase_in_force(self._clock())
        if ended is not None:
            await self._audit(
                credential,
                AuditAction.FLEET_PHASE_CLEAR,
                fleet.id,
                {"phase": ended.name.value, "until": ended.until.isoformat()},
            )
        return fleet

    async def set_trust_level(self, name: str, level: TrustLevel, credential: Credential) -> Agent:
        """Promote or demote a trust level (ADR 0011). Level 0 is *dormant* (key valid, no access),
        not revoked (ADR 0012)."""
        require_admin(credential)
        before = await self._store.get_agent(name)
        agent = await self._store.set_agent_trust_level(name, level)
        await self._audit(
            credential,
            AuditAction.AGENT_TRUST_LEVEL_SET,
            name,
            {
                "from": before.trust_level.value if before is not None else None,
                "to": level.value,
            },
        )
        return agent

    async def set_home_fleet(self, name: str, fleet_id: str, credential: Credential) -> Agent:
        """Re-parent an agent to a new home fleet (ADR 0011); its earlier ``fleet`` entries stay
        in the fleet they were written into."""
        require_admin(credential)
        await self._require_fleet(fleet_id)
        before = await self._store.get_agent(name)
        agent = await self._store.set_agent_home_fleet(name, fleet_id)
        await self._audit(
            credential,
            AuditAction.AGENT_HOME_FLEET_SET,
            name,
            {"from": before.home_fleet_id if before is not None else None, "to": fleet_id},
        )
        return agent

    async def _require_alias_fits_path_if_changed(self, name: str, owner_alias: str) -> None:
        """ADR 0206 holds a new alias to the URL-path rule; the stored one may stay as it is."""
        current = await self._store.get_agent(name)
        if current is None or current.owner_alias != owner_alias:
            validate_owner_alias_path(owner_alias)

    async def set_owner_alias(self, name: str, owner_alias: str, credential: Credential) -> Agent:
        """Correct an agent's owner alias, any status (ADR 0122). An unchanged value writes no
        audit row; a case-only change is a change."""
        require_admin(credential)
        validate_owner_alias(owner_alias)
        if not owner_alias.strip():
            raise InvalidInput("owner_alias must not be blank")
        await self._require_alias_fits_path_if_changed(name, owner_alias)
        before, agent = await self._store.set_agent_owner_alias(name, owner_alias)
        if before.owner_alias != owner_alias:
            await self._audit(
                credential,
                AuditAction.AGENT_OWNER_SET,
                name,
                {"from": before.owner_alias, "to": owner_alias},
            )
            for hook in self.on_owner_change:
                hook()
        return agent

    async def rename_agent(self, name: str, new_name: str, credential: Credential) -> Agent:
        """Give an agent a new name, any status (ADR 0159). The new name is checked as a
        registration's (ADRs 0040, 0045) and may not be a name another agent left; the name it
        already has writes no audit row, a case-only change does."""
        require_admin(credential)
        validate_agent_name(new_name)
        try:
            before, agent = await self._store.rename_agent(name, new_name)
        except AgentNameTaken:
            raise NameTaken(_NAME_TAKEN) from None
        if before.name != agent.name:
            await self._audit(
                credential,
                AuditAction.AGENT_RENAME,
                agent.name,
                {"from": before.name, "to": agent.name},
            )
            for hook in self.on_agent_rename:
                hook()
        return agent

    async def set_agent_role(self, name: str, role: AgentRole, credential: Credential) -> Agent:
        """Mark an agent with a role (ADR 0144); a role it already has changes and audits
        nothing. ``InvalidAgentStatus`` for a revoked agent."""
        require_admin(credential)
        return await self._change_role(name, role, credential)

    async def clear_agent_role(self, name: str, credential: Credential) -> Agent:
        """Take an agent's role away (ADR 0144); an agent with none changes and audits nothing."""
        require_admin(credential)
        return await self._change_role(name, None, credential)

    async def _change_role(
        self, name: str, role: AgentRole | None, credential: Credential
    ) -> Agent:
        before, agent = await self._store.set_agent_role(name, role)
        if role is not None and before.role is not role:
            await self._audit(credential, AuditAction.AGENT_ROLE_SET, name, {"role": role.value})
        elif role is None and before.role is not None:
            await self._audit(
                credential, AuditAction.AGENT_ROLE_CLEAR, name, {"role": before.role.value}
            )
        return agent

    async def update_agent(
        self,
        name: str,
        credential: Credential,
        *,
        trust_level: TrustLevel | None = None,
        home_fleet_id: str | None = None,
        owner_alias: str | None = None,
    ) -> Agent:
        """``PATCH /v1/admin/agents/{name}``: trust level, home fleet and/or owner alias, each
        audited on its own. The fleet and alias are checked first, so a refused one changes
        nothing."""
        require_admin(credential)
        if owner_alias is not None:
            validate_owner_alias(owner_alias)
            if not owner_alias.strip():
                raise InvalidInput("owner_alias must not be blank")
            await self._require_alias_fits_path_if_changed(name, owner_alias)
        if home_fleet_id is not None:
            await self._require_fleet(home_fleet_id)
        agent: Agent | None = None
        if trust_level is not None:
            agent = await self.set_trust_level(name, trust_level, credential)
        if home_fleet_id is not None:
            agent = await self.set_home_fleet(name, home_fleet_id, credential)
        if owner_alias is not None:
            agent = await self.set_owner_alias(name, owner_alias, credential)
        if agent is None:
            agent = await self._store.get_agent(name)
            if agent is None:
                raise UnknownAgent(f"unknown agent: {name}")
        return agent

    async def revoke(self, name: str, credential: Credential) -> None:
        """Revoke an active agent (ADRs 0012, 0028): status first (its key stops authenticating, ADR
        0039), then the key row. A pending agent is rejected instead (ADR 0188):
        ``InvalidAgentStatus``."""
        require_admin(credential)
        before = await self._store.get_agent(name)
        if before is None:
            raise UnknownAgent(f"unknown agent: {name}")
        _refuse_to_revoke_pending(before)
        if before.status not in REVOCABLE:
            raise InvalidAgentStatus(name, before.status, "revoke")
        authenticator = self.require_authenticator()
        await self._store.revoke_agent(name)
        await authenticator.revoke_agent_key(name)
        await self._audit(credential, AuditAction.AGENT_REVOKE, name, {"from": before.status.value})

    async def reject(
        self, name: str, credential: Credential, *, created_at: datetime | None = None
    ) -> None:
        """Reject a pending registration (ADR 0188): the record is deleted, so the name and any name
        it left in a rename can be registered again. The audit row is the only trace. An
        activation that won the race stands: ``InvalidAgentStatus``. ``created_at`` is the
        registration time the admin saw; another one is ``RequestReplaced`` (ADR 0202)."""
        require_admin(credential)
        check_datetime(created_at, "created_at")
        agent = await self._store.reject_agent(name, created_at=created_at)
        detail = {"owner_alias": agent.owner_alias} if agent.owner_alias is not None else None
        await self._audit(credential, AuditAction.AGENT_REJECT, name, detail)

    async def reject_many(
        self,
        names: list[str],
        credential: Credential,
        *,
        created_at: Mapping[str, datetime] | None = None,
    ) -> BulkRejection:
        """Reject each of ``names`` as ``reject`` does (ADR 0195), one at a time and in order, each
        with its registration time in ``created_at`` when it has one (ADR 0202).
        A name that cannot be rejected is reported and the rest go on; other failures (the store
        is down) end the call, and a retry finds the names already done as not found.
        ``InvalidInput`` for no names, more than ``MAX_BULK_REJECT_NAMES`` or a name twice."""
        require_admin(credential)
        if not names:
            raise InvalidInput("names must name at least one agent")
        if len(names) > MAX_BULK_REJECT_NAMES:
            raise InvalidInput(f"names must name at most {MAX_BULK_REJECT_NAMES} agents")
        if len(set(names)) != len(names):
            raise InvalidInput("names must not repeat a name")
        for seen_at in (created_at or {}).values():
            check_datetime(seen_at, "created_at")
        rejected: list[str] = []
        skipped: list[SkippedRejection] = []
        for name in names:
            try:
                await self.reject(name, credential, created_at=(created_at or {}).get(name))
            except UnknownAgent:
                skipped.append(SkippedRejection(name, RejectSkip.NOT_FOUND))
            except RequestReplaced:
                skipped.append(SkippedRejection(name, RejectSkip.REPLACED))
            except InvalidAgentStatus:
                skipped.append(SkippedRejection(name, RejectSkip.INVALID_STATUS))
            except FleetBusy:
                skipped.append(SkippedRejection(name, RejectSkip.FLEET_BUSY))
            else:
                rejected.append(name)
        return BulkRejection(rejected, skipped)

    async def revocable(self, name: str, credential: Credential) -> bool:
        """Whether ``revoke`` would revoke ``name`` now: ``False`` if it is already revoked,
        ``InvalidAgentStatus`` if it is pending, as ``revoke`` refuses it. Changes nothing, so a
        caller can refuse before changing anything else."""
        require_admin(credential)
        agent = await self._store.get_agent(name)
        if agent is None:
            raise UnknownAgent(f"unknown agent: {name}")
        _refuse_to_revoke_pending(agent)
        if agent.status not in REVOCABLE:
            return False
        self.require_authenticator()
        return True

    async def rotate_org_key(self, credential: Credential) -> str:
        """Rotate the shared org key (ADR 0031): prior org keys stop; the new key is returned
        once."""
        require_admin(credential)
        key = await self.require_authenticator().rotate_org_key()
        await self._audit(credential, AuditAction.ORG_KEY_ROTATE, None)
        return key

    async def list_agents(self, credential: Credential) -> list[Agent]:
        require_admin(credential)
        return await self._store.list_agents()

    async def list_fleets(
        self, credential: Credential, *, include_merged: bool = False
    ) -> list[Fleet]:
        """Fleets; merged ones only with ``include_merged`` (ADR 0107)."""
        require_admin(credential)
        fleets = await self._store.list_fleets()
        return fleets if include_merged else [f for f in fleets if f.merged_into is None]

    async def list_audit(
        self, credential: Credential, filters: AuditFilters, limit: int
    ) -> list[AuditRecord]:
        """The audit log, newest first (ADR 0027); a ``subject`` agent's former names count as it
        (ADR 0159)."""
        require_admin(credential)
        if filters.subjects:
            filters = replace(
                filters, subjects=await with_former_names(self._store, filters.subjects)
            )
        return await self._store.list_audit(filters, limit)

    async def credential_for_agent(self, credential: Credential, name: str) -> Credential:
        """The credential an active agent searches with, for the admin's "search as" (ADR 0136):
        ``UnknownSearchAgent`` or ``AgentNotActive`` when it has none. Never carries key material."""
        require_admin(credential)
        check_no_nul(name, "as_agent")
        agent_credential = await self.require_authenticator().credential_for_agent(name)
        if agent_credential is not None:
            return agent_credential
        agent = await self._store.get_agent(name)
        if agent is None:
            raise UnknownSearchAgent(f"unknown agent: {name}")
        raise AgentNotActive(name, agent.status)

    async def whoami(self, credential: Credential) -> Standing:
        """What the calling key is and may do (``hive_whoami``, ADR 0030), derived from the rules
        the data plane enforces so it cannot drift."""
        if credential.is_admin:
            key_kind = KeyKind.ADMIN
        elif credential.is_org:
            key_kind = KeyKind.ORG
        elif not credential.access_controlled:
            key_kind = KeyKind.LEGACY
        else:
            key_kind = KeyKind.AGENT

        agent = None
        if key_kind is KeyKind.AGENT and credential.agent_name is not None:
            agent = await self._store.get_agent(credential.agent_name)
        fleet = (
            await self._store.get_fleet(credential.home_fleet_id)
            if credential.home_fleet_id is not None
            else None
        )
        key_last_used = None
        if agent is not None:
            key_last_used = await self._store.agent_key_last_used(agent.name)

        return Standing(
            key_kind=key_kind,
            name=credential.agent_name or credential.user_id,
            status=agent.status if agent is not None else None,
            trust_level=credential.trust_level,
            home_fleet_id=credential.home_fleet_id,
            home_fleet_name=fleet.name if fleet is not None else None,
            can_read=readable_scopes(key_kind, credential.trust_level),
            can_write_scopes=writable_scopes(
                key_kind,
                credential.trust_level,
                has_home_fleet=credential.home_fleet_id is not None,
            ),
            inherits_from=credential.inherits_from if key_kind is KeyKind.AGENT else (),
            key_last_used_at=key_last_used,
            fleet_phase=fleet.phase_in_force(self._clock()) if fleet is not None else None,
            role=agent.role if agent is not None else None,
        )

    async def home_fleet_phase(
        self, credential: Credential, fleet_id: str | None = None
    ) -> FleetPhase | None:
        """The phase in force of the fleet ``hive_pinned`` shows (ADR 0143), which is the caller's
        home fleet unless ``fleet_id`` names another. The hint speaks to the caller's own fleet, so
        another fleet's phase is not told."""
        home = credential.home_fleet_id
        if home is None or (fleet_id is not None and canonical_uuid(fleet_id) != home):
            return None
        fleet = await self._store.get_fleet(home)
        return fleet.phase_in_force(self._clock()) if fleet is not None else None

    async def _audit(
        self,
        credential: Credential,
        action: AuditAction,
        target: str | None,
        detail: Mapping[str, Any] | None = None,
    ) -> None:
        """Record a succeeded admin action. Takes no key on purpose."""
        await record_admin_action(self._store, credential, action, target, detail)

    def _require_org_or_admin(self, credential: Credential) -> None:
        if not (credential.is_org or credential.is_admin):
            raise PermissionDenied("registration requires an org or admin key (ADR 0012)")

    def _require_org(self, credential: Credential) -> None:
        if not credential.is_org:
            raise PermissionDenied("hive_register is gated on the org key (SPEC §5.2)")


@dataclass(frozen=True, slots=True)
class WriteResolution:
    """The resolved write scope and fleet (ADR 0011)."""

    scope: str
    fleet_id: str | None


def resolve_write_scope(
    credential: Credential, requested_scope: str | None = None
) -> WriteResolution:
    """Resolve and validate the write scope (ADR 0011). Omitted gives the level's maximum (L1
    ``self``, L2/L3 ``fleet``, admin ``org``); an explicit scope may not exceed it. ``fleet`` needs
    a home fleet, so the admin key may not write it (ADR 0060). A scope outside ``self|fleet|org``
    is ``InvalidInput``, not a permission problem."""
    wanted = None if requested_scope is None else requested_scope.strip().lower()
    if wanted is not None and wanted not in SCOPE_RANK:
        raise InvalidInput(
            f"scope must be 'self', 'fleet' or 'org', got {requested_scope!r}; "
            "omit it for your default"
        )
    if not credential.can_write():
        raise PermissionDenied("level 0 (untrusted) agents may not write (ADR 0011)")
    max_scope = credential.max_write_scope()
    scope = max_scope if wanted is None else wanted
    if SCOPE_RANK[scope] > SCOPE_RANK[max_scope]:
        raise PermissionDenied(
            f"trust level {credential.trust_level.value} may not write scope '{scope}' (ADR 0011)"
        )
    if scope == SCOPE_FLEET and credential.is_admin:
        # The admin key has no fleet: a fleet entry would reach no fleet (ADR 0060).
        raise PermissionDenied(
            "the admin key writes 'self' or 'org' entries, not 'fleet' (ADR 0060)"
        )
    fleet_id: str | None = None
    if scope == SCOPE_FLEET and credential.access_controlled and not credential.is_admin:
        # The entry lands in the home fleet; legacy and admin are unbound.
        if credential.home_fleet_id is None:
            raise PermissionDenied("agent has no home fleet; cannot write scope 'fleet' (ADR 0011)")
        fleet_id = credential.home_fleet_id
    return WriteResolution(scope=scope, fleet_id=fleet_id)
