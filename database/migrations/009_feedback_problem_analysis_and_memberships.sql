-- Additive Duplicate Detection analysis and many-to-many membership schema.
-- Historical single-group assignments are copied into the junction table as
-- problem_index 0 and are not removed or changed in feedback.similar_group_id.

ALTER TABLE feedback
  ADD UNIQUE KEY uq_feedback_id_business_id (id, business_id);

ALTER TABLE similar_groups
  ADD UNIQUE KEY uq_similar_groups_id_business_id (id, business_id);

CREATE TABLE feedback_problem_analyses (
  feedback_id INT NOT NULL,
  business_id INT NOT NULL,
  model_tag VARCHAR(100) NOT NULL,
  prompt_version VARCHAR(50) NOT NULL,
  analysis_status VARCHAR(30) NOT NULL,
  problems_json JSON NOT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (feedback_id),
  KEY idx_fpa_business_id (business_id),
  CONSTRAINT fk_fpa_feedback_business
    FOREIGN KEY (feedback_id, business_id)
    REFERENCES feedback (id, business_id)
    ON DELETE CASCADE,
  CONSTRAINT fk_fpa_business
    FOREIGN KEY (business_id)
    REFERENCES businesses (id)
    ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE feedback_group_memberships (
  membership_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  feedback_id INT NOT NULL,
  similar_group_id INT NOT NULL,
  business_id INT NOT NULL,
  problem_index INT NOT NULL,
  problem_indexes_json JSON NOT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (membership_id),
  UNIQUE KEY uq_fgm_feedback_group (feedback_id, similar_group_id),
  KEY idx_fgm_feedback_business (feedback_id, business_id),
  KEY idx_fgm_group_business (similar_group_id, business_id),
  KEY idx_fgm_business_id (business_id),
  CONSTRAINT fk_fgm_feedback_business
    FOREIGN KEY (feedback_id, business_id)
    REFERENCES feedback (id, business_id)
    ON DELETE CASCADE,
  CONSTRAINT fk_fgm_group_business
    FOREIGN KEY (similar_group_id, business_id)
    REFERENCES similar_groups (id, business_id)
    ON DELETE CASCADE,
  CONSTRAINT fk_fgm_business
    FOREIGN KEY (business_id)
    REFERENCES businesses (id)
    ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

INSERT INTO feedback_group_memberships (
  feedback_id,
  similar_group_id,
  business_id,
  problem_index,
  problem_indexes_json
)
SELECT
  id,
  similar_group_id,
  business_id,
  0,
  JSON_ARRAY(0)
FROM feedback
WHERE similar_group_id IS NOT NULL;
