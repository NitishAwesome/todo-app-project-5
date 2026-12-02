-- Planova Migration v9: T-004 Task Completion Feedback & Admin Review System
-- Matches Common Technical Requirements v1.0 (Section 5)
-- Compatible with MySQL 8.0+ and TiDB Cloud Serverless (no ADD COLUMN IF NOT EXISTS)

SET FOREIGN_KEY_CHECKS=0;

-- Table A: task_review_submissions (13 columns)
CREATE TABLE IF NOT EXISTS task_review_submissions (
    id                INT AUTO_INCREMENT PRIMARY KEY,
    target_type       ENUM('task', 'occurrence', 'assignment') NOT NULL,
    target_id         INT NOT NULL,
    submitted_by      INT NOT NULL,
    submitter_name    VARCHAR(100) NOT NULL,
    assigned_admin_id INT NULL,
    title             VARCHAR(255) NOT NULL,
    source_snapshot   JSON NOT NULL,
    completion_notes  TEXT NOT NULL,
    proof_url         VARCHAR(2048) NULL,
    review_status     ENUM('pending_review', 'approved', 'changes_requested', 'rejected')
                      NOT NULL DEFAULT 'pending_review',
    attempt_number    INT NOT NULL,
    submitted_at      DATETIME(6) NOT NULL,

    CONSTRAINT fk_trs_submitted_by
        FOREIGN KEY (submitted_by) REFERENCES users(id) ON DELETE CASCADE,
    CONSTRAINT fk_trs_assigned_admin
        FOREIGN KEY (assigned_admin_id) REFERENCES users(id) ON DELETE SET NULL,

    CONSTRAINT chk_trs_target_id_positive CHECK (target_id > 0),
    CONSTRAINT chk_trs_attempt_positive CHECK (attempt_number > 0),

    CONSTRAINT uq_review_target_attempt UNIQUE (submitted_by, target_type, target_id, attempt_number),

    INDEX ix_review_status_date (review_status, submitted_at, id),
    INDEX ix_review_admin_status (assigned_admin_id, review_status, submitted_at),
    INDEX ix_review_owner_date (submitted_by, submitted_at, id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Table B: task_review_feedback (7 columns)
CREATE TABLE IF NOT EXISTS task_review_feedback (
    id            INT AUTO_INCREMENT PRIMARY KEY,
    submission_id INT NOT NULL,
    reviewed_by   INT NULL,
    reviewer_name VARCHAR(100) NOT NULL,
    decision      ENUM('approved', 'changes_requested', 'rejected') NOT NULL,
    comments      TEXT NULL,
    reviewed_at   DATETIME(6) NOT NULL,

    CONSTRAINT uq_trf_submission UNIQUE (submission_id),
    CONSTRAINT fk_trf_submission
        FOREIGN KEY (submission_id) REFERENCES task_review_submissions(id) ON DELETE CASCADE,
    CONSTRAINT fk_trf_reviewed_by
        FOREIGN KEY (reviewed_by) REFERENCES users(id) ON DELETE SET NULL,

    INDEX ix_review_feedback_reviewer (reviewed_by, reviewed_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

SET FOREIGN_KEY_CHECKS=1;
