-- Preserve existing account values while renaming the users' full-name column to username.
USE feedsense;

SET @has_name = (
    SELECT COUNT(*)
    FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'users'
      AND column_name = 'name'
);
SET @has_username = (
    SELECT COUNT(*)
    FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'users'
      AND column_name = 'username'
);
SET @rename_user_name_ddl = IF(
    @has_name > 0 AND @has_username = 0,
    'ALTER TABLE users CHANGE COLUMN name username VARCHAR(100) NOT NULL',
    'SELECT 1'
);
PREPARE feedsense_user_username_stmt FROM @rename_user_name_ddl;
EXECUTE feedsense_user_username_stmt;
DEALLOCATE PREPARE feedsense_user_username_stmt;
