/* =====================================================================
   v11: proactive seat monitoring was removed from the project.
   Drops the monitoring tables and columns from a database that ran the
   older monitoring migrations (v8, v9, v10). Safe to run on any database:
   everything is IF EXISTS. Student e-mail addresses are kept.
   ===================================================================== */
DROP TABLE IF EXISTS notifications CASCADE;
DROP TABLE IF EXISTS monitoring_runs CASCADE;
DROP TABLE IF EXISTS seat_alert_requests CASCADE;
DROP TABLE IF EXISTS telegram_link_tokens CASCADE;
DROP TABLE IF EXISTS student_telegram_accounts CASCADE;
DROP TABLE IF EXISTS demo_seat_backup;

ALTER TABLE terms DROP COLUMN IF EXISTS registration_closes_at;

