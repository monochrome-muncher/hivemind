-- transactional: false
--
-- ADR 0197: the author's History finds `entry.dismiss_flags` rows by `detail.author`, as it
-- does `entry.withdraw` rows (0030). Partial index so the subject query stays a BitmapOr.
--
-- `CONCURRENTLY` (hence `-- transactional: false`, ADR 0020 §6 / ADR 0025) so nothing takes
-- a write lock while sibling replicas append audit rows; `IF NOT EXISTS` because a cancelled
-- build leaves an INVALID index behind (docs/ops-runbook.md).
--
-- Expand-and-contract (ADR 0020): a new index is invisible to an older sibling.
CREATE INDEX CONCURRENTLY IF NOT EXISTS audit_log_dismiss_flags_author_idx
    ON audit_log ((detail->>'author'), occurred_at)
    WHERE action = 'entry.dismiss_flags';
