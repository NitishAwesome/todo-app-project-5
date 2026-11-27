-- ==============================================================================
-- Planova Safe Database Upgrade (MySQL 8.0 Compatible & Idempotent)
-- Target Database : todo_app
-- MySQL Version   : 8.0.43+
-- Author          : Academic Group 5 (Planova)
--
-- SAFETY GUARANTEES:
--  1. NO DROP DATABASE, NO DROP TABLE, NO TRUNCATE, NO DELETE.
--  2. 100% Idempotent: safe to run multiple times without duplicate errors.
--  3. Preserves all existing users, password hashes, tasks, and relationships.
--  4. Does NOT grant ALL PRIVILEGES to todo_backend.
-- ==============================================================================

USE todo_app;
SET FOREIGN_KEY_CHECKS=0;

-- ------------------------------------------------------------------------------
-- HELPER PROCEDURES FOR IDEMPOTENT COLUMN & CONSTRAINT MODIFICATIONS
-- (These temporary helpers are cleanly removed at the end of the script)
-- ------------------------------------------------------------------------------
DELIMITER $$

DROP PROCEDURE IF EXISTS sp_add_column_if_missing $$
CREATE PROCEDURE sp_add_column_if_missing(
    IN p_table_name VARCHAR(64),
    IN p_column_name VARCHAR(64),
    IN p_column_def TEXT
)
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = p_table_name
          AND COLUMN_NAME = p_column_name
    ) THEN
        SET @stmt = CONCAT('ALTER TABLE `', p_table_name, '` ADD COLUMN `', p_column_name, '` ', p_column_def);
        PREPARE s FROM @stmt;
        EXECUTE s;
        DEALLOCATE PREPARE s;
    END IF;
END $$

DROP PROCEDURE IF EXISTS sp_add_fk_if_missing $$
CREATE PROCEDURE sp_add_fk_if_missing(
    IN p_table_name VARCHAR(64),
    IN p_constraint_name VARCHAR(64),
    IN p_fk_clause TEXT
)
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.TABLE_CONSTRAINTS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = p_table_name
          AND CONSTRAINT_NAME = p_constraint_name
    ) THEN
        SET @stmt = CONCAT('ALTER TABLE `', p_table_name, '` ADD CONSTRAINT `', p_constraint_name, '` ', p_fk_clause);
        PREPARE s FROM @stmt;
        EXECUTE s;
        DEALLOCATE PREPARE s;
    END IF;
END $$

DELIMITER ;

-- ------------------------------------------------------------------------------
-- 1. UPGRADE USERS TABLE: Add is_active column
-- ------------------------------------------------------------------------------
CALL sp_add_column_if_missing('users', 'is_active', 'TINYINT(1) NOT NULL DEFAULT 1 AFTER role');

-- ------------------------------------------------------------------------------
-- 2. CREATE V2 SMART PRODUCTIVITY TABLES
-- ------------------------------------------------------------------------------

