-- Rollback (ADR 0020): drops the note column, so every request's note is lost,
-- and removes the `agent.reject` and `portal` audit rows the CHECKs it restores
-- (0036's) cannot hold. `hivemind-migrate` refuses this unless
-- `--discard-audit-rows` is given (ADR 0119). Agents deleted by a rejection
-- stay deleted.
DELETE FROM audit_log WHERE action = 'agent.reject' OR actor_kind = 'portal';

SET LOCAL lock_timeout = '5s';
ALTER TABLE agents DROP COLUMN IF EXISTS note;
ALTER TABLE audit_log DROP CONSTRAINT IF EXISTS audit_log_actor_kind_check;
ALTER TABLE audit_log
    ADD CONSTRAINT audit_log_actor_kind_check
    CHECK (actor_kind IN ('admin_key', 'cli', 'org_key', 'agent_key'));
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
        'agent.rename'
    ));
