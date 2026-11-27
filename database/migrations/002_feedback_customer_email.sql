-- Replace feedback source metadata with customer email without deleting feedback rows.
USE feedsense;

SET @has_customer_email = (
    SELECT COUNT(*)
    FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'feedback'
      AND column_name = 'customer_email'
);
SET @customer_email_ddl = IF(
    @has_customer_email = 0,
    'ALTER TABLE feedback ADD COLUMN customer_email VARCHAR(150) NULL AFTER customer_name',
    'SELECT 1'
);
PREPARE feedsense_customer_email_stmt FROM @customer_email_ddl;
EXECUTE feedsense_customer_email_stmt;
DEALLOCATE PREPARE feedsense_customer_email_stmt;

SET @has_source = (
    SELECT COUNT(*)
    FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'feedback'
      AND column_name = 'source'
);
SET @drop_source_ddl = IF(
    @has_source > 0,
    'ALTER TABLE feedback DROP COLUMN source',
    'SELECT 1'
);
PREPARE feedsense_drop_source_stmt FROM @drop_source_ddl;
EXECUTE feedsense_drop_source_stmt;
DEALLOCATE PREPARE feedsense_drop_source_stmt;
