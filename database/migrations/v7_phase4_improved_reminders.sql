-- Planova Migration v7: Phase 4 - Improved Reminder System
-- Additive & idempotent for MySQL 8.0 and TiDB Cloud Serverless.

SET FOREIGN_KEY_CHECKS=0;

ALTER TABLE reminders MODIFY COLUMN task_id INT NULL;
ALTER TABLE reminders ADD COLUMN occurrence_id INT NULL;
ALTER TABLE reminders ADD COLUMN habit_id INT NULL;
ALTER TABLE reminders ADD COLUMN preset_type ENUM('at_time', '10_min_before', '30_min_before', '1_hour_before', '1_day_before', 'custom') NOT NULL DEFAULT 'custom';
ALTER TABLE reminders ADD COLUMN offset_minutes INT NULL;
ALTER TABLE reminders ADD COLUMN recurrence_enabled BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE reminders ADD COLUMN snoozed_until DATETIME NULL;
ALTER TABLE reminders ADD COLUMN snooze_count INT NOT NULL DEFAULT 0;
ALTER TABLE reminders ADD COLUMN timezone VARCHAR(50) NOT NULL DEFAULT 'UTC';
ALTER TABLE reminders ADD COLUMN processing_key VARCHAR(120) NULL;
ALTER TABLE reminders ADD UNIQUE KEY uk_rem_proc_key (processing_key);
ALTER TABLE reminders ADD CONSTRAINT fk_rem_occurrence FOREIGN KEY (occurrence_id) REFERENCES task_occurrences(id) ON DELETE CASCADE;
ALTER TABLE reminders ADD CONSTRAINT fk_rem_habit FOREIGN KEY (habit_id) REFERENCES habits(id) ON DELETE CASCADE;

ALTER TABLE notifications ADD COLUMN habit_id INT NULL;
ALTER TABLE notifications ADD COLUMN reminder_id INT NULL;
ALTER TABLE notifications ADD COLUMN dedup_key VARCHAR(120) NULL;
ALTER TABLE notifications ADD UNIQUE KEY uk_notif_dedup (dedup_key);
ALTER TABLE notifications ADD CONSTRAINT fk_notif_habit FOREIGN KEY (habit_id) REFERENCES habits(id) ON DELETE SET NULL;
ALTER TABLE notifications ADD CONSTRAINT fk_notif_reminder FOREIGN KEY (reminder_id) REFERENCES reminders(id) ON DELETE SET NULL;

SET FOREIGN_KEY_CHECKS=1;