-- 2.1 Subtasks Table
CREATE TABLE IF NOT EXISTS subtasks (
    id INT AUTO_INCREMENT PRIMARY KEY,
    task_id INT NOT NULL,
    user_id INT NOT NULL,
    title VARCHAR(255) NOT NULL,
    is_completed BOOLEAN NOT NULL DEFAULT FALSE,
    sort_order INT NOT NULL DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_subtasks_task FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE,
    CONSTRAINT fk_subtasks_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    INDEX idx_subtasks_task_order (task_id, sort_order)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 2.2 Tags Table
CREATE TABLE IF NOT EXISTS tags (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    name VARCHAR(50) NOT NULL,
    color VARCHAR(20) NOT NULL DEFAULT '#6366f1',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_tags_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    UNIQUE KEY uk_user_tag (user_id, name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 2.3 Task Tags Junction Table
CREATE TABLE IF NOT EXISTS task_tags (
    task_id INT NOT NULL,
    tag_id INT NOT NULL,
    PRIMARY KEY (task_id, tag_id),
    CONSTRAINT fk_tt_task FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE,
    CONSTRAINT fk_tt_tag FOREIGN KEY (tag_id) REFERENCES tags(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 2.4 Reminders Table
CREATE TABLE IF NOT EXISTS reminders (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    task_id INT NOT NULL,
    remind_at DATETIME NOT NULL,
    status ENUM('Pending', 'Triggered', 'Cancelled') NOT NULL DEFAULT 'Pending',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    triggered_at DATETIME NULL,
    CONSTRAINT fk_reminders_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    CONSTRAINT fk_reminders_task FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE,
    INDEX idx_reminders_due (remind_at, status),
    INDEX idx_reminders_user_status (user_id, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 2.5 In-App Notifications Table
CREATE TABLE IF NOT EXISTS notifications (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    task_id INT NULL,
    type VARCHAR(50) NOT NULL DEFAULT 'reminder',
    title VARCHAR(150) NOT NULL,
    message TEXT NOT NULL,
    is_read BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    read_at DATETIME NULL,
    CONSTRAINT fk_notifications_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    CONSTRAINT fk_notifications_task FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE SET NULL,
    INDEX idx_notifications_user_read (user_id, is_read, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 2.6 Task Activity History Logs Table
CREATE TABLE IF NOT EXISTS task_activity_logs (
    id INT AUTO_INCREMENT PRIMARY KEY,
    task_id INT NOT NULL,
    actor_user_id INT NOT NULL,
    action VARCHAR(50) NOT NULL,
    changed_fields TEXT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_activity_task FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE,
    CONSTRAINT fk_activity_actor FOREIGN KEY (actor_user_id) REFERENCES users(id) ON DELETE CASCADE,
    INDEX idx_activity_task_created (task_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 2.7 User Preferences Table
CREATE TABLE IF NOT EXISTS user_preferences (
    user_id INT PRIMARY KEY,
    theme VARCHAR(20) NOT NULL DEFAULT 'light',
    timezone VARCHAR(50) NOT NULL DEFAULT 'UTC',
    notifications_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    default_task_view VARCHAR(20) NOT NULL DEFAULT 'dashboard',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_pref_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ------------------------------------------------------------------------------
-- 3. UPGRADE TASKS TABLE: Exact due time, datetime & timezone
-- ------------------------------------------------------------------------------
CALL sp_add_column_if_missing('tasks', 'due_time', 'TIME NULL AFTER due_date');
CALL sp_add_column_if_missing('tasks', 'due_datetime', 'DATETIME NULL AFTER due_time');
CALL sp_add_column_if_missing('tasks', 'timezone', "VARCHAR(50) NOT NULL DEFAULT 'UTC' AFTER due_datetime");

-- ------------------------------------------------------------------------------
-- 4. CREATE V3 TEAM COLLABORATION TABLES
-- ------------------------------------------------------------------------------

-- 4.1 Team Tasks Table
CREATE TABLE IF NOT EXISTS team_tasks (
    id INT AUTO_INCREMENT PRIMARY KEY,
    admin_id INT NOT NULL,
    title VARCHAR(255) NOT NULL,
    description TEXT NULL,
    instructions TEXT NULL,
    priority ENUM('Low', 'Medium', 'High') NOT NULL DEFAULT 'Medium',
    due_date DATE NULL,
    due_time TIME NULL,
    due_datetime DATETIME NULL,
    timezone VARCHAR(50) NOT NULL DEFAULT 'UTC',
    checklist JSON NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_team_tasks_admin FOREIGN KEY (admin_id) REFERENCES users(id) ON DELETE CASCADE,
    INDEX idx_team_tasks_admin (admin_id),
    INDEX idx_team_tasks_due (due_datetime)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 4.2 Task Assignments Table
CREATE TABLE IF NOT EXISTS task_assignments (
    id INT AUTO_INCREMENT PRIMARY KEY,
    team_task_id INT NOT NULL,
    user_id INT NOT NULL,
    status ENUM('Pending', 'InProgress', 'Completed') NOT NULL DEFAULT 'Pending',
    progress_percent INT NOT NULL DEFAULT 0,
    assigned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    started_at DATETIME NULL,
    completed_at DATETIME NULL,
    last_activity_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    notes TEXT NULL,
    blockers TEXT NULL,
    checklist_state JSON NULL,
    CONSTRAINT fk_ta_team_task FOREIGN KEY (team_task_id) REFERENCES team_tasks(id) ON DELETE CASCADE,
    CONSTRAINT fk_ta_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    UNIQUE KEY uk_team_task_user (team_task_id, user_id),
    INDEX idx_ta_user_status (user_id, status),
    INDEX idx_ta_team_task (team_task_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 4.3 Assignment Discussions Table
CREATE TABLE IF NOT EXISTS assignment_discussions (
    id INT AUTO_INCREMENT PRIMARY KEY,
    assignment_id INT NOT NULL,
    sender_id INT NOT NULL,
    sender_role ENUM('Admin', 'User') NOT NULL,
    message_type ENUM('comment', 'inquiry', 'progress_update', 'blocker_report', 'reminder', 'system') NOT NULL DEFAULT 'comment',
    message TEXT NOT NULL,
    progress_percent INT NULL,
    status_update ENUM('Pending', 'InProgress', 'Completed') NULL,
    is_read BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_ad_assignment FOREIGN KEY (assignment_id) REFERENCES task_assignments(id) ON DELETE CASCADE,
    CONSTRAINT fk_ad_sender FOREIGN KEY (sender_id) REFERENCES users(id) ON DELETE CASCADE,
    INDEX idx_ad_assignment_created (assignment_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ------------------------------------------------------------------------------
-- 5. UPGRADE NOTIFICATIONS TABLE: Link assignments & actor metadata
-- ------------------------------------------------------------------------------
CALL sp_add_column_if_missing('notifications', 'assignment_id', 'INT NULL AFTER task_id');
CALL sp_add_column_if_missing('notifications', 'action_url', 'VARCHAR(255) NULL AFTER message');
CALL sp_add_column_if_missing('notifications', 'actor_name', 'VARCHAR(100) NULL AFTER action_url');
CALL sp_add_fk_if_missing('notifications', 'fk_notif_assignment', 'FOREIGN KEY (assignment_id) REFERENCES task_assignments(id) ON DELETE CASCADE');

-- ------------------------------------------------------------------------------
-- 6. GRANT APPLICATION PERMISSIONS TO BACKEND USER ON NEW TABLES
-- (Maintains principle of least privilege: DML only, NO ALTER/DROP permissions)
-- ------------------------------------------------------------------------------
GRANT SELECT, INSERT, UPDATE, DELETE ON todo_app.* TO 'todo_backend'@'localhost';

-- ------------------------------------------------------------------------------
-- CLEANUP TEMPORARY HELPER PROCEDURES
-- ------------------------------------------------------------------------------
DROP PROCEDURE IF EXISTS sp_add_column_if_missing;
DROP PROCEDURE IF EXISTS sp_add_fk_if_missing;

SET FOREIGN_KEY_CHECKS=1;

-- ------------------------------------------------------------------------------
-- VERIFICATION QUERY
-- ------------------------------------------------------------------------------
SELECT TABLE_NAME, TABLE_ROWS 
FROM information_schema.TABLES 
WHERE TABLE_SCHEMA = 'todo_app'
ORDER BY TABLE_NAME;
