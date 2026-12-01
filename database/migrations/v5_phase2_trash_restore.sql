-- Planova Migration v5: Phase 2 - Trash and Restore (Soft Delete System)
-- Additive & idempotent for MySQL 8.0 and TiDB Cloud Serverless.

SET FOREIGN_KEY_CHECKS=0;

ALTER TABLE tasks ADD COLUMN deleted_at DATETIME NULL;
ALTER TABLE tasks ADD COLUMN deleted_by INT NULL;
ALTER TABLE tasks ADD COLUMN purge_after DATETIME NULL;
ALTER TABLE tasks ADD INDEX idx_tasks_user_deleted (user_id, deleted_at);
ALTER TABLE tasks ADD CONSTRAINT fk_tasks_deleted_by FOREIGN KEY (deleted_by) REFERENCES users(id) ON DELETE SET NULL;

ALTER TABLE task_occurrences ADD COLUMN deleted_at DATETIME NULL;

SET FOREIGN_KEY_CHECKS=1;
