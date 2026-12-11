-- ADR 0192: an admin can dismiss the flags on an entry.
--
-- `flag_dismissals` holds at most one row per entry: when the admin dismissed its
-- flags and why. A `stale`/`wrong` verdict whose `updated_at` is at or before
-- `dismissed_at` is left out of the flag backlog and the health counts; the
-- verdict rows themselves are never touched. A second dismissal replaces the row.
--
-- The audit CHECK is widened the 0014 ... 0039 way with `entry.dismiss_flags`.
--
-- ADR 0020 expand-and-contract: one new table nothing else reads and one widened
-- CHECK. An older pod ignores the table and never writes the action.
SET LOCAL lock_timeout = '5s';
CREATE TABLE IF NOT EXISTS flag_dismissals (
    entry_id uuid PRIMARY KEY REFERENCES entries(id) ON DELETE CASCADE,
    dismissed_at timestamptz NOT NULL,
    reason text NOT NULL
);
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
        'agent.reject',
        'entry.dismiss_flags'
    ));
