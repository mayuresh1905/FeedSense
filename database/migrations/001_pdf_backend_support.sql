-- One-time upgrade for databases created from the original FeedSense schema.
-- Existing rows had no account ownership metadata, so they are preserved under
-- one clearly named legacy business instead of being assigned to guessed users.
USE feedsense;

CREATE TABLE IF NOT EXISTS businesses (
    id INT AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(150) NOT NULL,
    business_type VARCHAR(100) NULL,
    email VARCHAR(150) NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO businesses (name, business_type, email)
SELECT 'Legacy FeedSense Data', NULL, NULL
WHERE NOT EXISTS (SELECT 1 FROM businesses WHERE name = 'Legacy FeedSense Data');
SET @legacy_business_id = (SELECT id FROM businesses WHERE name = 'Legacy FeedSense Data' ORDER BY id LIMIT 1);

ALTER TABLE users ADD COLUMN business_id INT NULL;
UPDATE users SET business_id = @legacy_business_id WHERE business_id IS NULL;
ALTER TABLE users MODIFY business_id INT NOT NULL;
ALTER TABLE users ADD INDEX idx_users_business (business_id);
ALTER TABLE users ADD CONSTRAINT fk_users_business FOREIGN KEY (business_id) REFERENCES businesses(id) ON DELETE CASCADE ON UPDATE CASCADE;

ALTER TABLE similar_groups ADD COLUMN business_id INT NULL, ADD COLUMN category VARCHAR(50) NULL;
UPDATE similar_groups SET business_id = @legacy_business_id WHERE business_id IS NULL;
ALTER TABLE similar_groups MODIFY business_id INT NOT NULL;
ALTER TABLE similar_groups ADD INDEX idx_groups_business (business_id);
ALTER TABLE similar_groups ADD CONSTRAINT fk_groups_business FOREIGN KEY (business_id) REFERENCES businesses(id) ON DELETE CASCADE ON UPDATE CASCADE;

ALTER TABLE feedback ADD COLUMN business_id INT NULL, ADD COLUMN product_service VARCHAR(150) NULL,
    ADD COLUMN source VARCHAR(50) NOT NULL DEFAULT 'Other';
UPDATE feedback SET business_id = @legacy_business_id WHERE business_id IS NULL;
ALTER TABLE feedback MODIFY business_id INT NOT NULL;
ALTER TABLE feedback ADD INDEX idx_feedback_business (business_id), ADD INDEX idx_feedback_submitted_at (submitted_at);
ALTER TABLE feedback ADD CONSTRAINT fk_feedback_business FOREIGN KEY (business_id) REFERENCES businesses(id) ON DELETE CASCADE ON UPDATE CASCADE;

ALTER TABLE actions ADD COLUMN business_id INT NULL, ADD COLUMN deadline DATETIME NULL,
    ADD COLUMN expected_resolution_date DATE NULL, ADD COLUMN scheduled_time TIME NULL,
    ADD COLUMN is_calendar_event BOOLEAN NOT NULL DEFAULT FALSE;
UPDATE actions SET business_id = @legacy_business_id WHERE business_id IS NULL;
ALTER TABLE actions MODIFY business_id INT NOT NULL;
ALTER TABLE actions ADD INDEX idx_actions_business (business_id), ADD INDEX idx_actions_deadline (deadline);
ALTER TABLE actions ADD CONSTRAINT fk_actions_business FOREIGN KEY (business_id) REFERENCES businesses(id) ON DELETE CASCADE ON UPDATE CASCADE;

ALTER TABLE impact_logs ADD COLUMN business_id INT NULL;
UPDATE impact_logs SET business_id = @legacy_business_id WHERE business_id IS NULL;
ALTER TABLE impact_logs MODIFY business_id INT NOT NULL;
ALTER TABLE impact_logs ADD INDEX idx_impact_business (business_id), ADD INDEX idx_impact_recorded (recorded_at);
ALTER TABLE impact_logs ADD CONSTRAINT fk_impact_business FOREIGN KEY (business_id) REFERENCES businesses(id) ON DELETE CASCADE ON UPDATE CASCADE;

CREATE TABLE IF NOT EXISTS action_progress (
    id INT AUTO_INCREMENT PRIMARY KEY,
    action_id INT NOT NULL,
    user_id INT NULL,
    note TEXT NOT NULL,
    status VARCHAR(30) NULL,
    expected_resolution_date DATE NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_action_progress_action (action_id),
    INDEX idx_action_progress_user (user_id),
    CONSTRAINT fk_action_progress_action FOREIGN KEY (action_id) REFERENCES actions(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_action_progress_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS business_settings (
    id INT AUTO_INCREMENT PRIMARY KEY,
    business_id INT NOT NULL,
    feedback_sources JSON NOT NULL,
    feedback_categories JSON NOT NULL,
    priority_similar_complaints BOOLEAN NOT NULL DEFAULT TRUE,
    priority_negative_sentiment BOOLEAN NOT NULL DEFAULT TRUE,
    priority_recency BOOLEAN NOT NULL DEFAULT TRUE,
    priority_customer_impact BOOLEAN NOT NULL DEFAULT TRUE,
    notify_high_priority BOOLEAN NOT NULL DEFAULT TRUE,
    notify_recurring_issue BOOLEAN NOT NULL DEFAULT TRUE,
    notify_action_deadline BOOLEAN NOT NULL DEFAULT FALSE,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uq_settings_business (business_id),
    CONSTRAINT fk_settings_business FOREIGN KEY (business_id) REFERENCES businesses(id) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO business_settings (business_id, feedback_sources, feedback_categories)
SELECT @legacy_business_id,
    JSON_ARRAY('Website Form', 'Google Reviews', 'Instagram', 'Email', 'Files'),
    JSON_ARRAY('Bug', 'Feature', 'UX', 'Pricing', 'Support', 'Performance', 'Other')
WHERE NOT EXISTS (SELECT 1 FROM business_settings WHERE business_id = @legacy_business_id);

CREATE TABLE IF NOT EXISTS response_drafts (
    id INT AUTO_INCREMENT PRIMARY KEY,
    business_id INT NOT NULL,
    feedback_id INT NOT NULL,
    created_by INT NULL,
    tone VARCHAR(30) NOT NULL DEFAULT 'professional',
    content TEXT NOT NULL,
    status VARCHAR(30) NOT NULL DEFAULT 'draft',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_response_business (business_id),
    INDEX idx_response_feedback (feedback_id),
    CONSTRAINT fk_response_business FOREIGN KEY (business_id) REFERENCES businesses(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_response_feedback FOREIGN KEY (feedback_id) REFERENCES feedback(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_response_user FOREIGN KEY (created_by) REFERENCES users(id) ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS password_reset_tokens (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    token_hash CHAR(64) NOT NULL,
    expires_at DATETIME NOT NULL,
    used_at DATETIME NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_password_reset_hash (token_hash),
    INDEX idx_password_reset_user (user_id),
    INDEX idx_password_reset_expiration (expires_at),
    CONSTRAINT fk_password_reset_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
