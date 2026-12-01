-- Rollback for Planova Migration v7: Phase 4 - Improved Reminders
SET FOREIGN_KEY_CHECKS=0;

ALTER TABLE notifications DROP FOREIGN KEY fk_notif_reminder;
ALTER TABLE notifications DROP FOREIGN KEY fk_notif_habit;
ALTER TABLE notifications DROP INDEX uk_notif_dedup;
ALTER TABLE notifications DROP COLUMN dedup_key;
ALTER TABLE notifications DROP COLUMN reminder_id;
ALTER TABLE notifications DROP COLUMN habit_id;

ALTER TABLE reminders DROP FOREIGN KEY fk_rem_habit;
ALTER TABLE reminders DROP FOREIGN KEY fk_rem_occurrence;
ALTER TABLE reminders DROP INDEX uk_rem_proc_key;
ALTER TABLE reminders DROP COLUMN processing_key;
ALTER TABLE reminders DROP COLUMN timezone;
ALTER TABLE reminders DROP COLUMN snooze_count;
ALTER TABLE reminders DROP COLUMN snoozed_until;
ALTER TABLE reminders DROP COLUMN recurrence_enabled;
ALTER TABLE reminders DROP COLUMN offset_minutes;
ALTER TABLE reminders DROP COLUMN preset_type;
ALTER TABLE reminders DROP COLUMN habit_id;
ALTER TABLE reminders DROP COLUMN occurrence_id;

SET FOREIGN_KEY_CHECKS=1;
