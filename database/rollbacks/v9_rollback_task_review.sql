-- Rollback for Planova Migration v9: T-004 Task Review System
-- WARNING: Destructive to review history; test only on disposable data.

SET FOREIGN_KEY_CHECKS=0;

DROP TABLE IF EXISTS task_review_feedback;
DROP TABLE IF EXISTS task_review_submissions;
DELETE FROM schema_migrations WHERE version = 'v9_task_review_system';

SET FOREIGN_KEY_CHECKS=1;
