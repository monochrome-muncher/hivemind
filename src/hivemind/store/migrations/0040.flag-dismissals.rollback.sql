-- Rollback (ADR 0020): drops the dismissals, so every dismissed flag is back in the
-- flag backlog, and removes the `entry.dismiss_flags` audit rows the CHECK it
-- restores (0039's) cannot hold. `hivemind-migrate` refuses this unless
-- `--discard-audit-rows` is given (ADR 0119).
DELETE FROM audit_log WHERE action = 'entry.dismiss_flags';

SET LOCAL lock_timeout = '5s';
DROP TABLE IF EXISTS flag_dismissals;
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
