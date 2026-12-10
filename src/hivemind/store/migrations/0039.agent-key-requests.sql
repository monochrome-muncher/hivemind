-- ADR 0188: an agent's key can be requested from the agent portal, and rejecting
-- a pending registration deletes it, which frees the name.
--
-- `agents.note` is what the requester wrote about the agent (which part of the
-- organization it is for); the admin reads it, nobody else. NULL for an agent
-- registered with the org key.
--
-- The audit CHECKs are widened the 0014 ... 0036 way: `agent.reject` for the
-- admin's rejection, and the actor kind `portal` for a key request, which has no
-- key to name (the owner alias goes in `detail`, unverified like `cli`).
--
-- ADR 0020 expand-and-contract: one nullable column with no default (a
-- catalogue change that rewrites nothing) and two widened CHECKs. An older pod
-- ignores the column and never writes the action or the actor kind. Nothing is
-- backfilled; rejections already stored as `revoked` stay so.
SET LOCAL lock_timeout = '5s';
ALTER TABLE agents ADD COLUMN IF NOT EXISTS note text;
ALTER TABLE audit_log DROP CONSTRAINT IF EXISTS audit_log_actor_kind_check;
ALTER TABLE audit_log
    ADD CONSTRAINT audit_log_actor_kind_check
    CHECK (actor_kind IN ('admin_key', 'cli', 'org_key', 'agent_key', 'portal'));
ALTER TABLE audit_log DROP CONSTRAINT IF EXISTS audit_log_action_check;
ALTER TABLE audit_log
    ADD CONSTRAINT audit_log_action_check
    CHECK (action IN (
        'agent.register',
        'agent.activate',
        'agent.trust_level_set',
        'agent.home_fleet_set',
        'agent.revoke',
        'fleet.create',
        'org_key.rotate',
        'entry.withdraw',
        'admin_key.issue',
        'admin_key.revoke',
        'agent_key.issue',
        'entry.pin',
        'entry.unpin',
        'fleet.merge',
        'fleet.unmerge',
        'fleet.rename',
        'agent_key.replace',
        'agent.cleanup',
        'agent.cleanup_undo',
        'fleet.move_agents',
        'fleet.move_undo',
        'agent.retire',
        'agent.retire_undo',
        'agent_key.lock',
        'schema.rollback',
        'agent.owner_set',
        'entry.restore',
        'entry.redact',
        'fleet.phase_set',
        'fleet.phase_clear',
        'agent.role_set',
        'agent.role_clear',
        'entry.move_to_self',
        'agent.rename',
        'agent.reject'
    ));
