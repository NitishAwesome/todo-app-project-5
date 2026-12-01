-- Rollback for Planova Migration v5: Phase 2 - Trash and Restore
SET FOREIGN_KEY_CHECKS=0;

ALTER TABLE task_occurrences DROP COLUMN deleted_at;

ALTER TABLE tasks DROP FOREIGN KEY fk_tasks_deleted_by;
ALTER TABLE tasks DROP INDEX idx_tasks_user_deleted;
ALTER TABLE tasks DROP COLUMN purge_after;
ALTER TABLE tasks DROP COLUMN deleted_by;
ALTER TABLE tasks DROP COLUMN deleted_at;

SET FOREIGN_KEY_CHECKS=1;
