-- Rollback (ADR 0020): drops the index; no audit row is touched.
-- `CONCURRENTLY`, governed by the forward file's `-- transactional: false`.
DROP INDEX CONCURRENTLY IF EXISTS audit_log_dismiss_flags_author_idx;
