USE feedsense;

ALTER TABLE actions
    ADD COLUMN assignee_text VARCHAR(200) NULL;
