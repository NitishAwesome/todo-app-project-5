-- Planova Migration v6: Phase 3 - Dedicated Habit Tracker
-- Additive & idempotent for MySQL 8.0 and TiDB Cloud Serverless.

SET FOREIGN_KEY_CHECKS=0;

CREATE TABLE IF NOT EXISTS habits (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    name VARCHAR(150) NOT NULL,
    description TEXT NULL,
    icon VARCHAR(32) NOT NULL DEFAULT '✨',
    color VARCHAR(20) NOT NULL DEFAULT '#6366f1',
    habit_type ENUM('boolean', 'quantitative') NOT NULL DEFAULT 'boolean',
    target_value INT NOT NULL DEFAULT 1,
    target_unit VARCHAR(30) NULL,
    frequency_type ENUM('daily', 'weekdays', 'weekends', 'weekly', 'custom_days', 'interval') NOT NULL DEFAULT 'daily',
    interval_days INT NOT NULL DEFAULT 1,
    weekdays_mask VARCHAR(32) NULL,
    target_days_per_week INT NULL,
    start_date DATE NOT NULL,
    reminder_time TIME NULL,
    timezone VARCHAR(50) NOT NULL DEFAULT 'UTC',
    is_paused BOOLEAN NOT NULL DEFAULT FALSE,
    paused_until DATE NULL,
    deleted_at DATETIME NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_habits_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    INDEX idx_habits_user_active (user_id, deleted_at, is_paused)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS habit_logs (
    id INT AUTO_INCREMENT PRIMARY KEY,
    habit_id INT NOT NULL,
    user_id INT NOT NULL,
    log_date DATE NOT NULL,
    status ENUM('Completed', 'Partial', 'Skipped', 'Missed') NOT NULL DEFAULT 'Completed',
    logged_value INT NOT NULL DEFAULT 0,
    target_value_snapshot INT NOT NULL DEFAULT 1,
    notes VARCHAR(255) NULL,
    completed_at DATETIME NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_hlog_habit FOREIGN KEY (habit_id) REFERENCES habits(id) ON DELETE CASCADE,
    CONSTRAINT fk_hlog_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    UNIQUE KEY uk_habit_log_date (habit_id, log_date),
    INDEX idx_hlog_user_date (user_id, log_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

SET FOREIGN_KEY_CHECKS=1;
