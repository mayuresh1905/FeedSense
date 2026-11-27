USE feedsense;

ALTER TABLE feedback
    ADD COLUMN matching_decision VARCHAR(20) NULL AFTER similar_group_id;
