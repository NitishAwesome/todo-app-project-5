-- Planova Migration v4: Phase 1 - Recurring Tasks, Occurrences & Independent Subtasks
-- Additive & idempotent for both MySQL 8.0 and TiDB Cloud Serverless.

SET FOREIGN_KEY_CHECKS=0;

-- 1. Extend tasks table with recurrence metadata
ALTER TABLE tasks ADD COLUMN is_recurring BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE tasks ADD COLUMN series_root_id INT NULL;
ALTER TABLE tasks ADD INDEX idx_tasks_user_recurring (user_id, is_recurring);

-- 2. Task Recurrence Rules (separates schedule definition from occurrence instances)
CREATE TABLE IF NOT EXISTS task_recurrence_rules (
    id INT AUTO_INCREMENT PRIMARY KEY,
    task_id INT NOT NULL,
    user_id INT NOT NULL,
    frequency ENUM('daily', 'weekdays', 'weekends', 'weekly', 'custom_days', 'monthly', 'yearly', 'custom_interval') NOT NULL,
    interval_value INT NOT NULL DEFAULT 1,
    interval_unit ENUM('day', 'week', 'month', 'year') NOT NULL DEFAULT 'day',
    weekdays_mask VARCHAR(32) NULL,
    month_day INT NULL,
    start_date DATE NOT NULL,
    scheduled_time TIME NULL,
    timezone VARCHAR(50) NOT NULL DEFAULT 'UTC',
    end_type ENUM('never', 'on_date', 'after_count') NOT NULL DEFAULT 'never',
    end_date DATE NULL,
    max_occurrences INT NULL,
    generated_count INT NOT NULL DEFAULT 0,
    status ENUM('active', 'paused', 'completed', 'archived') NOT NULL DEFAULT 'active',
    paused_at DATETIME NULL,
    pause_until DATE NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT uk_trr_task UNIQUE (task_id),
    CONSTRAINT fk_trr_task FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE,
    CONSTRAINT fk_trr_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    INDEX idx_trr_user_status (user_id, status),
    INDEX idx_trr_start (start_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 3. Task Occurrences (bounded individual instances + completion/skip/reschedule history)
CREATE TABLE IF NOT EXISTS task_occurrences (
    id INT AUTO_INCREMENT PRIMARY KEY,
    recurrence_rule_id INT NOT NULL,
    task_id INT NOT NULL,
    user_id INT NOT NULL,
    occurrence_index INT NOT NULL,
    original_date DATE NOT NULL,
    scheduled_date DATE NOT NULL,
    scheduled_time TIME NULL,
    scheduled_at_utc DATETIME NULL,
    status ENUM('Pending', 'InProgress', 'Completed', 'Skipped', 'Missed', 'Paused', 'Deleted') NOT NULL DEFAULT 'Pending',
    completed_at DATETIME NULL,
    skipped_at DATETIME NULL,
    rescheduled_at DATETIME NULL,
    is_exception BOOLEAN NOT NULL DEFAULT FALSE,
    title_override VARCHAR(255) NULL,
    description_override TEXT NULL,
    priority_override ENUM('Low', 'Medium', 'High') NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_occ_rule FOREIGN KEY (recurrence_rule_id) REFERENCES task_recurrence_rules(id) ON DELETE CASCADE,
    CONSTRAINT fk_occ_task FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE,
    CONSTRAINT fk_occ_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    UNIQUE KEY uk_occ_rule_original_date (recurrence_rule_id, original_date),
    INDEX idx_occ_user_sched (user_id, scheduled_date, status),
    INDEX idx_occ_task_sched (task_id, scheduled_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 4. Independent Subtask Completion States per Occurrence
CREATE TABLE IF NOT EXISTS task_occurrence_subtask_states (
    id INT AUTO_INCREMENT PRIMARY KEY,
    occurrence_id INT NOT NULL,
    subtask_id INT NOT NULL,
    is_completed BOOLEAN NOT NULL DEFAULT FALSE,
    completed_at DATETIME NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_toss_occ FOREIGN KEY (occurrence_id) REFERENCES task_occurrences(id) ON DELETE CASCADE,
    CONSTRAINT fk_toss_subtask FOREIGN KEY (subtask_id) REFERENCES subtasks(id) ON DELETE CASCADE,
    UNIQUE KEY uk_occ_subtask (occurrence_id, subtask_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

SET FOREIGN_KEY_CHECKS=1;
