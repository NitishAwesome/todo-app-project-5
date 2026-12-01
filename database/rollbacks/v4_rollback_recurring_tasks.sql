-- Rollback for Planova Migration v4: Phase 1 - Recurring Tasks
-- WARNING: Dropping these tables deletes recurring rules and occurrence history.

SET FOREIGN_KEY_CHECKS=0;

DROP TABLE IF EXISTS task_occurrence_subtask_states;
DROP TABLE IF EXISTS task_occurrences;
DROP TABLE IF EXISTS task_recurrence_rules;

ALTER TABLE tasks DROP INDEX idx_tasks_user_recurring;
ALTER TABLE tasks DROP COLUMN series_root_id;
ALTER TABLE tasks DROP COLUMN is_recurring;

SET FOREIGN_KEY_CHECKS=1;
