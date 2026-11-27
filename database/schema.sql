CREATE DATABASE IF NOT EXISTS feedsense CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE feedsense;

CREATE TABLE IF NOT EXISTS businesses (
    id INT AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(150) NOT NULL,
    business_type VARCHAR(100) NULL,
    email VARCHAR(150) NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS users (
    id INT AUTO_INCREMENT PRIMARY KEY,
    business_id INT NOT NULL,
    username VARCHAR(100) NOT NULL,
    email VARCHAR(150) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    role VARCHAR(50) NOT NULL DEFAULT 'staff',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uq_users_email (email),
    INDEX idx_users_business (business_id),
    CONSTRAINT fk_users_business FOREIGN KEY (business_id) REFERENCES businesses(id) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS similar_groups (
    id INT AUTO_INCREMENT PRIMARY KEY,
    business_id INT NOT NULL,
    title VARCHAR(200) NOT NULL,
    representative_text TEXT NOT NULL,
    category VARCHAR(50) NULL,
    occurrence_count INT NOT NULL DEFAULT 1,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_groups_business (business_id),
    CONSTRAINT fk_groups_business FOREIGN KEY (business_id) REFERENCES businesses(id) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS feedback (
    id INT AUTO_INCREMENT PRIMARY KEY,
    business_id INT NOT NULL,
    customer_name VARCHAR(100) NOT NULL,
    customer_email VARCHAR(150) NULL,
    product_service VARCHAR(150) NULL,
    message TEXT NOT NULL,
    submitted_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    sentiment VARCHAR(20) NULL,
    sentiment_score FLOAT NULL,
    severity_score FLOAT NULL,
    category VARCHAR(50) NULL,
    similar_group_id INT NULL,
    matching_decision VARCHAR(20) NULL,
    priority_score FLOAT NULL,
    status VARCHAR(30) NOT NULL DEFAULT 'new',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_feedback_business (business_id),
    INDEX idx_feedback_similar_group (similar_group_id),
    INDEX idx_feedback_status (status),
    INDEX idx_feedback_submitted_at (submitted_at),
    CONSTRAINT fk_feedback_business FOREIGN KEY (business_id) REFERENCES businesses(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_feedback_similar_group FOREIGN KEY (similar_group_id) REFERENCES similar_groups(id) ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS actions (
    id INT AUTO_INCREMENT PRIMARY KEY,
    business_id INT NOT NULL,
    feedback_id INT NULL,
    similar_group_id INT NULL,
    priority_override VARCHAR(10) NULL,
    similar_feedback_count_override INT NULL,
    title VARCHAR(200) NOT NULL,
    description TEXT NULL,
    assigned_to INT NULL,
    assignee_text VARCHAR(200) NULL,
    status VARCHAR(30) NOT NULL DEFAULT 'open',
    deadline DATETIME NULL,
    expected_resolution_date DATE NULL,
    scheduled_time TIME NULL,
    is_calendar_event BOOLEAN NOT NULL DEFAULT FALSE,
    completed_at DATETIME NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_actions_business (business_id),
    INDEX idx_actions_feedback (feedback_id),
    INDEX idx_actions_group (similar_group_id),
    INDEX idx_actions_assignee (assigned_to),
    INDEX idx_actions_status (status),
    INDEX idx_actions_deadline (deadline),
    CONSTRAINT fk_actions_business FOREIGN KEY (business_id) REFERENCES businesses(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_actions_feedback FOREIGN KEY (feedback_id) REFERENCES feedback(id) ON DELETE SET NULL ON UPDATE CASCADE,
    CONSTRAINT fk_actions_group FOREIGN KEY (similar_group_id) REFERENCES similar_groups(id) ON DELETE SET NULL ON UPDATE CASCADE,
    CONSTRAINT fk_actions_assignee FOREIGN KEY (assigned_to) REFERENCES users(id) ON DELETE SET NULL ON UPDATE CASCADE,
    CONSTRAINT ck_actions_priority_override CHECK (priority_override IS NULL OR priority_override IN ('High', 'Medium', 'Low')),
    CONSTRAINT ck_actions_similar_feedback_count_override_nonnegative CHECK (similar_feedback_count_override IS NULL OR similar_feedback_count_override >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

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

CREATE TABLE IF NOT EXISTS impact_logs (
    id INT AUTO_INCREMENT PRIMARY KEY,
    business_id INT NOT NULL,
    action_id INT NOT NULL,
    metric_name VARCHAR(100) NOT NULL,
    before_value FLOAT NULL,
    after_value FLOAT NULL,
    notes TEXT NULL,
    recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_impact_business (business_id),
    INDEX idx_impact_action (action_id),
    INDEX idx_impact_recorded (recorded_at),
    CONSTRAINT fk_impact_business FOREIGN KEY (business_id) REFERENCES businesses(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_impact_action FOREIGN KEY (action_id) REFERENCES actions(id) ON DELETE CASCADE ON UPDATE CASCADE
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

CREATE TABLE IF NOT EXISTS gmail_authorizations (
    id INT AUTO_INCREMENT PRIMARY KEY,
    business_id INT NOT NULL,
    authorized_by INT NULL,
    encrypted_refresh_token TEXT NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uq_gmail_authorization_business (business_id),
    INDEX idx_gmail_authorization_user (authorized_by),
    CONSTRAINT fk_gmail_authorization_business FOREIGN KEY (business_id) REFERENCES businesses(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_gmail_authorization_user FOREIGN KEY (authorized_by) REFERENCES users(id) ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS gmail_oauth_states (
    id INT AUTO_INCREMENT PRIMARY KEY,
    state_hash CHAR(64) NOT NULL,
    business_id INT NOT NULL,
    user_id INT NOT NULL,
    feedback_id INT NOT NULL,
    response_draft_id INT NOT NULL,
    expires_at DATETIME NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_gmail_oauth_state_hash (state_hash),
    INDEX idx_gmail_oauth_business (business_id),
    INDEX idx_gmail_oauth_user (user_id),
    INDEX idx_gmail_oauth_feedback (feedback_id),
    INDEX idx_gmail_oauth_draft (response_draft_id),
    INDEX idx_gmail_oauth_expiration (expires_at),
    CONSTRAINT fk_gmail_oauth_business FOREIGN KEY (business_id) REFERENCES businesses(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_gmail_oauth_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_gmail_oauth_feedback FOREIGN KEY (feedback_id) REFERENCES feedback(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_gmail_oauth_draft FOREIGN KEY (response_draft_id) REFERENCES response_drafts(id) ON DELETE CASCADE ON UPDATE CASCADE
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
