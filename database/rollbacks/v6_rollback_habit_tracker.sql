-- Rollback for Planova Migration v6: Phase 3 - Habit Tracker
SET FOREIGN_KEY_CHECKS=0;

DROP TABLE IF EXISTS habit_logs;
DROP TABLE IF EXISTS habits;

SET FOREIGN_KEY_CHECKS=1;
