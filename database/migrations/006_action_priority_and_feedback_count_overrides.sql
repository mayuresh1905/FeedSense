USE feedsense;

ALTER TABLE actions
    ADD COLUMN priority_override VARCHAR(10) NULL,
    ADD COLUMN similar_feedback_count_override INT NULL,
    ADD CONSTRAINT ck_actions_priority_override
        CHECK (priority_override IS NULL OR priority_override IN ('High', 'Medium', 'Low')),
    ADD CONSTRAINT ck_actions_similar_feedback_count_override_nonnegative
        CHECK (similar_feedback_count_override IS NULL OR similar_feedback_count_override >= 0);
