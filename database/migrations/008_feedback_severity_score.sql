USE feedsense;

ALTER TABLE feedback
    ADD COLUMN severity_score FLOAT NULL AFTER sentiment_score;
