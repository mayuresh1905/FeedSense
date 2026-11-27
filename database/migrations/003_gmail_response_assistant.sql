USE feedsense;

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
