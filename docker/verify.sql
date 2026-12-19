SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' AND table_type = 'BASE TABLE' ORDER BY table_name;
SELECT conrelid::regclass AS table_name, conname, pg_get_constraintdef(oid) FROM pg_constraint WHERE connamespace = 'public'::regnamespace ORDER BY 1,2;
SELECT tablename, indexname, indexdef FROM pg_indexes WHERE schemaname = 'public' ORDER BY 1,2;
SELECT table_name, column_name, data_type, is_nullable FROM information_schema.columns
WHERE table_schema = 'public'
ORDER BY table_name, ordinal_position;
SELECT indexname FROM pg_indexes WHERE schemaname = 'public'
AND indexname IN ('uq_users_email_normalized', 'idx_otp_email_purpose', 'idx_reset_grants_user', 'idx_auth_sessions_user', 'idx_auth_rate_expiry')
ORDER BY indexname;
